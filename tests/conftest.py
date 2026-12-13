import os
from datetime import date, datetime, timedelta, timezone

os.environ.setdefault("CRM_DATABASE_URL", "sqlite://")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.deps import get_today
from app.main import app
from app.models import Base, Company, Membership

# Frozen reference date used by every test and by the evidence generator.
FROZEN_TODAY = date(2026, 12, 13)
ORG = "11111111-1111-1111-1111-111111111111"
OTHER_ORG = "22222222-2222-2222-2222-222222222222"
USER = "33333333-3333-3333-3333-333333333333"
SITE = "44444444-4444-4444-4444-444444444444"
OTHER_SITE = "55555555-5555-5555-5555-555555555555"


@pytest.fixture()
def engine():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db(engine):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session


@pytest.fixture()
def client(engine):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        with factory() as session:
            yield session

    def override_today() -> date:
        return FROZEN_TODAY

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_today] = override_today
    with TestClient(app) as test_client:
        test_client.headers.update({"X-Org-Id": ORG, "X-User-Id": USER})
        yield test_client
    app.dependency_overrides.clear()


def make_company(
    db: Session,
    name: str,
    *,
    org_id: str = ORG,
    site_id: str | None = SITE,
    deleted: bool = False,
) -> Company:
    company = Company(
        org_id=org_id,
        site_id=site_id,
        name=name,
        created_by=USER,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        deleted_at=datetime(2026, 2, 1, tzinfo=timezone.utc) if deleted else None,
    )
    db.add(company)
    db.flush()
    return company


def make_membership(
    db: Session,
    company: Company,
    *,
    tier: str = "gold",
    start_date: date | None = None,
    end_date: date | None = None,
    status: str = "active",
    seat_count: int = 10,
    annual_fee_fen: int = 100000,
    renewal_of: Membership | None = None,
    site_id: str | None = SITE,
    org_id: str = ORG,
    deleted: bool = False,
) -> Membership:
    membership = Membership(
        org_id=org_id,
        site_id=site_id,
        company_id=company.id,
        tier=tier,
        start_date=start_date or (FROZEN_TODAY - timedelta(days=365)),
        end_date=end_date or (FROZEN_TODAY + timedelta(days=30)),
        status=status,
        seat_count=seat_count,
        annual_fee_fen=annual_fee_fen,
        renewal_of_id=renewal_of.id if renewal_of else None,
        created_by=USER,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        deleted_at=datetime(2026, 2, 1, tzinfo=timezone.utc) if deleted else None,
    )
    db.add(membership)
    db.flush()
    return membership