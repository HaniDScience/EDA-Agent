"""Dataset management for the super admin: a platform-wide directory and authorised deletion.

The admin sees METADATA only (name, owner, size, rows, columns, status, share counts). There is deliberately no code path here that
reads a dataset's stored files, its analysis bundle or its load report. Deleting goes through the same ProjectService.delete the
owner's own delete uses, so files, the in-memory copy and the row are all handled by one tested routine.
"""
from __future__ import annotations

import re
from typing import Any

from app.admin.users import Conflict, NotFound
from app.api.context import AppContext
from app.auth.principal import Principal
from app.core.errors import InvalidRequest

SORTS = {"created_desc", "created_asc", "name_asc", "owner_asc", "size_desc", "rows_desc"}
STATUSES = {"analyzing", "ready", "failed", "interrupted"}
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _require_supabase_storage(ctx: AppContext) -> None:
    if not ctx.settings.use_supabase_storage or ctx.projects is None:
        raise Conflict("Dataset management needs Supabase storage", "Projects are stored on this server's disk (PROJECT_STORAGE=local), not in the platform database.")


def valid_id(dataset_id: str) -> str:
    if not _ID.match(dataset_id or ""):
        raise NotFound("Dataset not found")
    return dataset_id


def list_datasets(ctx: AppContext, *, search: str | None, status: str | None, owner: str | None, sort: str, limit: int, offset: int) -> dict[str, Any]:
    _require_supabase_storage(ctx)
    if status not in (None, *STATUSES):
        raise InvalidRequest("Unknown status")
    if sort not in SORTS:
        raise InvalidRequest("Unknown sort order")
    if owner is not None and not _UUID.match(owner):
        raise InvalidRequest("Owner must be a user id")
    res = ctx.rest.rpc("admin_datasets", {"p_search": (search or "").strip()[:100] or None, "p_status": status, "p_owner": owner, "p_sort": sort,
                                          "p_limit": limit, "p_offset": offset, "p_id": None}, service=True)
    return {"total": res["total"], "total_bytes": res["total_bytes"], "items": res["items"], "limit": limit, "offset": offset}


def get_dataset(ctx: AppContext, dataset_id: str) -> dict[str, Any]:
    _require_supabase_storage(ctx)
    res = ctx.rest.rpc("admin_datasets", {"p_search": None, "p_status": None, "p_owner": None, "p_sort": "created_desc", "p_limit": 1, "p_offset": 0, "p_id": dataset_id}, service=True)
    if not res["items"]:
        raise NotFound("Dataset not found")
    return res["items"][0]


def delete_dataset(ctx: AppContext, actor: Principal, dataset_id: str, confirm_name: str, reason: str | None) -> dict[str, Any]:
    d = get_dataset(ctx, dataset_id)
    if (confirm_name or "").strip().lower() != str(d["name"]).strip().lower():
        raise InvalidRequest("Confirmation does not match", "Type the dataset's exact file name to confirm the deletion.")
    reason = (reason or "").strip()[:300] or None
    ctx.audit.record(actor, "datasets.delete", target_type="dataset", target_id=dataset_id, reason=reason,
                     before={"name": d["name"], "owner_id": d["owner"]["id"], "size_bytes": d["size_bytes"], "rows": d["rows"], "columns": d["columns"], "status": d["status"]})
    if not ctx.projects.delete(dataset_id, log_event=False):
        raise NotFound("Dataset not found", "It was deleted by someone else just now.")
    ctx.projects.log(d["owner"]["id"], "dataset.removed_by_admin", dataset_id)   # the owner sees in their own activity that it was removed
    return {"deleted": True, "id": dataset_id, "freed_bytes": d["size_bytes"], "owner_id": d["owner"]["id"]}
