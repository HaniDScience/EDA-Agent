"""Dataset authorization: the ONE place that decides whether a caller may touch a dataset.

Every route that reads or changes a dataset obtains it through AccessGateway.require(), which
  1. works out the caller's role on that dataset from the authoritative source (owner / share rows; never the URL, the
     request body, the token, or anything cached in memory),
  2. answers 404 (not 403) when the caller has no access at all, so ids cannot be probed,
  3. refuses with 403 when the role is too low for the operation, and
  4. only then fetches the data from memory or storage, and double-checks that the in-memory copy still has that owner.
Caches (analysis, charts, reports) live inside the Dataset object, so they can only be reached after this check.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.auth.principal import Principal
from app.core.dataset import Dataset
from app.projects.demo import DEMO_ID
from app.core.errors import DatasetNotFound, Forbidden, Unauthenticated

if TYPE_CHECKING:
    from app.api.context import AppContext

log = logging.getLogger("eda.access")
RANK = {"viewer": 1, "editor": 2, "owner": 3}


@dataclass(frozen=True)
class Granted:
    ds: Dataset
    role: str
    principal: Principal


def not_found() -> DatasetNotFound:
    # Identical for "does not exist" and "exists but is not yours".
    return DatasetNotFound("Dataset not found", "It may have been deleted, or you may not have access to it.", "Choose one of your projects or upload a file.")


class AccessGateway:
    def __init__(self, ctx: "AppContext"):
        self.ctx = ctx

    # The authoritative lookup. Reads ctx lazily so swapping the project service (e.g. in tests) is honoured.
    def role_for(self, user_id: str, ds_id: str) -> tuple[str, str] | None:
        projects = self.ctx.projects
        if projects is not None:
            return projects.repo.role_for(user_id, ds_id)
        ds = self.ctx.store.peek(ds_id)  # persistence off: the in-memory owner is all there is
        return ("owner", ds.owner_id) if ds is not None and ds.owner_id == user_id else None

    def authorize(self, principal: Principal, ds_id: str, need: str = "viewer") -> tuple[str, str | None]:
        """Decide access WITHOUT loading any data. Returns (role, authoritative owner id)."""
        if ds_id == DEMO_ID and self.ctx.demo is not None:
            self.ctx.feature("demo_enabled", "The demo dataset")
            if RANK[need] > RANK["viewer"]:
                raise Forbidden("The demo dataset is read-only", "Upload your own file to run new analyses.", "Sign in and upload a dataset.")
            return "viewer", None
        if principal.anonymous:
            raise Unauthenticated("Sign in to continue", "This request needs an account.", "Sign in and try again.")
        found = self.role_for(principal.user_id, ds_id)
        if found is None:
            raise not_found()
        role, owner = found
        if RANK[role] < RANK[need]:
            raise Forbidden(f"This needs {need} access", f"You have {role} access to this dataset.", "Ask the owner for a higher permission level." if role == "viewer" else "")
        return role, owner

    def require(self, principal: Principal, ds_id: str, need: str = "viewer") -> Granted:
        """authorize(), then fetch the dataset from memory or storage."""
        role, owner = self.authorize(principal, ds_id, need)
        if owner is None:  # the shared demo
            return Granted(self.ctx.demo.ensure(), role, principal)  # type: ignore[union-attr]
        ds = self.ctx.store.get_unchecked(ds_id)
        if ds.owner_id != owner:  # an in-memory copy that disagrees with the authoritative owner is never served
            log.error("dataset %s: in-memory owner differs from the stored owner; dropping the cached copy", ds_id)
            self.ctx.store.delete(ds_id)
            raise not_found()
        return Granted(ds, role, principal)
