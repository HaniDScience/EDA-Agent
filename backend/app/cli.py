"""Operator commands, run on a trusted machine with the service-role key in the environment.

    python -m app.cli grant-admin  --email you@example.com
    python -m app.cli revoke-admin --email you@example.com
    python -m app.cli import-local --owner-email you@example.com     (copies projects from local SQLite/files onto that account)

There is no HTTP route that can make someone an administrator, and signup cannot either: the first administrator is created
here, after that person has registered normally. Nothing is hard-coded.
"""
from __future__ import annotations

import argparse
import sys

from app.core.config import get_settings
from app.persistence.projects import ProjectRecord
from app.supabase.rest import SupabaseRest, SupabaseError


def _rest() -> SupabaseRest:
    s = get_settings()
    if s.auth_mode != "supabase" or not (s.supabase_url and s.supabase_service_role_key):
        raise SystemExit("Set AUTH_MODE=supabase, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in the environment first.")
    return SupabaseRest(s.supabase_url, s.supabase_anon_key, s.supabase_service_role_key)


def set_role(rest: SupabaseRest, email: str, role: str, pinned: str = "") -> str:
    """Change one user's platform role. Returns the user id. The user must already have registered."""
    if role not in {"admin", "client"}:
        raise ValueError("role must be admin or client")
    if role == "admin" and pinned and email.strip().lower() != pinned.strip().lower():
        raise ValueError(f"Only the designated super admin ({pinned}) can be made an administrator (SUPER_ADMIN_EMAIL).")
    rows = rest.select("profiles", {"select": "id,email,role,status", "email": f"eq.{email.strip().lower()}", "limit": "1"}, service=True)
    if not rows:
        raise SupabaseError("No such user", f"{email} has not registered yet.", "Ask them to sign up first, then run this again.", status=404)
    uid = rows[0]["id"]
    rest.update("profiles", {"id": f"eq.{uid}"}, {"role": role}, service=True)
    rest.insert("activity_events", {"actor_id": None, "event_type": "admin.role_granted" if role == "admin" else "admin.role_revoked",
                                    "entity_type": "user", "entity_id": uid, "metadata": {"via": "cli"}}, service=True)
    return uid


def import_local(rest: SupabaseRest, owner_email: str, data_dir, log=print) -> dict[str, int]:
    """Copy every local project (SQLite row + dataset + saved analysis) onto one real account.

    Idempotent (ids already in Supabase are skipped) and non-destructive (the local files are left exactly as they were, so a
    failed import can simply be run again; delete them yourself once you have checked the result)."""
    from pathlib import Path
    from app.persistence.artifacts import ArtifactStore
    from app.persistence.db import Database
    from app.persistence.projects import ProjectRepository
    from app.persistence.supabase_store import SupabaseArtifactStore, SupabaseProjectRepository

    rows = rest.select("profiles", {"select": "id,status", "email": f"eq.{owner_email.strip().lower()}", "limit": "1"}, service=True)
    if not rows:
        raise SupabaseError("No such user", f"{owner_email} has not registered yet.", "Register that account first, then import.", status=404)
    owner = rows[0]["id"]
    root = Path(data_dir)
    if not (root / "projects.sqlite3").exists():
        raise SystemExit(f"No local projects found in {root}.")
    local = ProjectRepository(Database(root / "projects.sqlite3"))
    files = ArtifactStore(root / "projects")
    remote = SupabaseProjectRepository(rest)
    store = SupabaseArtifactStore(rest, lambda pid: (lambda r: r.owner_id if r else None)(remote.get(pid)))
    done = {"imported": 0, "skipped": 0, "incomplete": 0}
    for rec in local.list("local-user"):
        if remote.get(rec.id) is not None:
            done["skipped"] += 1
            continue
        if not files.exists(rec.id):
            done["incomplete"] += 1
            log(f"skipped {rec.id}: its dataset file is missing locally")
            continue
        rec.owner_id = owner
        rec.size_bytes = (files.project_dir(rec.id) / "dataset.csv.gz").stat().st_size
        want_ready = rec.status == "ready" and (files.project_dir(rec.id) / "analysis.json.gz").is_file()
        remote.create(ProjectRecord(**{**rec.__dict__, "status": "analyzing"}))
        try:
            store.save_dataset(rec.id, files.load_dataset(rec.id))
            if want_ready:
                store.save_bundle(rec.id, files.load_bundle(rec.id))
                remote.mark_ready(rec.id, rec.analysis_version, rec.sample_size)
            else:  # anything not cleanly finished is recomputed from the data the first time it is opened
                remote._patch(rec.id, {"status": "interrupted"})
        except Exception:
            store.delete(rec.id)
            remote.delete(rec.id)  # no half-imported project is left behind
            raise
        rest.insert("activity_events", {"actor_id": owner, "event_type": "dataset.imported", "entity_type": "dataset", "entity_id": rec.id}, service=True)
        done["imported"] += 1
    return done


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("grant-admin", "revoke-admin"):
        sub.add_parser(name).add_argument("--email", required=True)
    sub.add_parser("purge-accounts", help="permanently delete accounts whose 30-day grace period has ended")
    imp = sub.add_parser("import-local")
    imp.add_argument("--owner-email", required=True)
    args = p.parse_args(argv)
    if args.cmd == "purge-accounts":
        from app.admin.purge import purge_due_accounts
        from app.persistence.supabase_store import SupabaseArtifactStore, SupabaseProjectRepository
        rest = _rest()
        repo = SupabaseProjectRepository(rest)
        store = SupabaseArtifactStore(rest, lambda pid: (lambda r: r.owner_id if r else None)(repo.get(pid)))
        res = purge_due_accounts(rest, repo, store, log=lambda m: print(m, file=sys.stderr))
        print(f"purged {res['purged']} account(s), removed {res['datasets_removed']} dataset(s), failed {res['failed']}.")
        return 1 if res["failed"] else 0
    if args.cmd == "import-local":
        try:
            res = import_local(_rest(), args.owner_email, get_settings().data_path)
        except SupabaseError as exc:
            print(f"error: {exc.title}: {exc.detail} {exc.hint}".strip(), file=sys.stderr)
            return 1
        print(f"imported {res['imported']}, already there {res['skipped']}, skipped {res['incomplete']}. Local files were left untouched.")
        return 0
    try:
        uid = set_role(_rest(), args.email, "admin" if args.cmd == "grant-admin" else "client", get_settings().super_admin)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except SupabaseError as exc:
        print(f"error: {exc.title}: {exc.detail} {exc.hint}".strip(), file=sys.stderr)
        return 1
    print(f"{args.email} ({uid}) is now {'an administrator' if args.cmd == 'grant-admin' else 'a client'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
