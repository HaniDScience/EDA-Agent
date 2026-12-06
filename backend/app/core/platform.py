"""Global platform settings (the single `platform_settings` row), read by the backend on the requests they govern.

Changes made by the super admin take effect without a restart: the row is cached in each process for a few seconds
(SETTINGS_CACHE_SECONDS, default 5) and the cache of the process that handled the change is cleared at once. With several backend
instances another instance may take up to that many seconds to notice. If the database cannot be read the last good values keep
being used (and, with none, the defaults below), so a database blip never locks people out or changes behaviour.
Without Supabase accounts (local mode) there is no settings row: the defaults come from the server's own environment.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.core.config import Settings

log = logging.getLogger("eda.platform")

DEFAULT_MAINTENANCE_MESSAGE = "EDA Analyst is undergoing maintenance. Please try again shortly."
COLUMNS = ("registration_enabled", "google_auth_enabled", "max_upload_mb", "default_storage_quota_mb", "online_timeout_seconds", "maintenance_mode",
           "maintenance_message", "account_deletion_grace_days", "ai_analyst_enabled", "report_export_enabled", "demo_enabled")


def defaults(settings: Settings) -> dict[str, Any]:
    return {"registration_enabled": True, "google_auth_enabled": True, "max_upload_mb": settings.max_upload_mb, "default_storage_quota_mb": settings.storage_quota_mb,
            "online_timeout_seconds": 300, "maintenance_mode": False, "maintenance_message": DEFAULT_MAINTENANCE_MESSAGE, "account_deletion_grace_days": 30,
            "ai_analyst_enabled": True, "report_export_enabled": True, "demo_enabled": True}


class PlatformSettings:
    def __init__(self, settings: Settings, rest: Any = None):
        self.settings, self.rest = settings, rest
        self.ttl = float(settings.settings_cache_seconds)
        self._lock = threading.Lock()
        self._value: dict[str, Any] | None = None
        self._at = 0.0

    @property
    def stored(self) -> bool:
        return self.rest is not None and self.settings.use_supabase_storage

    def invalidate(self) -> None:
        with self._lock:
            self._at = 0.0

    def row(self) -> dict[str, Any] | None:
        """The raw row (fresh, never cached): used by the admin page so it always shows what is really stored."""
        if not self.stored:
            return None
        rows = self.rest.select("platform_settings", {"select": ",".join((*COLUMNS, "updated_by", "updated_at")), "id": "eq.1", "limit": "1"}, service=True)
        return rows[0] if rows else None

    def get(self) -> dict[str, Any]:
        with self._lock:
            if self._value is not None and time.monotonic() - self._at < self.ttl:
                return self._value
        value = defaults(self.settings)
        if self.stored:
            try:
                row = self.row()
                if row:
                    value.update({k: row[k] for k in COLUMNS if row.get(k) is not None})
            except Exception as exc:  # keep serving the last good values
                log.warning("could not read platform settings (%s); using the last known values", type(exc).__name__)
                with self._lock:
                    if self._value is not None:
                        self._at = time.monotonic()
                        return self._value
        # the server's MAX_UPLOAD_MB is a hard ceiling that no setting can exceed (memory protection)
        value["max_upload_mb"] = max(1, min(int(value["max_upload_mb"]), self.settings.max_upload_mb))
        with self._lock:
            self._value, self._at = value, time.monotonic()
        return value
