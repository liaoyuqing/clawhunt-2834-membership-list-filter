from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import Principal, get_principal, get_today
from app.schemas import MembershipListResponse
from app.services.memberships import MembershipFilters, list_memberships

router = APIRouter(prefix="/api/crm", tags=["crm-memberships"])


@router.get("/memberships", response_model=MembershipListResponse)
def get_memberships(
    status: list[str] | None = Query(default=None, description="Repeatable status filter"),
    tier: list[str] | None = Query(default=None, description="Repeatable tier filter"),
    company_id: str | None = Query(default=None),
    site_id: str | None = Query(default=None),
    start_from: date | None = Query(default=None),
    start_to: date | None = Query(default=None),
    end_from: date | None = Query(default=None),
    end_to: date | None = Query(default=None),
    expiring_within_days: int | None = Query(default=None, description="30, 60 or 90"),
    has_renewal: bool | None = Query(default=None),
    seat_min: int | None = Query(default=None, ge=0),
    seat_max: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None, max_length=100),
    sort: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_principal),
    today: date = Depends(get_today),
) -> MembershipListResponse:
    filters = MembershipFilters(
        status=status,
        tier=tier,
        company_id=company_id,
        site_id=site_id,
        start_from=start_from,
        start_to=start_to,
        end_from=end_from,
        end_to=end_to,
        expiring_within_days=expiring_within_days,
        has_renewal=has_renewal,
        seat_min=seat_min,
        seat_max=seat_max,
        q=q,
    )
    try:
        return list_memberships(
            db,
            org_id=principal.org_id,
            today=today,
            filters=filters,
            page=page,
            page_size=page_size,
            sort=sort,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc