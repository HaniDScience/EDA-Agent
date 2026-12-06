"""A deliberately small PostgREST / Auth-admin client (httpx only).

Two identities, kept apart on purpose:
  * as_user(jwt): requests carry the caller's own token, so Postgres Row Level Security applies to them.
  * service():    uses the service-role key, which bypasses RLS. Only the admin module and background workers use it.
The service-role key lives only in this process's environment; it is never returned by any endpoint.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.core.errors import EDAError


class SupabaseError(EDAError):
    status = 502
    code = "supabase_error"


class SupabaseRest:
    def __init__(self, url: str, anon_key: str, service_key: str = "", client: httpx.Client | None = None, timeout: float = 10.0):
        self.url = url.rstrip("/")
        self._anon, self._service = anon_key, service_key
        self._http = client or httpx.Client(timeout=timeout)

    @property
    def has_service_role(self) -> bool:
        return bool(self._service)

    def _headers(self, jwt: str | None, service: bool) -> dict[str, str]:
        if service:
            if not self._service:
                raise SupabaseError("Server configuration is incomplete", "SUPABASE_SERVICE_ROLE_KEY is not set.", "Set it in the backend environment.")
            return {"apikey": self._service, "Authorization": f"Bearer {self._service}"}
        return {"apikey": self._anon, "Authorization": f"Bearer {jwt or self._anon}"}

    def request(self, method: str, path: str, *, jwt: str | None = None, service: bool = False, params: Any = None,
                json: Any = None, prefer: str | None = None) -> Any:
        headers = self._headers(jwt, service)
        if prefer:
            headers["Prefer"] = prefer
        try:
            r = self._http.request(method, f"{self.url}{path}", headers=headers, params=params, json=json)
        except httpx.HTTPError as exc:
            raise SupabaseError("The data service is unreachable", type(exc).__name__, "Try again in a moment.", status=503) from exc
        if r.status_code >= 400:
            detail = ""
            try:
                body = r.json()
                detail = str(body.get("message") or body.get("msg") or "")[:200]
            except Exception:
                pass
            raise SupabaseError("The data service rejected the request", f"HTTP {r.status_code} {detail}".strip(), status=502 if r.status_code >= 500 else r.status_code)
        if not r.content:
            return None
        return r.json()

    # convenience wrappers ------------------------------------------------------------------------------------
    def select(self, table: str, params: dict[str, Any], *, jwt: str | None = None, service: bool = False) -> list[dict[str, Any]]:
        return self.request("GET", f"/rest/v1/{table}", jwt=jwt, service=service, params=params) or []

    def update(self, table: str, match: dict[str, str], values: dict[str, Any], *, jwt: str | None = None, service: bool = False) -> list[dict[str, Any]]:
        return self.request("PATCH", f"/rest/v1/{table}", jwt=jwt, service=service, params=match, json=values, prefer="return=representation") or []

    def insert(self, table: str, values: Any, *, jwt: str | None = None, service: bool = False) -> list[dict[str, Any]]:
        return self.request("POST", f"/rest/v1/{table}", jwt=jwt, service=service, json=values, prefer="return=representation") or []

    def rpc(self, fn: str, args: dict[str, Any], *, jwt: str | None = None, service: bool = False) -> Any:
        return self.request("POST", f"/rest/v1/rpc/{fn}", jwt=jwt, service=service, json=args)
