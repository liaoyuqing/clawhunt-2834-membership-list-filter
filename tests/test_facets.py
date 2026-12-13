from datetime import timedelta

from sqlalchemy import func, select

from app.models import Company, Membership
from tests.conftest import FROZEN_TODAY, ORG, make_company, make_membership


def seed_facets(db):
    alpha = make_company(db, "Fictional Alpha Works")
    beta = make_company(db, "Fictional Beta Works")
    gamma = make_company(db, "Fictional Gamma Works")

    make_membership(
        db, alpha, tier="gold", status="active",
        end_date=FROZEN_TODAY + timedelta(days=10),
    )
    make_membership(
        db, beta, tier="silver", status="active",
        end_date=FROZEN_TODAY + timedelta(days=20),
    )
    make_membership(
        db, gamma, tier="gold", status="expired",
        end_date=FROZEN_TODAY - timedelta(days=10),
    )
    make_membership(
        db, alpha, tier="gold", status="terminated",
        end_date=FROZEN_TODAY + timedelta(days=5),
    )
    make_membership(
        db, beta, tier="bronze", status="pending",
        end_date=FROZEN_TODAY + timedelta(days=40),
    )
    # Excluded rows: soft-deleted membership, other org, deleted company.
    make_membership(db, gamma, tier="gold", status="active", deleted=True)
    other_company = make_company(db, "Fictional Other Org", org_id="66666666-6666-6666-6666-666666666666")
    make_membership(
        db, other_company, tier="gold", status="active",
        org_id="66666666-6666-6666-6666-666666666666",
    )
    deleted_company = make_company(db, "Fictional Deleted Works", deleted=True)
    make_membership(
        db, deleted_company, tier="gold", status="active",
        end_date=FROZEN_TODAY + timedelta(days=15),
    )
    db.commit()


def test_facets_match_per_status_and_per_tier_totals(client, db):
    seed_facets(db)
    base_params = {"end_from": FROZEN_TODAY.isoformat(), "page_size": 2}

    first_page = client.get("/api/crm/memberships", params={**base_params, "page": 1}).json()
    second_page = client.get("/api/crm/memberships", params={**base_params, "page": 2}).json()

    facets = first_page["facets"]
    assert facets["status"] == {"active": 2, "pending": 1, "terminated": 1}
    assert facets["tier"] == {"bronze": 1, "gold": 2, "silver": 1}
    assert first_page["total"] == 4
    assert second_page["facets"] == facets
    assert second_page["total"] == first_page["total"]
    assert sum(facets["status"].values()) == first_page["total"]
    assert sum(facets["tier"].values()) == first_page["total"]

    for status, expected in facets["status"].items():
        data = client.get(
            "/api/crm/memberships",
            params={**base_params, "status": status, "page_size": 100},
        ).json()
        assert data["total"] == expected, status
        assert data["facets"]["status"] == {status: expected}

    for tier, expected in facets["tier"].items():
        data = client.get(
            "/api/crm/memberships",
            params={**base_params, "tier": tier, "page_size": 100},
        ).json()
        assert data["total"] == expected, tier
        assert data["facets"]["tier"] == {tier: expected}


def test_facets_match_direct_group_by_counts(client, db):
    seed_facets(db)
    conditions = (
        Membership.org_id == ORG,
        Membership.deleted_at.is_(None),
        Membership.end_date >= FROZEN_TODAY,
    )
    expected_status = dict(
        db.execute(
            select(Membership.status, func.count())
            .join(Company, Membership.company_id == Company.id)
            .where(*conditions, Company.deleted_at.is_(None))
            .group_by(Membership.status)
        ).all()
    )
    expected_tier = dict(
        db.execute(
            select(Membership.tier, func.count())
            .join(Company, Membership.company_id == Company.id)
            .where(*conditions, Company.deleted_at.is_(None))
            .group_by(Membership.tier)
        ).all()
    )

    data = client.get(
        "/api/crm/memberships",
        params={"end_from": FROZEN_TODAY.isoformat(), "page_size": 100},
    ).json()

    assert data["facets"]["status"] == expected_status
    assert data["facets"]["tier"] == expected_tier


def test_facets_with_keyword_filter_follow_joined_company_scope(client, db):
    alpha = make_company(db, "Fictional Alpha Works")
    beta = make_company(db, "Fictional Beta Works")
    make_membership(db, alpha, tier="gold", status="active")
    make_membership(db, alpha, tier="silver", status="active")
    make_membership(db, beta, tier="gold", status="active")
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"q": "alpha", "page_size": 100}
    ).json()
    assert data["total"] == 2
    assert data["facets"]["status"] == {"active": 2}
    assert data["facets"]["tier"] == {"gold": 1, "silver": 1}