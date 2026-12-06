"""ASGI middleware: times every API request and hands the result to Metrics. Pure ASGI (not BaseHTTPMiddleware) so streamed uploads
are measured to the end of the response and nothing is buffered."""
from __future__ import annotations

import time
import uuid

from app.core.metrics import Metrics

SKIP_PREFIX = "/api/admin/monitoring"  # the dashboard's own polling would otherwise inflate the request volume it reports


class MetricsMiddleware:
    def __init__(self, app, metrics: Metrics):
        self.app, self.metrics = app, metrics

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api") or path.startswith(SKIP_PREFIX):
            return await self.app(scope, receive, send)
        rid = uuid.uuid4().hex[:12]
        status = {"code": 500}
        t0 = time.perf_counter()
        self.metrics.enter()

        async def wrapped(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        exc_name = None
        try:
            await self.app(scope, receive, wrapped)
        except Exception as exc:  # the framework's last-resort handler turns this into the 500 answer
            exc_name = type(exc).__name__
            status["code"] = 500
            raise
        finally:
            self.metrics.leave()
            route = scope.get("route")
            template = getattr(route, "path", None) or "(unmatched)"  # a template like /api/datasets/{ds_id}; never the real URL
            if template == "/{path:path}":  # the front-end catch-all answering an unknown /api path
                template = "(unmatched)"
            self.metrics.record_request(scope.get("method", "?"), template, status["code"], (time.perf_counter() - t0) * 1000, request_id=rid,
                                        error_code=scope.get("eda_error_code"), exception=exc_name or scope.get("eda_exception"))
