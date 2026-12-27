"""One error shape for the whole API: ``{"error": {code, message, details, request_id}}``."""

from typing import Any


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, details: Any = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.details = details


class NotFound(AppError):
    status, code = 404, "not_found"

    def __init__(self, what: str = "Record", **kw: Any):
        super().__init__(f"{what} not found", **kw)


class Forbidden(AppError):
    status, code = 403, "forbidden"


class Unauthenticated(AppError):
    status, code = 401, "unauthenticated"


class Conflict(AppError):
    status, code = 409, "conflict"


class Invalid(AppError):
    status, code = 422, "invalid"


class TooManyRequests(AppError):
    status, code = 429, "rate_limited"


class Busy(AppError):
    status, code = 503, "busy"
