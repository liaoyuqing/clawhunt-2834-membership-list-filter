from datetime import timedelta

from tests.conftest import FROZEN_TODAY, OTHER_ORG, make_company, make_membership


def test_has_renewal_false_returns_only_memberships_without_renewal(client, db):
    company = make_company(db, "Fictional Cedar Partners")
    renewed = make_membership(db, company, end_date=FROZEN_TODAY)
    renewal = make_membership(db, company, renewal_of=renewed, start_date=FROZEN_TODAY)
    plain = make_membership(db, company, tier="silver")
    soft_deleted_renewal_parent = make_membership(db, company, tier="bronze")
    make_membership(
        db,
        company,
        renewal_of=soft_deleted_renewal_parent,
        start_date=FROZEN_TODAY,
        deleted=True,
    )
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"has_renewal": "false", "page_size": 100}
    ).json()

    ids = {item["id"] for item in data["items"]}
    # The renewal row itself has no further renewal pointing at it, so it is
    # also a "not yet renewed" membership under the renewal_of_id definition.
    assert ids == {plain.id, soft_deleted_renewal_parent.id, renewal.id}
    assert renewed.id not in ids
    assert all(item["renewal_id"] is None for item in data["items"])


def test_has_renewal_true_exposes_renewal_id_and_ignores_deleted_rows(client, db):
    company = make_company(db, "Fictional Willow Collective")
    renewed = make_membership(db, company)
    renewal = make_membership(db, company, renewal_of=renewed, start_date=FROZEN_TODAY)
    deleted_renewal_parent = make_membership(db, company, tier="silver")
    make_membership(
        db, company, renewal_of=deleted_renewal_parent, deleted=True
    )
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"has_renewal": "true", "page_size": 100}
    ).json()

    assert [item["id"] for item in data["items"]] == [renewed.id]
    assert data["items"][0]["renewal_id"] == renewal.id
    assert deleted_renewal_parent.id not in {item["id"] for item in data["items"]}


def test_renewal_lookup_is_org_scoped(client, db):
    company = make_company(db, "Fictional Alder Services")
    other_company = make_company(db, "Fictional Alder Overseas", org_id=OTHER_ORG)
    parent = make_membership(db, company)
    make_membership(
        db, other_company, renewal_of=parent, org_id=OTHER_ORG
    )
    db.commit()

    data = client.get(
        "/api/crm/memberships", params={"has_renewal": "false", "page_size": 100}
    ).json()
    assert [item["id"] for item in data["items"]] == [parent.id]