import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal, cast
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AwareDatetime, BaseModel
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from starlette.exceptions import HTTPException

from app import api_models as m
from app import operations as ops
from app import queries as q
from app.auth import COOKIE, SESSION_AGE, authenticate, hasher, login, token_hash
from app.config import Settings
from app.db import make_engine, one, rows, sql
from app.domain import BusinessError
from app.http import RequestEnvelope, problem
from app.idempotency import Command, Payload, execute, sqlstate
from app.reconciliation import reconcile

API = "/api/v1"
Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[!-~]{1,128}$")]
PageSize = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]
AccountState = Literal["active", "closed", "frozen"]
PaymentState = Literal["authorized", "captured", "canceled", "partially_refunded", "refunded"]
TxKind = Literal["deposit", "transfer", "authorize", "capture", "cancel", "refund"]
router = APIRouter(prefix=API)


def engine(request: Request) -> AsyncEngine:
    return cast(AsyncEngine, request.app.state.engine)


def verify_origin(request: Request) -> None:
    if request.headers.get("origin") != request.app.state.settings.origin:
        raise BusinessError("invalid_origin", "Источник запроса не разрешён.", 403)


async def actor(request: Request) -> ops.Principal:
    token = request.cookies.get(COOKIE)
    if token is None or len(token) != 43:
        raise BusinessError("unauthorized", "Войдите, чтобы продолжить.", 401)
    async with engine(request).connect() as conn:
        principal = await authenticate(conn, token)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        verify_origin(request)
        csrf = request.headers.get("x-csrf-token", "").encode()
        if not secrets.compare_digest(principal.csrf.encode(), csrf):
            raise BusinessError("csrf", "Токен CSRF отсутствует или недействителен.", 403)
    return principal


Actor = Annotated[ops.Principal, Depends(actor)]


def session_data(principal: ops.Principal) -> m.LoginResult:
    return m.LoginResult(username=principal.username, role=principal.role, csrf=principal.csrf)


async def mutate[T: BaseModel](
    request: Request,
    response: Response,
    principal: ops.Principal,
    key: str,
    scope: str,
    data: Payload,
    status: int,
    model: type[T],
    command: Command,
) -> T:
    async def checked_command(conn: AsyncConnection) -> Payload:
        result = model.model_validate(await command(conn))
        return result.model_dump(mode="json", exclude_unset=True)

    response_status, body, replay = await execute(
        engine(request), principal.id, scope, key, data, status, checked_command
    )
    response.status_code = response_status
    response.headers["Idempotency-Replayed"] = str(replay).lower()
    request.state.transaction_id = body.get("transaction_id")
    request.state.payment_id = body.get("payment_id")
    return model.model_validate(body)


@router.post("/auth/login", summary="Вход", response_model=m.LoginResult)
async def sign_in(request: Request, response: Response, body: m.Login) -> m.LoginResult:
    verify_origin(request)
    principal, token = await login(
        engine(request), body.username, body.password, request.app.state.dummy_hash
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_AGE,
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.secure_cookie,
        path=API,
    )
    response.headers["Cache-Control"] = "no-store"
    return session_data(principal)


@router.get("/auth/me", summary="Текущий пользователь", response_model=m.LoginResult)
async def session(response: Response, principal: Actor) -> m.LoginResult:
    response.headers["Cache-Control"] = "no-store"
    return session_data(principal)


@router.post("/auth/logout", summary="Выход", status_code=204)
async def sign_out(request: Request, principal: Actor) -> Response:
    async with engine(request).begin() as conn:
        await sql(
            conn,
            "DELETE FROM sessions WHERE token_hash = :token",
            token=token_hash(request.cookies[COOKIE]),
        )
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE,
        path=API,
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.secure_cookie,
    )
    return response


@router.get("/accounts", summary="Список счетов", response_model=m.Page[m.Account])
async def list_accounts(
    request: Request,
    principal: Actor,
    limit: PageSize = 30,
    offset: Offset = 0,
    status: AccountState | None = None,
) -> m.Page[m.Account]:
    async with engine(request).connect() as conn:
        return await q.accounts(conn, principal, limit, offset, status)


@router.post("/accounts", summary="Создать счёт", status_code=201, response_model=m.Account)
async def create(
    request: Request,
    response: Response,
    body: m.AccountInput,
    principal: Actor,
    key: Key,
) -> m.Account:
    return await mutate(
        request,
        response,
        principal,
        key,
        "account_create",
        body.model_dump(),
        201,
        m.Account,
        lambda conn: ops.create_account(
            conn, principal, body.name, body.identifier, body.is_merchant
        ),
    )


@router.get("/accounts/{account_id}", summary="Данные счёта", response_model=m.Account)
@router.get("/accounts/{account_id}/balance", summary="Остатки счёта", response_model=m.Balance)
async def get_account(request: Request, principal: Actor, account_id: UUID) -> m.Account:
    async with engine(request).connect() as conn:
        return await q.account(conn, principal, account_id)


@router.post(
    "/accounts/{account_id}/freeze", summary="Заморозить счёт", response_model=m.AccountStatus
)
async def freeze(
    request: Request, response: Response, principal: Actor, account_id: UUID, key: Key
) -> m.AccountStatus:
    principal.require_admin()
    return await mutate(
        request,
        response,
        principal,
        key,
        "freeze",
        {"id": str(account_id)},
        200,
        m.AccountStatus,
        lambda conn: ops.account_status(conn, principal, account_id, "frozen"),
    )


@router.post(
    "/accounts/{account_id}/unfreeze", summary="Разморозить счёт", response_model=m.AccountStatus
)
async def unfreeze(
    request: Request, response: Response, principal: Actor, account_id: UUID, key: Key
) -> m.AccountStatus:
    principal.require_admin()
    return await mutate(
        request,
        response,
        principal,
        key,
        "unfreeze",
        {"id": str(account_id)},
        200,
        m.AccountStatus,
        lambda conn: ops.account_status(conn, principal, account_id, "active"),
    )


@router.post(
    "/deposits",
    summary="Пополнить счёт",
    status_code=201,
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def deposit(
    request: Request, response: Response, body: m.Deposit, principal: Actor, key: Key
) -> m.Mutation:
    principal.require_admin()
    return await mutate(
        request,
        response,
        principal,
        key,
        "deposit",
        body.model_dump(mode="json"),
        201,
        m.Mutation,
        lambda conn: ops.move(
            conn, principal, "deposit", body.account_id, int(body.amount), body.description
        ),
    )


async def move(
    request: Request,
    response: Response,
    body: m.Transfer,
    principal: ops.Principal,
    key: str,
    kind: str,
) -> m.Mutation:
    return await mutate(
        request,
        response,
        principal,
        key,
        kind,
        body.model_dump(mode="json"),
        201,
        m.Mutation,
        lambda conn: ops.move(
            conn,
            principal,
            kind,
            body.destination_account_id,
            int(body.amount),
            body.description,
            body.source_account_id,
        ),
    )


@router.post(
    "/transfers",
    summary="Перевести средства",
    status_code=201,
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def transfer(
    request: Request, response: Response, body: m.Transfer, principal: Actor, key: Key
) -> m.Mutation:
    return await move(request, response, body, principal, key, "transfer")


@router.post(
    "/payments",
    summary="Авторизовать платёж",
    status_code=201,
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def authorize(
    request: Request, response: Response, body: m.Transfer, principal: Actor, key: Key
) -> m.Mutation:
    return await move(request, response, body, principal, key, "authorize")


@router.get("/payments", summary="Список платежей", response_model=m.Page[m.Payment])
async def list_payments(
    request: Request,
    principal: Actor,
    limit: PageSize = 30,
    offset: Offset = 0,
    status: PaymentState | None = None,
) -> m.Page[m.Payment]:
    async with engine(request).connect() as conn:
        return await q.payments(conn, principal, limit, offset, status)


@router.get("/payments/{payment_id}", summary="Данные платежа", response_model=m.PaymentDetails)
async def get_payment(request: Request, principal: Actor, payment_id: UUID) -> m.PaymentDetails:
    async with engine(request).begin() as conn:
        await sql(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        payment = await q.payment(conn, principal, payment_id)
        history = await rows(
            conn,
            """
            SELECT operation, created_at, details FROM audit_logs WHERE payment_id = :id
            ORDER BY created_at, id
        """,
            id=payment_id,
        )
        return m.PaymentDetails(
            **payment.model_dump(),
            history=[m.AuditEvent.model_validate(row) for row in history],
        )


async def action(
    request: Request,
    response: Response,
    principal: ops.Principal,
    key: str,
    payment_id: UUID,
    kind: str,
    amount: int = 0,
) -> m.Mutation:
    return await mutate(
        request,
        response,
        principal,
        key,
        kind,
        {"id": str(payment_id), "amount": str(amount)},
        201 if kind == "refund" else 200,
        m.Mutation,
        lambda conn: ops.payment_action(conn, principal, payment_id, kind, amount),
    )


@router.post(
    "/payments/{payment_id}/capture",
    summary="Подтвердить списание",
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def capture(
    request: Request, response: Response, principal: Actor, payment_id: UUID, key: Key
) -> m.Mutation:
    return await action(request, response, principal, key, payment_id, "capture")


@router.post(
    "/payments/{payment_id}/cancel",
    summary="Отменить платёж",
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def cancel(
    request: Request, response: Response, principal: Actor, payment_id: UUID, key: Key
) -> m.Mutation:
    return await action(request, response, principal, key, payment_id, "cancel")


@router.post(
    "/payments/{payment_id}/refunds",
    summary="Оформить возврат",
    status_code=201,
    response_model=m.Mutation,
    response_model_exclude_none=True,
)
async def refund(
    request: Request,
    response: Response,
    principal: Actor,
    payment_id: UUID,
    key: Key,
    body: m.Amount,
) -> m.Mutation:
    return await action(request, response, principal, key, payment_id, "refund", int(body.amount))


@router.get(
    "/payments/{payment_id}/refunds", summary="Список возвратов", response_model=m.Page[m.Refund]
)
async def list_refunds(
    request: Request, principal: Actor, payment_id: UUID, limit: PageSize = 30, offset: Offset = 0
) -> m.Page[m.Refund]:
    async with engine(request).connect() as conn:
        await q.payment(conn, principal, payment_id)
        result = await rows(
            conn,
            """
            SELECT id, transaction_id, amount::text, created_at FROM refunds
            WHERE payment_id = :id ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset
        """,
            id=payment_id,
            limit=limit + 1,
            offset=offset,
        )
        return q.page(m.Refund, result, limit)


@router.get("/transactions", summary="История операций", response_model=m.Page[m.Transaction])
async def list_transactions(
    request: Request,
    principal: Actor,
    limit: PageSize = 30,
    offset: Offset = 0,
    kind: TxKind | None = None,
    account_id: UUID | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    status: Literal["posted"] | None = None,
) -> m.Page[m.Transaction]:
    if start is not None and end is not None and start >= end:
        raise BusinessError("date_range", "Дата окончания должна быть позже даты начала.", 422)
    async with engine(request).connect() as conn:
        return await q.transactions(conn, principal, limit, offset, kind, account_id, start, end)


@router.get(
    "/accounts/{account_id}/transactions",
    summary="Операции по счёту",
    response_model=m.Page[m.Transaction],
)
async def account_transactions(
    request: Request,
    principal: Actor,
    account_id: UUID,
    limit: PageSize = 30,
    offset: Offset = 0,
    kind: TxKind | None = None,
) -> m.Page[m.Transaction]:
    async with engine(request).connect() as conn:
        await q.account(conn, principal, account_id)
        return await q.transactions(conn, principal, limit, offset, kind, account_id, None, None)


@router.get(
    "/transactions/{transaction_id}", summary="Данные операции", response_model=m.Transaction
)
async def get_transaction(
    request: Request, principal: Actor, transaction_id: UUID
) -> m.Transaction:
    async with engine(request).connect() as conn:
        return await q.transaction(conn, principal, transaction_id)


@router.get(
    "/transactions/{transaction_id}/entries",
    summary="Бухгалтерские проводки",
    response_model=list[m.Entry],
)
async def transaction_entries(
    request: Request, principal: Actor, transaction_id: UUID
) -> list[m.Entry]:
    async with engine(request).connect() as conn:
        return await q.entries(conn, principal, transaction_id)


@router.post("/reconciliation/run", summary="Запустить сверку", response_model=m.Reconciliation)
async def run_reconciliation(request: Request, principal: Actor) -> m.Reconciliation:
    principal.require_admin()
    return m.Reconciliation.model_validate(await reconcile(engine(request), principal.id))


@router.get(
    "/system/diagnostics", summary="Диагностика базы данных", response_model=m.Diagnostics | None
)
async def diagnostics(request: Request, principal: Actor) -> m.Diagnostics | None:
    principal.require_admin()
    async with engine(request).connect() as conn:
        report = await one(
            conn,
            """
            SELECT numbackends, xact_commit, xact_rollback, deadlocks,
                   (SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid)
                    WHERE a.datname = current_database() AND NOT l.granted) AS lock_waiters,
                   (SELECT coalesce(max(extract(epoch FROM clock_timestamp() - l.waitstart)),0)
                    FROM pg_locks l JOIN pg_stat_activity a USING (pid)
                    WHERE a.datname = current_database() AND NOT l.granted)::float
                    AS longest_lock_wait_seconds,
                   (SELECT count(*) FROM ledger_transactions) AS posted_transactions
            FROM pg_stat_database WHERE datname = current_database()
        """,
        )
    return m.Diagnostics.model_validate(report) if report is not None else None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ]
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = make_engine(settings.database_url)
        try:
            app.state.dummy_hash = await asyncio.to_thread(hasher.hash, secrets.token_urlsafe())
            yield
        finally:
            await app.state.engine.dispose()

    app = FastAPI(
        title="Система обработки платежей",
        description="API виртуальных счетов, переводов, платежей и бухгалтерской сверки.",
        version="1.0",
        lifespan=lifespan,
        docs_url="/docs",
        swagger_ui_parameters={"persistAuthorization": False},
    )
    app.state.settings = settings
    app.add_middleware(RequestEnvelope)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        expose_headers=["Idempotency-Replayed", "X-Request-ID"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-CSRF-Token", "X-Request-ID"],
    )
    app.include_router(router)

    @app.exception_handler(BusinessError)
    async def business(request: Request, exc: BusinessError) -> Response:
        request.state.error_type = exc.code
        return problem(request.state.request_id, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError) -> Response:
        request.state.error_type = "validation"
        fields = ", ".join(dict.fromkeys(".".join(map(str, e["loc"])) for e in exc.errors()))
        return problem(
            request.state.request_id, 422, "validation", f"Некорректные данные запроса: {fields}."
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        message = {
            404: "Запрошенный ресурс не найден.",
            405: "Этот метод для ресурса не поддерживается.",
        }.get(exc.status_code, "Не удалось выполнить HTTP-запрос.")
        response = problem(request.state.request_id, exc.status_code, "http_error", message)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(DBAPIError)
    @app.exception_handler(OSError)
    @app.exception_handler(TimeoutError)
    async def database_error(request: Request, exc: Exception) -> Response:
        state = sqlstate(exc) if isinstance(exc, DBAPIError) else None
        unavailable = (
            isinstance(exc, (OSError, TimeoutError))
            or (isinstance(exc, DBAPIError) and exc.connection_invalidated)
            or bool(state and (state.startswith("08") or state in {"57P01", "57P03"}))
        )
        code = "database_unavailable" if unavailable else "internal_error"
        request.state.error_type = state or type(exc).__name__
        message = (
            "База данных недоступна. Повторите попытку."
            if unavailable
            else "Внутренняя ошибка сервера."
        )
        return problem(request.state.request_id, 503 if unavailable else 500, code, message)

    @app.get("/health/live", summary="Проверить доступность сервиса")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", summary="Проверить готовность сервиса")
    async def ready(request: Request) -> dict[str, str]:
        try:
            async with engine(request).connect() as conn:
                treasury = await one(conn, "SELECT id FROM ledger_accounts WHERE kind = 'treasury'")
        except (DBAPIError, OSError, TimeoutError) as exc:
            raise BusinessError("not_ready", "База данных не готова.", 503) from exc
        if treasury is None:
            raise BusinessError("not_ready", "Бухгалтерский журнал не инициализирован.", 503)
        return {"status": "ready"}

    return app
