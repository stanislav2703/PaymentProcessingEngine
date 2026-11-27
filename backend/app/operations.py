from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import one, sql
from app.domain import BusinessError, financial_kind, transition
from app.ledger import Record, audit, lock_accounts, post


@dataclass(frozen=True)
class Principal:
    id: UUID
    username: str
    role: str
    csrf: str = ""

    @property
    def admin(self) -> bool:
        return self.role == "admin"

    def require_admin(self) -> None:
        if not self.admin:
            raise BusinessError("forbidden", "Требуются права администратора.", 403)

    def require_owner(self, account: Record) -> None:
        if not self.admin and account["owner_id"] != self.id:
            raise BusinessError("not_found", "Ресурс не найден.", 404)


def require_status(account: Record, *allowed: str) -> None:
    if account["status"] not in allowed:
        raise BusinessError("account_state", "Текущий статус счёта не допускает операцию.")


async def create_account(
    conn: AsyncConnection,
    actor: Principal,
    name: str,
    identifier: str,
    merchant: bool,
) -> dict[str, Any]:
    account = await one(
        conn,
        """
        INSERT INTO accounts (owner_id, name, identifier, is_merchant)
        VALUES (:owner, :name, :identifier, :merchant)
        ON CONFLICT (identifier) DO NOTHING RETURNING id, name, identifier, currency, status
    """,
        owner=actor.id,
        name=name,
        identifier=identifier,
        merchant=merchant,
    )
    if account is None:
        raise BusinessError("identifier_conflict", "Этот идентификатор счёта уже используется.")
    await audit(conn, actor.id, "account_create", {"account_id": str(account["id"])})
    return {**account, "id": str(account["id"]), "available": "0", "reserved": "0", "total": "0"}


async def account_status(
    conn: AsyncConnection,
    actor: Principal,
    account_id: UUID,
    target: str,
) -> dict[str, Any]:
    actor.require_admin()
    account = (await lock_accounts(conn, account_id))[account_id]
    require_status(account, "active" if target == "frozen" else "frozen")
    await sql(
        conn, "UPDATE accounts SET status = :target WHERE id = :id", target=target, id=account_id
    )
    await audit(
        conn,
        actor.id,
        f"account_{target}",
        {"account_id": str(account_id), "from": account["status"], "to": target},
    )
    return {"id": str(account_id), "status": target}


async def move(
    conn: AsyncConnection,
    actor: Principal,
    kind: str,
    destination: UUID,
    amount: int,
    description: str,
    source: UUID | None = None,
) -> dict[str, Any]:
    if kind == "deposit":
        actor.require_admin()
    if source == destination:
        raise BusinessError("same_account", "Выберите два разных счёта.", 422)
    locked = await lock_accounts(conn, destination, *([source] if source else []))
    if source is not None:
        actor.require_owner(locked[source])
    for account in locked.values():
        require_status(account, "active")

    payment = uuid4() if kind == "authorize" else None
    if payment is not None:
        await sql(
            conn,
            """
            INSERT INTO payments (id, source_id, destination_id, amount, status, description)
            VALUES (:id, :source, :destination, :amount, 'authorized', :description)
        """,
            id=payment,
            source=source,
            destination=destination,
            amount=amount,
            description=description,
        )
    transaction = await post(
        conn, financial_kind(kind), amount, locked, source, destination, description, payment
    )
    await audit(conn, actor.id, kind, {"to": "authorized"} if payment else {}, transaction, payment)
    result = {"transaction_id": str(transaction), "amount": str(amount)}
    if payment is not None:
        result.update(payment_id=str(payment), status="authorized")
    return result


async def payment_action(
    conn: AsyncConnection,
    actor: Principal,
    payment_id: UUID,
    action: str,
    amount: int = 0,
) -> dict[str, Any]:
    payment = await one(conn, "SELECT * FROM payments WHERE id = :id FOR UPDATE", id=payment_id)
    if payment is None:
        raise BusinessError("not_found", "Платёж не найден.", 404)
    source, destination = payment["source_id"], payment["destination_id"]
    locked = await lock_accounts(conn, source, destination)
    actor.require_owner(locked[destination if action in {"capture", "refund"} else source])
    status = transition(payment["status"], action, payment["amount"], payment["refunded"], amount)
    require_status(locked[source], "active", "frozen")
    if action != "cancel":
        require_status(locked[destination], "active")
    value = amount if action == "refund" else payment["amount"]
    debit, credit = (destination, source) if action == "refund" else (source, destination)
    transaction = await post(
        conn,
        financial_kind(action),
        value,
        locked,
        debit,
        credit,
        payment["description"],
        payment_id,
    )
    refunded = payment["refunded"] + amount
    await sql(
        conn,
        "UPDATE payments SET status = :status, refunded = :refunded WHERE id = :id",
        status=status,
        refunded=refunded,
        id=payment_id,
    )
    result = {
        "transaction_id": str(transaction),
        "payment_id": str(payment_id),
        "status": status,
        "amount": str(value),
        "refunded": str(refunded),
    }
    if action == "refund":
        refund = await one(
            conn,
            """
            INSERT INTO refunds (payment_id, transaction_id, amount) VALUES (:id, :tx, :amount)
            RETURNING id
        """,
            id=payment_id,
            tx=transaction,
            amount=amount,
        )
        assert refund is not None
        result["refund_id"] = str(refund["id"])
    await audit(
        conn, actor.id, action, {"from": payment["status"], "to": status}, transaction, payment_id
    )
    return result
