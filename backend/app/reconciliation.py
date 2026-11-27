from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.db import one, rows, sql
from app.ledger import audit

CHECKS = """
WITH ledger AS (
    SELECT transaction_id, count(*) AS legs,
           sum(amount) FILTER (WHERE side = 'debit') AS debit,
           sum(amount) FILTER (WHERE side = 'credit') AS credit
    FROM ledger_entries GROUP BY transaction_id
), booked AS (
    SELECT la.account_id,
           sum(CASE WHEN e.side = 'credit' THEN e.amount ELSE -e.amount END)
             FILTER (WHERE la.kind IN ('available','merchant')) AS available,
           sum(CASE WHEN e.side = 'credit' THEN e.amount ELSE -e.amount END)
             FILTER (WHERE la.kind = 'reserved') AS reserved
    FROM ledger_accounts la LEFT JOIN ledger_entries e ON e.ledger_account_id = la.id
    WHERE la.account_id IS NOT NULL GROUP BY la.account_id
), holds AS (
    SELECT source_id, sum(amount) AS reserved FROM payments
    WHERE status = 'authorized' GROUP BY source_id
), actions AS (
    SELECT payment_id,
           count(*) FILTER (WHERE kind = 'authorize') AS authorized,
           count(*) FILTER (WHERE kind = 'capture') AS captured,
           count(*) FILTER (WHERE kind = 'cancel') AS canceled,
           sum(amount) FILTER (WHERE kind = 'refund') AS refunded
    FROM ledger_transactions WHERE payment_id IS NOT NULL GROUP BY payment_id
), refunds_by_payment AS (
    SELECT payment_id, sum(amount) AS refunded FROM refunds GROUP BY payment_id
), expected_legs AS (
    SELECT id, amount, 'debit' AS side, source_id AS account_id,
           CASE WHEN kind = 'deposit' THEN 'treasury'
                WHEN kind IN ('capture','cancel') THEN 'reserved' ELSE 'available' END AS bucket
    FROM ledger_transactions
    UNION ALL
    SELECT id, amount, 'credit', CASE WHEN kind IN ('authorize','cancel') THEN source_id
                                     ELSE destination_id END,
           CASE WHEN kind = 'authorize' THEN 'reserved' ELSE 'available' END
    FROM ledger_transactions
), issues AS (
    SELECT 'ledger_balance' AS code, t.id FROM ledger_transactions t
    LEFT JOIN ledger l ON l.transaction_id = t.id
    WHERE NOT t.sealed OR l.legs IS DISTINCT FROM 2 OR l.debit IS DISTINCT FROM t.amount
       OR l.credit IS DISTINCT FROM t.amount
    UNION ALL
    SELECT DISTINCT 'ledger_posting', x.id FROM expected_legs x
    WHERE NOT EXISTS (
       SELECT 1 FROM ledger_entries e JOIN ledger_accounts l ON l.id = e.ledger_account_id
       WHERE e.transaction_id = x.id AND e.side = x.side AND e.amount = x.amount
         AND l.account_id IS NOT DISTINCT FROM x.account_id
         AND CASE WHEN l.kind = 'merchant' THEN 'available' ELSE l.kind END = x.bucket
    )
    UNION ALL
    SELECT 'balance_projection', a.id FROM accounts a
    LEFT JOIN account_balances b ON b.account_id = a.id
    LEFT JOIN booked l ON l.account_id = a.id
    WHERE b.available IS DISTINCT FROM coalesce(l.available, 0)
       OR b.reserved IS DISTINCT FROM coalesce(l.reserved, 0)
       OR b.available < 0 OR b.reserved < 0
    UNION ALL
    SELECT 'reservation', a.id FROM accounts a
    LEFT JOIN account_balances b ON b.account_id = a.id LEFT JOIN holds h ON h.source_id = a.id
    WHERE b.reserved IS DISTINCT FROM coalesce(h.reserved, 0)
    UNION ALL
    SELECT 'payment_state', p.id FROM payments p LEFT JOIN actions a ON a.payment_id = p.id
    LEFT JOIN refunds_by_payment r ON r.payment_id = p.id
    WHERE a.authorized IS DISTINCT FROM 1
       OR a.captured IS DISTINCT FROM CASE WHEN p.status IN ('captured','partially_refunded','refunded') THEN 1 ELSE 0 END
       OR a.canceled IS DISTINCT FROM CASE WHEN p.status = 'canceled' THEN 1 ELSE 0 END
       OR p.refunded <> coalesce(a.refunded, 0) OR p.refunded <> coalesce(r.refunded, 0)
       OR coalesce(r.refunded, 0) > p.amount
    UNION ALL
    SELECT 'payment_posting', t.id FROM ledger_transactions t JOIN payments p ON p.id = t.payment_id
    WHERE (t.kind = 'refund' AND (t.source_id <> p.destination_id OR t.destination_id <> p.source_id))
       OR (t.kind <> 'refund' AND (t.source_id <> p.source_id OR t.destination_id <> p.destination_id
                                   OR t.amount <> p.amount))
    UNION ALL
    SELECT 'refund_posting', t.id FROM ledger_transactions t
    FULL JOIN refunds r ON r.transaction_id = t.id
    WHERE (t.kind = 'refund' OR r.id IS NOT NULL) AND (
        t.kind IS DISTINCT FROM 'refund' OR t.payment_id IS DISTINCT FROM r.payment_id
        OR t.amount IS DISTINCT FROM r.amount
    )
)
SELECT code, id::text FROM issues ORDER BY code, id
"""


async def reconcile(engine: AsyncEngine, actor: UUID) -> dict[str, Any]:
    started = perf_counter()
    async with engine.begin() as conn:
        await sql(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        counts = await one(
            conn,
            """
            SELECT (SELECT count(*) FROM accounts) AS checked_accounts,
                   (SELECT count(*) FROM ledger_transactions) AS checked_transactions
        """,
        )
        issues = await rows(conn, CHECKS)
        report = {
            **(counts or {}),
            "status": "issues_detected" if issues else "passed",
            "detected_issues": issues,
            "duration_ms": round((perf_counter() - started) * 1000, 2),
            "checked_at": datetime.now(UTC).isoformat(),
        }
        await audit(conn, actor, "reconciliation", report)
        return report
