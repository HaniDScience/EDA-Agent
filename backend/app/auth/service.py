"""AuthService: turns a request's Authorization header into a trusted Principal.

Local mode (development): everybody is the one local user. Supabase mode: the bearer token is verified (signature, expiry,
issuer, audience), then the caller's profile is loaded and checked. Role and status come from the profiles table only, so a
suspended user is refused even while their token is still valid, and nothing in the token or in user_metadata can make
someone an administrator.
"""
from __future__ import annotations

import threading
from dataclasses import replace
import time
from typing import Protocol

from app.auth.jwt import JwtVerifier
from app.auth.principal import ANONYMOUS, LOCAL_USER_ID, Principal
from app.core.config import Settings
from app.core.errors import AccountSuspended, Forbidden, Unauthenticated
from app.supabase.rest import SupabaseRest


class ProfileSource(Protocol):
    def fetch(self, user_id: str, jwt: str) -> dict | None: ...


class SupabaseProfiles:
    """Reads the caller's own profile with THEIR token (so RLS applies: a user can only ever read their own row)."""

    def __init__(self, rest: SupabaseRest):
        self.rest = rest

    def fetch(self, user_id: str, jwt: str) -> dict | None:
        rows = self.rest.select("profiles", {"select": "id,email,full_name,role,status", "id": f"eq.{user_id}", "limit": "1"}, jwt=jwt)
        return rows[0] if rows else None


class AuthService:
    def __init__(self, settings: Settings, verifier: JwtVerifier | None = None, profiles: ProfileSource | None = None):
        self.settings = settings
        self.mode = settings.auth_mode
        self.verifier, self.profiles = verifier, profiles
        self._cache: dict[str, tuple[float, Principal]] = {}
        self._lock = threading.Lock()
        self._local = Principal(user_id=LOCAL_USER_ID, email="local@localhost", full_name="Local user", role="admin")

    @classmethod
    def from_settings(cls, settings: Settings) -> "AuthService":
        if settings.auth_mode == "local":
            return cls(settings)
        base = settings.supabase_url.rstrip("/")
        verifier = JwtVerifier(issuer=f"{base}/auth/v1", audience=settings.supabase_jwt_audience, jwks_url=f"{base}/auth/v1/.well-known/jwks.json",
                               hs_secret=settings.supabase_jwt_secret)
        rest = SupabaseRest(settings.supabase_url, settings.supabase_anon_key, settings.supabase_service_role_key)
        return cls(settings, verifier, SupabaseProfiles(rest))

    # ------------------------------------------------------------------ main entry
    def authenticate(self, authorization: str | None, *, required: bool = True, fresh: bool = False) -> Principal:
        """Return the caller. With required=False a request without credentials is ANONYMOUS (only the public demo allows that)."""
        if self.mode == "local":
            return self._local
        token = self._bearer(authorization)
        if token is None:
            if required:
                raise Unauthenticated("Sign in to continue", "This request needs an account.", "Sign in and try again.")
            return ANONYMOUS
        claims = self.verifier.verify(token)  # type: ignore[union-attr]
        uid = str(claims["sub"])
        amr = claims.get("amr")
        oauth = isinstance(amr, list) and any(isinstance(m, dict) and m.get("method") == "oauth" for m in amr)
        cached = None if fresh else self._get_cached(uid)  # fresh: never trust a cached role (used by the admin panel)
        if cached is not None:
            return replace(cached, via_oauth=oauth)
        profile = self.profiles.fetch(uid, token)  # type: ignore[union-attr]
        if profile is None:
            raise Forbidden("Your account is not set up yet", "No profile exists for this sign-in.", "Contact the administrator.")
        status = profile.get("status")
        if status == "suspended":
            self.invalidate(uid)
            raise AccountSuspended("This account is suspended", "", "Contact the administrator if you think this is a mistake.")
        if status != "active":
            raise Forbidden("This account is no longer available", "", "Contact the administrator.")
        role = "admin" if profile.get("role") == "admin" else "client"
        principal = Principal(user_id=uid, email=str(profile.get("email") or ""), full_name=str(profile.get("full_name") or ""), role=role)
        self._put_cached(uid, principal)
        return replace(principal, via_oauth=oauth)

    @staticmethod
    def _bearer(header: str | None) -> str | None:
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise Unauthenticated("Your session is not valid", "The Authorization header is malformed.", "Sign in again.")
        return token.strip()

    # ------------------------------------------------------------------ cache (profiles are trusted for a few seconds only)
    def _get_cached(self, uid: str) -> Principal | None:
        with self._lock:
            hit = self._cache.get(uid)
            if hit and hit[0] > time.time():
                return hit[1]
            self._cache.pop(uid, None)
        return None

    def _put_cached(self, uid: str, p: Principal) -> None:
        ttl = self.settings.auth_profile_cache_seconds
        if ttl > 0:
            with self._lock:
                self._cache[uid] = (time.time() + ttl, p)

    def invalidate(self, uid: str | None = None) -> None:
        """Called after an admin changes a user's role or status, so the change applies to the very next request."""
        with self._lock:
            if uid is None:
                self._cache.clear()
            else:
                self._cache.pop(uid, None)
