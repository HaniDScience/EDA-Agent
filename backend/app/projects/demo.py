"""The public demo dataset: one shared, read-only, in-memory dataset that belongs to nobody.

It is never written to a user's project list, never persisted, never evicted, and its owner id is not a valid account id,
so no user (and no share) can ever be linked to it. Anonymous visitors get 'viewer' access to this one dataset and to
nothing else.
"""
from __future__ import annotations

import threading

from app.api.services import start_initial_analysis
from app.auth.principal import DEMO_OWNER_ID
from app.core.config import Settings
from app.core.dataset import Dataset, DatasetStore
from app.ingestion.coercion import build_analysis_view
from app.ingestion.loader import LoadReport
from app.profiling.schema import understand_schema
from app.sample import make_demo

DEMO_ID = "demo"
DEMO_NAME = "demo_customers.csv"


class DemoService:
    def __init__(self, settings: Settings, store: DatasetStore):
        self.settings, self.store = settings, store
        self._lock = threading.Lock()

    def ensure(self) -> Dataset:
        ds = self.store.peek(DEMO_ID)
        if ds is not None:
            return ds
        with self._lock:
            ds = self.store.peek(DEMO_ID)
            if ds is not None:
                return ds
            raw = make_demo()
            view, coercions = build_analysis_view(raw)
            schema = understand_schema(view, coercions)
            rep = LoadReport(filename=DEMO_NAME, size_bytes=int(raw.memory_usage(deep=True).sum()), encoding="utf-8", delimiter=",", has_header=True)
            rep.max_rows = self.settings.max_rows
            ds = Dataset(id=DEMO_ID, name=DEMO_NAME, raw=raw, df=view, schema=schema, coercions=coercions, load_report=rep.to_dict(),
                         owner_id=DEMO_OWNER_ID, pinned=True)
            self.store.put(ds)
            start_initial_analysis(ds, self.settings)  # no persistence hooks: nothing about the demo is ever saved
            return ds
