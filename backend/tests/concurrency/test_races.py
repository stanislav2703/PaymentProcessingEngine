import asyncio

from tests.conftest import Context
from tests.support import authorized, balance, movement, reconcile, send, setup


async def test_two_withdrawals(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    req = movement(source, target, "80000")
    results = await asyncio.gather(
        *(send(ctx.client, headers, "/transfers", req) for _ in range(2))
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    assert (
        next(r for r in results if r.status_code == 409).json()["error"]["code"]
        == "insufficient_funds"
    )
    assert await balance(ctx.client, source) == ("20000", "0", "20000")
    await reconcile(ctx.client, headers)


async def test_hundred_withdrawals(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    req = movement(source, target, "2000")
    results = await asyncio.gather(
        *(send(ctx.client, headers, "/transfers", req) for _ in range(100))
    )
    assert [r.status_code for r in results].count(201) == 50
    assert [r.status_code for r in results].count(409) == 50
    assert await balance(ctx.client, source) == ("0", "0", "0")
    await reconcile(ctx.client, headers)


async def test_reverse_transfers_and_deposits(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    deposits = await asyncio.gather(
        *(
            send(ctx.client, headers, "/deposits", {"account_id": target, "amount": "1000"})
            for _ in range(10)
        )
    )
    assert all(r.status_code == 201 for r in deposits)
    results = await asyncio.gather(
        *(
            send(ctx.client, headers, "/transfers", movement(a, b, "100"))
            for a, b in [(source, target), (target, source)] * 10
        )
    )
    assert all(r.status_code == 201 for r in results)
    assert await balance(ctx.client, target) == ("10000", "0", "10000")
    await reconcile(ctx.client, headers)


async def test_key_storm_conflict_and_response_loss(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    req = movement(source, target, "80000")
    results = await asyncio.gather(
        *(send(ctx.client, headers, "/transfers", req, "storm") for _ in range(10))
    )
    assert all(r.status_code == 201 for r in results)
    assert len({r.json()["transaction_id"] for r in results}) == 1
    assert [r.headers["Idempotency-Replayed"] for r in results].count("false") == 1
    after_lost_response = await send(ctx.client, headers, "/transfers", req, "storm")
    assert after_lost_response.json() == results[0].json()
    conflict = await send(ctx.client, headers, "/transfers", {**req, "amount": "1"}, "storm")
    assert (
        conflict.status_code == 409 and conflict.json()["error"]["code"] == "idempotency_conflict"
    )
    assert await balance(ctx.client, source) == ("20000", "0", "20000")
    await reconcile(ctx.client, headers)


async def test_capture_cancel_and_refund_races(ctx: Context) -> None:
    headers, source, target = await setup(ctx.client)
    payment = await authorized(ctx.client, headers, source, target)
    base = f"/payments/{payment}"
    captures = await asyncio.gather(
        *(send(ctx.client, headers, base + "/capture") for _ in range(2))
    )
    assert sorted(r.status_code for r in captures) == [200, 409]
    refunds = await asyncio.gather(
        *(send(ctx.client, headers, base + "/refunds", {"amount": "20000"}) for _ in range(2))
    )
    assert sorted(r.status_code for r in refunds) == [201, 409]
    assert await balance(ctx.client, source) == ("90000", "0", "90000")
    other = await authorized(ctx.client, headers, source, target)
    settlement = await asyncio.gather(
        *(
            send(ctx.client, headers, f"/payments/{other}/{action}")
            for action in ("capture", "cancel")
        )
    )
    assert sorted(r.status_code for r in settlement) == [200, 409]
    assert (await balance(ctx.client, source))[1] == "0"
    await reconcile(ctx.client, headers)
