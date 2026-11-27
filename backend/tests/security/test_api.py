import pytest

from tests.conftest import Context
from tests.support import API, account, movement, send, setup, sign_in


async def test_sessions_csrf_and_ownership(ctx: Context) -> None:
    client = ctx.client
    assert (await client.get(API + "/accounts")).status_code == 401
    admin, source, target = await setup(client)
    assert (
        "httponly"
        in (
            await client.post(
                API + "/auth/login",
                json={
                    "username": "admin",
                    "password": "test-password-only",
                },
                headers={"Origin": "http://testserver"},
            )
        )
        .headers["set-cookie"]
        .lower()
    )
    headers = await sign_in(client)
    assert (await send(client, {"Origin": headers["Origin"]}, "/accounts", {})).status_code == 403
    assert (
        await send(client, {**headers, "Origin": "http://other"}, "/accounts", {})
    ).status_code == 403
    tx = await send(client, headers, "/transfers", movement(source, target, "100"))
    assert tx.status_code == 201, tx.text
    operator = await sign_in(client, "operator")
    own = await account(client, operator, "Operator")
    assert (await client.get(f"{API}/accounts/{source}")).status_code == 404
    assert (
        await client.get(f"{API}/transactions/{tx.json()['transaction_id']}/entries")
    ).status_code == 404
    assert (
        await send(client, operator, "/transfers", movement(source, own, "1"))
    ).status_code == 404
    assert (
        await send(client, operator, "/deposits", {"account_id": own, "amount": "1"})
    ).status_code == 403
    assert (await send(client, operator, "/reconciliation/run")).status_code == 403
    assert (await client.get(API + "/system/diagnostics")).status_code == 403
    assert (await client.post(API + "/auth/logout", headers=operator)).status_code == 204
    assert (await client.get(API + "/accounts")).status_code == 401
    assert admin["X-CSRF-Token"] != operator["X-CSRF-Token"]


@pytest.mark.parametrize("bad", [1, 1.22, True, "0", "-5", "9223372036854775808"])
async def test_strict_money(ctx: Context, bad: object) -> None:
    headers, source, _ = await setup(ctx.client)
    result = await ctx.client.post(
        API + "/deposits",
        headers={**headers, "Idempotency-Key": "bad"},
        json={"account_id": source, "amount": bad},
    )
    assert result.status_code == 422


async def test_body_limit_and_ledger_rest_immutability(ctx: Context) -> None:
    headers, _, _ = await setup(ctx.client)
    response = await ctx.client.post(API + "/accounts", headers=headers, content=b" " * 17000)
    assert response.status_code == 413 and response.json()["error"]["code"] == "body_limit"
    result = await ctx.client.post(API + "/transactions/ledger/entries", headers=headers, json={})
    assert result.status_code == 405
