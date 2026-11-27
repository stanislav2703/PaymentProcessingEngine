from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncConnection

from app import api_models as m
from app.db import one, rows
from app.domain import BusinessError
from app.operations import Principal

ACCOUNTS = """
    SELECT a.id, a.name, a.identifier, a.currency, a.status,
           b.available::text, b.reserved::text, (b.available + b.reserved)::text AS total
    FROM accounts a JOIN account_balances b ON b.account_id = a.id
"""

TX = """
    SELECT t.id, t.kind, t.amount::text, t.source_id, t.destination_id,
           t.payment_id, t.description, t.created_at
    FROM ledger_transactions t
"""

PAYMENTS = """
    SELECT p.id, p.source_id, p.destination_id, p.amount::text, p.refunded::text,
           p.status, p.description, p.created_at FROM payments p
"""

PARTICIPANT = """EXISTS (
    SELECT 1 FROM accounts a WHERE a.owner_id = :principal
    AND a.id IN ({alias}.source_id, {alias}.destination_id)
)"""


def page[T: BaseModel](model: type[T], items: list[dict[str, object]], limit: int) -> m.Page[T]:
    return m.Page[T](
        items=[model.model_validate(row) for row in items[:limit]],
        has_more=len(items) > limit,
    )


def found[T](record: T | None) -> T:
    if record is None:
        raise BusinessError("not_found", "Ресурс не найден.", 404)
    return record


async def accounts(
    conn: AsyncConnection,
    actor: Principal,
    limit: int,
    offset: int,
    status: str | None,
) -> m.Page[m.Account]:
    result = await rows(
        conn,
        ACCOUNTS
        + """
        WHERE (:admin OR a.owner_id = :principal)
          AND (CAST(:status AS text) IS NULL OR a.status = :status)
        ORDER BY a.created_at DESC, a.id DESC LIMIT :limit OFFSET :offset
    """,
        admin=actor.admin,
        principal=actor.id,
        status=status,
        limit=limit + 1,
        offset=offset,
    )
    return page(m.Account, result, limit)


async def account(conn: AsyncConnection, actor: Principal, account_id: UUID) -> m.Account:
    result = await one(
        conn,
        ACCOUNTS
        + """
        WHERE a.id = :id AND (:admin OR a.owner_id = :principal)
    """,
        id=account_id,
        admin=actor.admin,
        principal=actor.id,
    )
    if result is None:
        raise BusinessError("not_found", "Счёт не найден.", 404)
    return m.Account.model_validate(result)


async def transactions(
    conn: AsyncConnection,
    actor: Principal,
    limit: int,
    offset: int,
    kind: str | None,
    account_id: UUID | None,
    start: datetime | None,
    end: datetime | None,
) -> m.Page[m.Transaction]:
    result = await rows(
        conn,
        TX
        + " WHERE t.sealed AND (:admin OR "
        + PARTICIPANT.format(alias="t")
        + """)
        AND (CAST(:kind AS text) IS NULL OR t.kind = :kind)
        AND (CAST(:account AS uuid) IS NULL OR :account IN (t.source_id, t.destination_id))
        AND (CAST(:start AS timestamptz) IS NULL OR t.created_at >= :start)
        AND (CAST(:end AS timestamptz) IS NULL OR t.created_at < :end)
        ORDER BY t.created_at DESC, t.id DESC LIMIT :limit OFFSET :offset
    """,
        admin=actor.admin,
        principal=actor.id,
        limit=limit + 1,
        offset=offset,
        kind=kind,
        account=account_id,
        start=start,
        end=end,
    )
    return page(m.Transaction, result, limit)


async def transaction(conn: AsyncConnection, actor: Principal, tx: UUID) -> m.Transaction:
    result = await one(
        conn,
        TX + " WHERE t.sealed AND t.id = :id AND (:admin OR " + PARTICIPANT.format(alias="t") + ")",
        id=tx,
        admin=actor.admin,
        principal=actor.id,
    )
    return m.Transaction.model_validate(found(result))


async def entries(conn: AsyncConnection, actor: Principal, tx: UUID) -> list[m.Entry]:
    await transaction(conn, actor, tx)
    result = await rows(
        conn,
        """
        SELECT e.id, l.account_id, coalesce(a.name, 'Казначейство') AS account_name,
               l.kind AS bucket, e.side, e.amount::text
        FROM ledger_entries e JOIN ledger_accounts l ON l.id = e.ledger_account_id
        LEFT JOIN accounts a ON a.id = l.account_id
        WHERE e.transaction_id = :id ORDER BY e.side DESC, e.id
    """,
        id=tx,
    )
    return [m.Entry.model_validate(row) for row in result]


async def payments(
    conn: AsyncConnection,
    actor: Principal,
    limit: int,
    offset: int,
    status: str | None,
) -> m.Page[m.Payment]:
    result = await rows(
        conn,
        PAYMENTS
        + " WHERE (:admin OR "
        + PARTICIPANT.format(alias="p")
        + """)
        AND (CAST(:status AS text) IS NULL OR p.status = :status)
        ORDER BY p.created_at DESC, p.id DESC LIMIT :limit OFFSET :offset
    """,
        admin=actor.admin,
        principal=actor.id,
        status=status,
        limit=limit + 1,
        offset=offset,
    )
    return page(m.Payment, result, limit)


async def payment(conn: AsyncConnection, actor: Principal, payment_id: UUID) -> m.Payment:
    result = await one(
        conn,
        PAYMENTS + " WHERE p.id = :id AND (:admin OR " + PARTICIPANT.format(alias="p") + ")",
        id=payment_id,
        admin=actor.admin,
        principal=actor.id,
    )
    return m.Payment.model_validate(found(result))
