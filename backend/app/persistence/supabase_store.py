"""Supabase implementations of the project repository and the artifact store (Postgres tables + private Storage buckets).

Same method surface as ProjectRepository / ArtifactStore, so ProjectService does not care which one it has.

Identity: this process uses the service-role key here, because analysis workers and hydration run outside any request.
Authorization is therefore NOT delegated to Row Level Security on this path: every request first passes AccessGateway
(role resolved from `role_for`), and every list is explicitly filtered by owner/user. RLS (migrations 0002/0004) is the
second layer for anything that reaches PostgREST/Storage directly with a user's token.
"""
from __future__ import annotations

import re
from typing import Any, Callable

import httpx
import pandas as pd

from app.persistence.artifacts import decode_bundle, decode_dataset, encode_bundle, encode_dataset
from app.persistence.projects import ProjectRecord, utcnow
from app.supabase.rest import SupabaseError, SupabaseRest

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_FILE_TYPES = {"csv", "tsv", "txt", "xlsx", "json", "parquet"}
_COLS = "id,owner_id,name,status,rows,columns,created_at,analyzed_at,analysis_version,sample_size,load_report,error,size_bytes"


def _pid(project_id: str) -> str:
    if not _ID.match(project_id or ""):
        raise ValueError("invalid project id")
    return project_id


def _uid(user_id: str) -> str:
    if not _UUID.match(user_id or ""):
        raise ValueError("invalid user id")
    return user_id.lower()


def _record(r: dict[str, Any]) -> ProjectRecord:
    return ProjectRecord(id=r["id"], name=r["name"], status=r["status"], rows=r["rows"], columns=r["columns"], created_at=r["created_at"],
                         analysis_version=r["analysis_version"], analyzed_at=r.get("analyzed_at"), sample_size=r.get("sample_size"),
                         load_report=r.get("load_report") or {}, error=r.get("error"), owner_id=r["owner_id"], size_bytes=int(r.get("size_bytes") or 0))


class SupabaseProjectRepository:
    def __init__(self, rest: SupabaseRest):
        self.rest = rest

    def _sel(self, params: dict[str, str]) -> list[dict[str, Any]]:
        return self.rest.select("datasets", {"select": _COLS, **params}, service=True)

    def create(self, rec: ProjectRecord) -> None:
        ext = rec.name.rsplit(".", 1)[-1].lower() if "." in rec.name else "csv"
        self.rest.insert("datasets", {"id": _pid(rec.id), "owner_id": _uid(rec.owner_id), "name": rec.name[:255] or "dataset", "file_type": ext if ext in _FILE_TYPES else "csv",
                                      "size_bytes": rec.size_bytes, "rows": rec.rows, "columns": rec.columns, "status": rec.status, "analysis_version": rec.analysis_version,
                                      "sample_size": rec.sample_size, "load_report": rec.load_report, "error": rec.error}, service=True)

    def get(self, project_id: str) -> ProjectRecord | None:
        try:
            rows = self._sel({"id": f"eq.{_pid(project_id)}", "limit": "1"})
        except ValueError:
            return None
        return _record(rows[0]) if rows else None

    def list(self, owner_id: str) -> list[ProjectRecord]:
        return [_record(r) for r in self._sel({"owner_id": f"eq.{_uid(owner_id)}", "order": "created_at.desc"})]

    def list_shared_with(self, user_id: str) -> list[tuple[ProjectRecord, str]]:
        shares = self.rest.select("dataset_shares", {"select": "dataset_id,role", "user_id": f"eq.{_uid(user_id)}"}, service=True)
        if not shares:
            return []
        ids = ",".join(_pid(s["dataset_id"]) for s in shares)
        roles = {s["dataset_id"]: s["role"] for s in shares}
        rows = self._sel({"id": f"in.({ids})", "order": "created_at.desc"})
        return [(_record(r), roles[r["id"]]) for r in rows]

    def role_for(self, user_id: str, project_id: str) -> tuple[str, str] | None:
        try:
            uid, pid = _uid(user_id), _pid(project_id)
        except ValueError:
            return None
        rows = self.rest.select("datasets", {"select": "owner_id", "id": f"eq.{pid}", "limit": "1"}, service=True)
        if not rows:
            return None
        owner = str(rows[0]["owner_id"]).lower()
        if owner == uid:
            return "owner", owner
        s = self.rest.select("dataset_shares", {"select": "role", "dataset_id": f"eq.{pid}", "user_id": f"eq.{uid}", "limit": "1"}, service=True)
        return (s[0]["role"], owner) if s else None

    def add_share(self, project_id: str, user_id: str, role: str, granted_by: str | None = None) -> None:
        self.rest.request("POST", "/rest/v1/dataset_shares", service=True, params={"on_conflict": "dataset_id,user_id"},
                          json={"dataset_id": _pid(project_id), "user_id": _uid(user_id), "role": role, "granted_by": _uid(granted_by) if granted_by else None},
                          prefer="resolution=merge-duplicates,return=minimal")

    def remove_share(self, project_id: str, user_id: str) -> bool:
        r = self.rest.request("DELETE", "/rest/v1/dataset_shares", service=True, params={"dataset_id": f"eq.{_pid(project_id)}", "user_id": f"eq.{_uid(user_id)}"},
                              prefer="return=representation")
        return bool(r)

    def usage(self, owner_id: str) -> tuple[int, int]:
        rows = self.rest.select("datasets", {"select": "size_bytes", "owner_id": f"eq.{_uid(owner_id)}"}, service=True)
        return len(rows), sum(int(r.get("size_bytes") or 0) for r in rows)

    def count_ready(self, owner_id: str) -> int:
        return len(self.rest.select("datasets", {"select": "id", "owner_id": f"eq.{_uid(owner_id)}", "status": "eq.ready"}, service=True))

    def ids(self) -> set[str]:
        return {r["id"] for r in self.rest.select("datasets", {"select": "id"}, service=True)}

    def _patch(self, project_id: str, values: dict[str, Any]) -> None:
        self.rest.update("datasets", {"id": f"eq.{_pid(project_id)}"}, values, service=True)

    def set_analyzing(self, project_id: str) -> None:
        self._patch(project_id, {"status": "analyzing", "error": None})

    def mark_ready(self, project_id: str, analysis_version: int, sample_size: int | None) -> None:
        self._patch(project_id, {"status": "ready", "analyzed_at": utcnow(), "analysis_version": analysis_version, "sample_size": sample_size, "error": None})

    def mark_failed(self, project_id: str, error: dict[str, Any]) -> None:
        self._patch(project_id, {"status": "failed", "error": error})

    def mark_interrupted(self) -> int:
        """Single-instance assumption (documented): at start-up nothing else is analysing, so 'analyzing' rows were cut off."""
        return len(self.rest.update("datasets", {"status": "eq.analyzing"}, {"status": "interrupted"}, service=True))

    def delete(self, project_id: str) -> bool:
        r = self.rest.request("DELETE", "/rest/v1/datasets", service=True, params={"id": f"eq.{_pid(project_id)}"}, prefer="return=representation")
        return bool(r)


class SupabaseArtifactStore:
    """Files live at <owner_id>/<dataset_id>/<file> in private buckets; the owner is looked up from the dataset row, never from the caller."""

    def __init__(self, rest: SupabaseRest, owner_of: Callable[[str], str | None]):
        self.rest, self.owner_of = rest, owner_of

    def project_dir(self, project_id: str) -> str:  # (kept for the "plain id only" check in ProjectService.hydrate)
        return _pid(project_id)

    def _path(self, project_id: str, filename: str) -> str:
        owner = self.owner_of(_pid(project_id))
        if not owner:
            raise FileNotFoundError(project_id)
        return f"{_uid(owner)}/{project_id}/{filename}"

    def _object(self, method: str, bucket: str, path: str, **kw: Any) -> httpx.Response:
        h = self.rest._headers(None, True)
        h.update(kw.pop("headers", {}))
        try:
            return self.rest._http.request(method, f"{self.rest.url}/storage/v1/{path.replace('{b}', bucket)}", headers=h, **kw)
        except httpx.HTTPError as exc:
            raise SupabaseError("The file service is unreachable", type(exc).__name__, "Try again in a moment.", status=503) from exc

    def _put(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        r = self._object("POST", bucket, f"object/{{b}}/{path}", content=data, headers={"Content-Type": content_type, "x-upsert": "true"})
        if r.status_code >= 400:
            raise SupabaseError("A file could not be saved", f"HTTP {r.status_code}", "Try again; if it keeps failing, check the Storage buckets exist (migration 0004).", status=502)

    def _get(self, bucket: str, path: str) -> bytes:
        r = self._object("GET", bucket, f"object/{{b}}/{path}")
        if r.status_code == 404 or (r.status_code == 400 and b"not_found" in r.content.lower()):
            raise FileNotFoundError(path)
        if r.status_code >= 400:
            raise SupabaseError("A file could not be read", f"HTTP {r.status_code}", status=502)
        return r.content

    def exists(self, project_id: str) -> bool:
        try:
            path = self._path(project_id, "dataset.csv.gz")
        except (FileNotFoundError, ValueError):
            return False
        folder, _, name = path.rpartition("/")
        r = self._object("POST", "datasets", "object/list/{b}", json={"prefix": folder, "search": name, "limit": 5})
        return r.status_code < 400 and any(o.get("name") == name for o in (r.json() or []))

    def save_dataset(self, project_id: str, raw: pd.DataFrame) -> int:
        schema, csv_gz = encode_dataset(raw)
        self._put("datasets", self._path(project_id, "dataset.schema.json"), schema, "application/json")
        self._put("datasets", self._path(project_id, "dataset.csv.gz"), csv_gz, "application/gzip")
        return len(csv_gz)

    def load_dataset(self, project_id: str) -> pd.DataFrame:
        return decode_dataset(self._get("datasets", self._path(project_id, "dataset.schema.json")), self._get("datasets", self._path(project_id, "dataset.csv.gz")))

    def save_bundle(self, project_id: str, bundle: dict[str, Any]) -> None:
        self._put("analysis", self._path(project_id, "analysis.json.gz"), encode_bundle(bundle), "application/gzip")

    def load_bundle(self, project_id: str) -> dict[str, Any]:
        return decode_bundle(self._get("analysis", self._path(project_id, "analysis.json.gz")))

    def delete(self, project_id: str) -> None:
        """Remove the dataset's files. A failure RAISES (it is not swallowed): the caller then keeps the database row, so the dataset
        stays visible and counted, and the delete can be retried, instead of leaving uncounted orphan files behind."""
        owner = self.owner_of(project_id)
        if not owner:
            return
        base = f"{_uid(owner)}/{project_id}"
        for bucket, files in (("datasets", ["dataset.schema.json", "dataset.csv.gz"]), ("analysis", ["analysis.json.gz"])):
            r = self._object("DELETE", bucket, "object/{b}", json={"prefixes": [f"{base}/{f}" for f in files]})
            if r.status_code >= 400 and r.status_code != 404:
                raise SupabaseError("The dataset's files could not be deleted", f"HTTP {r.status_code}", "Nothing else was removed. Try again.", status=502)

    def directories(self) -> list[str]:
        return []  # orphan sweeping across all owners is a maintenance job (Phase 8), not a start-up step
