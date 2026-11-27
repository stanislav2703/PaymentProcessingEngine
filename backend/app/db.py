from collections.abc import Mapping
from os import environ
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine


def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=int(environ.get("DB_POOL_SIZE", "10")),
        max_overflow=0,
        pool_pre_ping=True,
        pool_timeout=5,
        hide_parameters=True,
        isolation_level="READ COMMITTED",
        connect_args={"server_settings": {"lock_timeout": "5s", "statement_timeout": "30s"}},
    )


async def sql(conn: AsyncConnection, statement: str, **params: Any) -> CursorResult[Any]:
    return await conn.execute(text(statement), params)


async def one(conn: AsyncConnection, statement: str, **params: Any) -> Mapping[str, Any] | None:
    row = (await sql(conn, statement, **params)).mappings().one_or_none()
    return None if row is None else dict(row)


async def rows(conn: AsyncConnection, statement: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in (await sql(conn, statement, **params)).mappings()]
