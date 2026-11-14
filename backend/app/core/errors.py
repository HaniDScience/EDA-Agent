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
