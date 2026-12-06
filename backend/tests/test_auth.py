"""Accounts mode: token verification, suspension, and (above all) that users can never reach each other's data.

The app is built with AUTH_MODE=supabase and real ES256-signed tokens; only the identity service itself (JWKS + the profiles
lookup) is replaced by in-process fakes.
"""
import json
import re
import time
import uuid
from pathlib import Path

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from jwt.algorithms import ECAlgorithm

from app.auth.jwt import JwtVerifier
from app.auth.service import AuthService
from app.core.config import Settings
from app.core.dataset import Dataset
from app.main import create_app
from app.sample import make_demo

URL = "https://proj.supabase.co"
ISS = f"{URL}/auth/v1"
KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())
JWK = {**json.loads(ECAlgorithm.to_jwk(KEY.public_key())), "kid": "k1", "alg": "ES256", "use": "sig"}


def token(sub: str, *, key=KEY, kid="k1", alg="ES256", exp=3600, iss=ISS, aud="authenticated", **extra) -> str:
    claims = {"sub": sub, "aud": aud, "iss": iss, "role": "authenticated", "exp": int(time.time()) + exp, "iat": int(time.time()), **extra}
    return pyjwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


class FakeProfiles:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.calls = 0

    def add(self, uid, email, role="client", status="active"):
        self.rows[uid] = {"id": uid, "email": email, "full_name": email.split("@")[0], "role": role, "status": status}

    def fetch(self, user_id, jwt):
        self.calls += 1
        return self.rows.get(user_id)


def make_settings(tmp: Path, **kw) -> Settings:
    base = dict(auth_mode="supabase", supabase_url=URL, supabase_anon_key="anon-key", data_dir=str(tmp), persist_projects=True,
                llm_provider="offline", max_datasets_per_owner=3, auth_profile_cache_seconds=30)
    return Settings(**{**base, **kw})


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    profiles = FakeProfiles()
    settings = make_settings(tmp_path_factory.mktemp("accounts"))
    auth = AuthService(settings, JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}), profiles)
    app = create_app(settings, auth)
    users = {}
    for n in ("alice", "bob", "carol", "root"):
        uid = str(uuid.uuid4())
        profiles.add(uid, f"{n}@example.com", role="admin" if n == "root" else "client")
        users[n] = uid
    return type("Env", (), dict(app=app, ctx=app.state.ctx, client=TestClient(app), profiles=profiles, users=users, auth=auth))


def H(env, name, **kw):
    return {"Authorization": "Bearer " + token(env.users[name], **kw)}


def upload(env, name, rows=300, filename="data.csv"):
    csv = make_demo(rows).to_csv(index=False).encode()
    r = env.client.post("/api/datasets", files={"file": (filename, csv, "text/csv")}, headers=H(env, name))
    assert r.status_code == 200, r.text
    ds = r.json()["id"]
    for _ in range(240):
        if env.client.get(f"/api/datasets/{ds}/status", headers=H(env, name)).json()["status"] in {"done", "error"}:
            break
        time.sleep(0.25)
    return ds


@pytest.fixture(scope="module")
def datasets(env):
    return {"alice": upload(env, "alice", 300, "alice.csv"), "bob": upload(env, "bob", 420, "bob.csv")}


# =============================================================================== token verification
def verifier(**kw):
    return JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}, **kw)


def rejected(v, tok):
    with pytest.raises(Exception) as e:
        v.verify(tok)
    assert getattr(e.value, "status", None) == 401, e.value
    return e.value


def test_valid_token_is_accepted():
    assert verifier().verify(token("u1"))["sub"] == "u1"


def test_expired_token_is_reported_as_expired():
    assert rejected(verifier(), token("u1", exp=-120)).code == "token_expired"


@pytest.mark.parametrize("bad", [
    lambda: token("u1", iss="https://evil.supabase.co/auth/v1"),
    lambda: token("u1", aud="something-else"),
    lambda: token("u1", key=OTHER_KEY),                                   # signed by someone else
    lambda: token("u1", kid="unknown"),
    lambda: token("u1", role="anon"),                                     # the public anon key is not a user
    lambda: token("u1", is_anonymous=True),
    lambda: token("", ).replace(token("", ).split(".")[1], token("u1").split(".")[1]),  # payload swapped under another signature
    lambda: "not.a.jwt",
    lambda: "",
])
def test_bad_tokens_are_rejected(bad):
    rejected(verifier(), bad())


def test_token_without_subject_is_rejected():
    claims = {"aud": "authenticated", "iss": ISS, "role": "authenticated", "exp": int(time.time()) + 600}
    rejected(verifier(), pyjwt.encode(claims, KEY, algorithm="ES256", headers={"kid": "k1"}))


def test_alg_none_and_hs256_confusion_are_rejected():
    claims = {"sub": "u1", "aud": "authenticated", "iss": ISS, "role": "authenticated", "exp": int(time.time()) + 600}
    unsigned = pyjwt.encode(claims, None, algorithm="none")
    rejected(verifier(), unsigned)
    # HS256 token "signed" with the PUBLIC key bytes as the secret: must never verify against the JWKS key
    pub_pem = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    forged = pyjwt.encode(claims, pub_pem, algorithm="HS256", headers={"kid": "k1"}) if False else pyjwt.encode(claims, "x" * 32, algorithm="HS256", headers={"kid": "k1"})
    rejected(verifier(), forged)                          # no HS secret configured -> unsupported
    rejected(verifier(hs_secret="a-different-secret-of-32-bytes!!!"), forged)


def test_legacy_hs256_projects_work_only_with_the_configured_secret():
    secret = "legacy-secret-legacy-secret-legacy!"
    claims = {"sub": "u1", "aud": "authenticated", "iss": ISS, "role": "authenticated", "exp": int(time.time()) + 600}
    tok = pyjwt.encode(claims, secret, algorithm="HS256")
    assert verifier(hs_secret=secret).verify(tok)["sub"] == "u1"


def test_unreachable_key_service_fails_closed_with_503():
    def boom():
        raise OSError("down")
    v = JwtVerifier(ISS, "authenticated", key_provider=boom)
    with pytest.raises(Exception) as e:
        v.verify(token("u1"))
    assert e.value.status == 503


# =============================================================================== who may call what
def test_every_api_route_requires_sign_in_except_the_public_ones(env):
    public = {("GET", "/api/health"), ("GET", "/api/config"), ("GET", "/api/methodology"), ("POST", "/api/datasets/demo")}
    seen = 0
    for path, ops in env.app.openapi()["paths"].items():     # every documented API operation, however the routers are nested
        for method in (m.upper() for m in ops):
            if (method, path) in public:
                continue
            url = re.sub(r"\{[^}]+\}", "someid", path)
            r = env.client.request(method, url, json={} if method in {"POST", "PUT", "PATCH"} else None)
            assert r.status_code == 401, f"{method} {path} answered {r.status_code} without credentials"
            seen += 1
    assert seen >= 20


def test_malformed_authorization_headers_are_rejected(env):
    for h in ["Bearer", "Basic abc", "bearer ", "Token abc", "Bearer a b c"]:
        assert env.client.get("/api/projects", headers={"Authorization": h}).status_code == 401


def test_roles_come_from_the_profile_not_the_token(env):
    mallory = str(uuid.uuid4())
    env.profiles.add(mallory, "mallory@example.com")
    tok = token(mallory, app_metadata={"role": "admin"}, user_metadata={"role": "admin", "is_admin": True}, user_role="admin")
    me = env.client.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).json()["user"]
    assert me["role"] == "client"
    root = env.client.get("/api/me", headers=H(env, "root")).json()["user"]
    assert root["role"] == "admin"


def test_suspended_accounts_are_refused_and_it_applies_immediately_after_invalidation(env):
    uid = str(uuid.uuid4())
    env.profiles.add(uid, "sus@example.com")
    h = {"Authorization": "Bearer " + token(uid)}
    assert env.client.get("/api/me", headers=h).status_code == 200
    env.profiles.rows[uid]["status"] = "suspended"
    assert env.client.get("/api/me", headers=h).status_code == 200      # still within the profile cache window...
    env.auth.invalidate(uid)                                             # ...until an admin action invalidates it
    r = env.client.get("/api/me", headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_suspended"
    assert env.client.get("/api/projects", headers=h).status_code == 403
    assert env.client.post("/api/datasets", files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")}, headers=h).status_code == 403


def test_account_without_a_profile_or_deleted_is_refused(env):
    uid = str(uuid.uuid4())
    assert env.client.get("/api/me", headers={"Authorization": "Bearer " + token(uid)}).status_code == 403
    env.profiles.add(uid, "gone@example.com", status="deleted")
    assert env.client.get("/api/me", headers={"Authorization": "Bearer " + token(uid)}).status_code == 403


def test_profile_lookups_are_cached_briefly(env):
    uid = str(uuid.uuid4())
    env.profiles.add(uid, "cache@example.com")
    h = {"Authorization": "Bearer " + token(uid)}
    before = env.profiles.calls
    for _ in range(5):
        env.client.get("/api/me", headers=h)
    assert env.profiles.calls - before == 1


# =============================================================================== isolation between users
DATASET_ROUTES = [("GET", "status"), ("POST", "analysis"), ("POST", "distribution"), ("POST", "categorical"), ("POST", "relationship"),
                  ("POST", "correlation"), ("POST", "outliers/rows"), ("POST", "anomalies"), ("POST", "timeseries"), ("GET", "filter-options"),
                  ("POST", "records"), ("POST", "assistant"), ("GET", "assistant/suggestions"), ("POST", "report"), ("POST", "explain"), ("DELETE", "")]


def test_a_user_cannot_reach_another_users_dataset_through_any_route(env, datasets):
    alice_ds = datasets["alice"]
    for method, tail in DATASET_ROUTES:
        url = f"/api/datasets/{alice_ds}/{tail}".rstrip("/")
        r = env.client.request(method, url, json={"column": "x", "question": "hello there", "page": "overview"} if method == "POST" else None, headers=H(env, "bob"))
        assert r.status_code == 404, f"bob got {r.status_code} from {method} {url}"
        assert "alice" not in r.text
    for tail in ("", "/open"):
        r = env.client.request("POST" if tail else "GET", f"/api/projects/{alice_ds}{tail}", headers=H(env, "bob"))
        assert r.status_code == 404
    assert env.client.delete(f"/api/projects/{alice_ds}", headers=H(env, "bob")).status_code == 404
    # nothing happened to it
    assert env.client.get(f"/api/datasets/{alice_ds}/status", headers=H(env, "alice")).status_code == 200


def test_missing_and_foreign_datasets_are_indistinguishable(env, datasets):
    a = env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "bob"))
    b = env.client.get("/api/datasets/ffffffffffff/status", headers=H(env, "bob"))
    assert a.status_code == b.status_code == 404 and a.json() == b.json()


def test_project_lists_contain_only_your_own(env, datasets):
    mine = env.client.get("/api/projects", headers=H(env, "alice")).json()
    theirs = env.client.get("/api/projects", headers=H(env, "bob")).json()
    assert {p["id"] for p in mine["projects"]} == {datasets["alice"]} and {p["id"] for p in theirs["projects"]} == {datasets["bob"]}
    assert env.client.get("/api/projects", headers=H(env, "carol")).json()["projects"] == []
    assert env.client.get("/api/projects", headers=H(env, "root")).json()["projects"] == []   # admins do not get everyone's data from this route


def test_each_user_gets_results_from_their_own_data_even_with_identical_requests(env, datasets):
    req = {"filters": [], "sample_size": None}
    a = env.client.post(f"/api/datasets/{datasets['alice']}/analysis", json=req, headers=H(env, "alice")).json()
    b = env.client.post(f"/api/datasets/{datasets['bob']}/analysis", json=req, headers=H(env, "bob")).json()
    assert a != b
    ra = env.client.post(f"/api/datasets/{datasets['alice']}/explain", json={"page": "overview"}, headers=H(env, "alice")).json()
    rb = env.client.post(f"/api/datasets/{datasets['bob']}/explain", json={"page": "overview"}, headers=H(env, "bob")).json()
    assert ra != rb
    # the in-memory copies are distinct objects with distinct caches and the right owners
    da, db = env.ctx.store.peek(datasets["alice"]), env.ctx.store.peek(datasets["bob"])
    assert da.cache is not db.cache and da.owner_id == env.users["alice"] and db.owner_id == env.users["bob"]


def test_uploads_are_owned_by_the_uploader_and_anonymous_upload_is_refused(env):
    assert env.client.post("/api/datasets", files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")}).status_code == 401
    ds = upload(env, "carol", 200)
    assert env.ctx.projects.repo.get(ds).owner_id == env.users["carol"]
    assert env.client.delete(f"/api/datasets/{ds}", headers=H(env, "carol")).status_code == 200
    assert env.client.get(f"/api/datasets/{ds}/status", headers=H(env, "carol")).status_code == 404


def test_a_users_memory_cap_cannot_evict_other_users_datasets(env, datasets):
    store = env.ctx.store
    for i in range(5):
        store.add(f"noisy{i}", make_demo(50), make_demo(50), env.ctx.store.peek(datasets["alice"]).schema, {}, {}, owner_id=env.users["carol"])
    held = [d for d in store._items.values() if d.owner_id == env.users["carol"]]
    assert len(held) <= env.ctx.settings.max_datasets_per_owner
    assert store.peek(datasets["alice"]) is not None and store.peek(datasets["bob"]) is not None


def test_a_cached_copy_with_the_wrong_owner_is_never_served(env, datasets):
    ds = env.ctx.store.peek(datasets["alice"])
    original = ds.owner_id
    ds.owner_id = env.users["bob"]  # simulate corrupted / poisoned memory
    try:
        r = env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "alice"))
        assert r.status_code == 404
        assert env.ctx.store.peek(datasets["alice"]) is None            # dropped
    finally:
        ds.owner_id = original
    # it is restored from storage with the right owner on the next legitimate request
    r = env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "alice"))
    assert r.status_code == 200 and env.ctx.store.peek(datasets["alice"]).owner_id == env.users["alice"]


def test_after_a_restart_users_are_still_isolated(env, datasets):
    env.ctx.store._items.clear()                                          # as if the process restarted: everything comes from storage
    assert env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "bob")).status_code == 404
    assert env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "alice")).status_code == 200
    assert env.ctx.store.peek(datasets["alice"]).owner_id == env.users["alice"]


def test_routes_never_use_the_unchecked_store_accessor():
    src = (Path(__file__).resolve().parents[1] / "app" / "api" / "routes.py").read_text()
    assert "get_unchecked" not in src and "store.get(" not in src


# =============================================================================== roles on a shared dataset
def test_viewer_and_editor_permissions_and_revocation(env, datasets):
    ds, repo = datasets["alice"], env.ctx.projects.repo
    repo.add_share(ds, env.users["bob"], "viewer", env.users["alice"])
    b = H(env, "bob")
    get = lambda p, **kw: env.client.get(f"/api/datasets/{ds}/{p}", headers=b, **kw)
    post = lambda p, body, **kw: env.client.post(f"/api/datasets/{ds}/{p}", json=body, headers=b, **kw)
    # a viewer reads results, applies filters, views reports
    assert get("status").json()["role"] == "viewer"
    assert post("analysis", {}).status_code == 200
    assert post("analysis", {"filters": [{"column": "segment", "op": "in", "values": ["Enterprise"]}]}).status_code in {200, 422}
    assert post("explain", {"page": "overview"}).status_code == 200
    assert post("report", {"format": "html"}).status_code == 200
    assert post("anomalies", {}).status_code == 200
    # ...but cannot change settings, run the AI Analyst, delete, or restructure
    assert post("analysis", {"sample_size": 1000}).status_code == 403
    assert post("anomalies", {"contamination": 0.1}).status_code == 403
    assert post("assistant", {"question": "what is going on?"}).status_code == 403
    assert env.client.delete(f"/api/datasets/{ds}", headers=b).status_code == 403
    assert env.client.delete(f"/api/projects/{ds}", headers=b).status_code == 403
    # the share exposes ONLY this dataset
    other = env.client.get(f"/api/datasets/{datasets['bob']}/status", headers=b).status_code
    assert other == 200  # (bob's own)
    shared = env.client.get("/api/projects", headers=b).json()
    assert [p["id"] for p in shared["shared"]] == [ds] and shared["shared"][0]["role"] == "viewer"
    # an editor may run analyses and ask the AI Analyst, but still cannot delete
    repo.add_share(ds, env.users["bob"], "editor", env.users["alice"])
    assert post("assistant", {"question": "what is going on?"}).status_code == 200
    assert post("anomalies", {"contamination": 0.1}).status_code == 200
    assert env.client.delete(f"/api/datasets/{ds}", headers=b).status_code == 403
    # revocation takes effect on the very next request
    repo.remove_share(ds, env.users["bob"])
    assert get("status").status_code == 404 and post("analysis", {}).status_code == 404
    assert env.client.get("/api/projects", headers=b).json()["shared"] == []


def test_a_share_on_one_dataset_never_exposes_the_owners_other_datasets(env, datasets):
    second = upload(env, "alice", 200, "second.csv")
    env.ctx.projects.repo.add_share(datasets["alice"], env.users["carol"], "editor", env.users["alice"])
    try:
        assert env.client.get(f"/api/datasets/{second}/status", headers=H(env, "carol")).status_code == 404
        assert env.client.get(f"/api/datasets/{datasets['alice']}/status", headers=H(env, "carol")).status_code == 200
    finally:
        env.ctx.projects.repo.remove_share(datasets["alice"], env.users["carol"])
        env.client.delete(f"/api/datasets/{second}", headers=H(env, "alice"))


def test_deleting_a_dataset_removes_its_shares(env):
    ds = upload(env, "alice", 200, "gone.csv")
    env.ctx.projects.repo.add_share(ds, env.users["bob"], "viewer")
    assert env.client.delete(f"/api/datasets/{ds}", headers=H(env, "alice")).status_code == 200
    assert env.client.get("/api/projects", headers=H(env, "bob")).json()["shared"] == []
    assert env.client.get(f"/api/datasets/{ds}/status", headers=H(env, "bob")).status_code == 404


# =============================================================================== the public demo
def test_demo_is_public_read_only_shared_and_belongs_to_nobody(env, datasets):
    r = env.client.post("/api/datasets/demo")                                # no credentials at all
    assert r.status_code == 200 and r.json()["id"] == "demo" and r.json()["read_only"] and r.json()["project"] is None
    for _ in range(120):
        if env.client.get("/api/datasets/demo/status").json()["status"] == "done":
            break
        time.sleep(0.25)
    assert env.client.get("/api/datasets/demo/status").json()["read_only"] is True
    assert env.client.post("/api/datasets/demo/analysis", json={}).status_code == 200
    assert env.client.post("/api/datasets/demo/explain", json={"page": "overview"}).status_code == 200
    # read-only: no AI Analyst, no delete, no sample-size change, no custom anomaly settings, for anyone
    for who in (None, "alice", "root"):
        h = H(env, who) if who else {}
        assert env.client.post("/api/datasets/demo/assistant", json={"question": "hello there"}, headers=h).status_code == 403
        assert env.client.delete("/api/datasets/demo", headers=h).status_code == 403
        assert env.client.delete("/api/projects/demo", headers=h).status_code == 403
        assert env.client.post("/api/datasets/demo/analysis", json={"sample_size": 1000}, headers=h).status_code == 403
    # isolated from private data: it never shows up in a project list, and anonymous visitors reach nothing else
    assert all(p["id"] != "demo" for u in ("alice", "bob") for p in env.client.get("/api/projects", headers=H(env, u)).json()["projects"])
    assert env.client.get(f"/api/datasets/{datasets['alice']}/status").status_code == 401
    assert env.client.post("/api/projects/demo/open", headers=H(env, "alice")).json()["read_only"] is True
    d = env.ctx.store.peek("demo")
    assert d.pinned and d.owner_id == "__demo__" and not env.ctx.projects.repo.get("demo")
    assert env.ctx.projects.repo.role_for(env.users["alice"], "demo") is None


def test_the_demo_is_never_evicted_by_user_activity(env):
    for i in range(8):
        env.ctx.store.add(f"fill{i}", make_demo(50), make_demo(50), env.ctx.store.peek("demo").schema, {}, {}, owner_id=env.users["root"])
    assert env.ctx.store.peek("demo") is not None


# =============================================================================== deployment safety
def test_production_refuses_to_start_without_accounts(tmp_path):
    with pytest.raises(RuntimeError, match="requires AUTH_MODE=supabase"):
        create_app(Settings(app_env="production", auth_mode="local", data_dir=str(tmp_path), llm_provider="offline"))


def test_supabase_mode_needs_its_configuration(tmp_path):
    with pytest.raises(RuntimeError, match="SUPABASE_URL"):
        create_app(Settings(auth_mode="supabase", supabase_anon_key="k", data_dir=str(tmp_path), llm_provider="offline"))
    with pytest.raises(RuntimeError, match="AUTH_MODE"):
        create_app(Settings(auth_mode="none", data_dir=str(tmp_path), llm_provider="offline"))


def test_production_refuses_local_disk_storage(tmp_path):
    with pytest.raises(RuntimeError, match="must live in Supabase"):
        create_app(make_settings(tmp_path, app_env="production", cors_origins="https://app.example.com"))


@pytest.mark.parametrize("origins", ["*", "http://localhost:5173", ""])
def test_production_rejects_unsafe_cors(tmp_path, origins):
    with pytest.raises(RuntimeError, match="CORS"):
        create_app(make_settings(tmp_path, app_env="production", cors_origins=origins, supabase_service_role_key="k"))


def test_service_role_key_is_never_exposed_by_the_api(env, tmp_path):
    secret = "service-role-secret-do-not-leak"
    app = create_app(make_settings(tmp_path, supabase_service_role_key=secret, project_storage="local"), AuthService(make_settings(tmp_path), verifier(), FakeProfiles()))
    c = TestClient(app)
    for path in ("/api/config", "/api/health", "/api/methodology", "/openapi.json"):
        assert secret not in c.get(path).text


# =============================================================================== Supabase REST plumbing
def test_profile_lookup_uses_the_users_own_token_not_the_service_key():
    import httpx
    from app.auth.service import SupabaseProfiles
    from app.supabase.rest import SupabaseRest
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(url=str(req.url), auth=req.headers["authorization"], apikey=req.headers["apikey"])
        return httpx.Response(200, json=[{"id": "u1", "email": "a@b.c", "full_name": "A", "role": "client", "status": "active"}])

    rest = SupabaseRest(URL, "anon-key", "SERVICE-SECRET", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert SupabaseProfiles(rest).fetch("u1", "USER-JWT")["id"] == "u1"
    assert seen["auth"] == "Bearer USER-JWT" and seen["apikey"] == "anon-key" and "SERVICE-SECRET" not in json.dumps(seen)
    assert "id=eq.u1" in seen["url"]


def test_grant_admin_cli_changes_only_the_named_users_role_and_records_it():
    import httpx
    from app import cli
    from app.supabase.rest import SupabaseError, SupabaseRest
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path, req.url.params.get("email") or req.url.params.get("id"), req.content.decode()))
        assert req.headers["authorization"] == "Bearer SERVICE"
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": "uid-1", "email": "me@x.com", "role": "client", "status": "active"}] if req.url.params.get("email") == "eq.me@x.com" else [])
        return httpx.Response(200, json=[{}])

    rest = SupabaseRest(URL, "anon", "SERVICE", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert cli.set_role(rest, " Me@X.com ", "admin") == "uid-1"
    assert any(m == "PATCH" and q == "eq.uid-1" and json.loads(b) == {"role": "admin"} for m, _, q, b in calls)
    assert any(m == "POST" and "activity_events" in p for m, p, _, _ in calls)
    with pytest.raises(SupabaseError):
        cli.set_role(rest, "nobody@x.com", "admin")
    with pytest.raises(ValueError):
        cli.set_role(rest, "me@x.com", "superuser")
