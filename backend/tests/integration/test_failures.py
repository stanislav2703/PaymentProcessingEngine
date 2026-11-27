import asyncio
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection

from app import main, operations
from app.config import Settings
from app.db import one, sql
from app.idempotency import execute
from app.main import create_app
from tests.conftest import Context
from tests.support import balance, movement, reconcile, send, setup


async def test_lock_timeout_does_not_keep_claim(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    body = movement(source, target, "20000")
    async with ctx.db.begin() as conn:
        await sql(conn, "SELECT id FROM accounts WHERE id = :id FOR UPDATE", id=UUID(source))
        response = await send(ctx.client, headers, "/transfers", body, "blocked")
        assert response.status_code == 503, response.text
    assert await balance(ctx.client, source) == ("100000", "0", "100000")
    result = await send(ctx.client, headers, "/transfers", body, "blocked")
    assert result.status_code == 201, result.text
    await reconcile(ctx.client, headers)


async def test_real_deadlock_retries_new_transaction(ctx: Context) -> None:
    _, a, b = await setup(ctx.client)
    async with ctx.db.connect() as conn:
        admin = await one(conn, "SELECT id FROM users WHERE username = 'admin'")
    assert admin is not None
    barrier = asyncio.Barrier(2)
    attempts: dict[str, int] = {a: 0, b: 0}

    async def command(conn: AsyncConnection, first: str, second: str) -> dict[str, str]:
        attempts[first] += 1
        await sql(conn, "SELECT id FROM accounts WHERE id = :id FOR UPDATE", id=UUID(first))
        if attempts[first] == 1:
            await barrier.wait()
        await sql(conn, "SELECT id FROM accounts WHERE id = :id FOR UPDATE", id=UUID(second))
        return {"locked": first}

    async def run(first: str, second: str) -> tuple[int, dict[str, object], bool]:
        return await execute(
            ctx.db,
            admin["id"],
            "deadlock-test",
            first,
            {},
            200,
            lambda conn: command(conn, first, second),
        )

    async with asyncio.timeout(15):
        results = await asyncio.gather(run(a, b), run(b, a))
    assert sorted(attempts.values()) == [1, 2]
    assert all(result[0] == 200 for result in results)


async def test_refund_shortfall_is_atomic(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    auth = await send(ctx.client, headers, "/payments", movement(source, target, "10000"))
    path = f"/payments/{auth.json()['payment_id']}"
    await send(ctx.client, headers, path + "/capture")
    await send(ctx.client, headers, "/transfers", movement(target, source, "10000"))
    result = await send(ctx.client, headers, path + "/refunds", {"amount": "1"})
    assert result.status_code == 409 and result.json()["error"]["code"] == "insufficient_funds"
    payment = await ctx.client.get("/api/v1" + path)
    assert payment.json()["refunded"] == "0" and payment.json()["status"] == "captured"
    await reconcile(ctx.client, headers)


async def test_lost_response_after_commit(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    headers, source, target = await setup(ctx.client)
    mutate = main.mutate

    async def lose_response(*args, **kwargs):
        await mutate(*args, **kwargs)
        raise RuntimeError("synthetic response failure")

    command = movement(source, target, "80000")
    with monkeypatch.context() as patch:
        patch.setattr(main, "mutate", lose_response)
        lost = await send(ctx.client, headers, "/transfers", command, "response-lost")
        assert lost.status_code == 500, lost.text
    replay = await send(ctx.client, headers, "/transfers", command, "response-lost")
    assert replay.status_code == 201
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert await balance(ctx.client, source) == ("20000", "0", "20000")
    await reconcile(ctx.client, headers)


async def test_invalid_mutation_result_rolls_back(
    ctx: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, source, target = await setup(ctx.client)
    move = operations.move
    command = movement(source, target, "80000")

    async def invalid_result(*args, **kwargs):
        result = await move(*args, **kwargs)
        del result["transaction_id"]
        return result

    with monkeypatch.context() as patch:
        patch.setattr(operations, "move", invalid_result)
        failed = await send(ctx.client, headers, "/transfers", command, "invalid-result")
    assert failed.status_code == 500
    assert await balance(ctx.client, source) == ("100000", "0", "100000")

    accepted = await send(ctx.client, headers, "/transfers", command, "invalid-result")
    assert accepted.status_code == 201, accepted.text
    assert accepted.headers["Idempotency-Replayed"] == "false"
    assert await balance(ctx.client, source) == ("20000", "0", "20000")
    await reconcile(ctx.client, headers)


async def test_database_unreachable() -> None:
    origin = "http://testserver"
    app = create_app(Settings("postgresql+asyncpg://no:no@127.0.0.1:1/ppe_test", origin, False))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client:
            assert (await client.get("/health/live")).status_code == 200
            assert (await client.get("/health/ready")).status_code == 503
            login = await client.post(
                "/api/v1/auth/login",
                headers={"Origin": origin},
                json={"username": "a", "password": "b"},
            )
            assert login.status_code == 503
            assert login.json()["error"]["code"] == "database_unavailable"


@pytest.mark.parametrize("stage", ["before_commit", "projection_update"])
async def test_database_failure_is_atomic(ctx: Context, stage: str) -> None:
    headers, source, target = await setup(ctx.client)
    when = (
        "AFTER UPDATE ON ledger_transactions DEFERRABLE INITIALLY DEFERRED"
        if stage == "before_commit"
        else "BEFORE UPDATE ON account_balances"
    )
    kind = "CONSTRAINT " if stage == "before_commit" else ""
    table = "ledger_transactions" if stage == "before_commit" else "account_balances"
    async with ctx.db.begin() as conn:
        await sql(
            conn,
            """
            CREATE FUNCTION ppe_test_fail() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic failure'; END $$
        """,
        )
        await sql(
            conn,
            f"CREATE {kind}TRIGGER ppe_test_fail {when} FOR EACH ROW EXECUTE FUNCTION ppe_test_fail()",
        )
    try:
        result = await send(
            ctx.client, headers, "/transfers", movement(source, target, "50000"), "failed"
        )
        assert result.status_code == 500, result.text
    finally:
        async with ctx.db.begin() as conn:
            await sql(conn, f"DROP TRIGGER ppe_test_fail ON {table}")
            await sql(conn, "DROP FUNCTION ppe_test_fail()")
    assert await balance(ctx.client, source) == ("100000", "0", "100000")
    assert await balance(ctx.client, target) == ("0", "0", "0")
    await reconcile(ctx.client, headers)
