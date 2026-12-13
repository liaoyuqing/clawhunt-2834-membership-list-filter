from datetime import timedelta

from tests.conftest import FROZEN_TODAY, make_company, make_membership


def test_expiring_30_includes_today_and_day_30_but_excludes_day_31(client, db):
    company = make_company(db, "Fictional Harbour Group")
    m_today = make_membership(
        db, company, end_date=FROZEN_TODAY, status="active", tier="gold"
    )
    m_day30 = make_membership(
        db, company, end_date=FROZEN_TODAY + timedelta(days=30), status="active", tier="silver"
    )
    m_day31 = make_membership(
        db, company, end_date=FROZEN_TODAY + timedelta(days=31), status="active", tier="gold"
    )
    m_terminated = make_membership(
        db, company, end_date=FROZEN_TODAY + timedelta(days=10), status="terminated"
    )
    m_yesterday = make_membership(
        db, company, end_date=FROZEN_TODAY - timedelta(days=1), status="active"
    )
    db.commit()

    response = client.get(
        "/api/crm/memberships",
        params={"expiring_within_days": 30, "page_size": 100},
    )

    assert response.status_code == 200
    data = response.json()
    assert {item["id"] for item in data["items"]} == {m_today.id, m_day30.id}
    assert [item["days_to_end"] for item in data["items"]] == [0, 30]
    assert m_day31.id not in {item["id"] for item in data["items"]}
    assert m_terminated.id not in {item["id"] for item in data["items"]}
    assert m_yesterday.id not in {item["id"] for item in data["items"]}


def test_expiring_60_and_90_windows_follow_the_same_boundary(client, db):
    company = make_company(db, "Fictional Northwind Studio")
    m_day60 = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=60))
    m_day61 = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=61))
    m_day90 = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=90))
    m_day91 = make_membership(db, company, end_date=FROZEN_TODAY + timedelta(days=91))
    db.commit()

    data60 = client.get(
        "/api/crm/memberships", params={"expiring_within_days": 60, "page_size": 100}
    ).json()
    data90 = client.get(
        "/api/crm/memberships", params={"expiring_within_days": 90, "page_size": 100}
    ).json()

    ids60 = {item["id"] for item in data60["items"]}
    ids90 = {item["id"] for item in data90["items"]}
    assert ids60 == {m_day60.id}
    assert m_day61.id not in ids60
    assert ids90 == {m_day60.id, m_day61.id, m_day90.id}
    assert m_day91.id not in ids90


def test_expiring_within_days_rejects_unsupported_values(client):
    for value in (0, 15, 45, 120):
        response = client.get(
            "/api/crm/memberships", params={"expiring_within_days": value}
        )
        assert response.status_code == 422, value