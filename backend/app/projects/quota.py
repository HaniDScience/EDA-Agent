"""One place that decides how much storage a user may use. Used by uploads, the dashboard and the admin Storage page, so the
number an administrator sets is the number the backend enforces.

Accounts mode (Supabase storage):  the user's individual quota (profiles.storage_quota_bytes) if one is set, otherwise the
platform default (platform_settings.default_storage_quota_mb; 0 = no limit). If the settings row cannot be found at all the
server's STORAGE_QUOTA_MB is used. Local mode: STORAGE_QUOTA_MB (0 = no limit).
An individual quota of 0 means "no uploads". It is read from the database on every check (no cache), so a change applies to the
user's very next upload.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings

MB = 1024 * 1024
MAX_QUOTA_MB = 1024 * 1024  # 1 TiB: a sanity ceiling for anything an administrator types


@dataclass(frozen=True)
class Quota:
    bytes: int | None   # None = unlimited
    source: str         # individual | default | server | unlimited

    @property
    def unlimited(self) -> bool:
        return self.bytes is None


def default_quota(rest, settings: Settings) -> Quota:
    """The quota a user without an individual one gets."""
    if rest is not None and settings.use_supabase_storage:
        rows = rest.select("platform_settings", {"select": "default_storage_quota_mb", "id": "eq.1", "limit": "1"}, service=True)
        if rows:
            mb = int(rows[0]["default_storage_quota_mb"])
            return Quota(mb * MB, "default") if mb > 0 else Quota(None, "unlimited")
    mb = max(0, settings.storage_quota_mb)
    return Quota(mb * MB, "server") if mb > 0 else Quota(None, "unlimited")


def effective_quota(rest, settings: Settings, user_id: str) -> Quota:
    if rest is not None and settings.use_supabase_storage:
        rows = rest.select("profiles", {"select": "storage_quota_bytes", "id": f"eq.{user_id}", "limit": "1"}, service=True)
        if rows and rows[0].get("storage_quota_bytes") is not None:
            return Quota(int(rows[0]["storage_quota_bytes"]), "individual")
    return default_quota(rest, settings)


def describe(q: Quota) -> str:
    if q.bytes is None:
        return "no limit"
    return "0 MB (uploads are turned off)" if q.bytes == 0 else (f"{q.bytes / MB:.0f} MB" if q.bytes >= MB else f"{q.bytes} bytes")
