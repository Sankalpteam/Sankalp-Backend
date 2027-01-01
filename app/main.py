from contextlib import asynccontextmanager
import asyncio
import logging
import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from app.ai.gateway import service as ai_service
from app.ai.memory.conversation_store import ConversationStore
from app.user.chat.approvals import router as approvals_router
from app.server.security.auth import extract_principal, validate_production_security_config
from app.user.content.capabilities import router as capabilities_router
from app.user.chat.agent_async import router as agent_async_router
from app.tools.web_research.api import router as web_research_router
from app.user.chat.chat import router as chat_router
from app.user.connectors.connector_security import enforce_connector_user_scope
from app.user.chat.conversations import page_router, router as conversations_router
from app.user.content.documents import router as documents_router
from app.user.content.files import router as files_router
from app.server.security.errors import error_response
from app.user.connectors.integrations import router as integrations_router
from app.user.plugins.inbuilt.emails.zoho_mail.oauth_routes import router as zoho_mail_oauth_router
from app.user.plugins.inbuilt.emails.gmail.routes import router as gmail_router
from app.user.plugins.inbuilt.emails.zoho_mail.routes import router as zoho_mail_router
from app.channels.instagram.api.instagram import router as instagram_router
from app.channels.instagram.api.instagram_comments import router as instagram_comments_router
from app.channels.instagram.api.instagram_insights import router as instagram_insights_router
from app.channels.instagram.api.instagram_messaging import router as instagram_messaging_router
from app.channels.instagram.api.instagram_advanced import router as instagram_advanced_router
from app.channels.instagram.api.instagram_publishing import router as instagram_publishing_router
from app.channels.instagram.api.instagram_webhooks import router as instagram_webhooks_router
from app.channels.instagram.api.instagram_automation import router as instagram_automation_router
from app.user.content.memory import router as memory_router
from app.server.ops.observability import router as observability_router
from app.user.chat.notifications import initialize as initialize_notification_store
from app.ai.execution.limits import initialize as initialize_usage_limits
from app.user.chat.notifications import router as notifications_router
from app.user.chat.platform import router as platform_router
from app.ai.gateway.observability import begin_request, record_request
from app.server.security.request_context import clear_principal_id, get_request_id, new_request_id, set_principal_id
from app.server.security.network_security import configure_network_security, validate_network_security_config
from app.server.security.environment_security import validate_environment_security_config
from app.channels.telegram.api import router as telegram_router
from app.channels.whatsapp.api import router as whatsapp_router
from app.user.vibe.voice_socket import router as voice_session_router
from app.developer.router import router as developer_router
from app.user.usage import router as usage_router
from app.user.profile import router as profile_router
from app.user.plugins.mcp.routes import router as mcp_router
from app.user.vibe.vibe import router as vibe_router
from app.capabilities.connectors.db_runtime import configure_sqlite_runtime, sqlite_runtime_status
from app.capabilities.connectors.store import initialize as initialize_capability_store

logger = logging.getLogger("sankalpvibe.api")

_DEFAULT_MAX_REQUEST_BYTES = 40 * 1024 * 1024
_PROCESS_STARTED = time.monotonic()
_REQUEST_COUNT = 0
_STATUS_COUNTS: dict[str, int] = {}
_CONVERSATION_CLEANUP_STORE = ConversationStore()
_PROVIDER_WEBHOOK_PATHS = frozenset(
    {
        "/api/integrations/whatsapp/webhook",
        "/api/integrations/instagram/webhook",
        "/api/telegram/webhook/incoming",
    }
)
# OAuth providers redirect the user's browser to these HTTPS callbacks
# without an Sankalp Bearer token. Each callback handler must validate its
# short-lived, single-use OAuth state before exchanging the provider code.
_PUBLIC_OAUTH_CALLBACK_PATHS = frozenset(
    {
        "/api/integrations/zoho-mail/callback",
        "/api/integrations/github/callback",
    }
)


class RequestBodyTooLarge(Exception):
    pass


def _max_request_bytes() -> int:
    raw = os.getenv("INDOONE_MAX_REQUEST_BYTES", str(_DEFAULT_MAX_REQUEST_BYTES)).strip()
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_MAX_REQUEST_BYTES
    return max(1, min(value, 100 * 1024 * 1024))


def _limited_receive(receive, max_bytes: int):
    received = 0

    async def wrapped_receive():
        nonlocal received
        message = await receive()
        if message.get("type") == "http.request":
            received += len(message.get("body", b""))
            if received > max_bytes:
                raise RequestBodyTooLarge
        return message

    return wrapped_receive


def _error_response_with_request_id(
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details=None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    response = JSONResponse(status_code=status_code, content=error_response(code, message, details))
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    # A refusal that carries Retry-After must keep it. This handler used to rebuild the
    # response and drop the header, so every 429 told the client to back off without
    # saying for how long - the one thing the header exists for.
    for name, value in (headers or {}).items():
        response.headers[name] = value
    return response


def _log_request(request: Request, request_id: str, started: float, status_code: int) -> None:
    global _REQUEST_COUNT
    _REQUEST_COUNT += 1
    status_key = str(status_code)
    _STATUS_COUNTS[status_key] = _STATUS_COUNTS.get(status_key, 0) + 1
    # One span per request, recorded here because every path through the
    # middleware already passes this line, including every early return.
    record_request(
        request.method,
        request.url.path,
        status_code=status_code,
        duration_ms=(time.perf_counter() - started) * 1000.0,
    )
    logger.info(
        "request completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


async def _conversation_cleanup_loop() -> None:
    store = _CONVERSATION_CLEANUP_STORE
    while True:
        try:
            deleted = store.purge_expired_closed(max_age_days=7)
            if deleted:
                logger.info("expired conversations deleted", extra={"deleted_count": deleted})
        except Exception:
            logger.exception("expired conversation cleanup failed")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_production_security_config()
    validate_network_security_config()
    validate_environment_security_config()
    configure_sqlite_runtime()
    initialize_capability_store()
    initialize_notification_store()
    # The daily quota counter lives in the same store as everything else; creating it
    # on every start is what keeps a fresh deployment from refusing every message with
    # a missing-table error instead of admitting them.
    initialize_usage_limits()
    cleanup_task = asyncio.create_task(_conversation_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        for task in (cleanup_task,):
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Sankalp Backend", version="0.3.0", lifespan=lifespan)
configure_network_security(app)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    started = time.perf_counter()
    request_id = new_request_id()
    begin_request(request_id)
    clear_principal_id()
    request.state.principal_id = ""
    authorization = request.headers.get("authorization", "")
    provider_webhook = request.url.path in _PROVIDER_WEBHOOK_PATHS and request.method.upper() in {"GET", "POST"}
    public_oauth_callback = (
        request.url.path in _PUBLIC_OAUTH_CALLBACK_PATHS
        and request.method.upper() == "GET"
    )
    # Liveness/readiness probes are intentionally public so reverse proxies and
    # deployment monitors can check the process without app-user credentials.
    # /health/kingdom is public for the same reason: a monitor that needs an app-user token
    # cannot report that the app is down. It does expose operational state - subsystem
    # statuses, pool saturation, quota state - so it is a deliberate trade: reachability of
    # the monitor, in exchange for publishing how the fleet is doing.
    public_health_check = (
        request.method.upper() == "GET"
        and request.url.path in {"/health", "/ready", "/health/kingdom"}
    )
    # A shared conversation is a public page by design: the whole point of the link is that
    # someone without an account can open it. Without this, turning INDOONE_AUTH_REQUIRED on
    # - which production does - answered every share link with 401.
    public_share_page = (
        request.method.upper() == "GET"
        and request.url.path.startswith("/share/")
    )
    # A CORS preflight carries no credentials, by design: the browser sends it
    # before it will send the real request. This middleware runs before the CORS
    # middleware, so refusing a preflight here means the browser never receives
    # an allow-origin header - and then never sends the real call at all. The
    # CORS middleware still decides whether the origin is allowed, and answers a
    # preflight from an origin it does not allow without that header.
    preflight = request.method.upper() == "OPTIONS"
    # The sign-in callback is called by the browser right after Indo Account sends the person
    # back, before any app session exists: it carries the one-time code, not a bearer token.
    public_auth_callback = (
        request.method.upper() == "POST"
        and request.url.path == "/api/v1/auth/callback"
    )
    authentication_exempt = (
        provider_webhook
        or public_oauth_callback
        or public_auth_callback
        or public_health_check
        or public_share_page
        or preflight
    )
    principal = ""
    if authorization and not authentication_exempt:
        try:
            principal = extract_principal(authorization)
            set_principal_id(principal)
        except (RuntimeError, ValueError) as exc:
            response = _error_response_with_request_id(401, "AUTH_INVALID", str(exc), request_id)
            _log_request(request, request_id, started, response.status_code)
            return response
    elif not authentication_exempt and os.getenv("INDOONE_AUTH_REQUIRED", "true").strip().lower() == "true":
        response = _error_response_with_request_id(401, "AUTH_REQUIRED", "bearer authentication required", request_id)
        _log_request(request, request_id, started, response.status_code)
        return response

    # One burst limit for the whole API surface, keyed by client address. Provider webhooks
    # are excluded: they are bursty by nature and already authenticated by signature.
    if request.url.path.startswith("/api/") and not provider_webhook:
        from app.ai.execution import limits as api_limits

        if api_limits.api_limits_enabled():
            client = request.client.host if request.client else "unknown"
            admission = api_limits.take_api_burst(f"ip:{client}")

            if not admission.allowed:
                response = _error_response_with_request_id(
                    429, admission.code, admission.message, request_id
                )
                response.headers["Retry-After"] = str(admission.retry_after)
                _log_request(request, request_id, started, response.status_code)
                return response

    content_length = request.headers.get("content-length")
    max_request_bytes = _max_request_bytes()
    if content_length:
        try:
            declared_length = int(content_length)
        except ValueError:
            response = _error_response_with_request_id(400, "CONTENT_LENGTH_INVALID", "invalid content-length header", request_id)
            _log_request(request, request_id, started, response.status_code)
            return response
        if declared_length < 0 or declared_length > max_request_bytes:
            response = _error_response_with_request_id(413, "REQUEST_TOO_LARGE", "request body exceeds configured size limit", request_id)
            _log_request(request, request_id, started, response.status_code)
            return response

    request._receive = _limited_receive(request._receive, max_request_bytes)

    if principal:
        request.state.principal_id = principal

    try:
        await enforce_connector_user_scope(request)
        response = await call_next(request)
    except RequestBodyTooLarge:
        response = _error_response_with_request_id(413, "REQUEST_TOO_LARGE", "request body exceeds configured size limit", request_id)
        _log_request(request, request_id, started, response.status_code)
        return response
    except HTTPException as exc:
        response = _error_response_with_request_id(exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail), request_id)
        _log_request(request, request_id, started, response.status_code)
        return response

    response.headers["X-Request-ID"] = get_request_id() or request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    _log_request(request, request_id, started, response.status_code)
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "request failed"
    # A refusal raised by the frontline carries its own code ("SECURITY_REJECTED"); a plain
    # HTTPException has none, and falls back to the status.
    code = getattr(exc, "code", "") or f"HTTP_{exc.status_code}"
    return _error_response_with_request_id(
        exc.status_code,
        code,
        message,
        get_request_id() or str(getattr(request.state, "request_id", "")),
        headers=dict(getattr(exc, "headers", None) or {}),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Pydantic v2 puts the offending value under an "input" key. Echoing it back would
    # return a credential that failed validation to whoever sent it, which is the opposite
    # of what this handler is for. Only the shape of the failure goes out.
    errors = [
        {
            "type": str(item.get("type", "")),
            "loc": list(item.get("loc", ())),
            "msg": str(item.get("msg", "")),
        }
        for item in exc.errors()
    ]
    return _error_response_with_request_id(422, "VALIDATION_ERROR", "request validation failed", get_request_id() or str(getattr(request.state, "request_id", "")), {"errors": errors})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = get_request_id() or str(getattr(request.state, "request_id", ""))
    route = getattr(request.scope.get("route"), "path", None) or request.url.path
    logger.exception(
        "unhandled request exception",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "route": route,
            "exception_type": type(exc).__name__,
        },
    )
    return _error_response_with_request_id(500, "INTERNAL_ERROR", "internal server error", request_id)


# Register Zoho OAuth endpoints before the broader routers so their
# exact callback path cannot be intercepted by another integration route.
app.include_router(zoho_mail_oauth_router, prefix="/api")
app.include_router(gmail_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
app.include_router(page_router)
app.include_router(platform_router, prefix="/api")
app.include_router(observability_router, prefix="/api")
from app.user.integrations.account_deleted import router as account_deleted_router
from app.user.integrations.indo_login import router as indo_login_router

app.include_router(memory_router, prefix="/api")
app.include_router(account_deleted_router, prefix="/api")
app.include_router(indo_login_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")
app.include_router(capabilities_router, prefix="/api")
app.include_router(agent_async_router, prefix="/api")
app.include_router(web_research_router, prefix="/api")
app.include_router(documents_router, prefix="/api")
app.include_router(files_router, prefix="/api")
app.include_router(voice_session_router, prefix="/api")
app.include_router(vibe_router, prefix="/api")
# The console calls /v1/keys and /v1/keys/revoke. Nothing served them.
app.include_router(developer_router, prefix="/v1")
app.include_router(usage_router, prefix="/api")
app.include_router(profile_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")
app.include_router(approvals_router, prefix="/api")
app.include_router(integrations_router, prefix="/api")
app.include_router(zoho_mail_router, prefix="/api")
app.include_router(telegram_router, prefix="/api")
app.include_router(whatsapp_router, prefix="/api")
app.include_router(instagram_router, prefix="/api")
app.include_router(instagram_insights_router, prefix="/api")
app.include_router(instagram_comments_router, prefix="/api")
app.include_router(instagram_messaging_router, prefix="/api")
app.include_router(instagram_advanced_router, prefix="/api")
app.include_router(instagram_publishing_router, prefix="/api")
app.include_router(instagram_webhooks_router, prefix="/api")
app.include_router(instagram_automation_router, prefix="/api")


def _database_is_reachable() -> bool:
    """Whether the one dependency every request needs can be opened and read.

    Cheap on purpose: a connection and a SELECT 1. This endpoint is called by a load balancer, so
    it has to be fast - but "fast" is not "unchecked", which is what it was.
    """
    from app.storage.database import connect

    try:
        connection = connect()
        try:
            connection.execute("SELECT 1")
        finally:
            connection.close()
        return True
    except Exception:
        logger.warning("health check could not reach the database", exc_info=True)
        return False


@app.get("/health")
async def health(response: Response) -> dict[str, str]:
    """Liveness, and the one dependency that makes a reply possible.

    It returned a literal {"status": "ok"} - so a server whose database could not be written still
    read as healthy. A deploy check, a load balancer and an uptime monitor all see green while
    every request that touches storage fails. An unwritable path answered 200 ok.
    """
    if not _database_is_reachable():
        response.status_code = 503
        return {"status": "degraded", "database": "unreachable"}
    return {"status": "ok"}


# The same ceiling the capability endpoint declares in its model.
_MAX_VOICE_UPLOAD_BYTES = 16_000_000


@app.post("/voice/transcribe")
async def voice_transcribe(request: Request) -> dict[str, object]:
    """Audio in, text out - and the text goes through the same chat pipeline as typing.

    Authenticated like every other spending endpoint: speech costs money per second, so it is
    not public the way a liveness probe is.
    """
    from app.shared.voice import gateway

    if not gateway.voice_enabled():
        raise HTTPException(status_code=503, detail="Voice is switched off on this deployment.")

    form = await request.form()
    upload = form.get("audio")
    language = str(form.get("language") or gateway.DEFAULT_LANGUAGE)

    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(status_code=400, detail="No audio was sent.")

    # A limit, before the read. This endpoint took a raw upload and called .read() on it with no
    # size check at all - so a 1 GB post was read into memory on a box with far less, which is the
    # cheapest denial of service there is. Its twin at /api/voice/transcribe declares a 16 MB cap in
    # its model; this one, being two implementations of the same operation, had none.
    limit = _MAX_VOICE_UPLOAD_BYTES

    # Closed however this ends. The upload is a spooled temporary file, and nothing here closed it -
    # so every request that failed the size check, or sent nothing, left a handle open until the
    # garbage collector noticed. In production that is a file descriptor per bad request.
    try:
        declared = getattr(upload, "size", None)
        if isinstance(declared, int) and declared > limit:
            raise HTTPException(
                status_code=413,
                detail=f"That audio is too large. The limit is {limit // 1_000_000} MB.",
            )

        audio = await upload.read()

        if len(audio) > limit:
            raise HTTPException(
                status_code=413,
                detail=f"That audio is too large. The limit is {limit // 1_000_000} MB.",
            )

        if not audio:
            raise HTTPException(status_code=400, detail="No audio was sent.")
    finally:
        close = getattr(upload, "close", None)
        if callable(close):
            await close()

    try:
        result = await gateway.transcribe(
            audio,
            language=language,
            mime_type=str(getattr(upload, "content_type", "") or "audio/wav"),
        )
    except gateway.SpeechUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # a provider failure is a 502, not a crash
        raise HTTPException(status_code=502, detail="Speech recognition failed.") from exc

    return {"text": result.text, "language": result.language}


@app.post("/voice/speak")
async def voice_speak(body: dict[str, object]) -> Response:
    """Text in, audio out. The words are the assistant's own; nothing is added here."""
    from app.shared.voice import gateway

    if not gateway.voice_enabled():
        raise HTTPException(status_code=503, detail="Voice is switched off on this deployment.")

    text = str(body.get("text") or "")

    try:
        result = await gateway.speak(text, language=str(body.get("language") or gateway.DEFAULT_LANGUAGE))
    except gateway.SpeechUnavailable as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Speech synthesis failed.") from exc

    return Response(content=result.audio, media_type=result.mime_type)


@app.get("/health/kingdom")
async def health_kingdom(response: Response) -> dict[str, object]:
    """The whole fleet in one JSON, for a monitor or a human at 3 a.m.

    Deliberately a NEW path: ``/health`` is what the deploy script curls and what the
    container health check uses, and changing what it returns is a change to the deployment
    contract. This adds a view; it does not alter the one that already exists.
    """
    from app.server import health

    snapshot = health.collect_from_fleet()

    # The status code has to agree with the body. This answered 200 whatever the fleet said, so a
    # monitor polling it - and it is public, because a monitor has no token - saw green while the
    # JSON said CRITICAL. DEGRADED stays 200: it is under pressure and still serving.
    if str(snapshot.overall_status).upper() == "CRITICAL":
        response.status_code = 503

    return {
        "status": snapshot.overall_status,
        "timestamp": snapshot.iso_timestamp,
        "summary": snapshot.summary_message,
        "action_chips": snapshot.action_chips,
        "subsystems": {
            name: {
                "status": report.status,
                "latency_ms": report.latency_ms,
                "details": report.details,
                "error": report.error,
            }
            for name, report in snapshot.subsystems.items()
        },
    }


@app.get("/ready")
async def ready() -> JSONResponse:
    try:
        sqlite_runtime_status()
        provider_status = ai_service.ai_provider_status()
        if not provider_status["configuration_ready"]:
            logger.error(
                "AI provider configuration is incomplete",
                extra={
                    "provider": provider_status["provider"],
                    "model": provider_status["model"],
                    "api_key_configured": provider_status["api_key_configured"],
                },
            )
            return _error_response_with_request_id(
                503,
                "AI_PROVIDER_NOT_READY",
                "selected AI provider configuration is incomplete",
                get_request_id() or "",
            )
    except Exception:
        logger.exception("readiness check failed")
        return _error_response_with_request_id(503, "NOT_READY", "service dependencies are not ready", get_request_id() or "")
    return JSONResponse(status_code=200, content={"status": "ready"})


@app.get("/health/details")
async def health_details() -> dict[str, object]:
    return {
        "status": "ok",
        "uptime_seconds": round(time.monotonic() - _PROCESS_STARTED, 2),
        "requests_total": _REQUEST_COUNT,
        "responses_by_status": dict(sorted(_STATUS_COUNTS.items())),
        "sqlite": sqlite_runtime_status(),
        "ai": {
            **ai_service.ai_provider_status(),
        },
    }
