from datetime import timedelta

from tests.conftest import (
    FROZEN_TODAY,
    ORG,
    OTHER_ORG,
    OTHER_SITE,
    SITE,
    make_company,
    make_membership,
)


def test_default_sort_without_expiry_is_start_date_desc(client, db):
    company = make_company(db, "Fictional Sort Works")
    old = make_membership(
        db, company, start_date=FROZEN_TODAY - timedelta(days=100)
    )
    recent = make_membership(
        db, company, start_date=FROZEN_TODAY - timedelta(days=10)
    )
    middle = make_membership(
        db, company, start_date=FROZEN_TODAY - timedelta(days=50)
    )
    db.commit()

    data = client.get("/api/crm/memberships", params={"page_size": 100}).json()
    assert [item["id"] for item in data["items"]] == [
        recent.id, middle.id, old.id
    ]


def test_default_sort_with_expiry_is_end_date_ascending(client, db):
    company = make_company(db, "Fictional Expiry Works")
    later = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=25))
    sooner = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=3))
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"expiring_within_days": 30}
    ).json()
    assert [item["id"] for item in data["items"]] == [sooner.id, later.id]


def test_sort_whitelist_and_invalid_sort(client, db):
    alpha = make_company(db, "Fictional Zeta Works")
    beta = make_company(db, "Fictional Amber Works")
    cheap = make_membership(db, alpha, annual_fee_fen=100000)
    pricey = make_membership(db, beta, annual_fee_fen=900000)
    db.commit()

    by_fee = client.get(
        "/api/crm/memberships", params={"sort": "-annual_fee_fen"}
    ).json()
    assert [item["id"] for item in by_fee["items"]] == [pricey.id, cheap.id]

    by_name = client.get(
        "/api/crm/memberships", params={"sort": "company_name"}
    ).json()
    assert [item["company_name"] for item in by_name["items"]] == [
        "Fictional Amber Works",
        "Fictional Zeta Works",
    ]

    invalid = client.get("/api/crm/memberships", params={"sort": "id"})
    assert invalid.status_code == 422
    assert "sort" in invalid.json()["detail"]


def test_item_fields_include_negative_days_to_end_and_renewal(client, db):
    company = make_company(db, "Fictional Field Works")
    parent = make_membership(
        db,
        company,
        tier="platinum",
        end_date=FROZEN_TODAY - timedelta(days=5),
        status="expired",
        seat_count=42,
        annual_fee_fen=1234500,
    )
    renewal = make_membership(db, company, renewal_of=parent, start_date=FROZEN_TODAY)
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"company_id": company.id}
    ).json()
    item = next(row for row in data["items"] if row["id"] == parent.id)

    assert set(item) == {
        "id", "company_id", "company_name", "tier", "start_date", "end_date",
        "days_to_end", "status", "seat_count", "annual_fee_fen", "renewal_id",
    }
    assert item["company_name"] == "Fictional Field Works"
    assert item["days_to_end"] == -5
    assert item["seat_count"] == 42
    assert item["annual_fee_fen"] == 1234500
    assert item["renewal_id"] == renewal.id


def test_keyword_q_matches_company_name_case_insensitively(client, db):
    english = make_company(db, "Blue Elephant Media Studio")
    chinese = make_company(db, "青禾空间会员中心")
    make_membership(db, english)
    make_membership(db, chinese)
    db.commit()

    by_lower = client.get("/api/crm/memberships", params={"q": "elephant"}).json()
    assert by_lower["total"] == 1
    assert by_lower["items"][0]["company_name"] == "Blue Elephant Media Studio"

    by_upper = client.get("/api/crm/memberships", params={"q": "ELEPHANT"}).json()
    assert by_upper["total"] == 1

    by_cn = client.get("/api/crm/memberships", params={"q": "青禾"}).json()
    assert [item["company_name"] for item in by_cn["items"]] == ["青禾空间会员中心"]

    by_none = client.get("/api/crm/memberships", params={"q": "no-such-name"}).json()
    assert by_none["total"] == 0
    assert by_none["facets"] == {"status": {}, "tier": {}}


def test_pagination_is_stable_and_bounded(client, db):
    company = make_company(db, "Fictional Paging Works")
    created = [
        make_membership(
            db, company, start_date=FROZEN_TODAY - timedelta(days=offset)
        )
        for offset in range(5)
    ]
    db.commit()

    first = client.get(
        "/api/crm/memberships", params={"page": 1, "page_size": 2}
    ).json()
    third = client.get(
        "/api/crm/memberships", params={"page": 3, "page_size": 2}
    ).json()

    assert first["total"] == 5
    assert first["total_pages"] == 3
    assert len(first["items"]) == 2
    assert len(third["items"]) == 1
    assert third["items"][0]["id"] == created[-1].id
    assert len({item["id"] for item in first["items"]}) == 2

    oversized = client.get("/api/crm/memberships", params={"page_size": 101})
    assert oversized.status_code == 422


def test_org_isolation_and_soft_delete(client, db):
    mine = make_company(db, "Fictional Mine Works")
    visible = make_membership(db, mine)
    make_membership(db, mine, deleted=True)
    deleted_company = make_company(db, "Fictional Removed Works", deleted=True)
    make_membership(db, deleted_company)
    foreign_company = make_company(db, "Fictional Foreign Works", org_id=OTHER_ORG)
    make_membership(db, foreign_company, org_id=OTHER_ORG)
    db.commit()

    data = client.get("/api/crm/memberships", params={"page_size": 100}).json()
    assert [item["id"] for item in data["items"]] == [visible.id]
    assert data["total"] == 1


def test_company_site_seat_and_date_range_filters(client, db):
    alpha = make_company(db, "Fictional Filter Alpha")
    beta = make_company(db, "Fictional Filter Beta")
    target = make_membership(
        db,
        alpha,
        seat_count=25,
        start_date=FROZEN_TODAY - timedelta(days=30),
        end_date=FROZEN_TODAY + timedelta(days=20),
    )
    make_membership(
        db, beta, seat_count=5, site_id=OTHER_SITE,
        start_date=FROZEN_TODAY - timedelta(days=300),
        end_date=FROZEN_TODAY + timedelta(days=200),
    )
    db.commit()

    target_only = [
        {"company_id": alpha.id},
        {"site_id": SITE},
        {"seat_min": 20, "seat_max": 30},
        {"start_from": (FROZEN_TODAY - timedelta(days=60)).isoformat()},
        {"end_to": (FROZEN_TODAY + timedelta(days=30)).isoformat()},
    ]
    for params in target_only:
        data = client.get("/api/crm/memberships", params=params).json()
        assert [item["id"] for item in data["items"]] == [target.id], params

    # The older membership starts before the cutoff, so it is the only match.
    older = client.get(
        "/api/crm/memberships",
        params={"start_to": (FROZEN_TODAY - timedelta(days=100)).isoformat()},
    ).json()
    assert len(older["items"]) == 1
    assert older["items"][0]["id"] != target.id

    later = client.get(
        "/api/crm/memberships",
        params={"end_from": (FROZEN_TODAY + timedelta(days=100)).isoformat()},
    ).json()
    assert len(later["items"]) == 1
    assert later["items"][0]["id"] != target.id

    empty = client.get(
        "/api/crm/memberships", params={"seat_min": 50}
    ).json()
    assert empty["total"] == 0


def test_multi_value_status_and_tier_filters(client, db):
    company = make_company(db, "Fictional Multi Works")
    gold_active = make_membership(db, company, tier="gold", status="active")
    silver_expired = make_membership(db, company, tier="silver", status="expired")
    bronze_active = make_membership(db, company, tier="bronze", status="active")
    make_membership(db, company, tier="platinum", status="terminated")
    db.commit()

    data = client.get(
        "/api/crm/memberships",
        params=[("status", "active"), ("status", "expired"), ("tier", "gold"), ("tier", "silver")],
    ).json()
    assert {item["id"] for item in data["items"]} == {gold_active.id, silver_expired.id}
    assert bronze_active.id not in {item["id"] for item in data["items"]}


def test_invalid_date_and_seat_ranges_are_rejected(client):
    cases = [
        {"start_from": "2026-02-01", "start_to": "2026-01-01"},
        {"end_from": "2026-02-01", "end_to": "2026-01-01"},
        {"seat_min": 10, "seat_max": 5},
    ]
    for params in cases:
        response = client.get("/api/crm/memberships", params=params)
        assert response.status_code == 422, params


def test_missing_org_header_is_rejected(client):
    response = client.get("/api/crm/memberships", headers={"X-Org-Id": ""})
    assert response.status_code == 401