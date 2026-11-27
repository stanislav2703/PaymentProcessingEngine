import asyncio
import hashlib
import json
import random
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db import one, sql
from app.domain import BusinessError

log = structlog.get_logger()
Payload = dict[str, Any]
Command = Callable[[AsyncConnection], Awaitable[Payload]]


def fingerprint(payload: Payload) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def sqlstate(exc: DBAPIError) -> str | None:
    return getattr(exc.orig, "sqlstate", None)


async def execute(
    engine: AsyncEngine,
    principal: UUID,
    scope: str,
    key: str,
    payload: Payload,
    status: int,
    command: Command,
) -> tuple[int, Payload, bool]:
    params = {"principal": principal, "scope": scope, "key": key}
    digest = fingerprint(payload)
    for attempt in range(4):
        try:
            async with engine.begin() as conn:
                claim = await one(
                    conn,
                    """
                    INSERT INTO idempotency_keys (principal_id, scope, key, fingerprint)
                    VALUES (:principal, :scope, :key, :digest)
                    ON CONFLICT DO NOTHING RETURNING key
                """,
                    **params,
                    digest=digest,
                )
                if claim is None:
                    existing = await one(
                        conn,
                        """
                        SELECT fingerprint, response_status, body FROM idempotency_keys
                        WHERE principal_id = :principal AND scope = :scope AND key = :key
                    """,
                        **params,
                    )
                    if existing is None or existing["body"] is None:
                        raise RuntimeError("Committed idempotency claim has no response")
                    if existing["fingerprint"] != digest:
                        raise BusinessError(
                            "idempotency_conflict",
                            "Этот ключ уже использован с другими параметрами.",
                        )
                    return existing["response_status"], existing["body"], True
                body = await command(conn)
                await sql(
                    conn,
                    """
                    UPDATE idempotency_keys SET response_status = :status, body = CAST(:body AS jsonb)
                    WHERE principal_id = :principal AND scope = :scope AND key = :key
                """,
                    **params,
                    status=status,
                    body=json.dumps(body),
                )
                return status, body, False
        except TimeoutError as exc:
            raise BusinessError(
                "database_busy", "База данных занята. Повторите попытку.", 503
            ) from exc
        except DBAPIError as exc:
            state = sqlstate(exc)
            if state in {"40P01", "40001"} and attempt < 3:
                log.warning(
                    "transaction_retry",
                    operation=scope,
                    retry_attempt=attempt + 1,
                    error_type=state,
                )
                await asyncio.sleep(random.uniform(0, 0.02 * 2**attempt))
                continue
            if state in {"40P01", "40001", "55P03", "57014", "57P01"} or exc.connection_invalidated:
                raise BusinessError(
                    "database_busy", "База данных занята. Повторите попытку.", 503
                ) from exc
            raise
    raise AssertionError("Retry loop exhausted")
