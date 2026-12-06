"""Real-PostgreSQL harness for the Supabase migrations.

Starts a throw-away local cluster, builds the parts of Supabase the migrations rely on (auth/storage schemas, the three
API roles and Supabase's permissive default grants) and applies supabase/migrations/*.sql in order. Skipped when no
PostgreSQL server binaries are installed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
PG_BIN = next((p for p in Path("/usr/lib/postgresql").glob("*/bin") if (p / "initdb").exists()), None)
MIGRATIONS = Path(os.environ.get("EDA_MIGRATIONS_DIR") or Path(__file__).resolve().parents[3] / "supabase" / "migrations")

SUPABASE_STUB = """
create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
create extension if not exists pgcrypto;
create schema auth; create schema storage;
create table auth.users (id uuid primary key default gen_random_uuid(), email text unique, email_confirmed_at timestamptz,
                         raw_app_meta_data jsonb not null default '{}', raw_user_meta_data jsonb not null default '{}');
create function auth.uid() returns uuid language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''), (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'))::uuid $$;
create function auth.role() returns text language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claim.role', true), ''), (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role'))::text $$;
create table storage.buckets (id text primary key, name text, public boolean default false);
create table storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text references storage.buckets(id), name text, owner uuid);
alter table storage.objects enable row level security;
create function storage.foldername(name text) returns text[] language sql immutable as $$
  select (string_to_array(name, '/'))[1:array_length(string_to_array(name, '/'), 1) - 1] $$;
grant usage on schema public, auth, storage to anon, authenticated, service_role;
grant select on auth.users to authenticated;  -- (Supabase does not do this; SECURITY DEFINER code must not depend on it)
revoke select on auth.users from authenticated;
grant all on all tables in schema storage to service_role;
grant select, insert, delete on storage.objects to authenticated;
grant select on storage.buckets to authenticated;
-- Supabase's defaults: every new object in public is wide open to the API roles. The migrations must tighten this.
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
"""


@pytest.fixture(scope="session")
def pg_dsn():
    if PG_BIN is None or os.geteuid() != 0 and shutil.which("initdb") is None:
        pytest.skip("PostgreSQL server binaries are not installed")
    root = Path(tempfile.mkdtemp(prefix="eda_pg_"))
    shutil.chown(root, "postgres", "postgres") if os.geteuid() == 0 else None
    data, sock = root / "data", root / "sock"
    run = (lambda *a, **k: subprocess.run(["runuser", "-u", "postgres", "--", *a], check=True, capture_output=True, **k)) if os.geteuid() == 0 \
        else (lambda *a, **k: subprocess.run(list(a), check=True, capture_output=True, **k))
    sock.mkdir()
    if os.geteuid() == 0:
        shutil.chown(sock, "postgres", "postgres")
    run(str(PG_BIN / "initdb"), "-D", str(data), "--auth=trust", "-U", "postgres")
    # -l sends the server's output to a file; otherwise the daemon keeps our captured pipe open and run() never returns
    run(str(PG_BIN / "pg_ctl"), "-D", str(data), "-l", str(root / "pg.log"), "-o", f"-k {sock} -c listen_addresses='' -c fsync=off", "-w", "start")
    dsn = f"host={sock} dbname=postgres user=postgres"
    try:
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute("create database eda")
        dsn = f"host={sock} dbname=eda user=postgres"
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute(SUPABASE_STUB)
            for f in sorted(MIGRATIONS.glob("*.sql")):
                try:
                    c.execute(f.read_text())
                except Exception as exc:  # name the migration that failed
                    raise RuntimeError(f"migration {f.name} failed: {exc}") from exc
        yield dsn
    finally:
        run(str(PG_BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "stop")
        shutil.rmtree(root, ignore_errors=True)


class Db:
    """Helpers that mimic how Supabase evaluates a request: SET ROLE + request.jwt.claims."""

    def __init__(self, dsn: str):
        self.dsn = dsn

    def admin(self):
        return psycopg.connect(self.dsn, autocommit=True)

    def add_user(self, email: str, *, confirmed: bool = True, meta: dict | None = None, app_meta: dict | None = None) -> str:
        uid = str(uuid.uuid4())
        with self.admin() as c:
            c.execute("insert into auth.users (id, email, email_confirmed_at, raw_user_meta_data, raw_app_meta_data) values (%s, %s, %s, %s, %s)",
                      (uid, email, datetime.now(timezone.utc) if confirmed else None, json.dumps(meta or {}), json.dumps(app_meta or {})))
        return uid

    def set_admin(self, uid: str) -> None:
        with self.admin() as c:
            c.execute("update public.profiles set role = 'admin' where id = %s", (uid,))

    @contextmanager
    def as_user(self, uid: str | None, role: str = "authenticated"):
        """Connection acting as an API role. Always rolled back, so tests cannot leak state into each other."""
        conn = psycopg.connect(self.dsn, autocommit=False)
        try:
            claims = {"role": role, **({"sub": uid} if uid else {})}
            conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
            conn.execute(f"set local role {role}")
            yield conn
        finally:
            conn.rollback()
            conn.close()

    @contextmanager
    def committed(self, uid: str | None, role: str = "authenticated"):
        """Like as_user but commits, for setting up fixtures that later assertions read as another user."""
        conn = psycopg.connect(self.dsn, autocommit=False)
        try:
            conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"role": role, **({"sub": uid} if uid else {})}),))
            conn.execute(f"set local role {role}")
            yield conn
            conn.commit()
        finally:
            conn.close()


@pytest.fixture(scope="session")
def db(pg_dsn) -> Db:
    return Db(pg_dsn)
