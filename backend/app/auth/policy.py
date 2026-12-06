"""Declares, ON the dependency functions that actually enforce access, what each one enforces.

The permissions matrix (Admin > Roles & permissions) reads these tags off the real route table, so changing a route's `Depends(editor)` to
`Depends(viewer)` changes the matrix with it. The tags never grant or check anything themselves: the enforcement is the function they sit on.

kind:  public (no dependency)            anyone, signed in or not
       optional                          anonymous callers are let through (the public demo); signed-in callers are still checked
       signed_in                         needs a valid, active account
       dataset  + need viewer|editor|owner   needs that role ON THE DATASET in the URL (AccessGateway)
       super_admin                       needs the one pinned super-admin account
"""
from __future__ import annotations

from typing import Callable, TypeVar

F = TypeVar("F", bound=Callable)
KINDS = ("public", "optional", "signed_in", "dataset", "super_admin")
DATASET_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def authz(kind: str, need: str | None = None) -> Callable[[F], F]:
    assert kind in KINDS and (need is None or need in DATASET_RANK)

    def deco(fn: F) -> F:
        fn.__authz__ = {"kind": kind, "need": need}  # type: ignore[attr-defined]
        return fn
    return deco
