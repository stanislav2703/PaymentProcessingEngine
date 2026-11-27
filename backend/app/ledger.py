import json
from collections import defaultdict
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import rows, sql
from app.domain import POSTINGS, BusinessError, Kind, validate_balance

Record = Mapping[str, Any]


async def lock_accounts(conn: AsyncConnection, *ids: UUID) -> dict[UUID, Record]:
    locked = await rows(
        conn,
        """
        SELECT id, owner_id, status FROM accounts WHERE id = ANY(CAST(:ids AS uuid[]))
        ORDER BY id FOR UPDATE
    """,
        ids=list(set(ids)),
    )
    if len(locked) != len(set(ids)):
        raise BusinessError("not_found", "Счёт не найден.", 404)
    # При READ COMMITTED новый запрос видит остаток после фиксации предыдущего списания.
    balances = await rows(
        conn,
        """
        SELECT * FROM account_balances WHERE account_id = ANY(CAST(:ids AS uuid[]))
    """,
        ids=list(set(ids)),
    )
    by_id = {row["account_id"]: row for row in balances}
    return {row["id"]: {**row, **by_id[row["id"]]} for row in locked}


async def audit(
    conn: AsyncConnection,
    principal: UUID,
    operation: str,
    details: dict[str, Any],
    transaction: UUID | None = None,
    payment: UUID | None = None,
) -> None:
    await sql(
        conn,
        """
        INSERT INTO audit_logs (principal_id, operation, transaction_id, payment_id, details)
        VALUES (:principal, :operation, :transaction, :payment, CAST(:details AS jsonb))
    """,
        principal=principal,
        operation=operation,
        transaction=transaction,
        payment=payment,
        details=json.dumps(details),
    )


async def post(
    conn: AsyncConnection,
    kind: Kind,
    amount: int,
    locked: Mapping[UUID, Record],
    source: UUID | None,
    destination: UUID,
    description: str,
    payment: UUID | None,
) -> UUID:
    legs = []
    changes: dict[UUID, dict[str, int]] = defaultdict(lambda: {"available": 0, "reserved": 0})
    parties = {"source": source, "destination": destination, "system": None}
    for side, posting in zip(("debit", "credit"), POSTINGS[kind], strict=True):
        account = parties[posting.party]
        legs.append((side, account, posting.bucket))
        if account is not None:
            changes[account][posting.bucket] += amount if side == "credit" else -amount
    for account, delta in changes.items():
        current = locked[account]
        validate_balance(
            current["available"] + delta["available"], current["reserved"] + delta["reserved"]
        )

    transaction = uuid4()
    await sql(
        conn,
        """
        INSERT INTO ledger_transactions (id, kind, amount, source_id, destination_id, description, payment_id)
        VALUES (:id, :kind, :amount, :source, :destination, :description, :payment)
    """,
        id=transaction,
        kind=kind,
        amount=amount,
        source=source,
        destination=destination,
        description=description,
        payment=payment,
    )
    for side, account, bucket in legs:
        result = await sql(
            conn,
            """
            INSERT INTO ledger_entries (transaction_id, ledger_account_id, side, amount)
            SELECT :transaction, id, :side, :amount FROM ledger_accounts
            WHERE account_id IS NOT DISTINCT FROM CAST(:account AS uuid)
              AND (kind = :bucket OR (:bucket = 'available' AND kind = 'merchant'))
        """,
            transaction=transaction,
            side=side,
            amount=amount,
            account=account,
            bucket=bucket,
        )
        if result.rowcount != 1:
            raise RuntimeError("Ledger account is missing or ambiguous")

    await sql(conn, "UPDATE ledger_transactions SET sealed = true WHERE id = :id", id=transaction)
    return transaction
