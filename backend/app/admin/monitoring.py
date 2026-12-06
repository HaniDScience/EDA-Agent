"""Admin > Monitoring. Two kinds of numbers, never mixed:

  instance  measured by THIS server process (requests, latency, errors, CPU, memory, disk, AI calls, probes). In memory; starts at
            process start; lost on restart; not shared between instances. The reply says since when it has been collecting.
  platform  read from the database at request time (uploads, analyses, failures, users, database size). Durable and the same no
            matter which instance answers.

Nothing here is simulated. Where a figure cannot be known it is null and the page says why.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app import __version__
from app.api.context import AppContext
from app.auth.principal import Principal
from app.core.errors import InvalidRequest

RANGES = {"1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800, "30d": 2592000}
INSTANCE_MAX = 86400            # the instance keeps at most 24 h of history, whatever range is asked for
ERROR_STATUS = {"500", "502", "503", "504"}
KINDS = {"request", "analysis", "ai"}
SLOW_P95_MS = 2000
ERROR_RATE_WARN = 0.05
MIN_REQUESTS_FOR_RATE = 20
AUDIT_VIEW_EVERY = 300          # viewing the error log is audited, at most once per actor per 5 minutes (auto-refresh must not flood the log)
_last_view: dict[str, float] = {}


def _range(key: str) -> int:
    if key not in RANGES:
        raise InvalidRequest("Unknown time range", f"Use one of: {', '.join(RANGES)}.")
    return RANGES[key]


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def probe(ctx: AppContext, *, record: bool = True) -> dict[str, Any]:
    """Ping the database and storage now. Reports failures instead of raising (the page must work while things are broken)."""
    def timed(name: str, fn) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            fn()
            r = {"status": "ok", "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception as exc:
            r = {"status": "error", "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "error": type(exc).__name__}
        if record:
            ctx.metrics.record_probe(name, r["status"] == "ok", r["latency_ms"], r.get("error"))
        return r
    return {"database": timed("database", lambda: ctx.rest.select("platform_settings", {"select": "id", "limit": "1"}, service=True)),
            "storage": timed("storage", lambda: ctx.rest.request("GET", "/storage/v1/bucket", service=True))}


def ai_status(ctx: AppContext, snap: dict[str, Any] | None = None) -> dict[str, Any]:
    """Derived only from real calls made by this instance. There is no live probe: that would spend the owner's tokens on every refresh."""
    p, a = ctx.provider, (snap or ctx.metrics.snapshot(3600))["ai"]
    on = bool(ctx.platform.get()["ai_analyst_enabled"])
    configured = bool(getattr(p, "available", False))
    if not configured:
        state, why = "not_configured", "No LLM key is configured, so answers are composed by the built-in rules."
    elif not on:
        state, why = "switched_off", "Switched off in Admin > Settings; no external AI call is made."
    elif a["calls"] == 0:
        state, why = "idle", "No AI call has been made by this instance since it started, so nothing can be said about the provider yet."
    elif a["last_error_at"] and (not a["last_ok_at"] or a["last_error_at"] >= a["last_ok_at"]):
        state, why = "failing", f"The most recent call failed ({a['last_error_type']})."
    else:
        state, why = "ok", "The most recent call succeeded."
    return {"state": state, "why": why, "provider": getattr(p, "name", "unknown"), "model": getattr(p, "model", "") or None, "key_configured": configured,
            "switched_on": on, "calls_since_start": a["calls"], "errors_since_start": a["errors"], "last_ok_at": _iso(a["last_ok_at"]),
            "last_error_at": _iso(a["last_error_at"]), "last_error_type": a["last_error_type"], "live_probe": False}


def health(ctx: AppContext, snap: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    level = "ok"
    def bump(to: str, why: str):
        nonlocal level
        reasons.append(why)
        level = "down" if to == "down" or level == "down" else "degraded"
    bad = [k for k, v in live.items() if v["status"] != "ok"]
    if len(bad) == len(live):
        bump("down", "The database and storage both failed their check.")
    else:
        for k in bad:
            bump("degraded", f"The {k} check failed ({live[k].get('error', 'error')}).")
    t = snap["totals"]
    if t["requests"] >= MIN_REQUESTS_FOR_RATE and (t["error_rate_5xx"] or 0) > ERROR_RATE_WARN:
        bump("degraded", f"{t['error_rate_5xx'] * 100:.1f}% of requests in this window failed with a server error.")
    if t["p95_ms"] and t["p95_ms"] > SLOW_P95_MS and t["requests"] >= MIN_REQUESTS_FOR_RATE:
        bump("degraded", f"Slow responses: about 95% finished within {t['p95_ms']:.0f} ms.")
    return {"status": level, "reasons": reasons, "checked_at": _iso(time.time())}


def summary(ctx: AppContext, rng: str) -> dict[str, Any]:
    secs = _range(rng)
    window = min(secs, INSTANCE_MAX)
    # take a fresh reading so the page is never empty when the background sampler is off, then read the window
    ctx.metrics.sample_process(str(ctx.settings.data_path))
    live = probe(ctx)
    snap = ctx.metrics.snapshot(window)
    platform: dict[str, Any]
    try:
        since = datetime.now(timezone.utc) - timedelta(seconds=secs)
        platform = {"available": True, **ctx.rest.rpc("admin_monitoring_platform", {"p_since": since.isoformat(), "p_bucket": "day" if secs > 7 * 86400 else "hour",
                                                                                 "p_online_seconds": int(ctx.platform.get()["online_timeout_seconds"])}, service=True)}
    except Exception as exc:  # the instance half still works when the database is unreachable
        platform = {"available": False, "error": type(exc).__name__}
    latest = (snap["resources"] or [{}])[-1]
    return {"range": rng, "generated_at": _iso(time.time()), "version": __version__, "env": ctx.settings.app_env,
            "health": health(ctx, snap, live),
            "instance": {"scope": "this server instance only", "limited_to_seconds": INSTANCE_MAX if secs > INSTANCE_MAX else None, "started_at": _iso(snap["since"]),
                         "persistent": False, "live": live, "current": latest, **{**snap, "ai": ai_status(ctx, snap)},
                         "cache": ctx.store.stats()},
            "platform": {"scope": "whole platform (database)", "online_timeout_seconds": int(ctx.platform.get()["online_timeout_seconds"]), **platform}}


def errors(ctx: AppContext, actor: Principal, *, limit: int, kind: str | None, status: str | None, route: str | None, rng: str) -> dict[str, Any]:
    """The recent-error log. It is sensitive (routes, exception classes, request ids), so reading it is audited (throttled)."""
    if kind and kind not in KINDS:
        raise InvalidRequest("Unknown error kind", f"Use one of: {', '.join(sorted(KINDS))}.")
    if status and status not in ERROR_STATUS:
        raise InvalidRequest("Unknown status", f"Use one of: {', '.join(sorted(ERROR_STATUS))}.")
    secs = _range(rng)
    now = time.time()
    if now - _last_view.get(actor.user_id, 0) >= AUDIT_VIEW_EVERY:
        ctx.audit.record(actor, "monitoring.errors_viewed", target_type="monitoring", target_id="errors", after={"range": rng, "kind": kind, "status": status})
        _last_view[actor.user_id] = now
    out = ctx.metrics.errors(limit=limit, kind=kind, status=status, route=(route or None), since=now - secs)
    for e in out["items"]:
        e["at"] = _iso(e["at"])
    return {**out, "since": _iso(ctx.metrics.started_at), "persistent": False}


def clear_errors(ctx: AppContext, actor: Principal, reason: str | None) -> dict[str, Any]:
    held = ctx.metrics.errors(limit=1)["held"]
    ctx.audit.record(actor, "monitoring.errors_cleared", target_type="monitoring", target_id="errors", before={"entries": held}, reason=reason)
    return {"cleared": ctx.metrics.clear_errors()}


class Sampler:
    """Background thread: real CPU/memory readings and database/storage pings, so history exists even when nobody has the page open."""

    def __init__(self, ctx: AppContext):
        self.ctx, self._stop = ctx, threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        s = self.ctx.settings
        if s.metrics_sample_seconds <= 0 or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="metrics-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        s, last_probe = self.ctx.settings, 0.0
        while not self._stop.wait(s.metrics_sample_seconds):
            try:
                self.ctx.metrics.sample_process(str(s.data_path))
                if s.metrics_probe_seconds > 0 and self.ctx.rest is not None and time.time() - last_probe >= s.metrics_probe_seconds:
                    last_probe = time.time()
                    probe(self.ctx)
            except Exception:
                pass  # monitoring must never take the server down
