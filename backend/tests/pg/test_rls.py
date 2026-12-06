"""Row Level Security and signup-guard tests, run against a real PostgreSQL with the Supabase migrations applied."""
import json
import uuid

import psycopg
import pytest
from psycopg import errors as E

pytestmark = pytest.mark.pg


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@pytest.fixture()
def users(db):
    tag = uuid.uuid4().hex[:6]
    u = {n: db.add_user(f"{n}-{tag}@example.com") for n in ("alice", "bob", "carol")}
    u["tag"] = tag
    return u


def make_dataset(db, owner: str, name="d.csv") -> str:
    ds = new_id()
    with db.committed(owner) as c:
        c.execute("insert into datasets (id, owner_id, name) values (%s, %s, %s)", (ds, owner, name))
    return ds


def share(db, owner: str, ds: str, recipient_email: str, recipient: str, role: str):
    with db.committed(owner) as c:
        inv = c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, %s, %s, %s) returning id",
                        (ds, recipient_email, role, owner)).fetchone()[0]
    with db.committed(recipient) as c:
        c.execute("select accept_invitation(%s)", (inv,))
    return inv


def visible(db, uid, sql="select id from datasets"):
    with db.as_user(uid) as c:
        return {r[0] for r in c.execute(sql).fetchall()}


# ------------------------------------------------------------------------------------------------------ signup / profiles
def test_signup_creates_client_profile_and_ignores_role_in_metadata(db):
    uid = db.add_user(f"x-{uuid.uuid4().hex[:6]}@example.com", meta={"role": "admin", "full_name": "Hani A", "is_admin": True},
                      app_meta={"provider": "email"})
    with db.admin() as c:
        role, status, name = c.execute("select role, status, full_name from profiles where id = %s", (uid,)).fetchone()
    assert (role, status, name) == ("client", "active", "Hani A")


def test_user_reads_only_own_profile_and_cannot_escalate(db, users):
    with db.as_user(users["alice"]) as c:
        rows = c.execute("select id from profiles").fetchall()
        assert [str(r[0]) for r in rows] == [users["alice"]]
    for col, val in [("role", "admin"), ("status", "active"), ("email", "z@z.com"), ("storage_quota_bytes", 10**12), ("suspended_at", None)]:
        with db.as_user(users["alice"]) as c, pytest.raises(E.InsufficientPrivilege):
            c.execute(f"update profiles set {col} = %s where id = %s", (val, users["alice"]))
    with db.as_user(users["alice"]) as c:  # the display name is allowed
        assert c.execute("update profiles set full_name = 'Alice' where id = %s", (users["alice"],)).rowcount == 1
    with db.as_user(users["alice"]) as c:  # ...but only on her own row
        assert c.execute("update profiles set full_name = 'Hacked' where id = %s", (users["bob"],)).rowcount == 0


def test_user_cannot_insert_or_delete_profiles_or_edit_settings(db, users):
    with db.as_user(users["alice"]) as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("insert into profiles (id, email, role) values (gen_random_uuid(), 'evil@x.com', 'admin')")
    with db.as_user(users["alice"]) as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("delete from profiles where id = %s", (users["bob"],))
    with db.as_user(users["alice"]) as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("update platform_settings set registration_enabled = false")


def test_nobody_reads_other_profiles_through_the_api_not_even_admins(db, users):
    """Migration 0011: profiles_select is own-row only. Admin screens read profiles with the service key in the backend."""
    db.set_admin(users["alice"])
    try:
        with db.as_user(users["alice"]) as c:
            assert c.execute("select count(*) from profiles").fetchone()[0] == 1
        with db.as_user(users["bob"]) as c:
            assert c.execute("select count(*) from profiles").fetchone()[0] == 1
    finally:
        with db.admin() as c:
            c.execute("update profiles set role = 'client' where id = %s", (users["alice"],))


def test_introspection_reports_real_catalog_and_is_service_only(db, users):
    with db.admin() as c:
        data = c.execute("select public.admin_permissions_introspect()").fetchone()[0]
    tables = {t["table"]: t for t in data["tables"]}
    assert {"profiles", "datasets", "dataset_shares", "platform_settings", "activity_events"} <= set(tables)
    assert all(t["rls_enabled"] for t in tables.values())
    assert tables["profiles"]["privileges"]["authenticated"]["update"] == {"scope": "columns", "columns": ["full_name"]}
    assert tables["profiles"]["privileges"]["anon"]["select"]["scope"] == "none"
    names = {f["name"]: f for f in data["functions"]}
    assert names["admin_permissions_introspect"]["authenticated_can_execute"] is False
    assert names["admin_permissions_introspect"]["anon_can_execute"] is False
    for who in ("alice",):
        with db.as_user(users[who]) as c, pytest.raises(E.InsufficientPrivilege):
            c.execute("select public.admin_permissions_introspect()")


def test_signup_guard_follows_platform_settings(db):
    mail = lambda: f"s-{uuid.uuid4().hex[:8]}@example.com"
    with db.admin() as c:
        c.execute("update platform_settings set registration_enabled = false")
    try:
        with pytest.raises(psycopg.Error, match="registration_disabled"):
            db.add_user(mail())
        # an administrator-created account (app_metadata is not settable by public signup) is still allowed
        uid = db.add_user(mail(), app_meta={"created_by_admin": True})
        with db.admin() as c:
            assert c.execute("select role from profiles where id = %s", (uid,)).fetchone()[0] == "client"
        # a *user-supplied* created_by_admin in user_metadata must not bypass the guard
        with pytest.raises(psycopg.Error, match="registration_disabled"):
            db.add_user(mail(), meta={"created_by_admin": True})
    finally:
        with db.admin() as c:
            c.execute("update platform_settings set registration_enabled = true")
    with db.admin() as c:
        c.execute("update platform_settings set google_auth_enabled = false")
    try:
        with pytest.raises(psycopg.Error, match="google_auth_disabled"):
            db.add_user(mail(), app_meta={"provider": "google"})
        db.add_user(mail(), app_meta={"provider": "email"})
    finally:
        with db.admin() as c:
            c.execute("update platform_settings set google_auth_enabled = true")


def test_anonymous_role_has_no_access_to_anything(db):
    for table in ("profiles", "datasets", "dataset_shares", "share_invitations", "activity_events", "analyses", "user_presence", "platform_settings"):
        with db.as_user(None, role="anon") as c, pytest.raises(E.InsufficientPrivilege):
            c.execute(f"select * from {table} limit 1")


# --------------------------------------------------------------------------------------------------------------- datasets
def test_datasets_are_private_to_their_owner(db, users):
    d1 = make_dataset(db, users["alice"])
    assert d1 in visible(db, users["alice"])
    assert d1 not in visible(db, users["bob"])
    # guessing an id returns nothing, and cannot be modified or deleted either
    with db.as_user(users["bob"]) as c:
        assert c.execute("select * from datasets where id = %s", (d1,)).fetchall() == []
        assert c.execute("update datasets set name = 'pwned' where id = %s", (d1,)).rowcount == 0
        assert c.execute("delete from datasets where id = %s", (d1,)).rowcount == 0


def test_cannot_create_datasets_for_someone_else_or_set_system_columns(db, users):
    with db.as_user(users["bob"]) as c, pytest.raises(psycopg.Error):
        c.execute("insert into datasets (id, owner_id, name) values (%s, %s, 'x')", (new_id(), users["alice"]))
    with db.as_user(users["bob"]) as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("insert into datasets (id, owner_id, name, analysis_path) values (%s, %s, 'x', 'p')", (new_id(), users["bob"]))
    d = make_dataset(db, users["bob"])
    with db.as_user(users["bob"]) as c, pytest.raises(E.InsufficientPrivilege):  # not even the owner may reassign it
        c.execute("update datasets set owner_id = %s where id = %s", (users["alice"], d))


def test_sharing_is_per_dataset_and_role_limited(db, users):
    d1, d2 = make_dataset(db, users["alice"], "one.csv"), make_dataset(db, users["alice"], "two.csv")
    share(db, users["alice"], d1, f"bob-{users['tag']}@example.com", users["bob"], "viewer")
    assert visible(db, users["bob"]) == {d1}                     # d2 stays invisible
    with db.as_user(users["bob"]) as c:
        assert c.execute("update datasets set name = 'x' where id = %s", (d1,)).rowcount == 0   # viewer cannot modify
        assert c.execute("delete from datasets where id = %s", (d1,)).rowcount == 0
    share(db, users["alice"], d1, f"carol-{users['tag']}@example.com", users["carol"], "editor")
    with db.as_user(users["carol"]) as c:
        assert c.execute("update datasets set name = 'renamed' where id = %s", (d1,)).rowcount == 1   # editor can
        assert c.execute("delete from datasets where id = %s", (d1,)).rowcount == 0                  # but not delete
        assert c.execute("select * from datasets where id = %s", (d2,)).fetchall() == []


def test_shares_cannot_be_forged_directly(db, users):
    d1 = make_dataset(db, users["alice"])
    with db.as_user(users["bob"]) as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("insert into dataset_shares (dataset_id, user_id, role) values (%s, %s, 'editor')", (d1, users["bob"]))
    with db.as_user(users["alice"]) as c, pytest.raises(E.InsufficientPrivilege):   # not even the owner: use invitations
        c.execute("insert into dataset_shares (dataset_id, user_id, role) values (%s, %s, 'viewer')", (d1, users["bob"]))


def test_only_the_owner_can_invite_and_only_to_their_datasets(db, users):
    d1 = make_dataset(db, users["alice"])
    with db.as_user(users["bob"]) as c, pytest.raises(psycopg.Error):
        c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, 'x@y.com', 'editor', %s)", (d1, users["bob"]))
    with db.as_user(users["bob"]) as c, pytest.raises(psycopg.Error):  # impersonating the owner as inviter
        c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, 'x@y.com', 'editor', %s)", (d1, users["alice"]))
    with db.as_user(users["alice"]) as c, pytest.raises(psycopg.Error):  # inviting oneself
        c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, %s, 'editor', %s)",
                  (d1, f"alice-{users['tag']}@example.com", users["alice"]))


def test_invitation_visibility_and_acceptance_rules(db, users):
    d1 = make_dataset(db, users["alice"])
    with db.committed(users["alice"]) as c:
        inv = c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, %s, 'viewer', %s) returning id",
                        (d1, f"bob-{users['tag']}@example.com", users["alice"])).fetchone()[0]
    with db.as_user(users["carol"]) as c:                          # a third party sees nothing and cannot accept
        assert c.execute("select * from share_invitations").fetchall() == []
        with pytest.raises(psycopg.Error, match="invitation_not_found"):
            c.execute("select accept_invitation(%s)", (inv,))
    with db.as_user(users["bob"]) as c:
        assert len(c.execute("select * from share_invitations").fetchall()) == 1
    with db.as_user(None, role="anon") as c, pytest.raises(E.InsufficientPrivilege):
        c.execute("select accept_invitation(%s)", (inv,))
    # an UNVERIFIED account with the invited address cannot claim it
    ghost = db.add_user(f"bob-{users['tag']}@example.com".replace("bob", "bob2"), confirmed=False)
    with db.as_user(ghost) as c, pytest.raises(psycopg.Error, match="not_allowed"):
        c.execute("select accept_invitation(%s)", (inv,))
    with db.committed(users["bob"]) as c:
        assert c.execute("select accept_invitation(%s)", (inv,)).fetchone()[0]["role"] == "viewer"
    with db.as_user(users["bob"]) as c, pytest.raises(psycopg.Error, match="invitation_not_pending"):
        c.execute("select accept_invitation(%s)", (inv,))


def test_expired_invitations_cannot_be_accepted(db, users):
    d1 = make_dataset(db, users["alice"])
    with db.committed(users["alice"]) as c:
        inv = c.execute("insert into share_invitations (dataset_id, invited_email, role, invited_by) values (%s, %s, 'viewer', %s) returning id",
                        (d1, f"bob-{users['tag']}@example.com", users["alice"])).fetchone()[0]
    with db.admin() as c:
        c.execute("update share_invitations set expires_at = now() - interval '1 day' where id = %s", (inv,))
    with db.committed(users["bob"]) as c, pytest.raises(psycopg.Error, match="invitation_expired"):
        c.execute("select accept_invitation(%s)", (inv,))
    assert d1 not in visible(db, users["bob"])


def test_revoking_access_takes_effect_immediately_and_collaborators_can_leave(db, users):
    d1 = make_dataset(db, users["alice"])
    share(db, users["alice"], d1, f"bob-{users['tag']}@example.com", users["bob"], "viewer")
    share(db, users["alice"], d1, f"carol-{users['tag']}@example.com", users["carol"], "viewer")
    with db.committed(users["alice"]) as c:
        assert c.execute("delete from dataset_shares where dataset_id = %s and user_id = %s", (d1, users["bob"])).rowcount == 1
    assert d1 not in visible(db, users["bob"])
    with db.as_user(users["carol"]) as c:                           # cannot remove someone else's share, can remove her own
        assert c.execute("delete from dataset_shares where dataset_id = %s and user_id = %s", (d1, users["bob"])).rowcount == 0
        assert c.execute("delete from dataset_shares where dataset_id = %s and user_id = %s", (d1, users["carol"])).rowcount == 1


def test_an_owner_cannot_be_given_a_share_on_their_own_dataset(db, users):
    d1 = make_dataset(db, users["alice"])
    with db.admin() as c, pytest.raises(psycopg.Error, match="owner"):
        c.execute("insert into dataset_shares (dataset_id, user_id, role) values (%s, %s, 'viewer')", (d1, users["alice"]))


def test_suspended_accounts_lose_all_data_access_even_with_a_valid_token(db, users):
    d1 = make_dataset(db, users["alice"])
    assert d1 in visible(db, users["alice"])
    with db.admin() as c:
        c.execute("update profiles set status = 'suspended' where id = %s", (users["alice"],))
    assert visible(db, users["alice"]) == set()
    with db.as_user(users["alice"]) as c, pytest.raises(psycopg.Error):
        c.execute("insert into datasets (id, owner_id, name) values (%s, %s, 'x')", (new_id(), users["alice"]))
    with db.admin() as c:
        c.execute("update profiles set status = 'active' where id = %s", (users["alice"],))
    assert d1 in visible(db, users["alice"])


def test_suspended_collaborator_loses_shared_access(db, users):
    d1 = make_dataset(db, users["alice"])
    share(db, users["alice"], d1, f"bob-{users['tag']}@example.com", users["bob"], "editor")
    with db.admin() as c:
        c.execute("update profiles set status = 'suspended' where id = %s", (users["bob"],))
    assert visible(db, users["bob"]) == set()


def test_admins_do_not_get_dataset_contents_through_rls(db, users):
    d1 = make_dataset(db, users["bob"])
    db.set_admin(users["alice"])
    assert d1 not in visible(db, users["alice"])           # admin tooling reads metadata via backend functions, not RLS
    with db.admin() as c:
        c.execute("update profiles set role = 'client' where id = %s", (users["alice"],))


# -------------------------------------------------------------------------------------------------------- activity logs
def test_activity_log_is_append_only_and_not_writable_by_users(db, users):
    with db.committed(None, role="service_role") as c:
        eid = c.execute("insert into activity_events (actor_id, event_type, metadata) values (%s, 'login', '{}') returning id", (users["alice"],)).fetchone()[0]
    with db.as_user(users["alice"]) as c:
        assert [r[0] for r in c.execute("select id from activity_events").fetchall()] == [eid]
        with pytest.raises(E.InsufficientPrivilege):
            c.execute("insert into activity_events (actor_id, event_type) values (%s, 'fake')", (users["alice"],))
    with db.as_user(users["bob"]) as c:
        assert c.execute("select * from activity_events where id = %s", (eid,)).fetchall() == []
    with db.committed(None, role="service_role") as c, pytest.raises(psycopg.Error, match="append-only"):
        c.execute("update activity_events set event_type = 'x' where id = %s", (eid,))
    with db.committed(None, role="service_role") as c, pytest.raises(psycopg.Error, match="append-only"):
        c.execute("delete from activity_events where id = %s", (eid,))
    with db.committed(None, role="service_role") as c:     # only the retention job (explicit setting) may purge
        c.execute("select set_config('app.retention_purge', 'on', true)")
        assert c.execute("delete from activity_events where id = %s", (eid,)).rowcount == 1


def test_metadata_size_is_capped(db, users):
    with db.committed(None, role="service_role") as c, pytest.raises(psycopg.Error):
        c.execute("insert into activity_events (event_type, metadata) values ('x', %s)", (json.dumps({"a": "x" * 6000}),))


# ---------------------------------------------------------------------------------------------------------- storage
def test_storage_policies_follow_dataset_access(db, users):
    d1 = make_dataset(db, users["alice"])
    path = f"{users['alice']}/{d1}/dataset.csv.gz"
    with db.committed(users["alice"]) as c:
        c.execute("insert into storage.objects (bucket_id, name, owner) values ('datasets', %s, %s)", (path, users["alice"]))
    assert visible(db, users["alice"], "select name from storage.objects") == {path}
    assert visible(db, users["bob"], "select name from storage.objects") == set()
    share(db, users["alice"], d1, f"bob-{users['tag']}@example.com", users["bob"], "viewer")
    assert visible(db, users["bob"], "select name from storage.objects") == {path}
    with db.as_user(users["bob"]) as c, pytest.raises(psycopg.Error):                    # viewers cannot write
        c.execute("insert into storage.objects (bucket_id, name, owner) values ('datasets', %s, %s)", (f"{users['alice']}/{d1}/evil", users["bob"]))
    with db.as_user(users["bob"]) as c:                                                  # ...or delete
        assert c.execute("delete from storage.objects where name = %s", (path,)).rowcount == 0
    with db.as_user(users["carol"]) as c, pytest.raises(psycopg.Error):                  # uploading into someone else's folder
        c.execute("insert into storage.objects (bucket_id, name, owner) values ('datasets', %s, %s)", (f"{users['alice']}/{d1}/evil", users["carol"]))
    with db.admin() as c:
        assert c.execute("select bool_and(not public) from storage.buckets").fetchone()[0] is True


# ------------------------------------------------------------------------------------------------ admin_overview (0005)
def test_admin_overview_is_service_role_only_and_counts_real_rows(db, users):
    mk = make_dataset(db, users["alice"], "a.csv")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 1000, status = 'ready', \"rows\" = 50 where id = %s", (mk,))
        c.execute("update profiles set last_seen_at = now() where id = %s", (users["alice"],))
        c.execute("update profiles set status = 'suspended' where id = %s", (users["carol"],))
    for who in ("authenticated", "anon"):
        with pytest.raises(E.InsufficientPrivilege):
            with db.as_user(users["alice"] if who == "authenticated" else None, who) as c:
                c.execute("select admin_overview(300)")
    with db.as_user(None, "service_role") as c:
        o = c.execute("select admin_overview(300)").fetchone()[0]
    assert o["users"]["total"] >= 3 and o["users"]["suspended"] >= 1 and o["users"]["online_now"] >= 1
    assert o["datasets"]["total"] >= 1 and o["datasets"]["ready"] >= 1 and o["datasets"]["storage_bytes"] >= 1000 and o["datasets"]["total_rows"] >= 50
    assert len(o["signups_by_day"]) == 30 and len(o["uploads_by_day"]) == 30
    assert sum(d["count"] for d in o["signups_by_day"]) >= 3 and o["uploads_by_day"][-1]["count"] >= 1
    # a user who has not been seen recently is not "online"
    with db.admin() as c:
        c.execute("update profiles set last_seen_at = now() - interval '1 hour' where id = %s", (users["alice"],))
    with db.as_user(None, "service_role") as c:
        before = c.execute("select (admin_overview(300))->'users'->>'online_now'").fetchone()[0]
        wide = c.execute("select (admin_overview(7200))->'users'->>'online_now'").fetchone()[0]
    assert int(wide) == int(before) + 1


# ------------------------------------------------------------------------------------------------ admin_users (0006)
def _admin_users(db, **kw):
    args = {"p_search": None, "p_role": None, "p_state": None, "p_sort": "created_desc", "p_limit": 25, "p_offset": 0, "p_id": None, **kw}
    with db.as_user(None, "service_role") as c:
        return c.execute("select admin_users(%(p_search)s, %(p_role)s, %(p_state)s, %(p_sort)s, %(p_limit)s, %(p_offset)s, %(p_id)s::uuid)", args).fetchone()[0]


def test_admin_users_is_service_role_only(db, users):
    for role, uid in (("authenticated", users["alice"]), ("anon", None)):
        with pytest.raises(E.InsufficientPrivilege):
            with db.as_user(uid, role) as c:
                c.execute("select admin_users()")


def test_admin_users_searches_filters_counts_and_pages(db, users):
    tag = users["tag"]
    d1, d2 = make_dataset(db, users["alice"], "x.csv"), make_dataset(db, users["alice"], "y.csv")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 700 where id = %s", (d1,))
        c.execute("update datasets set size_bytes = 300 where id = %s", (d2,))
        c.execute("update profiles set status = 'suspended', suspended_at = now() where id = %s", (users["bob"],))
        c.execute("update profiles set status = 'suspended', deletion_scheduled_for = now() + interval '30 days' where id = %s", (users["carol"],))
        c.execute("update profiles set role = 'admin' where id = %s", (users["carol"],))
    mine = _admin_users(db, p_search=f"-{tag}@")
    assert mine["total"] == 3
    by = {i["email"].split("-")[0]: i for i in mine["items"]}
    assert by["alice"]["dataset_count"] == 2 and by["alice"]["storage_bytes"] == 1000 and by["alice"]["state"] == "active"
    assert by["bob"]["state"] == "suspended" and by["carol"]["state"] == "pending_deletion" and by["carol"]["role"] == "admin"
    assert by["bob"]["dataset_count"] == 0 and by["bob"]["storage_bytes"] == 0
    assert _admin_users(db, p_search=f"-{tag}@", p_state="suspended")["total"] == 1
    assert _admin_users(db, p_search=f"-{tag}@", p_state="pending_deletion")["items"][0]["email"].startswith("carol")
    assert [i["email"].split("-")[0] for i in _admin_users(db, p_search=f"-{tag}@", p_role="admin")["items"]] == ["carol"]
    assert _admin_users(db, p_search=f"ALICE-{tag}")["total"] == 1                              # case-insensitive
    assert [i["email"].split("-")[0] for i in _admin_users(db, p_search=f"-{tag}@", p_sort="storage_desc")["items"]][0] == "alice"
    assert [i["email"].split("-")[0] for i in _admin_users(db, p_search=f"-{tag}@", p_sort="email_asc")["items"]] == ["alice", "bob", "carol"]
    page = _admin_users(db, p_search=f"-{tag}@", p_sort="email_asc", p_limit=2, p_offset=2)
    assert page["total"] == 3 and [i["email"].split("-")[0] for i in page["items"]] == ["carol"]
    one = _admin_users(db, p_id=users["alice"])
    assert one["total"] == 1 and one["items"][0]["id"] == users["alice"]
    assert _admin_users(db, p_id=str(uuid.uuid4()))["items"] == []


def test_admin_users_search_treats_like_wildcards_literally(db, users):
    assert _admin_users(db, p_search="%")["total"] == 0 and _admin_users(db, p_search="_")["total"] == 0
    assert _admin_users(db, p_search="\\")["total"] == 0
    assert _admin_users(db, p_search="' or 1=1 --")["total"] == 0


# ------------------------------------------------------------------------------------------------ admin_datasets (0007)
def _admin_datasets(db, **kw):
    args = {"p_search": None, "p_status": None, "p_owner": None, "p_sort": "created_desc", "p_limit": 25, "p_offset": 0, "p_id": None, **kw}
    with db.as_user(None, "service_role") as c:
        return c.execute("select admin_datasets(%(p_search)s, %(p_status)s, %(p_owner)s::uuid, %(p_sort)s, %(p_limit)s, %(p_offset)s, %(p_id)s)", args).fetchone()[0]


def test_admin_datasets_is_service_role_only(db, users):
    for role, uid in (("authenticated", users["alice"]), ("anon", None)):
        with pytest.raises(E.InsufficientPrivilege):
            with db.as_user(uid, role) as c:
                c.execute("select admin_datasets()")


def test_admin_datasets_lists_everyones_datasets_with_owner_and_metadata_only(db, users):
    tag = users["tag"]
    a1, a2, b1 = make_dataset(db, users["alice"], f"sales-{tag}.csv"), make_dataset(db, users["alice"], f"hr_{tag}.csv"), make_dataset(db, users["bob"], f"ops-{tag}.csv")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 5000, \"rows\" = 100, \"columns\" = 7, status = 'ready', analyzed_at = now(), analysis_version = 1, sample_size = 50000 where id = %s", (a1,))
        c.execute("update datasets set size_bytes = 900, \"rows\" = 10, \"columns\" = 3, status = 'failed', error = '{\"title\": \"Could not parse\", \"detail\": \"secret detail\"}' where id = %s", (a2,))
        c.execute("update datasets set size_bytes = 70, \"rows\" = 5, \"columns\" = 2 where id = %s", (b1,))
        c.execute("update datasets set load_report = '{\"columns_seen\": [\"salary\"]}' where id = %s", (a1,))
    res = _admin_datasets(db, p_search=f"{tag}")
    names = {i["name"]: i for i in res["items"]}
    assert set(names) == {f"sales-{tag}.csv", f"hr_{tag}.csv", f"ops-{tag}.csv"} and res["total"] == 3 and res["total_bytes"] == 5970
    s = names[f"sales-{tag}.csv"]
    assert (s["size_bytes"], s["rows"], s["columns"], s["status"], s["analysis_version"]) == (5000, 100, 7, "ready", 1)
    assert s["owner"]["email"].startswith("alice-") and s["owner"]["id"] == users["alice"] and s["file_type"] == "csv"
    assert names[f"ops-{tag}.csv"]["owner"]["email"].startswith("bob-")
    assert names[f"hr_{tag}.csv"]["error_title"] == "Could not parse"
    assert "secret detail" not in str(res) and "salary" not in str(res) and "load_report" not in str(res) and "error" not in {k for i in res["items"] for k in i}


def test_admin_datasets_search_filter_sort_page_and_detail(db, users):
    tag = users["tag"]
    ids = [make_dataset(db, users["alice"], f"b-{tag}.csv"), make_dataset(db, users["alice"], f"a-{tag}.csv"), make_dataset(db, users["carol"], f"c-{tag}.csv")]
    with db.admin() as c:
        for i, (sz, rw) in zip(ids, ((300, 1), (100, 9), (200, 5))):
            c.execute("update datasets set size_bytes = %s, \"rows\" = %s where id = %s", (sz, rw, i))
        c.execute("update datasets set status = 'ready' where id = %s", (ids[0],))
    names = lambda r: [i["name"].split("-")[0] for i in r["items"]]
    assert names(_admin_datasets(db, p_search=tag, p_sort="name_asc")) == ["a", "b", "c"]
    assert names(_admin_datasets(db, p_search=tag, p_sort="size_desc")) == ["b", "c", "a"]
    assert names(_admin_datasets(db, p_search=tag, p_sort="rows_desc")) == ["a", "c", "b"]
    assert names(_admin_datasets(db, p_search=tag, p_sort="owner_asc"))[-1] == "c"
    assert names(_admin_datasets(db, p_search=tag, p_status="ready")) == ["b"]
    assert sorted(names(_admin_datasets(db, p_search=tag, p_owner=users["alice"]))) == ["a", "b"]
    assert _admin_datasets(db, p_search=f"alice-{tag}")["total"] >= 2                           # matches the OWNER's email too
    pg_ = _admin_datasets(db, p_search=tag, p_sort="name_asc", p_limit=2, p_offset=2)
    assert pg_["total"] == 3 and names(pg_) == ["c"]
    one = _admin_datasets(db, p_id=ids[1])
    assert one["total"] == 1 and one["items"][0]["id"] == ids[1] and _admin_datasets(db, p_id="nope")["items"] == []
    for wild in ("%", "__", "_%", "\\", "' or 1=1 --"):
        assert _admin_datasets(db, p_search=wild)["total"] == 0


def test_admin_datasets_counts_shares_without_naming_recipients(db, users):
    ds = make_dataset(db, users["alice"], "shared.csv")
    share(db, users["alice"], ds, f"bob-{users['tag']}@example.com", users["bob"], "viewer")
    share(db, users["alice"], ds, f"carol-{users['tag']}@example.com", users["carol"], "editor")
    it = _admin_datasets(db, p_id=ds)["items"][0]
    assert it["shares"] == {"viewers": 1, "editors": 1} and f"bob-{users['tag']}@example.com" not in str(it)


def test_deleting_a_dataset_releases_storage_and_cleans_dependents_but_keeps_analysis_history(db, users):
    ds = make_dataset(db, users["alice"], "gone.csv")
    share(db, users["alice"], ds, f"bob-{users['tag']}@example.com", users["bob"], "viewer")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 4000 where id = %s", (ds,))
        c.execute("insert into analyses (dataset_id, user_id, kind, status) values (%s, %s, 'pipeline', 'success')", (ds, users["alice"]))
    before = _admin_users_usage(db, users["alice"])
    with db.admin() as c:
        c.execute("delete from datasets where id = %s", (ds,))
        assert c.execute("select count(*) from dataset_shares where dataset_id = %s", (ds,)).fetchone()[0] == 0          # shares go with it
        assert c.execute("select count(*) from share_invitations where dataset_id = %s", (ds,)).fetchone()[0] == 0
        assert c.execute("select count(*), count(dataset_id) from analyses where user_id = %s", (users["alice"],)).fetchone() == (1, 0)   # usage history stays, unlinked
    after = _admin_users_usage(db, users["alice"])
    assert before["storage_bytes"] - after["storage_bytes"] == 4000 and before["dataset_count"] - after["dataset_count"] == 1
    assert _admin_datasets(db, p_id=ds)["items"] == []


def _admin_users_usage(db, uid):
    with db.as_user(None, "service_role") as c:
        return c.execute("select admin_users(null, null, null, 'created_desc', 1, 0, %s::uuid)", (uid,)).fetchone()[0]["items"][0]


# ------------------------------------------------------------------------------------------------ admin_storage_* (0008)
def _storage_users(db, **kw):
    args = {"p_search": None, "p_state": None, "p_usage": None, "p_sort": "used_desc", "p_limit": 25, "p_offset": 0, "p_id": None, **kw}
    with db.as_user(None, "service_role") as c:
        return c.execute("select admin_storage_users(%(p_search)s, %(p_state)s, %(p_usage)s, %(p_sort)s, %(p_limit)s, %(p_offset)s, %(p_id)s::uuid)", args).fetchone()[0]


def _set_default_mb(db, mb):
    with db.admin() as c:
        c.execute("update platform_settings set default_storage_quota_mb = %s where id = 1", (mb,))


def test_admin_storage_functions_are_service_role_only(db, users):
    for role, uid in (("authenticated", users["alice"]), ("anon", None)):
        for sql in ("select admin_storage_overview()", "select admin_storage_users()"):
            with pytest.raises(E.InsufficientPrivilege):
                with db.as_user(uid, role) as c:
                    c.execute(sql)


def test_users_cannot_change_their_own_quota_or_the_default(db, users):
    with pytest.raises(E.InsufficientPrivilege):
        with db.as_user(users["alice"]) as c:
            c.execute("update profiles set storage_quota_bytes = 999999999999 where id = %s", (users["alice"],))
    with pytest.raises(E.InsufficientPrivilege):
        with db.as_user(users["alice"]) as c:
            c.execute("update platform_settings set default_storage_quota_mb = 999999")


def test_effective_quota_percentage_and_filters(db, users):
    tag = users["tag"]
    for who, size in (("alice", 900), ("bob", 100)):
        ds = make_dataset(db, users[who], f"{who}.csv")
        with db.admin() as c:
            c.execute("update datasets set size_bytes = %s where id = %s", (size, ds))
    _set_default_mb(db, 1)                                  # 1 MiB default
    with db.admin() as c:
        c.execute("update profiles set storage_quota_bytes = 1000 where id = %s", (users["alice"],))     # alice: individual 1000 B, 90% used
        c.execute("update profiles set storage_quota_bytes = 0 where id = %s", (users["carol"],))        # carol: no uploads allowed
    try:
        by = {i["email"].split("-")[0]: i for i in _storage_users(db, p_search=f"-{tag}@")["items"]}
        a, b, c_ = by["alice"], by["bob"], by["carol"]
        assert a["effective_quota_bytes"] == 1000 and a["quota_source"] == "individual" and a["percent_used"] == 90.0 and not a["at_limit"]
        assert b["effective_quota_bytes"] == 1048576 and b["quota_source"] == "default" and b["individual_quota_bytes"] is None and b["percent_used"] == 0.0
        assert c_["effective_quota_bytes"] == 0 and c_["at_limit"] and c_["percent_used"] is None
        names = lambda **k: {i["email"].split("-")[0] for i in _storage_users(db, p_search=f"-{tag}@", **k)["items"]}
        assert names(p_usage="near_limit") == {"alice"} and names(p_usage="at_limit") == {"carol"} and names(p_usage="custom") == {"alice", "carol"}
        assert names(p_usage="empty") == {"carol"}
        order = [i["email"].split("-")[0] for i in _storage_users(db, p_search=f"-{tag}@", p_sort="percent_desc")["items"]]
        assert order[0] == "alice"
        # a default of 0 means "no limit"; individual quotas still win
        _set_default_mb(db, 0)
        by = {i["email"].split("-")[0]: i for i in _storage_users(db, p_search=f"-{tag}@")["items"]}
        assert by["bob"]["effective_quota_bytes"] is None and by["bob"]["quota_source"] == "unlimited" and by["bob"]["percent_used"] is None
        assert by["alice"]["effective_quota_bytes"] == 1000
        assert names(p_usage="unlimited") == {"bob"}
        # one user / bad search wildcards
        assert _storage_users(db, p_id=users["bob"])["total"] == 1
        assert _storage_users(db, p_search="%")["total"] == 0
    finally:
        _set_default_mb(db, 2000)


def test_admin_storage_overview_counts_real_rows(db, users):
    ds = make_dataset(db, users["bob"], "big.csv")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 5000 where id = %s", (ds,))
    with db.as_user(None, "service_role") as c:
        o = c.execute("select admin_storage_overview(30)").fetchone()[0]
        direct = c.execute("select coalesce(sum(size_bytes), 0) from datasets").fetchone()[0]
    assert o["used_bytes"] == direct >= 5000 and o["users_consuming"] >= 1 and o["users_total"] >= 3
    assert len(o["by_day"]) == 30 and o["by_day"][-1]["cumulative_bytes"] == direct and o["by_day"][-1]["uploaded_bytes"] >= 5000
    assert o["by_day"][0]["cumulative_bytes"] <= o["by_day"][-1]["cumulative_bytes"]
    assert o["default_quota_bytes"] == 2000 * 1048576 and o["allocated_bytes"] >= o["default_quota_bytes"]
    # deleting the dataset releases the accounting immediately
    with db.admin() as c:
        c.execute("delete from datasets where id = %s", (ds,))
    with db.as_user(None, "service_role") as c:
        assert c.execute("select (admin_storage_overview(30))->>'used_bytes'").fetchone()[0] == str(int(direct) - 5000)


# ------------------------------------------------------------------------------------------------ platform feature switches (0009)
def test_feature_switches_exist_default_on_and_are_not_writable_by_users(db, users):
    with db.as_user(users["alice"]) as c:                                  # readable by signed-in users (the app needs them)
        row = c.execute("select ai_analyst_enabled, report_export_enabled, demo_enabled, registration_enabled, google_auth_enabled from platform_settings").fetchone()
    assert all(v is True for v in row)
    for col in ("ai_analyst_enabled", "report_export_enabled", "demo_enabled", "registration_enabled", "maintenance_mode", "max_upload_mb"):
        with pytest.raises(E.InsufficientPrivilege):
            with db.as_user(users["alice"]) as c:
                c.execute(f"update platform_settings set {col} = {col}")
    with pytest.raises(E.InsufficientPrivilege):
        with db.as_user(None, "anon") as c:
            c.execute("select * from platform_settings")


def test_closing_registration_stops_new_accounts_but_not_existing_sign_ins(db, users):
    with db.admin() as c:
        c.execute("update platform_settings set registration_enabled = false where id = 1")
    try:
        with pytest.raises(psycopg.Error, match="registration_disabled"):
            with db.admin() as c:
                c.execute("insert into auth.users (id, email) values (gen_random_uuid(), %s)", (f"late-{users['tag']}@x.test",))
        with db.as_user(users["alice"]) as c:                               # an existing user is unaffected
            assert c.execute("select count(*) from profiles where id = %s", (users["alice"],)).fetchone()[0] == 1
    finally:
        with db.admin() as c:
            c.execute("update platform_settings set registration_enabled = true where id = 1")


# ------------------------------------------------------------------------------------------------ admin_monitoring_platform (0010)
def _monitoring(db, since="now() - interval '24 hours'", bucket="hour", online=300):
    with db.as_user(None, "service_role") as c:
        return c.execute(f"select admin_monitoring_platform({since}, %s, %s)", (bucket, online)).fetchone()[0]


def test_admin_monitoring_function_is_service_role_only(db, users):
    for role, uid in (("authenticated", users["alice"]), ("anon", None)):
        with pytest.raises(E.InsufficientPrivilege):
            with db.as_user(uid, role) as c:
                c.execute("select admin_monitoring_platform(now() - interval '1 hour', 'hour', 300)")


def test_admin_monitoring_counts_real_rows_and_invents_no_history(db, users):
    ok = make_dataset(db, users["alice"], "m-ok.csv")
    bad = make_dataset(db, users["alice"], "m-bad.csv")
    old = make_dataset(db, users["alice"], "m-old.csv")
    with db.admin() as c:
        c.execute("update datasets set size_bytes = 500, status = 'ready', analyzed_at = created_at + interval '4 seconds' where id = %s", (ok,))
        c.execute("update datasets set size_bytes = 300, status = 'failed' where id = %s", (bad,))
        c.execute("update datasets set created_at = now() - interval '10 days', analyzed_at = now() - interval '10 days' where id = %s", (old,))
        c.execute("insert into activity_events (actor_id, event_type) values (%s, 'dataset.uploaded')", (users["alice"],))
        c.execute("update profiles set last_seen_at = now() where id = %s", (users["alice"],))
    o = _monitoring(db)
    w, n = o["window"], o["now"]
    assert w["uploads"] >= 2 and w["analyses_ready"] >= 1 and w["analyses_failed"] >= 1 and w["upload_bytes"] >= 800
    with db.admin() as c:   # (other tests share this database, so compare with an independent query over the same window)
        avg, = c.execute("select round(avg(extract(epoch from (analyzed_at - created_at)))::numeric, 2) from datasets where analyzed_at >= now() - interval '24 hours'").fetchone()
    assert float(w["analysis_seconds_avg"]) == pytest.approx(float(avg), abs=0.05) and 0 < float(w["analysis_seconds_p95"]) <= 4.01 and w["analysis_seconds_p95"] >= w["analysis_seconds_p50"]
    assert n["online_users"] >= 1 and n["users_active"] >= 3 and o["database"]["size_bytes"] > 0 and o["database"]["connections"] >= 1
    assert o["database"]["rows"]["datasets"] >= 3 and o["bucket"] == "hour"
    # the series: contiguous hourly buckets up to now, and the 10-day-old dataset is NOT in a 24 h window
    s = o["series"]
    assert 24 <= len(s) <= 26 and sum(x["uploads"] for x in s) == w["uploads"] and sum(x["analyses_failed"] for x in s) == w["analyses_failed"]
    assert sum(x["active_users"] for x in s) >= 1
    # a longer window with day buckets does include it; nothing before the rows exist is invented (empty days are 0)
    d = _monitoring(db, since="now() - interval '30 days'", bucket="day")
    assert d["bucket"] == "day" and 30 <= len(d["series"]) <= 32 and d["window"]["uploads"] >= w["uploads"] + 1
    assert sum(1 for x in d["series"] if x["uploads"] == 0) >= 20


def test_admin_monitoring_window_is_capped_and_returns_no_names_or_emails(db, users):
    make_dataset(db, users["alice"], "classified-name.csv")
    o = _monitoring(db, since="now() - interval '5 years'", bucket="day")
    assert len(o["series"]) <= 33
    blob = str(o)
    assert "classified-name" not in blob and "@example.com" not in blob and "storage_path" not in blob


def test_admin_monitoring_flags_stuck_analyses(db, users):
    stuck = make_dataset(db, users["alice"], "stuck.csv")
    with db.admin() as c:
        c.execute("update datasets set status = 'analyzing', created_at = now() - interval '2 hours' where id = %s", (stuck,))
    n = _monitoring(db)["now"]
    assert n["analyzing"] >= 1 and n["stuck_analyzing"] >= 1


def test_design_checks_pass_on_the_real_schema_and_fail_when_it_drifts(db):
    from app.admin.permissions import database_checks
    with db.admin() as c:
        data = c.execute("select public.admin_permissions_introspect()").fetchone()[0]
    res = {x["key"]: x["status"] for x in database_checks(data)}
    assert res and set(res.values()) == {"pass"}, [x for x in database_checks(data) if x["status"] != "pass"]
    try:
        with db.admin() as c:
            c.execute("grant update (role) on public.profiles to authenticated")
            drift = c.execute("select public.admin_permissions_introspect()").fetchone()[0]
        assert {x["key"]: x["status"] for x in database_checks(drift)}["profile_columns"] == "fail"
    finally:
        with db.admin() as c:
            c.execute("revoke update (role) on public.profiles from authenticated")
