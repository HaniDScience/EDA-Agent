"""Human-readable application errors. Every error carries a title, detail and a hint."""
from __future__ import annotations


class EDAError(Exception):
    status = 400
    code = "error"

    def __init__(self, title: str, detail: str = "", hint: str = "", status: int | None = None):
        super().__init__(title)
        self.title = title
        self.detail = detail
        self.hint = hint
        if status is not None:
            self.status = status

    def with_code(self, code: str) -> "EDAError":
        self.code = code
        return self

    def to_dict(self) -> dict:
        return {"code": self.code, "title": self.title, "detail": self.detail, "hint": self.hint}


class UploadError(EDAError):
    status = 400
    code = "upload_error"


class DatasetNotFound(EDAError):
    status = 404
    code = "dataset_not_found"


class InvalidRequest(EDAError):
    status = 422
    code = "invalid_request"


class AnalysisError(EDAError):
    status = 500
    code = "analysis_error"


class Unauthenticated(EDAError):
    """No valid credentials: the client should sign in again."""
    status = 401
    code = "unauthenticated"


class Forbidden(EDAError):
    """Signed in, but not allowed to do this."""
    status = 403
    code = "forbidden"


class AccountSuspended(Forbidden):
    code = "account_suspended"


class Maintenance(EDAError):
    """The platform is in maintenance mode (the super admin is exempt). The title carries the administrator's message."""
    status = 503
    code = "maintenance"


class FeatureDisabled(Forbidden):
    """A global feature switched off by the administrator."""
    code = "feature_disabled"


class GoogleDisabled(Forbidden):
    code = "google_disabled"
