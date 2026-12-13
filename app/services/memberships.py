from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import Company, Membership
from app.schemas import Facets, MembershipItem, MembershipListResponse

EXPIRING_DAYS = (30, 60, 90)

# Whitelisted sort keys and their SQL expressions. Any other value is rejected
# with HTTP 422 instead of being passed through to the database.
SORT_COLUMNS = {
    "end_date": (Membership.end_date, "asc"),
    "-end_date": (Membership.end_date, "desc"),
    "start_date": (Membership.start_date, "asc"),
    "-start_date": (Membership.start_date, "desc"),
    "annual_fee_fen": (Membership.annual_fee_fen, "asc"),
    "-annual_fee_fen": (Membership.annual_fee_fen, "desc"),
    "company_name": (Company.name, "asc"),
    "-company_name": (Company.name, "desc"),
}


@dataclass
class MembershipFilters:
    status: list[str] | None = None
    tier: list[str] | None = None
    company_id: str | None = None
    site_id: str | None = None
    start_from: date | None = None
    start_to: date | None = None
    end_from: date | None = None
    end_to: date | None = None
    expiring_within_days: int | None = None
    has_renewal: bool | None = None
    seat_min: int | None = None
    seat_max: int | None = None
    q: str | None = None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _build_conditions(
    filters: MembershipFilters, *, org_id: str, today: date, dialect: str
) -> list:
    if filters.start_from and filters.start_to and filters.start_from > filters.start_to:
        raise ValueError("start_from must be on or before start_to")
    if filters.end_from and filters.end_to and filters.end_from > filters.end_to:
        raise ValueError("end_from must be on or before end_to")
    if filters.seat_min is not None and filters.seat_max is not None and filters.seat_min > filters.seat_max:
        raise ValueError("seat_min must be less than or equal to seat_max")

    conditions = [
        Membership.org_id == org_id,
        Membership.deleted_at.is_(None),
    ]

    if filters.status:
        conditions.append(Membership.status.in_(sorted(set(filters.status))))
    if filters.tier:
        conditions.append(Membership.tier.in_(sorted(set(filters.tier))))
    if filters.company_id:
        conditions.append(Membership.company_id == filters.company_id)
    if filters.site_id:
        conditions.append(Membership.site_id == filters.site_id)
    if filters.start_from:
        conditions.append(Membership.start_date >= filters.start_from)
    if filters.start_to:
        conditions.append(Membership.start_date <= filters.start_to)
    if filters.end_from:
        conditions.append(Membership.end_date >= filters.end_from)
    if filters.end_to:
        conditions.append(Membership.end_date <= filters.end_to)

    if filters.expiring_within_days is not None:
        if filters.expiring_within_days not in EXPIRING_DAYS:
            raise ValueError("expiring_within_days must be one of 30, 60, 90")
        conditions.extend(
            [
                Membership.end_date >= today,
                Membership.end_date <= today + timedelta(days=filters.expiring_within_days),
                Membership.status != "terminated",
            ]
        )

    if filters.has_renewal is not None:
        renewal = aliased(Membership)
        renewal_exists = (
            select(renewal.id)
            .where(
                renewal.renewal_of_id == Membership.id,
                renewal.org_id == org_id,
                renewal.deleted_at.is_(None),
            )
            .exists()
        )
        conditions.append(renewal_exists if filters.has_renewal else ~renewal_exists)

    if filters.seat_min is not None:
        conditions.append(Membership.seat_count >= filters.seat_min)
    if filters.seat_max is not None:
        conditions.append(Membership.seat_count <= filters.seat_max)

    if filters.q:
        keyword = filters.q.strip()
        if keyword:
            pattern = f"%{_escape_like(keyword)}%"
            name_match = Company.name.ilike(pattern, escape="\\")
            if dialect == "postgresql":
                # pg_trgm powers fuzzy recall; ILIKE keeps exact substrings.
                name_match = or_(name_match, Company.name.op("%")(keyword))
            conditions.append(name_match)

    return conditions


def _order_by(sort: str | None, *, expiring: bool):
    key = sort or ("end_date" if expiring else "-start_date")
    if key not in SORT_COLUMNS:
        raise ValueError(
            "sort must be one of: " + ", ".join(sorted(SORT_COLUMNS))
        )
    column, direction = SORT_COLUMNS[key]
    order = column.asc() if direction == "asc" else column.desc()
    # Stable tiebreaker so pagination never skips or repeats a row.
    return [order, Membership.id.asc()]


def list_memberships(
    db: Session,
    *,
    org_id: str,
    today: date,
    filters: MembershipFilters,
    page: int,
    page_size: int,
    sort: str | None,
) -> MembershipListResponse:
    dialect = db.get_bind().dialect.name
    conditions = _build_conditions(
        filters, org_id=org_id, today=today, dialect=dialect
    )
    order_by = _order_by(sort, expiring=filters.expiring_within_days is not None)

    company_join = and_(
        Membership.company_id == Company.id,
        Company.org_id == Membership.org_id,
        Company.deleted_at.is_(None),
    )

    total = db.scalar(
        select(func.count())
        .select_from(Membership)
        .join(Company, company_join)
        .where(*conditions)
    ) or 0

    status_rows = db.execute(
        select(Membership.status, func.count())
        .select_from(Membership)
        .join(Company, company_join)
        .where(*conditions)
        .group_by(Membership.status)
    ).all()
    tier_rows = db.execute(
        select(Membership.tier, func.count())
        .select_from(Membership)
        .join(Company, company_join)
        .where(*conditions)
        .group_by(Membership.tier)
    ).all()
    facets = Facets(
        status=dict(sorted((row[0], row[1]) for row in status_rows)),
        tier=dict(sorted((row[0], row[1]) for row in tier_rows)),
    )

    rows = db.execute(
        select(Membership, Company.name)
        .join(Company, company_join)
        .where(*conditions)
        .order_by(*order_by)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()

    renewal_ids: dict[str, str] = {}
    ids = [membership.id for membership, _ in rows]
    if ids:
        renewal_rows = db.execute(
            select(Membership.renewal_of_id, Membership.id)
            .where(
                Membership.renewal_of_id.in_(ids),
                Membership.org_id == org_id,
                Membership.deleted_at.is_(None),
            )
            .order_by(Membership.created_at.desc(), Membership.id.asc())
        ).all()
        for parent_id, renewal_id in renewal_rows:
            renewal_ids.setdefault(parent_id, renewal_id)

    items = [
        MembershipItem(
            id=membership.id,
            company_id=membership.company_id,
            company_name=company_name,
            tier=membership.tier,
            start_date=membership.start_date,
            end_date=membership.end_date,
            days_to_end=(membership.end_date - today).days,
            status=membership.status,
            seat_count=membership.seat_count,
            annual_fee_fen=membership.annual_fee_fen,
            renewal_id=renewal_ids.get(membership.id),
        )
        for membership, company_name in rows
    ]

    return MembershipListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size) if total else 0,
        facets=facets,
    )