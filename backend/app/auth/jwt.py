"""Verification of Supabase Auth access tokens.

* Asymmetric tokens (ES256 / RS256 / EdDSA, the default for current Supabase projects) are verified with the project's
  published JWKS. Legacy projects that sign with HS256 are supported only when SUPABASE_JWT_SECRET is configured.
* The accepted algorithm is taken from an explicit allow-list, never trusted blindly from the token header: "none" is
  rejected, and an HS256 token can never be "verified" with a public key (the classic algorithm-confusion attack).
* Signature, expiry, issuer and audience are all required. Tokens for the anon key, and anonymous-sign-in tokens, are rejected.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

import httpx
import jwt as pyjwt
from jwt import PyJWK

from app.core.errors import EDAError, Unauthenticated

log = logging.getLogger("eda.auth")

ASYMMETRIC = {"ES256", "RS256", "EdDSA"}


class AuthUnavailable(EDAError):
    status = 503
    code = "auth_unavailable"


class JwtVerifier:
    def __init__(self, issuer: str, audience: str = "authenticated", jwks_url: str | None = None, hs_secret: str = "",
                 key_provider: Callable[[], dict[str, Any]] | None = None, leeway: int = 10, jwks_ttl: int = 600):
        self.issuer, self.audience, self.leeway = issuer.rstrip("/"), audience, leeway
        self.hs_secret = hs_secret
        self.jwks_url = jwks_url
        self._provider = key_provider           # tests inject keys here; production fetches the JWKS
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at = 0.0
        self._last_attempt = 0.0
        self._ttl = jwks_ttl
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ keys
    def _fetch(self) -> dict[str, Any]:
        if self._provider:
            return self._provider()
        assert self.jwks_url
        r = httpx.get(self.jwks_url, timeout=5.0)
        r.raise_for_status()
        return r.json()

    def _refresh(self, force: bool = False) -> None:
        now = time.time()
        with self._lock:
            if not force and self._keys and now - self._fetched_at < self._ttl:
                return
            if now - self._last_attempt < 30 and self._keys:  # an unknown kid must not make us hammer the JWKS endpoint
                return
            self._last_attempt = now
            try:
                doc = self._fetch()
                keys = {k["kid"]: PyJWK.from_dict(k) for k in doc.get("keys", []) if k.get("kid") and k.get("kty")}
            except Exception as exc:
                log.warning("could not refresh the signing keys: %s", type(exc).__name__)
                if self._keys and now - self._fetched_at < 86400:
                    return  # keep verifying with the last known keys for a while
                raise AuthUnavailable("Sign-in is temporarily unavailable", "The identity service's signing keys could not be loaded.", "Try again in a moment.") from exc
            self._keys, self._fetched_at = keys, now

    def _key_for(self, kid: str | None) -> PyJWK:
        self._refresh()
        if kid not in self._keys:
            self._refresh(force=True)
        key = self._keys.get(kid or "")
        if key is None:
            raise Unauthenticated("Your session is not valid", "The token was signed with an unknown key.", "Sign in again.")
        return key

    # ------------------------------------------------------------------ verify
    def verify(self, token: str) -> dict[str, Any]:
        try:
            header = pyjwt.get_unverified_header(token)
        except pyjwt.PyJWTError:
            raise Unauthenticated("Your session is not valid", "", "Sign in again.") from None
        alg = header.get("alg")
        if alg in ASYMMETRIC:
            key: Any = self._key_for(header.get("kid")).key
        elif alg == "HS256" and self.hs_secret:
            key = self.hs_secret
        else:  # includes "none" and any algorithm we were not configured for
            raise Unauthenticated("Your session is not valid", "Unsupported token type.", "Sign in again.")
        try:
            claims = pyjwt.decode(token, key, algorithms=[alg], audience=self.audience, issuer=self.issuer, leeway=self.leeway,
                                  options={"require": ["exp", "sub", "aud", "iss"]})
        except pyjwt.ExpiredSignatureError:
            raise Unauthenticated("Your session has expired", "", "Sign in again.", status=401).with_code("token_expired") from None
        except pyjwt.PyJWTError:
            raise Unauthenticated("Your session is not valid", "", "Sign in again.") from None
        if claims.get("role") != "authenticated" or claims.get("is_anonymous"):
            raise Unauthenticated("Your session is not valid", "This token does not belong to a signed-in account.", "Sign in again.")
        return claims
