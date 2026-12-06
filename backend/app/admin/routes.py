"""/api/admin: the super-admin control panel API.

Access rule (one dependency, applied to the whole router, so a route cannot forget it):
    no token / invalid token -> 401   |   any signed-in account that is not THE pinned super admin -> 404 (the panel does not exist for them)
The role is read fresh from the database on every call (never from the token or the profile cache).
"""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.api.context import AppContext
from app.auth.policy import authz
from app.auth.principal import Principal
from app.admin import monitoring as mon
from app.admin import overview as ov
from app.admin import datasets as dm
from app.admin import permissions as perm
from app.admin import platform_settings as pm
from app.admin import storage as sm
from app.admin import users as um
from app.core.errors import EDAError, InvalidRequest

log = logging.getLogger("eda.admin")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T[\d:.+Z-]+)?$")


from app.admin.users import NotFound  # (one 404 type for the whole admin area)


class Reason(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class Confirm(BaseModel):
    confirm_email: str = Field(max_length=320)


class DeleteDataset(BaseModel):
    confirm_name: str = Field(max_length=255)
    reason: str | None = Field(default=None, max_length=300)


class QuotaChange(BaseModel):
    quota_mb: StrictInt | None = Field(default=None, description="null removes the individual quota; 0 turns uploads off")
    reason: str | None = Field(default=None, max_length=300)


class DefaultQuota(BaseModel):
    quota_mb: StrictInt
    reason: str | None = Field(default=None, max_length=300)


class SettingsPatch(BaseModel):
    """Only the fields that are sent change. Strict types, no unknown fields (so nothing else in the row can be reached through here)."""
    model_config = ConfigDict(extra="forbid")
    registration_enabled: StrictBool | None = None
    google_auth_enabled: StrictBool | None = None
    maintenance_mode: StrictBool | None = None
    maintenance_message: str | None = Field(default=None, max_length=2000)
    max_upload_mb: StrictInt | None = None
    default_storage_quota_mb: StrictInt | None = None
    account_deletion_grace_days: StrictInt | None = None
    online_timeout_seconds: StrictInt | None = None
    ai_analyst_enabled: StrictBool | None = None
    report_export_enabled: StrictBool | None = None
    demo_enabled: StrictBool | None = None
    reason: str | None = Field(default=None, max_length=300)


class ClearLog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=300)


class RoleChange(BaseModel):
    role: str = Field(max_length=16)


def build_admin_router(ctx: AppContext) -> APIRouter:
    @authz("super_admin")
    def require_super_admin(authorization: str | None = Header(default=None)) -> Principal:
        principal = ctx.auth.authenticate(authorization, required=True, fresh=True)
        if not ctx.is_super_admin(principal):
            log.warning("admin area probed by a non-admin account (%s)", principal.user_id)  # id only; never tokens or emails
            raise NotFound("Not found")
        if ctx.audit is None or ctx.rest is None:  # misconfigured: refuse rather than run unaudited
            raise NotFound("Not found")
        return principal

    router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_super_admin)])
    router.authz_source = True  # (the permissions page reads this router's routes)

    def me(principal: Principal = Depends(require_super_admin)) -> Principal:  # (same check, but hands the actor to the handler)
        return principal

    @router.get("/overview")
    def overview() -> dict[str, Any]:
        return ov.overview(ctx)

    @router.get("/health")
    def health() -> dict[str, Any]:
        return ov.system_health(ctx)

    # ------------------------------------------------------------------ users
    @router.get("/users")
    def users(search: str | None = Query(None, max_length=100), role: str | None = Query(None, max_length=10), status: str | None = Query(None, max_length=20),
              sort: str = Query("created_desc", max_length=20), limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)) -> dict[str, Any]:
        return um.list_users(ctx, search=search, role=role, state=status, sort=sort, limit=limit, offset=offset)

    @router.get("/users/{user_id}")
    def user(user_id: str) -> dict[str, Any]:
        return um.get_user(ctx, um.valid_id(user_id))

    @router.post("/users/{user_id}/suspend")
    def suspend(user_id: str, body: Reason, actor: Principal = Depends(me)) -> dict[str, Any]:
        return um.suspend(ctx, actor, um.valid_id(user_id), body.reason)

    @router.post("/users/{user_id}/reactivate")
    def reactivate(user_id: str, actor: Principal = Depends(me)) -> dict[str, Any]:
        return um.reactivate(ctx, actor, um.valid_id(user_id))

    @router.post("/users/{user_id}/delete")
    def schedule_deletion(user_id: str, body: Confirm, actor: Principal = Depends(me)) -> dict[str, Any]:
        return um.schedule_deletion(ctx, actor, um.valid_id(user_id), body.confirm_email)

    @router.post("/users/{user_id}/cancel-deletion")
    def cancel_deletion(user_id: str, actor: Principal = Depends(me)) -> dict[str, Any]:
        return um.cancel_deletion(ctx, actor, um.valid_id(user_id))

    @router.post("/users/{user_id}/role")
    def change_role(user_id: str, body: RoleChange, actor: Principal = Depends(me)) -> dict[str, Any]:
        return um.change_role(ctx, actor, um.valid_id(user_id), body.role)

    # ------------------------------------------------------------------ datasets (metadata only)
    @router.get("/datasets")
    def datasets(search: str | None = Query(None, max_length=100), status: str | None = Query(None, max_length=20), owner: str | None = Query(None, max_length=36),
                 sort: str = Query("created_desc", max_length=20), limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)) -> dict[str, Any]:
        return dm.list_datasets(ctx, search=search, status=status, owner=owner, sort=sort, limit=limit, offset=offset)

    @router.get("/datasets/{dataset_id}")
    def dataset(dataset_id: str) -> dict[str, Any]:
        return dm.get_dataset(ctx, dm.valid_id(dataset_id))

    @router.delete("/datasets/{dataset_id}")
    def delete_dataset(dataset_id: str, body: DeleteDataset, actor: Principal = Depends(me)) -> dict[str, Any]:
        return dm.delete_dataset(ctx, actor, dm.valid_id(dataset_id), body.confirm_name, body.reason)

    # ------------------------------------------------------------------ platform settings
    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        return pm.view(ctx)

    @router.patch("/settings")
    def patch_settings(body: SettingsPatch, actor: Principal = Depends(me)) -> dict[str, Any]:
        patch = {k: getattr(body, k) for k in body.model_fields_set if k != "reason" and getattr(body, k) is not None}
        return pm.update(ctx, actor, patch, body.reason)

    # ------------------------------------------------------------------ storage
    @router.get("/storage/overview")
    def storage_overview() -> dict[str, Any]:
        return sm.overview(ctx)

    @router.get("/storage/users")
    def storage_users(search: str | None = Query(None, max_length=100), state: str | None = Query(None, max_length=20), usage: str | None = Query(None, max_length=20),
                      sort: str = Query("used_desc", max_length=20), limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)) -> dict[str, Any]:
        return sm.list_users(ctx, search=search, state=state, usage=usage, sort=sort, limit=limit, offset=offset)

    @router.get("/storage/users/{user_id}")
    def storage_user(user_id: str) -> dict[str, Any]:
        return sm.get_user(ctx, um.valid_id(user_id))

    @router.put("/storage/users/{user_id}/quota")
    def set_quota(user_id: str, body: QuotaChange, actor: Principal = Depends(me)) -> dict[str, Any]:
        return sm.set_user_quota(ctx, actor, um.valid_id(user_id), body.quota_mb, body.reason)

    @router.put("/storage/default-quota")
    def set_default_quota(body: DefaultQuota, actor: Principal = Depends(me)) -> dict[str, Any]:
        return sm.set_default_quota(ctx, actor, body.quota_mb, body.reason)

    # ------------------------------------------------------------------ monitoring
    @router.get("/monitoring/summary")
    def monitoring_summary(range: str = Query("24h", max_length=4)) -> dict[str, Any]:
        return mon.summary(ctx, range)

    @router.get("/monitoring/errors")
    def monitoring_errors(range: str = Query("24h", max_length=4), limit: int = Query(50, ge=1, le=200), kind: str | None = Query(None, max_length=10),
                          status: str | None = Query(None, max_length=3), route: str | None = Query(None, max_length=80),
                          actor: Principal = Depends(me)) -> dict[str, Any]:
        return mon.errors(ctx, actor, limit=limit, kind=kind, status=status, route=route, rng=range)

    @router.post("/monitoring/errors/clear")
    def monitoring_clear(body: ClearLog, actor: Principal = Depends(me)) -> dict[str, Any]:
        return mon.clear_errors(ctx, actor, body.reason)

    @router.get("/permissions")
    def permissions() -> dict[str, Any]:
        """Read-only. There is deliberately no write route for permissions anywhere."""
        return perm.view(ctx)

    @router.get("/audit")
    def audit(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100000), actor_id: str | None = None, action: str | None = Query(None, max_length=48),
              target_type: str | None = Query(None, max_length=32), target_id: str | None = Query(None, max_length=128),
              since: str | None = None, until: str | None = None) -> dict[str, Any]:
        if actor_id and not _UUID.match(actor_id):
            raise InvalidRequest("Invalid actor id")
        if action and not re.match(r"^[a-z_.]+$", action):
            raise InvalidRequest("Invalid action filter")
        for d in (since, until):
            if d and not _DATE.match(d):
                raise InvalidRequest("Dates must look like 2026-11-25 or 2026-11-25T10:00:00Z")
        return ctx.audit.list(limit=limit, offset=offset, actor_id=actor_id, action=action, target_type=target_type, target_id=target_id, since=since, until=until)

    return router
