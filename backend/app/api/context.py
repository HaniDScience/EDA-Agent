"""The objects a running application is made of, created once and shared by the routes."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.auth.access import AccessGateway
from app.auth.principal import Principal
from app.auth.service import AuthService
from app.core.config import Settings
from app.core.dataset import DatasetStore
from app.core.errors import FeatureDisabled, GoogleDisabled, Maintenance
from app.core.platform import PlatformSettings
from app.core.metrics import Metrics
from app.llm.providers import MeteredProvider, OfflineProvider, get_provider
from app.projects.demo import DemoService
from app.projects.service import ProjectService


@dataclass
class AppContext:
    settings: Settings
    store: DatasetStore
    projects: ProjectService | None
    provider: Any
    auth: AuthService
    demo: DemoService | None = None
    rest: Any = None        # service-role Supabase client (None in local mode / without a service key); used by the admin module and storage
    audit: Any = None
    platform: Any = None    # PlatformSettings: the super admin's global switches
    routers: Any = None     # the API routers, set by create_app: lets Admin > Roles & permissions read the real route table
    docs_enabled: bool = False
    metrics: Any = None     # Metrics: real counters for THIS process only (Admin > Monitoring)
    started_at: float = field(default_factory=time.time)
    gateway: AccessGateway = field(init=False)

    def __post_init__(self) -> None:
        self.gateway = AccessGateway(self)
        if self.platform is None:
            self.platform = PlatformSettings(self.settings, self.rest)
        if self.metrics is None:
            self.metrics = Metrics(error_capacity=max(10, self.settings.error_log_size))

    @classmethod
    def create(cls, settings: Settings, auth: AuthService | None = None, rest: Any = None) -> "AppContext":
        settings.validate_for_startup()
        if rest is None and settings.auth_mode == "supabase" and settings.supabase_url and settings.supabase_service_role_key:
            from app.supabase.rest import SupabaseRest
            rest = SupabaseRest(settings.supabase_url, settings.supabase_anon_key, settings.supabase_service_role_key)
        store = DatasetStore(settings.max_datasets_in_memory, settings.dataset_ttl_minutes, settings.max_datasets_per_owner)
        projects = ProjectService.create(settings, store, rest) if settings.persist_projects else None
        ctx = cls(settings=settings, store=store, projects=projects, provider=get_provider(settings), auth=auth or AuthService.from_settings(settings), rest=rest)
        if projects is not None:
            projects.metrics = ctx.metrics
        if rest is not None:
            from app.admin.audit import AuditLog
            ctx.audit = AuditLog(rest)
        # In supabase mode the demo is one shared, read-only, never-persisted dataset. In local mode "demo" just makes a normal project.
        ctx.demo = DemoService(settings, store) if settings.auth_mode == "supabase" else None
        return ctx

    # ------------------------------------------------------------------ global switches
    def admit(self, p: Principal) -> Principal:
        """Applied to every user-facing request after authentication: maintenance mode and the Google switch. The pinned super admin
        is never locked out by either (otherwise one wrong click could lock everybody, including the person who can undo it)."""
        if not p.anonymous:
            self.metrics.seen_user(p.user_id)
        if self.settings.auth_mode != "supabase":
            return p
        s = self.platform.get()
        exempt = self.is_super_admin(p)
        if s["maintenance_mode"] and not exempt:
            raise Maintenance(str(s["maintenance_message"]), "", "Please try again later.")
        if not s["google_auth_enabled"] and p.via_oauth and not exempt:
            raise GoogleDisabled("Google sign-in is currently disabled", "", "Sign in with your email and password, or contact the administrator.")
        return p

    def feature(self, key: str, label: str) -> None:
        """Raise unless the global feature switch is on (key: ai_analyst_enabled | report_export_enabled | demo_enabled)."""
        if not self.platform.get().get(key, True):
            raise FeatureDisabled(f"{label} is turned off", "An administrator has disabled it for the whole platform.", "Try again later or contact the administrator.")

    def active_provider(self):
        """The LLM provider to use right now: the configured one, or the deterministic offline one while the AI Analyst is switched off
        (so reports and page explanations keep working, without calling an external AI)."""
        return MeteredProvider(self.provider, self.metrics) if self.platform.get()["ai_analyst_enabled"] else OfflineProvider()

    def is_super_admin(self, p: Principal) -> bool:
        """The ONLY test for admin-panel access. All four must hold: accounts mode, not anonymous, role=admin in the database, and
        the account's email is the one pinned in SUPER_ADMIN_EMAIL. (Local mode has no accounts, so the panel does not exist there.)"""
        s = self.settings
        return bool(s.auth_mode == "supabase" and s.super_admin and not p.anonymous and p.is_admin and p.email.strip().lower() == s.super_admin)
