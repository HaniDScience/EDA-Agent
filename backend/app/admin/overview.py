"""Data for the Super Admin home page. Every figure is read from the database or the running process at request time."""
from __future__ import annotations

import time
from typing import Any

from app import __version__
from app.api.context import AppContext

DEFAULT_ONLINE_SECONDS = 300


def online_timeout(ctx: AppContext) -> int:
    return int(ctx.platform.get()["online_timeout_seconds"])


def recent_events(ctx: AppContext, limit: int = 15) -> list[dict[str, Any]]:
    """Latest events of any kind (ids and event names only: never dataset names, contents or tokens)."""
    rows = ctx.rest.select("activity_events", {"select": "id,created_at,actor_id,event_type,entity_type,entity_id", "order": "id.desc", "limit": str(limit)}, service=True)
    ids = sorted({r["actor_id"] for r in rows if r.get("actor_id")})
    who = {p["id"]: p["email"] for p in ctx.rest.select("profiles", {"select": "id,email", "id": f"in.({','.join(ids)})"}, service=True)} if ids else {}
    return [{"id": r["id"], "at": r["created_at"], "event": r["event_type"], "actor_email": who.get(r.get("actor_id") or ""),
             "target": {"type": r.get("entity_type"), "id": r.get("entity_id")}} for r in rows]


def _timed(fn) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        fn()
        return {"status": "ok", "latency_ms": round((time.perf_counter() - t0) * 1000)}
    except Exception as exc:  # report, never raise: the health panel must work while things are broken
        return {"status": "error", "latency_ms": round((time.perf_counter() - t0) * 1000), "detail": type(exc).__name__}


def system_health(ctx: AppContext) -> dict[str, Any]:
    """Live checks. Process figures describe THIS server instance only."""
    checks = {
        "database": _timed(lambda: ctx.rest.select("platform_settings", {"select": "id", "limit": "1"}, service=True)),
        "storage": _timed(lambda: ctx.rest.request("GET", "/storage/v1/bucket", service=True)),
    }
    proc: dict[str, Any] = {"uptime_seconds": int(time.time() - ctx.started_at)}
    try:
        import psutil
        p = psutil.Process()
        proc.update(memory_mb=round(p.memory_info().rss / 1048576, 1), cpu_percent=p.cpu_percent(interval=None), threads=p.num_threads())
    except Exception:
        pass  # psutil is optional; the fields are simply absent
    overall = "ok" if all(c["status"] == "ok" for c in checks.values()) else ("down" if all(c["status"] != "ok" for c in checks.values()) else "degraded")
    return {"status": overall, "version": __version__, "auth_mode": ctx.settings.auth_mode, "checks": checks, "instance": proc,
            "cache": ctx.store.stats(), "ai_provider": getattr(ctx.provider, "name", "unknown")}


def overview(ctx: AppContext) -> dict[str, Any]:
    timeout = online_timeout(ctx)
    stats = ctx.rest.rpc("admin_overview", {"p_online_seconds": timeout}, service=True)
    return {"online_timeout_seconds": timeout, **stats, "recent_activity": recent_events(ctx), "health": system_health(ctx)}
