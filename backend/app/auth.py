import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db import one, sql
from app.domain import BusinessError
from app.operations import Principal

COOKIE = "ppe_session"
SESSION_AGE = 8 * 60 * 60
hasher = PasswordHasher()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def login(
    engine: AsyncEngine,
    username: str,
    password: str,
    dummy_hash: str,
) -> tuple[Principal, str]:
    async with engine.connect() as conn:
        user = await one(conn, "SELECT * FROM users WHERE username = :name", name=username)
    try:
        await asyncio.to_thread(
            hasher.verify, user["password_hash"] if user else dummy_hash, password
        )
    except VerifyMismatchError:
        user = None
    if user is None:
        raise BusinessError("invalid_credentials", "Неверное имя пользователя или пароль.", 401)
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    async with engine.begin() as conn:
        await sql(
            conn,
            """
            INSERT INTO sessions (token_hash, csrf, user_id, expires_at)
            VALUES (:token, :csrf, :user, :expires)
        """,
            token=token_hash(token),
            csrf=csrf,
            user=user["id"],
            expires=datetime.now(UTC) + timedelta(seconds=SESSION_AGE),
        )
    return Principal(user["id"], user["username"], user["role"], csrf), token


async def authenticate(conn: AsyncConnection, token: str) -> Principal:
    user = await one(
        conn,
        """
        SELECT u.id, u.username, u.role, s.csrf FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = :token AND s.expires_at > now()
    """,
        token=token_hash(token),
    )
    if user is None:
        raise BusinessError("unauthorized", "Войдите, чтобы продолжить.", 401)
    return Principal(UUID(str(user["id"])), user["username"], user["role"], user["csrf"])
