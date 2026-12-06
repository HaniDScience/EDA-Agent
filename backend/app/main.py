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
from app.api.context import AppContext
from app.api.routes import build_router
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.core.errors import EDAError
from app.core.middleware import MetricsMiddleware

logging.basicConfig(level=logging.INFO)


def create_app(settings: Settings | None = None, auth: AuthService | None = None, rest=None) -> FastAPI:
    """Build the application. Tests and deployments pass their own Settings; refuses to start if the auth setup is unsafe."""
    settings = settings or get_settings()
    ctx = AppContext.create(settings, auth, rest)
    from contextlib import asynccontextmanager
    from app.admin.monitoring import Sampler
    sampler = Sampler(ctx)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        sampler.start()  # (tests that do not enter the app's lifespan never start the thread)
        yield
        sampler.stop()

    docs = settings.app_env != "production"  # the interactive API docs list every route, admin ones included: public only while developing
    ctx.docs_enabled = docs
    application = FastAPI(title="EDA Analyst API", version=__version__, lifespan=lifespan, docs_url="/docs" if docs else None,
                          redoc_url="/redoc" if docs else None, openapi_url="/openapi.json" if docs else None)
    application.state.ctx = ctx
    application.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID"])
    application.add_middleware(MetricsMiddleware, metrics=ctx.metrics)  # added last = outermost, so it times everything including CORS
    api_router = build_router(ctx)
    from app.admin.routes import build_admin_router
    admin_router = build_admin_router(ctx)
    ctx.routers = [api_router, admin_router]  # (the permissions page introspects these exact routers)
    application.include_router(api_router)
    application.include_router(admin_router)

    @application.exception_handler(EDAError)
    async def eda_error_handler(request: Request, exc: EDAError) -> JSONResponse:
        request.scope["eda_error_code"] = exc.code
        request.scope["eda_exception"] = type(exc).__name__
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(status_code=exc.status, content={"error": exc.to_dict()}, headers=headers)

    @application.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return JSONResponse(status_code=422, content={"error": {"code": "invalid_request", "title": "The request was not valid",
                                                               "detail": f"{loc}: {first.get('msg', '')}".strip(": "), "hint": "Check the selected options and try again."}})

    @application.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        if settings.app_env == "development":
            traceback.print_exc()
        else:  # exception MESSAGES can quote data values (e.g. a pandas parse error), so production logs carry the class and the code location only
            frames = traceback.extract_tb(exc.__traceback__)[-4:]
            logging.getLogger("eda.errors").error("unhandled %s at %s", type(exc).__name__, " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames)))
        return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "title": "Something went wrong while analysing the data",
                                                               "detail": f"{type(exc).__name__}: {str(exc)[:200]}" if settings.app_env == "development" else type(exc).__name__, "hint": "Try again, or upload a smaller file."}})

    _mount_frontend(application)
    return application


# Serve the built frontend (production) when present
def _mount_frontend(app: FastAPI) -> None:
    _dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not _dist.exists():
        return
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


app = create_app()
