"""Regenerate docs/checks/ac-evidence.log against an in-memory SQLite database.

The script freezes the reference date to 2026-12-13, seeds only fictional
records, and exercises the same HTTP endpoint the application serves. It exits
non-zero when any acceptance assertion fails, so the log is never a hand edit.
"""
from __future__ import annotations

import json
import os
import platform
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("CRM_DATABASE_URL", "sqlite://")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.deps import get_today
from app.main import app
from app.models import Base, Company, Membership

FROZEN = date(2026, 12, 13)
ORG = "11111111-1111-1111-1111-111111111111"
USER = "33333333-3333-3333-3333-333333333333"
SITE = "44444444-4444-4444-4444-444444444444"
LOG_PATH = ROOT / "docs" / "checks" / "ac-evidence.log"

lines: list[str] = []


def emit(line: str) -> None:
    lines.append(line)
    print(line)


def short(value: str) -> str:
    return value[:8]


engine = create_engine(
    "sqlite+pysqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(engine)
Factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def override_get_db():
    with Factory() as session:
        yield session


def override_today() -> date:
    return FROZEN


app.dependency_overrides[get_db] = override_get_db
app.dependency_overrides[get_today] = override_today
client = TestClient(app)
client.headers.update({"X-Org-Id": ORG, "X-User-Id": USER})


def company(session: Session, name: str) -> Company:
    row = Company(
        org_id=ORG,
        site_id=SITE,
        name=name,
        created_by=USER,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    session.add(row)
    session.flush()
    return row


def membership(
    session: Session,
    company_row: Company,
    *,
    tier: str = "gold",
    status: str = "active",
    end_date: date | None = None,
    start_date: date | None = None,
    seat_count: int = 10,
    annual_fee_fen: int = 100000,
    renewal_of: Membership | None = None,
    deleted: bool = False,
) -> Membership:
    row = Membership(
        org_id=ORG,
        site_id=SITE,
        company_id=company_row.id,
        tier=tier,
        start_date=start_date or (FROZEN - timedelta(days=365)),
        end_date=end_date or (FROZEN + timedelta(days=30)),
        status=status,
        seat_count=seat_count,
        annual_fee_fen=annual_fee_fen,
        renewal_of_id=renewal_of.id if renewal_of else None,
        created_by=USER,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        deleted_at=datetime(2026, 2, 1, tzinfo=timezone.utc) if deleted else None,
    )
    session.add(row)
    session.flush()
    return row


def reset_db() -> None:
    with Factory() as session:
        session.execute(delete(Membership))
        session.execute(delete(Company))
        session.commit()


def get(path: str, **params: object) -> dict:
    response = client.get(path, params=params)
    assert response.status_code == 200, (response.status_code, response.text)
    return response.json()


try:
    import fastapi
    import pydantic
    import sqlalchemy

    emit(
        "[env] python={} fastapi={} sqlalchemy={} pydantic={} db=sqlite-memory frozen_today={}".format(
            platform.python_version(),
            fastapi.__version__,
            sqlalchemy.__version__,
            pydantic.__version__,
            FROZEN.isoformat(),
        )
    )

    # ---- AC1: expiring window boundary -------------------------------------
    with Factory() as session:
        ac1_company = company(session, "Fictional Harbour Group")
        m_today = membership(session, ac1_company, end_date=FROZEN)
        m_day30 = membership(session, ac1_company, end_date=FROZEN + timedelta(days=30), tier="silver")
        m_day31 = membership(session, ac1_company, end_date=FROZEN + timedelta(days=31))
        m_terminated = membership(
            session, ac1_company, end_date=FROZEN + timedelta(days=10), status="terminated"
        )
        m_past = membership(session, ac1_company, end_date=FROZEN - timedelta(days=1))
        session.commit()

    data30 = get("/api/crm/memberships", expiring_within_days=30, page_size=100)
    ids30 = [item["id"] for item in data30["items"]]
    assert set(ids30) == {m_today.id, m_day30.id}
    assert [item["days_to_end"] for item in data30["items"]] == [0, 30]
    assert m_day31.id not in ids30
    assert m_terminated.id not in ids30
    assert m_past.id not in ids30
    emit(
        "[AC1] window=30 total={} included=[{}] days_to_end={} day31_excluded=true "
        "terminated_excluded=true past_excluded=true sorted_by=end_date".format(
            data30["total"],
            ", ".join(short(i) for i in ids30),
            [item["days_to_end"] for item in data30["items"]],
        )
    )

    with Factory() as session:
        ac1_company_db = session.get(Company, ac1_company.id)
        m_day60 = membership(session, ac1_company_db, end_date=FROZEN + timedelta(days=60))
        m_day61 = membership(session, ac1_company_db, end_date=FROZEN + timedelta(days=61))
        m_day90 = membership(session, ac1_company_db, end_date=FROZEN + timedelta(days=90))
        m_day91 = membership(session, ac1_company_db, end_date=FROZEN + timedelta(days=91))
        session.commit()
    data60 = get("/api/crm/memberships", expiring_within_days=60, page_size=100)
    data90 = get("/api/crm/memberships", expiring_within_days=90, page_size=100)
    ids60 = {item["id"] for item in data60["items"]}
    ids90 = {item["id"] for item in data90["items"]}
    assert ids60 == {
        m_today.id,
        m_day30.id,
        m_day31.id,
        m_day60.id,
    }
    assert m_day61.id not in ids60
    assert ids90 == {
        m_today.id,
        m_day30.id,
        m_day31.id,
        m_day60.id,
        m_day61.id,
        m_day90.id,
    }
    assert m_day91.id not in ids90
    emit(
        "[AC1] window=60 total={} day60_included=true day61_excluded=true | "
        "window=90 total={} day90_included=true day91_excluded=true".format(
            data60["total"], data90["total"]
        )
    )
    emit("[AC1] PASS")

    # ---- AC2: has_renewal filter -------------------------------------------
    reset_db()
    with Factory() as session:
        ac2_company = company(session, "Fictional Cedar Partners")
        renewed = membership(session, ac2_company, end_date=FROZEN)
        renewal = membership(session, ac2_company, renewal_of=renewed, start_date=FROZEN)
        plain = membership(session, ac2_company, tier="silver")
        soft_parent = membership(session, ac2_company, tier="bronze")
        membership(session, ac2_company, renewal_of=soft_parent, deleted=True)
        session.commit()

    false_data = get("/api/crm/memberships", has_renewal="false", page_size=100)
    false_ids = {item["id"] for item in false_data["items"]}
    assert renewed.id not in false_ids, (renewed.id, false_ids)
    assert {plain.id, soft_parent.id, renewal.id} == false_ids, (
        {plain.id, soft_parent.id, renewal.id},
        false_ids,
    )
    assert all(item["renewal_id"] is None for item in false_data["items"])

    true_data = get("/api/crm/memberships", has_renewal="true", page_size=100)
    true_ids = {item["id"] for item in true_data["items"]}
    assert true_ids == {renewed.id}, (true_ids, true_data)
    assert true_data["items"][0]["renewal_id"] == renewal.id, true_data
    emit(
        "[AC2] has_renewal=false total={} ids=[{}] renewed_parent_excluded=true "
        "soft_deleted_renewal_ignored=true".format(
            false_data["total"], ", ".join(sorted(short(i) for i in false_ids))
        )
    )
    emit(
        "[AC2] has_renewal=true total={} returned=[{}] renewal_id={}".format(
            true_data["total"], short(true_data["items"][0]["id"]), short(renewal.id)
        )
    )
    emit("[AC2] PASS")

    # ---- AC3: facets consistency -------------------------------------------
    reset_db()
    with Factory() as session:
        alpha = company(session, "Fictional Alpha Works")
        beta = company(session, "Fictional Beta Works")
        gamma = company(session, "Fictional Gamma Works")
        membership(session, alpha, tier="gold", status="active", end_date=FROZEN + timedelta(days=10))
        membership(session, beta, tier="silver", status="active", end_date=FROZEN + timedelta(days=20))
        membership(session, gamma, tier="gold", status="expired", end_date=FROZEN - timedelta(days=10))
        membership(session, alpha, tier="gold", status="terminated", end_date=FROZEN + timedelta(days=5))
        membership(session, beta, tier="bronze", status="pending", end_date=FROZEN + timedelta(days=40))
        membership(session, gamma, tier="gold", status="active", deleted=True)
        session.commit()

    base_params = {"end_from": FROZEN.isoformat(), "page_size": 2}
    page1 = get("/api/crm/memberships", page=1, **base_params)
    page2 = get("/api/crm/memberships", page=2, **base_params)
    facets = page1["facets"]
    assert page2["facets"] == facets
    assert page1["total"] == 4
    assert sum(facets["status"].values()) == page1["total"]
    assert sum(facets["tier"].values()) == page1["total"]

    status_totals = {}
    for status_value, expected in facets["status"].items():
        filtered = get(
            "/api/crm/memberships",
            **{**base_params, "status": status_value, "page_size": 100},
        )
        status_totals[status_value] = filtered["total"]
        assert filtered["total"] == expected
    tier_totals = {}
    for tier_value, expected in facets["tier"].items():
        filtered = get(
            "/api/crm/memberships",
            **{**base_params, "tier": tier_value, "page_size": 100},
        )
        tier_totals[tier_value] = filtered["total"]
        assert filtered["total"] == expected

    with Factory() as session:
        direct_status = dict(
            session.execute(
                select(Membership.status, func.count())
                .join(Company, Membership.company_id == Company.id)
                .where(
                    Membership.org_id == ORG,
                    Membership.deleted_at.is_(None),
                    Membership.end_date >= FROZEN,
                    Company.deleted_at.is_(None),
                )
                .group_by(Membership.status)
            ).all()
        )
        direct_tier = dict(
            session.execute(
                select(Membership.tier, func.count())
                .join(Company, Membership.company_id == Company.id)
                .where(
                    Membership.org_id == ORG,
                    Membership.deleted_at.is_(None),
                    Membership.end_date >= FROZEN,
                    Company.deleted_at.is_(None),
                )
                .group_by(Membership.tier)
            ).all()
        )
    assert direct_status == facets["status"]
    assert direct_tier == facets["tier"]
    emit(
        "[AC3] total={} status={} tier={} status_filter_totals={} tier_filter_totals={} "
        "page1_eq_page2=true".format(
            page1["total"],
            json.dumps(facets["status"], ensure_ascii=False, sort_keys=True),
            json.dumps(facets["tier"], ensure_ascii=False, sort_keys=True),
            json.dumps(status_totals, ensure_ascii=False, sort_keys=True),
            json.dumps(tier_totals, ensure_ascii=False, sort_keys=True),
        )
    )
    emit("[AC3] PASS")

    emit("[RESULT] AC1=PASS AC2=PASS AC3=PASS")
except AssertionError as exc:
    emit("[RESULT] FAIL assertion={}".format(exc))
    LOG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.exit(1)
finally:
    app.dependency_overrides.clear()

LOG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("evidence written to", LOG_PATH)