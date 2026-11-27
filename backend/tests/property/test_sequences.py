from uuid import uuid4

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.conftest import Context
from tests.support import account, balance, movement, reconcile, send, sign_in

Command = tuple[str, int]


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["transfer", "authorize", "capture", "cancel", "refund"]),
            st.integers(min_value=1, max_value=160),
        ),
        min_size=4,
        max_size=18,
    )
)
@settings(
    max_examples=16, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
async def test_operation_sequences(ctx: Context, commands: list[Command]) -> None:
    client = ctx.client
    headers = await sign_in(client)
    source = await account(client, headers, "P" + uuid4().hex)
    target = await account(client, headers, "M" + uuid4().hex)
    assert (
        await send(client, headers, "/deposits", {"account_id": source, "amount": "100"})
    ).status_code == 201
    available, reserved, merchant, principal, returned = 100, 0, 0, 0, 0
    payment, status = None, "none"
    for kind, amount in commands:
        if kind == "transfer":
            response = await send(
                client, headers, "/transfers", movement(source, target, str(amount))
            )
            assert response.status_code == (201 if amount <= available else 409), response.text
            if response.status_code == 201:
                available -= amount
                merchant += amount
        elif kind == "authorize" and status != "authorized":
            response = await send(
                client, headers, "/payments", movement(source, target, str(amount))
            )
            assert response.status_code == (201 if amount <= available else 409), response.text
            if response.status_code == 201:
                payment, status = response.json()["payment_id"], "authorized"
                available -= amount
                reserved, principal, returned = amount, amount, 0
        elif payment is not None and kind in {"capture", "cancel"}:
            response = await send(client, headers, f"/payments/{payment}/{kind}")
            assert response.status_code == (200 if status == "authorized" else 409), response.text
            if response.status_code == 200:
                if kind == "capture":
                    merchant += reserved
                    status = "captured"
                else:
                    available += reserved
                    status = "canceled"
                reserved = 0
                assert response.json()["status"] == status
        elif payment is not None and kind == "refund":
            response = await send(
                client, headers, f"/payments/{payment}/refunds", {"amount": str(amount)}
            )
            valid = status in {"captured", "partially_refunded"} and amount <= principal - returned
            assert response.status_code == (201 if valid else 409), response.text
            if valid:
                returned += amount
                merchant -= amount
                available += amount
                status = "refunded" if returned == principal else "partially_refunded"
                assert response.json()["status"] == status
        assert await balance(client, source) == (
            str(available),
            str(reserved),
            str(available + reserved),
        )
        assert await balance(client, target) == (str(merchant), "0", str(merchant))
    await reconcile(client, headers)
