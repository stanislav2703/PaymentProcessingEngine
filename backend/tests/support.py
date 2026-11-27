from uuid import uuid4

from httpx import AsyncClient, Response

ORIGIN = "http://testserver"
API = "/api/v1"


async def sign_in(client: AsyncClient, user: str = "admin") -> dict[str, str]:
    response = await client.post(
        API + "/auth/login",
        headers={"Origin": ORIGIN},
        json={"username": user, "password": "test-password-only"},
    )
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}


async def send(
    client: AsyncClient,
    headers: dict[str, str],
    path: str,
    body: dict[str, str] | None = None,
    key: str | None = None,
) -> Response:
    return await client.post(
        API + path, headers={**headers, "Idempotency-Key": key or uuid4().hex}, json=body
    )


async def account(client: AsyncClient, headers: dict[str, str], name: str) -> str:
    result = await send(client, headers, "/accounts", {"name": name, "identifier": name.lower()})
    assert result.status_code == 201, result.text
    return str(result.json()["id"])


async def setup(client: AsyncClient, value: str = "100000") -> tuple[dict[str, str], str, str]:
    headers = await sign_in(client)
    source = await account(client, headers, "Payer")
    target = await account(client, headers, "Merchant")
    result = await send(client, headers, "/deposits", {"account_id": source, "amount": value})
    assert result.status_code == 201, result.text
    return headers, source, target


def movement(source: str, target: str, value: str) -> dict[str, str]:
    return {"source_account_id": source, "destination_account_id": target, "amount": value}


async def authorized(
    client: AsyncClient, headers: dict[str, str], source: str, target: str, amount: str = "30000"
) -> str:
    response = await send(client, headers, "/payments", movement(source, target, amount))
    assert response.status_code == 201, response.text
    return str(response.json()["payment_id"])


async def balance(client: AsyncClient, id: str) -> tuple[str, str, str]:
    response = await client.get(f"{API}/accounts/{id}/balance")
    assert response.status_code == 200, response.text
    data = response.json()
    return data["available"], data["reserved"], data["total"]


async def reconcile(client: AsyncClient, headers: dict[str, str]) -> None:
    result = await send(client, headers, "/reconciliation/run")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "passed", result.text
