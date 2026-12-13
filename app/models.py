from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_uuid() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class AuditMixin:
    """Common audit columns required by the platform convention."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    created_by: Mapped[str | None] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Company(AuditMixin, Base):
    __tablename__ = "crm_companies"

    name: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        Index("ix_crm_companies_org_name", "org_id", "name"),
    )


class Membership(AuditMixin, Base):
    __tablename__ = "crm_memberships"

    company_id: Mapped[str] = mapped_column(
        ForeignKey("crm_companies.id"), nullable=False
    )
    tier: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    seat_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    annual_fee_fen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    renewal_of_id: Mapped[str | None] = mapped_column(
        ForeignKey("crm_memberships.id")
    )

    __table_args__ = (
        Index("ix_crm_memberships_org_end", "org_id", "end_date"),
        Index("ix_crm_memberships_org_status", "org_id", "status"),
        Index("ix_crm_memberships_org_tier", "org_id", "tier"),
        Index("ix_crm_memberships_company", "company_id"),
        Index("ix_crm_memberships_renewal_of", "renewal_of_id"),
        Index("ix_crm_memberships_org_deleted", "org_id", "deleted_at"),
    )