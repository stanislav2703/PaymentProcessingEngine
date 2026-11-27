import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth import hasher
from app.bootstrap import RUNTIME_GRANTS
from app.config import Settings
from app.db import make_engine, sql
from app.main import create_app

ORIGIN = "http://testserver"
PASSWORD = "test-password-only"
TEST_TABLES = """
    TRUNCATE audit_logs, idempotency_keys, refunds, ledger_entries, ledger_transactions,
    payments, ledger_accounts, account_balances, accounts, sessions, users
"""


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:17-alpine", driver="asyncpg") as postgres:
        yield postgres.get_connection_url()


@pytest.fixture(scope="session")
def migrated(database: str) -> str:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MIGRATION_DATABASE_URL", database)
        command.upgrade(Config("alembic.ini"), "head")
    return database


@dataclass
class Context:
    client: AsyncClient
    db: AsyncEngine


@pytest.fixture
async def ctx(migrated: str) -> AsyncIterator[Context]:
    db = make_engine(migrated)
    password = hasher.hash(PASSWORD)
    async with db.begin() as conn:
        await sql(
            conn,
            """
            DO $$ BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ppe_runtime') THEN
                    CREATE ROLE ppe_runtime LOGIN PASSWORD 'test-runtime-password';
                END IF;
            END $$
        """,
        )
        for grant in RUNTIME_GRANTS:
            await sql(conn, grant)
        await sql(conn, TEST_TABLES)
        await sql(conn, "INSERT INTO ledger_accounts (kind) VALUES ('treasury')")
        await sql(
            conn,
            """
            INSERT INTO users (username, password_hash, role)
            VALUES ('admin', :password, 'admin'), ('operator', :password, 'operator')
        """,
            password=password,
        )
    url = os.environ.get("TEST_RUNTIME_DATABASE_URL") or make_url(migrated).set(
        username="ppe_runtime",
        password="test-runtime-password",
    ).render_as_string(hide_password=False)
    app = create_app(Settings(url, ORIGIN, False))
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as client:
                yield Context(client, db)
    finally:
        await db.dispose()
