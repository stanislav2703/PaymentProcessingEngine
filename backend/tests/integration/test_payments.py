from uuid import UUID

import pytest
from sqlalchemy.exc import DBAPIError

from app import operations
from app.db import one, sql
from tests.conftest import Context
from tests.support import API, authorized, balance, movement, reconcile, send, setup


async def test_full_lifecycle(ctx: Context) -> None:
    client = ctx.client
    headers, source, target = await setup(client)
    tx = await send(client, headers, "/transfers", movement(source, target, "1000"))
    assert tx.status_code == 201, tx.text
    payment = await authorized(client, headers, source, target)
    assert await balance(client, source) == ("69000", "30000", "99000")
    capture = await send(client, headers, f"/payments/{payment}/capture")
    assert capture.status_code == 200, capture.text
    posted = capture.json()["transaction_id"]
    entries = (await client.get(f"{API}/transactions/{posted}/entries")).json()
    assert {(e["bucket"], e["side"], e["amount"]) for e in entries} == {
        ("reserved", "debit", "30000"),
        ("available", "credit", "30000"),
    }
    refund = await send(client, headers, f"/payments/{payment}/refunds", {"amount": "10000"})
    assert refund.json()["status"] == "partially_refunded", refund.text
    refund = await send(client, headers, f"/payments/{payment}/refunds", {"amount": "20000"})
    assert refund.json()["status"] == "refunded", refund.text
    assert await balance(client, source) == ("99000", "0", "99000")
    canceled = await authorized(client, headers, source, target, "500")
    await send(client, headers, f"/accounts/{source}/freeze")
    result = await send(client, headers, f"/payments/{canceled}/cancel")
    assert result.json()["status"] == "canceled", result.text
    assert await balance(client, source) == ("99000", "0", "99000")
    await reconcile(client, headers)


async def test_maximum_balance_cannot_overflow(ctx: Context) -> None:
    client = ctx.client
    maximum = "9223372036854775807"
    headers, source, _ = await setup(client, maximum)
    result = await send(client, headers, "/deposits", {"account_id": source, "amount": "1"})
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "balance_limit"
    assert await balance(client, source) == (maximum, "0", maximum)
    await reconcile(client, headers)


async def test_failure_rolls_back_and_key_recovers(
    ctx: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ctx.client
    headers, source, target = await setup(client)

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("synthetic failure after postings")

    body = movement(source, target, "80000")
    with monkeypatch.context() as patch:
        patch.setattr(operations, "audit", fail)
        result = await send(client, headers, "/transfers", body, "retry")
        assert result.status_code == 500, result.text
    assert await balance(client, source) == ("100000", "0", "100000")
    assert await balance(client, target) == ("0", "0", "0")
    result = await send(client, headers, "/transfers", body, "retry")
    assert result.status_code == 201, result.text
    await reconcile(client, headers)


async def test_database_guards_and_reconciliation(ctx: Context) -> None:
    client = ctx.client
    headers, source, _ = await setup(client)
    account_id = UUID(source)
    with pytest.raises(DBAPIError, match="append-only"):
        async with ctx.db.begin() as conn:
            await sql(conn, "UPDATE ledger_entries SET amount = amount + 1")
    with pytest.raises(DBAPIError, match="Ledger must be sealed and balanced"):
        async with ctx.db.begin() as conn:
            await sql(
                conn,
                """
                INSERT INTO ledger_transactions (kind, amount, destination_id, description)
                VALUES ('deposit', 99, :id, '')
            """,
                id=account_id,
            )
    async with ctx.db.begin() as conn:
        await sql(
            conn, "UPDATE account_balances SET available = 1 WHERE account_id = :id", id=account_id
        )
    report = await send(client, headers, "/reconciliation/run")
    assert report.json()["detected_issues"] == [{"id": source, "code": "balance_projection"}]
    async with ctx.db.connect() as conn:
        row = await one(
            conn, "SELECT count(*) AS n FROM audit_logs WHERE operation = 'reconciliation'"
        )
        assert row and row["n"] == 1
