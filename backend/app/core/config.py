"""Central configuration, loaded from environment / .env."""
from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: str = "auto"  # auto | anthropic | openai | offline
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    max_upload_mb: int = 200
    max_rows: int = 2_000_000
    max_columns: int = 500
    sample_size: int = 100_000
    anomaly_sample_size: int = 20_000
    max_datasets_in_memory: int = 6
    dataset_ttl_minutes: int = 360

    # Local project history (SQLite metadata + dataset/analysis artifacts on disk). No cloud services involved.
    data_dir: str = ""
    persist_projects: bool = True

    # --- accounts -----------------------------------------------------------------------------------------------
    # local    = single-user development: no login, every request acts as one local user (SQLite + files). Refused in production.
    # supabase = real accounts: every request needs a Supabase Auth JWT, verified here.
    app_env: str = "development"  # development | production
    auth_mode: str = "local"      # local | supabase
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""   # server-side only. Never sent to the browser, never logged.
    supabase_jwt_secret: str = ""         # only for legacy projects that still sign with HS256; leave empty with JWKS (ES256/RS256)
    supabase_jwt_audience: str = "authenticated"
    auth_profile_cache_seconds: int = 30  # how long a profile (role/status) is trusted; admin actions invalidate it at once
    max_datasets_per_owner: int = 3       # in-memory datasets one user may hold, so nobody can flush everybody else's
    project_storage: str = "auto"         # auto | local | supabase. auto = supabase when AUTH_MODE=supabase and a service-role key is set
    storage_quota_mb: int = 500           # per user, counted on uploaded file size; 0 = unlimited
    provider_storage_capacity_mb: int = 0  # what YOU know your Supabase plan allows (the API does not report it); 0 = not declared. Shown as "declared", never as measured.
    metrics_sample_seconds: int = 15      # how often a background thread reads this process's CPU/memory (0 = no thread; samples are then only taken when the page is opened)
    metrics_probe_seconds: int = 60       # how often it pings the database and storage so latency history exists (0 = only when the page asks)
    error_log_size: int = 200             # how many recent server errors the instance remembers (memory only)
    settings_cache_seconds: int = 5       # how long a process remembers platform_settings (changes also clear it at once in the process that made them)
    super_admin_email: str = ""           # the ONE account allowed into /api/admin (it must also hold role=admin). Empty = admin panel disabled.
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    upload_dir: str = ""

    def validate_for_startup(self) -> None:
        """Fail closed: a misconfigured deployment must not come up without authentication."""
        if self.auth_mode not in {"local", "supabase"}:
            raise RuntimeError(f"AUTH_MODE must be 'local' or 'supabase', got {self.auth_mode!r}")
        if self.app_env == "production" and self.auth_mode != "supabase":
            raise RuntimeError("Refusing to start: APP_ENV=production requires AUTH_MODE=supabase (local mode has no login).")
        if self.project_storage not in {"auto", "local", "supabase"}:
            raise RuntimeError(f"PROJECT_STORAGE must be auto, local or supabase, got {self.project_storage!r}")
        if self.project_storage == "supabase" and not (self.auth_mode == "supabase" and self.supabase_url and self.supabase_service_role_key):
            raise RuntimeError("PROJECT_STORAGE=supabase needs AUTH_MODE=supabase, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        if self.app_env == "production" and not self.use_supabase_storage and self.persist_projects:
            raise RuntimeError("Refusing to start: in production projects must live in Supabase (the host's disk is ephemeral). Set SUPABASE_SERVICE_ROLE_KEY.")
        if self.auth_mode == "supabase":
            missing = [n for n, v in (("SUPABASE_URL", self.supabase_url), ("SUPABASE_ANON_KEY", self.supabase_anon_key)) if not v]
            if missing:
                raise RuntimeError("AUTH_MODE=supabase needs " + ", ".join(missing))
            if self.app_env == "production" and not self.cors_list:
                raise RuntimeError("Set CORS_ORIGINS to the frontend's origin in production.")
            if self.app_env == "production" and any(o in {"*", ""} or "localhost" in o for o in self.cors_list):
                raise RuntimeError("CORS_ORIGINS must list only the deployed frontend origin(s) in production.")

    @property
    def use_supabase_storage(self) -> bool:
        if self.project_storage == "local":
            return False
        return self.auth_mode == "supabase" and bool(self.supabase_url and self.supabase_service_role_key)

    @property
    def super_admin(self) -> str:
        return self.super_admin_email.strip().lower()

    @property
    def quota_bytes(self) -> int:
        return max(0, self.storage_quota_mb) * 1024 * 1024

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir) if self.data_dir else Path(__file__).resolve().parents[2] / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir) if self.upload_dir else Path(tempfile.gettempdir()) / "eda_uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
