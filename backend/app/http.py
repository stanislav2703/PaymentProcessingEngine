import re
from time import perf_counter
from uuid import uuid4

import structlog
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,80}")
MAX_BODY = 16 * 1024
log = structlog.get_logger()


def problem(request_id: str, status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id}},
        status_code=status,
        headers={"X-Request-ID": request_id},
    )


class RequestEnvelope:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin1")
        request_id = incoming if REQUEST_ID.fullmatch(incoming) else uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        started = perf_counter()
        status = 500
        response_started = False
        tokens = structlog.contextvars.bind_contextvars(request_id=request_id)

        async def send_wrapped(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = [
                    (key, value) for key, value in message["headers"] if key != b"x-request-id"
                ]
                message["headers"] = headers + [(b"x-request-id", request_id.encode())]
            await send(message)

        async def dispatch() -> None:
            if scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
                await self.app(scope, receive, send_wrapped)
                return
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > MAX_BODY:
                    await problem(
                        request_id, 413, "body_limit", "Превышен допустимый размер запроса."
                    )(
                        scope,
                        receive,
                        send_wrapped,
                    )
                    return
                if not message.get("more_body"):
                    break
            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if delivered:
                    return await receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, replay, send_wrapped)

        try:
            await dispatch()
        except Exception as exc:
            log.error("unhandled_error", error_type=type(exc).__name__)
            if response_started:
                raise
            await problem(request_id, 500, "internal_error", "Внутренняя ошибка сервера.")(
                scope,
                receive,
                send_wrapped,
            )
        finally:
            route = scope.get("route")
            log.info(
                "http_request",
                operation=getattr(route, "path", scope["method"]),
                result=status,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                transaction_id=state.get("transaction_id"),
                payment_id=state.get("payment_id"),
                error_type=state.get("error_type"),
            )
            structlog.contextvars.reset_contextvars(**tokens)
