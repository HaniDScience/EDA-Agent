"""An in-process stand-in for PostgREST + Storage (just the calls the backend makes), served through httpx.MockTransport.

It enforces the service-role key like the real thing, applies eq./in. filters, and keeps objects in memory, so tests can
inspect exactly what the backend stored and under which path.
"""
import json
import re
from urllib.parse import unquote

import httpx

from app.supabase.rest import SupabaseRest

SERVICE = "service-key"


class FakeSupabase:
    def __init__(self):
        self.tables = {"datasets": [], "dataset_shares": [], "activity_events": [], "profiles": [], "platform_settings": []}
        self.objects: dict[tuple[str, str], bytes] = {}
        self.requests: list[tuple[str, str]] = []
        self.rpc: dict[str, object] = {}      # name -> canned result, or a callable(args) -> result
        self.bans: dict[str, str] = {}
        self.fail_prefixes: list[str] = []    # any request whose path starts with one of these answers 500 (simulates an outage)
        self.storage_delete_status = 200      # set to 500 to simulate Storage failing on delete
        self.rest = SupabaseRest("https://proj.supabase.co", "anon", SERVICE, client=httpx.Client(transport=httpx.MockTransport(self.handle)))

    # -- filtering
    @staticmethod
    def _match(row, params):
        for k, v in params:
            if k in {"select", "order", "limit", "offset", "on_conflict"}:
                continue
            if v.startswith("like."):
                if not str(row.get(k) or "").startswith(v[5:].rstrip("*")):
                    return False
            elif v.startswith("gte."):
                if not str(row.get(k)) >= v[4:]:
                    return False
            elif v.startswith("lt."):
                if not str(row.get(k)) < v[3:]:
                    return False
            elif v.startswith("neq."):
                if str(row.get(k)).lower() == v[4:].lower():
                    return False
            elif v.startswith("eq."):
                if str(row.get(k)).lower() != v[3:].lower():
                    return False
            elif v.startswith("in.("):
                if str(row.get(k)) not in v[4:-1].split(","):
                    return False
            else:
                raise AssertionError(f"unsupported filter {k}={v}")
        return True

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append((req.method, req.url.path))
        if req.headers.get("authorization") != f"Bearer {SERVICE}":
            return httpx.Response(401, json={"message": "bad key"})
        path = req.url.path
        params = list(req.url.params.multi_items())
        if any(path.startswith(p) for p in self.fail_prefixes):
            return httpx.Response(500, json={"message": "simulated outage"})
        if path.startswith("/rest/v1/rpc/"):
            fn = path.rsplit("/", 1)[1]
            self.rpc_calls = getattr(self, "rpc_calls", []) + [(fn, json.loads(req.content or b"{}"))]
            if fn not in self.rpc:
                return httpx.Response(404, json={"message": "no such function"})
            out = self.rpc[fn]
            return httpx.Response(200, json=out(json.loads(req.content or b"{}")) if callable(out) else out)
        m = re.match(r"/auth/v1/admin/users/([0-9a-f-]{36})$", path)
        if m:
            uid = m.group(1)
            if req.method == "PUT":
                self.bans[uid] = json.loads(req.content)["ban_duration"]
                return httpx.Response(200, json={"id": uid})
            if req.method == "DELETE":   # like the real thing: the profile (and what hangs off it) goes with the auth user
                self.tables["profiles"] = [r for r in self.tables["profiles"] if r["id"] != uid]
                self.tables["datasets"] = [r for r in self.tables["datasets"] if r["owner_id"] != uid]
                return httpx.Response(200, json={})
        if path == "/storage/v1/bucket":
            return httpx.Response(200, json=[{"id": "datasets"}])
        if path.startswith("/rest/v1/"):
            return self._rest(req, path.removeprefix("/rest/v1/"), params)
        if path.startswith("/storage/v1/"):
            return self._storage(req, path.removeprefix("/storage/v1/"))
        return httpx.Response(404)

    def _rest(self, req, table, params):
        opts = dict(params)
        rows = self.tables[table]
        sel = [r for r in rows if self._match(r, params)]
        if req.method == "GET":
            if "order" in opts:
                col, _, d = opts["order"].partition(".")
                sel = sorted(sel, key=lambda r: (r.get(col) if isinstance(r.get(col), int) else str(r.get(col))), reverse=d == "desc")
            sel = sel[int(opts.get("offset", 0)):]
            if "limit" in opts:
                sel = sel[: int(opts["limit"])]
            cols = opts.get("select", "*").split(",")
            return httpx.Response(200, json=[r if cols == ["*"] else {c: r.get(c) for c in cols} for r in sel])
        body = json.loads(req.content) if req.content else None
        if req.method == "POST":
            items = body if isinstance(body, list) else [body]
            for it in items:
                if table == "datasets":
                    assert re.match(r"^[0-9a-f-]{36}$", it["owner_id"]), "owner_id must be a uuid"
                    it = {"created_at": "2026-01-01T00:00:00Z", "analyzed_at": None, "size_bytes": 0, **it}
                if table == "dataset_shares":
                    rows[:] = [r for r in rows if not (r["dataset_id"] == it["dataset_id"] and r["user_id"] == it["user_id"])]
                if table == "activity_events":
                    it = {"id": len(rows) + 1, "created_at": f"2026-01-01T00:00:{len(rows):02d}Z", **it}
                rows.append(it)
            return httpx.Response(201, json=items)
        if req.method == "PATCH":
            for r in sel:
                r.update(body)
            return httpx.Response(200, json=sel)
        if req.method == "DELETE":
            for r in sel:
                rows.remove(r)
            return httpx.Response(200, json=sel)
        return httpx.Response(405)

    def _storage(self, req, path):
        if path.startswith("object/list/"):
            bucket = path.removeprefix("object/list/")
            b = json.loads(req.content)
            return httpx.Response(200, json=[{"name": k[1].rsplit("/", 1)[1]} for k in self.objects if k[0] == bucket and k[1].startswith(b["prefix"] + "/")])
        m = re.match(r"object/([a-z]+)(?:/(.+))?$", path)
        bucket, key = m.group(1), unquote(m.group(2) or "")
        if req.method == "POST":
            self.objects[(bucket, key)] = req.content
            return httpx.Response(200, json={"Key": key})
        if req.method == "GET":
            return httpx.Response(200, content=self.objects[(bucket, key)]) if (bucket, key) in self.objects else httpx.Response(404, json={"error": "not_found"})
        if req.method == "DELETE":
            if self.storage_delete_status >= 400:
                return httpx.Response(self.storage_delete_status, json={"message": "storage error"})
            for p in json.loads(req.content)["prefixes"]:
                self.objects.pop((bucket, p), None)
            return httpx.Response(200, json=[])
        return httpx.Response(405)
