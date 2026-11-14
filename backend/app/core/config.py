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

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    upload_dir: str = ""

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
