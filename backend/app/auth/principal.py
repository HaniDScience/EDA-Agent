"""Who is making a request."""
from __future__ import annotations

from dataclasses import dataclass

LOCAL_USER_ID = "local-user"   # the single user of AUTH_MODE=local
DEMO_OWNER_ID = "__demo__"     # owner of the shared, read-only demo dataset; not a real account and never a valid user id


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str = ""
    full_name: str = ""
    role: str = "client"       # client | admin  (from the profiles table, never from the token)
    anonymous: bool = False
    via_oauth: bool = False    # this session was started with an OAuth provider (Google), from the token's `amr` claim; never cached across tokens

    @property
    def is_admin(self) -> bool:
        return self.role == "admin" and not self.anonymous

    def to_api(self) -> dict:
        return {"id": self.user_id, "email": self.email, "full_name": self.full_name, "role": self.role, "anonymous": self.anonymous}


ANONYMOUS = Principal(user_id="", role="anonymous", anonymous=True)
