import asyncio
import os
from uuid import UUID

from app.auth import hasher
from app.db import make_engine, one, sql
from app.idempotency import execute
from app.operations import Principal, create_account, move

RUNTIME_GRANTS = (
    "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
    "GRANT USAGE ON SCHEMA public TO ppe_runtime",
    """GRANT SELECT ON users, sessions, accounts, account_balances, ledger_accounts,
       ledger_transactions, ledger_entries, payments, refunds, idempotency_keys, audit_logs
       TO ppe_runtime""",
    """GRANT INSERT ON sessions, accounts, ledger_transactions, ledger_entries, payments,
       refunds, idempotency_keys, audit_logs TO ppe_runtime""",
    "GRANT DELETE ON sessions TO ppe_runtime",
    "GRANT UPDATE (status) ON accounts TO ppe_runtime",
    "GRANT UPDATE (sealed) ON ledger_transactions TO ppe_runtime",
    "GRANT UPDATE (status, refunded) ON payments TO ppe_runtime",
    "GRANT UPDATE (response_status, body) ON idempotency_keys TO ppe_runtime",
)


async def prepare() -> None:
    engine = make_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        async with engine.begin() as conn:
            for grant in RUNTIME_GRANTS:
                await sql(conn, grant)
        password = os.environ.get("DEMO_PASSWORD", "")
        if not password:
            return
        if len(password) < 12:
            raise ValueError("DEMO_PASSWORD должен содержать не менее 12 символов")
        username = os.environ.get("DEMO_USERNAME", "demo")
        async with engine.begin() as conn:
            user = await one(
                conn,
                """
                INSERT INTO users (username, password_hash, role) VALUES (:username, :password, 'admin')
                ON CONFLICT (username) DO NOTHING RETURNING id, role
            """,
                username=username,
                password=await asyncio.to_thread(hasher.hash, password),
            )
            if user is None:
                user = await one(
                    conn, "SELECT id, role FROM users WHERE username = :name", name=username
                )
            if user is None or user["role"] != "admin":
                raise RuntimeError("У демопользователя нет прав администратора")
        admin = Principal(user["id"], username, "admin")
        _, customer, _ = await execute(
            engine,
            admin.id,
            "account_create",
            "seed:customer:v1",
            {"identifier": "demo-customer"},
            201,
            lambda conn: create_account(
                conn, admin, "Демонстрационный плательщик", "demo-customer", False
            ),
        )
        await execute(
            engine,
            admin.id,
            "account_create",
            "seed:merchant:v1",
            {"identifier": "demo-merchant"},
            201,
            lambda conn: create_account(
                conn, admin, "Демонстрационный продавец", "demo-merchant", True
            ),
        )
        account_id = UUID(customer["id"])
        await execute(
            engine,
            admin.id,
            "deposit",
            "seed:deposit:v1",
            {"id": str(account_id), "amount": "100000"},
            201,
            lambda conn: move(
                conn,
                admin,
                "deposit",
                account_id,
                100000,
                "Начальное пополнение виртуальными средствами",
            ),
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(prepare())
