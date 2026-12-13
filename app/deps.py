from dataclasses import dataclass
from datetime import date

from fastapi import Header, HTTPException


@dataclass(frozen=True)
class Principal:
    """Identity resolved for one request.

    This is the S2-IAM integration point. The production deployment replaces
    this header based stub with the shared token verification middleware; the
    router only relies on Principal.org_id, so the swap needs no query changes.
    """

    org_id: str
    user_id: str


def get_principal(
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
) -> Principal:
    if not x_org_id:
        raise HTTPException(status_code=401, detail="X-Org-Id header is required")
    return Principal(org_id=x_org_id, user_id=x_user_id or "system")


def get_today() -> date:
    """Clock dependency; tests override it to freeze the reference date."""
    return date.today()