import argparse
import asyncio
import os
from uuid import uuid4

import httpx


async def run(scenario: str, origin: str) -> None:
    async with httpx.AsyncClient(base_url=origin + "/api/v1/") as client:
        sign_in = await client.post(
            "auth/login",
            headers={"Origin": origin},
            json={
                "username": os.getenv("DEMO_USERNAME", "demo"),
                "password": os.environ["DEMO_PASSWORD"],
            },
        )
        sign_in.raise_for_status()
        auth = {"Origin": origin, "X-CSRF-Token": sign_in.json()["csrf"]}

        async def post(
            path: str, body: dict[str, str] | None = None, key: str | None = None
        ) -> httpx.Response:
            return await client.post(
                path, json=body, headers={**auth, "Idempotency-Key": key or uuid4().hex}
            )

        async def accepted(path: str, body: dict[str, str] | None = None) -> dict:
            response = await post(path, body)
            response.raise_for_status()
            return response.json()

        suffix = uuid4().hex[:8]
        source = (
            await accepted(
                "accounts",
                {"name": "Плательщик демосценария", "identifier": f"payer-{suffix}"},
            )
        )["id"]
        target = (
            await accepted(
                "accounts",
                {"name": "Продавец демосценария", "identifier": f"merchant-{suffix}"},
            )
        )["id"]
        await accepted("deposits", {"account_id": source, "amount": "100000"})

        async def check(expected: str, reserved: str = "0") -> None:
            response = await client.get(f"accounts/{source}/balance")
            response.raise_for_status()
            actual = response.json()
            assert (actual["available"], actual["reserved"]) == (expected, reserved), (
                actual
            )
            print(actual)

        move = {"source_account_id": source, "destination_account_id": target}
        if scenario == "lifecycle":
            created = await accepted("payments", {**move, "amount": "30000"})
            payment = f"payments/{created['payment_id']}"
            await check("70000", "30000")
            await accepted(payment + "/capture")
            await check("70000")
            await accepted(payment + "/refunds", {"amount": "10000"})
            await check("80000")
            await accepted(payment + "/refunds", {"amount": "20000"})
            await check("100000")
        elif scenario == "race":
            responses = await asyncio.gather(
                *(post("transfers", {**move, "amount": "80000"}) for _ in range(2))
            )
            assert sorted(response.status_code for response in responses) == [201, 409]
            await check("20000")
        elif scenario == "storm":
            key = uuid4().hex
            responses = await asyncio.gather(
                *(
                    post("transfers", {**move, "amount": "10000"}, key)
                    for _ in range(10)
                )
            )
            assert all(response.status_code == 201 for response in responses)
            assert (
                len({response.json()["transaction_id"] for response in responses}) == 1
            )
            await check("90000")
        report = await accepted("reconciliation/run")
        assert report["status"] == "passed", report
        print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=["lifecycle", "race", "storm", "reconcile"])
    parser.add_argument("--origin", default="http://localhost:8787")
    args = parser.parse_args()
    asyncio.run(run(args.scenario, args.origin))
