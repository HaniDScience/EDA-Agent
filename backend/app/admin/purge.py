"""Permanent deletion of accounts whose grace period has ended. Run it from a scheduled job (Render cron): `python -m app.cli purge-accounts`.

Per account: (1) an audit entry is written, (2) every dataset the account owns is removed (files, then rows), (3) the Supabase
Auth user is deleted, which cascades the profile and its shares. Audit and activity rows are kept with the actor cleared by the
database (ON DELETE SET NULL); the audit entries only ever contain the user id, never the email. Re-running after a failure is
safe: whatever is already gone is skipped, and the account stays pending until step 3 succeeds.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable


def purge_due_accounts(rest, repo, store, *, now: datetime | None = None, log: Callable[[str], None] = print) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    due = rest.select("profiles", {"select": "id,deletion_scheduled_for", "status": "eq.suspended", "deletion_scheduled_for": f"lt.{now.isoformat()}"}, service=True)
    done = {"purged": 0, "datasets_removed": 0, "failed": 0}
    for row in due:
        uid = row["id"]
        try:
            owned = repo.list(uid)
            rest.insert("activity_events", {"actor_id": None, "event_type": "admin.accounts.purge", "entity_type": "user", "entity_id": uid,
                                            "metadata": {"datasets_removed": len(owned), "scheduled_for": str(row["deletion_scheduled_for"])[:10]}}, service=True)
            for rec in owned:
                store.delete(rec.id)
                repo.delete(rec.id)
                done["datasets_removed"] += 1
            rest.request("DELETE", f"/auth/v1/admin/users/{uid}", service=True)
            done["purged"] += 1
        except Exception as exc:  # keep going: one broken account must not block the rest
            done["failed"] += 1
            log(f"could not purge {uid}: {type(exc).__name__}")
    return done
