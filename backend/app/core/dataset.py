"""In-memory dataset registry with TTL + LRU eviction and per-dataset analysis caches."""
from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd

from app.core.errors import DatasetNotFound
from app.profiling.schema import Schema

PIPELINE_STEPS = [
    ("upload", "Uploading dataset"),
    ("profile", "Profiling columns"),
    ("quality", "Checking data quality"),
    ("stats", "Computing statistics"),
    ("relationships", "Detecting relationships"),
    ("outliers", "Detecting outliers"),
    ("insights", "Generating insights"),
    ("dashboard", "Preparing dashboard"),
]


@dataclass
class JobState:
    status: str = "pending"  # pending | running | done | error
    steps: list[dict[str, Any]] = field(default_factory=lambda: [{"key": k, "label": l, "status": "pending"} for k, l in PIPELINE_STEPS])
    error: dict[str, Any] | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None

    def start_step(self, key: str) -> None:
        for s in self.steps:
            if s["key"] == key:
                s["status"] = "running"
                s["t0"] = time.time()

    def finish_step(self, key: str, note: str | None = None) -> None:
        for s in self.steps:
            if s["key"] == key:
                s["status"] = "done"
                s["seconds"] = round(time.time() - s.get("t0", time.time()), 2)
                if note:
                    s["note"] = note

    def to_dict(self) -> dict[str, Any]:
        done = sum(1 for s in self.steps if s["status"] == "done")
        return {"status": self.status, "progress": done / len(self.steps), "steps": [
            {k: v for k, v in s.items() if k != "t0"} for s in self.steps], "error": self.error,
            "elapsed": round((self.finished or time.time()) - self.started, 2)}


@dataclass
class Dataset:
    id: str
    name: str
    raw: pd.DataFrame
    df: pd.DataFrame
    schema: Schema
    coercions: dict[str, dict[str, Any]]
    load_report: dict[str, Any]
    created: float = field(default_factory=time.time)
    last_access: float = field(default_factory=time.time)
    job: JobState = field(default_factory=JobState)
    cache: dict[str, Any] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)

    def touch(self) -> None:
        self.last_access = time.time()

    def cached(self, key: str, fn):
        """Thread-safe memoisation scoped to this dataset (cleared when the dataset is evicted)."""
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        value = fn()
        with self.lock:
            if len(self.cache) > 400:
                for k in list(self.cache)[:100]:
                    del self.cache[k]
            self.cache[key] = value
        return value


class DatasetStore:
    def __init__(self, max_datasets: int, ttl_minutes: int):
        self._items: OrderedDict[str, Dataset] = OrderedDict()
        self._lock = threading.Lock()
        self.max_datasets = max_datasets
        self.ttl = ttl_minutes * 60
        # Optional loader for datasets that are not in memory (evicted, expired, or the server restarted).
        # It returns a ready Dataset or None. Injected by the app so this module stays free of persistence concerns.
        self.hydrator: Callable[[str], Dataset | None] | None = None
        self._hydrating: dict[str, threading.Lock] = {}

    def add(self, name: str, raw: pd.DataFrame, df: pd.DataFrame, schema: Schema,
            coercions: dict[str, dict[str, Any]], load_report: dict[str, Any]) -> Dataset:
        ds = Dataset(id=uuid.uuid4().hex[:12], name=name, raw=raw, df=df, schema=schema, coercions=coercions, load_report=load_report)
        self.put(ds)
        return ds

    def put(self, ds: Dataset) -> None:
        with self._lock:
            self._evict()
            self._items[ds.id] = ds

    def get(self, ds_id: str) -> Dataset:
        with self._lock:
            ds = self._items.get(ds_id)
            if ds is not None:
                self._items.move_to_end(ds_id)
        if ds is None and self.hydrator is not None:
            ds = self._hydrate(ds_id)
        if ds is None:
            raise DatasetNotFound(
                "Dataset not found", "It may have been deleted, or the server was restarted before it was saved.", "Upload the file again.")
        ds.touch()
        return ds

    def _hydrate(self, ds_id: str) -> Dataset | None:
        """Load a saved dataset exactly once even when several requests ask for it at the same time."""
        with self._lock:
            gate = self._hydrating.setdefault(ds_id, threading.Lock())
        try:
            with gate:
                with self._lock:
                    ds = self._items.get(ds_id)
                if ds is None:
                    ds = self.hydrator(ds_id) if self.hydrator else None
                    if ds is not None:
                        self.put(ds)
                return ds
        finally:
            with self._lock:
                self._hydrating.pop(ds_id, None)

    def delete(self, ds_id: str) -> None:
        with self._lock:
            self._items.pop(ds_id, None)

    def _evict(self) -> None:
        now = time.time()
        for k in [k for k, v in self._items.items() if now - v.last_access > self.ttl]:
            del self._items[k]
        while len(self._items) >= self.max_datasets:
            self._items.popitem(last=False)
