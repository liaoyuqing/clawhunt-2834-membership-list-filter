from datetime import date

from pydantic import BaseModel, Field


class MembershipItem(BaseModel):
    id: str
    company_id: str
    company_name: str
    tier: str
    start_date: date
    end_date: date
    days_to_end: int
    status: str
    seat_count: int
    annual_fee_fen: int
    renewal_id: str | None = None


class Facets(BaseModel):
    status: dict[str, int] = Field(default_factory=dict)
    tier: dict[str, int] = Field(default_factory=dict)


class MembershipListResponse(BaseModel):
    items: list[MembershipItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    facets: Facets