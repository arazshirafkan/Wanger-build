import hmac
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException

from . import __version__
from .api import auth, orgs, projects, registers
from .core import metrics
from .core.config import get_settings
from .core.db import get_engine
from .core.errors import AppError
from .core.logs import configure_logging, request_id
from .services import registry  # noqa: F401 - registers every resource

log = logging.getLogger("wanger.api")
PREFIX = "/api/v1"
HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}


def _error(status: int, code: str, message: str, details=None, headers=None) -> JSONResponse:
    from fastapi.encoders import jsonable_encoder
    return JSONResponse({"error": {"code": code, "message": message, "details": jsonable_encoder(details),
                                   "request_id": request_id.get()}}, status, headers)


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging()
    app = FastAPI(
        title="Wanger Build API", version=__version__, openapi_url=f"{PREFIX}/openapi.json", docs_url=f"{PREFIX}/docs",
        redoc_url=None, description="Construction operating system. Amounts and quantities are decimal strings; "
        "dates are ISO 8601. Writes need the `version` you last read. Errors share one shape.")

    @app.middleware("http")
    async def frame(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if 0 < len(incoming) <= 64 and incoming.replace("-", "").isalnum() else uuid.uuid4().hex
        token, started = request_id.set(rid), time.perf_counter()
        try:
            size = request.headers.get("content-length", "0")
            if size.isdigit() and int(size) > (s.max_upload_mb + 1) * 1024 * 1024:
                response = _error(413, "file_too_large", f"The limit is {s.max_upload_mb} MB")
            else:
                try:
                    response = await call_next(request)
                except Exception:
                    log.exception("unhandled error", extra={"path": request.url.path})
                    response = _error(500, "internal", "Something went wrong on our side. Quote the request id to support.")
            ms = round((time.perf_counter() - started) * 1000, 1)
            route = request.scope.get("route")
            name = getattr(route, "path", "unmatched")
            log.info("request", extra={"method": request.method, "route": name, "status": response.status_code,
                                       "ms": ms})
            metrics.observe(request.method, name, response.status_code, ms / 1000)
            response.headers["X-Request-Id"] = rid
            response.headers["Server-Timing"] = f"app;dur={ms}"
            for header, value in HEADERS.items():
                response.headers.setdefault(header, value)
            if s.is_production:
                response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            if response.headers.get("content-type", "").startswith("application/json"):
                response.headers.setdefault("Cache-Control", "no-store")
            return response
        finally:
            request_id.reset(token)

    app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-Wanger-Client", "X-Request-Id"])

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        headers = {"Retry-After": "60"} if exc.status == 429 else {"Retry-After": "5"} if exc.status == 503 else None
        return _error(exc.status, exc.code, exc.message, exc.details, headers)

    async def validation_error(_: Request, exc: Exception):
        assert isinstance(exc, RequestValidationError | ValidationError)
        items = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"),
                  "message": e["msg"].removeprefix("Value error, ")} for e in exc.errors()]
        return _error(422, "validation", "Some fields need attention", items)

    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(ValidationError, validation_error)

    @app.exception_handler(StaleDataError)
    async def stale(_: Request, exc: StaleDataError):
        return _error(409, "version_conflict", "This record was changed by someone else. Reload and try again.")

    @app.exception_handler(IntegrityError)
    async def integrity(_: Request, exc: IntegrityError):
        diag = getattr(exc.orig, "diag", None)
        name = getattr(diag, "constraint_name", None) or ""
        log.warning("integrity error", extra={"constraint": name})
        if name.startswith("uq_"):
            return _error(409, "duplicate", "That value is already in use", {"constraint": name})
        return _error(422, "invalid", "The data breaks a rule in the database", {"constraint": name})

    @app.exception_handler(OperationalError)
    async def operational(_: Request, exc: OperationalError):
        if getattr(exc.orig, "sqlstate", None) in ("40P01", "40001"):  # deadlock, serialisation failure
            return _error(409, "busy", "Someone else is changing the same data. Try again.")
        log.exception("database error", exc_info=exc)
        return _error(503, "unavailable", "The database is not available. Try again shortly.")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return _error(exc.status_code, {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error"),
                      str(exc.detail))

    @app.get(f"{PREFIX}/health", tags=["System"])
    def health():
        return {"status": "ok", "version": __version__}

    @app.get(f"{PREFIX}/ready", tags=["System"])
    def ready():
        """Ready only when the database answers and its role cannot step around tenant isolation."""
        try:
            with get_engine().connect() as c:
                revision = c.execute(text("select version_num from alembic_version")).scalar()
                unsafe = c.execute(text("select rolsuper or rolbypassrls from pg_roles "
                                        "where rolname = current_user")).scalar()
        except Exception:
            log.exception("not ready")
            return _error(503, "not_ready", "The database is not available")
        if unsafe:
            log.error("the database role is a superuser or bypasses row-level security; use an ordinary role")
            return _error(503, "unsafe_database_role", "The database role can bypass tenant isolation")
        return {"status": "ready", "schema": revision}

    @app.get(f"{PREFIX}/metrics", include_in_schema=False)
    def prometheus(request: Request):
        token = get_settings().metrics_token
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not token or not hmac.compare_digest(given.encode(), token.encode()):
            return _error(404, "not_found", "Not Found")
        return Response(metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8")

    # Specific project routes come first so a register's /{record_id} cannot shadow them.
    for router in (auth.router, orgs.router, projects.org_router, projects.router, *registers.routers()):
        app.include_router(router, prefix=PREFIX)
    return app


app = create_app()
