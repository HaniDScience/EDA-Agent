"""In-process metrics for THIS server instance (what Admin > Monitoring calls "instance-level").

Honesty rules:
  * Everything here is measured from real requests, real provider calls and real process samples taken by this process.
  * It lives in memory: it starts empty when the process starts, is lost on restart, and is NOT shared between instances. The snapshot
    always says since when it has been collecting (`since`), so a chart never implies history that does not exist.
  * Only low-cardinality, non-sensitive facts are kept: route TEMPLATES (never URLs, query strings or ids), methods, status codes,
    durations, exception CLASS NAMES (never messages, which can contain data values), and user COUNTS per minute (the ids are held
    in memory only to count distinct users and are never returned).
"""
from __future__ import annotations

import itertools
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

# Latency histogram upper edges in milliseconds (the last bucket is open-ended). Percentiles are ESTIMATES interpolated inside a bucket.
EDGES = (5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000)
MAX_USERS_PER_BUCKET = 5000
MAX_ROUTES_PER_BUCKET = 120


@dataclass
class _Bucket:
    n: int = 0
    s4: int = 0
    s5: int = 0
    dur: float = 0.0
    hist: list[int] = field(default_factory=lambda: [0] * (len(EDGES) + 1))
    users: set[str] = field(default_factory=set)
    routes: dict[str, list[float]] = field(default_factory=dict)  # route -> [count, errors(5xx), duration sum, max]
    uploads: int = 0
    ai_calls: int = 0
    ai_errors: int = 0
    ai_dur: float = 0.0


def _slot(ms: float) -> int:
    for i, e in enumerate(EDGES):
        if ms <= e:
            return i
    return len(EDGES)


def percentile(hist: list[int], q: float) -> float | None:
    """Estimate the q-quantile (0..1) in ms from a latency histogram, interpolating linearly inside the bucket that holds it."""
    total = sum(hist)
    if total == 0:
        return None
    target, seen = q * total, 0
    for i, c in enumerate(hist):
        if c and seen + c >= target:
            lo = 0 if i == 0 else EDGES[i - 1]
            hi = EDGES[i] if i < len(EDGES) else EDGES[-1] * 2
            return round(lo + (hi - lo) * ((target - seen) / c), 1)
        seen += c
    return float(EDGES[-1])


class Metrics:
    def __init__(self, *, retention_seconds: int = 86400, bucket_seconds: int = 60, error_capacity: int = 200, sample_capacity: int = 5760,
                 clock: Callable[[], float] = time.time):
        self.clock = clock
        self.started_at = clock()
        self.instance_id = uuid.uuid4().hex[:8]
        self.retention = retention_seconds
        self.step = bucket_seconds
        self._lock = threading.Lock()
        self._buckets: dict[int, _Bucket] = {}
        self._errors: deque[dict[str, Any]] = deque(maxlen=error_capacity)
        self._error_seq = itertools.count(1)
        self._samples: deque[dict[str, Any]] = deque(maxlen=sample_capacity)
        self._probes: deque[dict[str, Any]] = deque(maxlen=sample_capacity)
        self._ai: dict[str, Any] = {"last_ok_at": None, "last_error_at": None, "last_error_type": None, "calls": 0, "errors": 0}
        self.in_flight = 0
        self._psutil_proc = None
        self.cleared_at: float | None = None

    # ------------------------------------------------------------------ writers
    def _bucket(self, now: float) -> _Bucket:
        key = int(now // self.step) * self.step
        b = self._buckets.get(key)
        if b is None:
            b = self._buckets[key] = _Bucket()
            cutoff = now - self.retention
            for k in [k for k in self._buckets if k < cutoff]:
                del self._buckets[k]
        return b

    def enter(self) -> None:
        with self._lock:
            self.in_flight += 1

    def leave(self) -> None:
        with self._lock:
            self.in_flight = max(0, self.in_flight - 1)

    def record_request(self, method: str, route: str, status: int, ms: float, *, request_id: str | None = None, error_code: str | None = None,
                       exception: str | None = None) -> None:
        now = self.clock()
        with self._lock:
            b = self._bucket(now)
            b.n += 1
            b.dur += ms
            b.hist[_slot(ms)] += 1
            if 400 <= status < 500:
                b.s4 += 1
            if status >= 500:
                b.s5 += 1
            if route in b.routes or len(b.routes) < MAX_ROUTES_PER_BUCKET:
                r = b.routes.setdefault(route, [0, 0, 0.0, 0.0])
                r[0] += 1
                r[1] += 1 if status >= 500 else 0
                r[2] += ms
                r[3] = max(r[3], ms)
            if method == "POST" and route.endswith("/datasets") and status < 400:
                b.uploads += 1
        if status >= 500:
            self.record_error("request", route=route, method=method, status=status, code=error_code or "internal_error", exception=exception,
                              request_id=request_id, ms=ms)

    def seen_user(self, user_id: str | None) -> None:
        if not user_id:
            return
        with self._lock:
            b = self._bucket(self.clock())
            if len(b.users) < MAX_USERS_PER_BUCKET:
                b.users.add(user_id)

    def record_error(self, kind: str, *, route: str | None = None, method: str | None = None, status: int | None = None, code: str | None = None,
                     exception: str | None = None, request_id: str | None = None, ms: float | None = None, detail: str | None = None) -> None:
        """kind: request (a 5xx answer) | analysis (a background analysis failed) | ai (a provider call failed). Never stores messages or payloads."""
        with self._lock:
            self._errors.append({"id": next(self._error_seq), "at": self.clock(), "kind": kind, "route": route, "method": method, "status": status,
                                 "code": (code or "")[:64] or None, "exception": (exception or "")[:80] or None, "request_id": request_id,
                                 "duration_ms": round(ms, 1) if ms is not None else None, "detail": (detail or "")[:160] or None})

    def record_ai(self, provider: str, model: str, ok: bool, ms: float, error_type: str | None = None) -> None:
        now = self.clock()
        with self._lock:
            b = self._bucket(now)
            b.ai_calls += 1
            b.ai_dur += ms
            self._ai["calls"] += 1
            self._ai["provider"], self._ai["model"] = provider, model
            if ok:
                self._ai["last_ok_at"] = now
            else:
                b.ai_errors += 1
                self._ai["errors"] += 1
                self._ai["last_error_at"], self._ai["last_error_type"] = now, error_type
        if not ok:
            self.record_error("ai", exception=error_type, code="provider_error", ms=ms, detail=f"{provider} call failed")

    def sample_process(self, disk_path: str | None = None) -> dict[str, Any]:
        """One real reading of this process (CPU %, memory, threads) and the host's memory as the container sees it."""
        s: dict[str, Any] = {"at": self.clock(), "in_flight": self.in_flight}
        try:
            import psutil
            if self._psutil_proc is None:
                self._psutil_proc = psutil.Process()
                self._psutil_proc.cpu_percent(interval=None)  # the first call has nothing to compare with; the next sample is real
            p = self._psutil_proc
            s.update(cpu_percent=p.cpu_percent(interval=None), rss_mb=round(p.memory_info().rss / 1048576, 1), threads=p.num_threads())
            vm = psutil.virtual_memory()
            s.update(host_memory_percent=vm.percent, host_memory_total_mb=round(vm.total / 1048576))
        except Exception:
            pass  # psutil missing: the fields are absent, never invented
        if disk_path:
            try:
                import shutil
                du = shutil.disk_usage(disk_path)
                s.update(disk_used_percent=round(du.used * 100 / du.total, 1), disk_free_mb=round(du.free / 1048576))
            except Exception:
                pass
        with self._lock:
            self._samples.append(s)
        return s

    def record_probe(self, name: str, ok: bool, ms: float, error_type: str | None = None) -> None:
        with self._lock:
            self._probes.append({"at": self.clock(), "name": name, "ok": ok, "ms": round(ms, 1), "error": error_type})

    # ------------------------------------------------------------------ readers
    def errors(self, *, limit: int = 50, kind: str | None = None, status: str | None = None, route: str | None = None, since: float | None = None) -> dict[str, Any]:
        with self._lock:
            rows = list(self._errors)
        out = []
        for e in reversed(rows):
            if kind and e["kind"] != kind:
                continue
            if status and (e["status"] is None or str(e["status"]) != status):
                continue
            if route and route.lower() not in (e["route"] or "").lower():
                continue
            if since and e["at"] < since:
                continue
            out.append(dict(e))  # a copy: callers format fields (timestamps) and must never change what is stored
        return {"items": out[:limit], "total": len(out), "capacity": self._errors.maxlen, "held": len(rows)}

    def clear_errors(self) -> int:
        with self._lock:
            n = len(self._errors)
            self._errors.clear()
            self.cleared_at = self.clock()
        return n

    def snapshot(self, window: int, points: int = 60) -> dict[str, Any]:
        """Series and totals for the last `window` seconds, capped to what this process has actually observed."""
        now = self.clock()
        window = min(window, self.retention)
        covered = min(window, max(now - self.started_at, 1))
        step = max(self.step, -(-(window // points) // self.step) * self.step)  # a whole number of buckets per chart point
        first = int((now - window) // step) * step
        with self._lock:
            buckets = {k: b for k, b in self._buckets.items() if k >= int((now - window) // self.step) * self.step}
            samples = [s for s in self._samples if s["at"] >= now - window]
            probes = [p for p in self._probes if p["at"] >= now - window]
            in_flight = self.in_flight
            ai = dict(self._ai)
        # re-bin the per-minute buckets into `step`-second points (only from the moment this process started)
        series, tot = [], _Bucket()
        routes: dict[str, list[float]] = {}
        started_slot = int(self.started_at // step) * step
        for t in range(max(first, started_slot), int(now) + 1, step):
            agg, users = _Bucket(), set()
            for k, b in buckets.items():
                if t <= k < t + step:
                    agg.n += b.n; agg.s4 += b.s4; agg.s5 += b.s5; agg.dur += b.dur; agg.uploads += b.uploads
                    agg.ai_calls += b.ai_calls; agg.ai_errors += b.ai_errors; agg.ai_dur += b.ai_dur
                    agg.hist = [x + y for x, y in zip(agg.hist, b.hist)]
                    users |= b.users
                    for r, v in b.routes.items():
                        a = routes.setdefault(r, [0, 0, 0.0, 0.0])
                        a[0] += v[0]; a[1] += v[1]; a[2] += v[2]; a[3] = max(a[3], v[3])
            series.append({"at": t, "requests": agg.n, "errors_4xx": agg.s4, "errors_5xx": agg.s5, "avg_ms": round(agg.dur / agg.n, 1) if agg.n else None,
                           "p50_ms": percentile(agg.hist, 0.5), "p95_ms": percentile(agg.hist, 0.95), "active_users": len(users), "uploads": agg.uploads,
                           "ai_calls": agg.ai_calls, "ai_errors": agg.ai_errors})
            tot.n += agg.n; tot.s4 += agg.s4; tot.s5 += agg.s5; tot.dur += agg.dur; tot.uploads += agg.uploads
            tot.ai_calls += agg.ai_calls; tot.ai_errors += agg.ai_errors; tot.ai_dur += agg.ai_dur
            tot.hist = [x + y for x, y in zip(tot.hist, agg.hist)]
            tot.users |= users
        top = sorted(({"route": r, "requests": int(v[0]), "errors_5xx": int(v[1]), "avg_ms": round(v[2] / v[0], 1), "max_ms": round(v[3], 1)} for r, v in routes.items() if v[0]),
                     key=lambda x: -x["requests"])[:15]
        ok_probe = {n: [p for p in probes if p["name"] == n] for n in ("database", "storage")}
        return {
            "instance_id": self.instance_id, "since": self.started_at, "uptime_seconds": int(now - self.started_at), "window_seconds": window,
            "covered_seconds": int(covered), "step_seconds": step, "in_flight": in_flight,
            "totals": {"requests": tot.n, "errors_4xx": tot.s4, "errors_5xx": tot.s5, "error_rate_5xx": round(tot.s5 / tot.n, 4) if tot.n else None,
                       "avg_ms": round(tot.dur / tot.n, 1) if tot.n else None, "p50_ms": percentile(tot.hist, 0.5), "p95_ms": percentile(tot.hist, 0.95),
                       "p99_ms": percentile(tot.hist, 0.99), "distinct_users": len(tot.users), "uploads": tot.uploads, "ai_calls": tot.ai_calls, "ai_errors": tot.ai_errors,
                       "ai_avg_ms": round(tot.ai_dur / tot.ai_calls, 1) if tot.ai_calls else None},
            "series": series, "routes": top,
            "resources": [{k: v for k, v in s.items() if k != "in_flight"} for s in _thin(samples, points)],
            "probes": {n: [{"at": p["at"], "ok": p["ok"], "ms": p["ms"]} for p in _thin(v, points)] for n, v in ok_probe.items()},
            "ai": ai,
        }


def _thin(rows: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """Keep at most n evenly spaced readings (the readings themselves are real; only the density is reduced for the chart)."""
    if len(rows) <= n:
        return rows
    stride = len(rows) / n
    return [rows[int(i * stride)] for i in range(n)]
