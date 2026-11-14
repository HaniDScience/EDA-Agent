"""FastAPI application entry point."""
from __future__ import annotations

import logging
import traceback

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app import __version__
from app.api.routes import router, settings
from app.core.errors import EDAError

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="EDA Analyst API", version=__version__)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)


@app.exception_handler(EDAError)
async def eda_error_handler(_: Request, exc: EDAError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"error": exc.to_dict()})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(status_code=422, content={"error": {"code": "invalid_request", "title": "The request was not valid",
                                                           "detail": f"{loc}: {first.get('msg', '')}".strip(": "), "hint": "Check the selected options and try again."}})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    traceback.print_exc()
    return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "title": "Something went wrong while analysing the data",
                                                           "detail": f"{type(exc).__name__}: {str(exc)[:200]}", "hint": "Try again, or upload a smaller file."}})


# Serve the built frontend (production) when present
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    _dist_root = _dist.resolve()
    app.mount("/assets", StaticFiles(directory=_dist_root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/") or path == "api":  # an unknown API route is a 404, not the app shell
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "title": "Not found", "detail": "", "hint": ""}})
        candidate = (_dist_root / path).resolve()
        # Only files that really live inside the built frontend are served; "..", encoded slashes and symlinks cannot escape it.
        if path and candidate.is_file() and candidate.is_relative_to(_dist_root):
            return FileResponse(candidate)
        return FileResponse(_dist_root / "index.html")
