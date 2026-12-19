"""PostgreSQL 16 pg_trgm coverage for the ``q`` company-name keyword filter.

This module is skipped on the default in-memory SQLite track. It runs only when
``CRM_DATABASE_URL`` points at PostgreSQL 16 whose schema was built with
``alembic upgrade head``. The keyword is a typo of a fictional company name:
plain substring (ILIKE) matching cannot return it, so a successful response
proves that the pg_trgm ``%`` operator participated in the API query. The same
q condition is then EXPLAINed on PostgreSQL to show the GIN index path.
"""
from __future__ import annotations

import pytest
from sqlalchemy import event, select, text

from app.models import Company
from tests.conftest import USE_POSTGRES, make_company, make_membership

pytestmark = pytest.mark.pg_trgm

PG_TRGM_INDEX = "ix_crm_companies_name_trgm"
REQUIRED_EXTENSION = "pg_trgm"


@pytest.mark.skipif(
    not USE_POSTGRES,
    reason="PostgreSQL 16 pg_trgm path needs CRM_DATABASE_URL pointing at PostgreSQL",
)
def test_q_uses_pg_trgm_percent_match_and_gin_index_on_postgresql(client, db, engine):
    assert engine.dialect.name == "postgresql"

    # 1. PostgreSQL 16 server, extension, GIN index and Alembic head are real.
    with engine.connect() as conn:
        server_version = conn.execute(text("SHOW server_version")).scalar_one()
        extension = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = :name"),
            {"name": REQUIRED_EXTENSION},
        ).scalar_one_or_none()
        indexdef = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname = current_schema() AND tablename = :table "
                "AND indexname = :index"
            ),
            {"table": "crm_companies", "index": PG_TRGM_INDEX},
        ).scalar_one_or_none()
        revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert server_version.startswith("16."), server_version
    assert extension == "1.6", extension
    assert indexdef is not None and "USING gin" in indexdef and "gin_trgm_ops" in indexdef, indexdef
    assert revision == "0001", revision
    print(
        "[pg_trgm] server_version={} extension={}/{} index={} revision={}".format(
            server_version, REQUIRED_EXTENSION, extension, PG_TRGM_INDEX, revision
        )
    )

    # 2. Fictional companies: target typo match, a non-match decoy, an ASCII
    #    substring and a Chinese name. Every company owns one membership.
    target = make_company(db, "Fictional Nebula Logistics")
    decoy = make_company(db, "Fictional Cobalt Ventures")
    english = make_company(db, "Fictional Blue Elephant Media Studio")
    chinese = make_company(db, "青禾空间会员中心")
    target_membership = make_membership(db, target)
    for company in (decoy, english, chinese):
        make_membership(db, company)
    db.commit()

    # "Logistcs" is a typo of "Logistics": no ILIKE substring match exists,
    # but pg_trgm similarity is above the default 0.3 threshold.
    keyword = "Nebula Logistcs"
    response = client.get("/api/crm/memberships", params={"q": keyword, "page_size": 100})
    assert response.status_code == 200, response.text
    data = response.json()
    assert [item["id"] for item in data["items"]] == [target_membership.id]
    assert [item["company_name"] for item in data["items"]] == [target.name]
    assert keyword.lower() not in data["items"][0]["company_name"].lower()
    assert data["total"] == 1
    assert data["facets"] == {"status": {"active": 1}, "tier": {"gold": 1}}

    # The % operator ignores case too, and the exact-substring / Chinese
    # branches of the same PostgreSQL q filter continue to work through ILIKE.
    assert client.get("/api/crm/memberships", params={"q": keyword.lower()}).json()["total"] == 1
    elephant = client.get("/api/crm/memberships", params={"q": "ELEPHANT"}).json()
    assert [item["company_name"] for item in elephant["items"]] == ["Fictional Blue Elephant Media Studio"]
    cn = client.get("/api/crm/memberships", params={"q": "青禾"}).json()
    assert [item["company_name"] for item in cn["items"]] == ["青禾空间会员中心"]
    none = client.get("/api/crm/memberships", params={"q": "no-such-name"}).json()
    assert none["total"] == 0 and none["facets"] == {"status": {}, "tier": {}}

    # 3. SQL-level proof that only the pg_trgm % operator can select the row.
    with engine.connect() as conn:
        sql_probe = text(
            "SELECT name ILIKE '%' || :kw || '%' AS ilike_hit, "
            "name % :kw AS trgm_hit, similarity(name, :kw) AS score "
            "FROM crm_companies WHERE id = :id"
        )
        target_probe = conn.execute(sql_probe, {"kw": keyword, "id": target.id}).one()
        decoy_probe = conn.execute(sql_probe, {"kw": keyword, "id": decoy.id}).one()
    assert target_probe.ilike_hit is False
    assert target_probe.trgm_hit is True
    assert float(target_probe.score) > 0.3
    assert decoy_probe.ilike_hit is False and decoy_probe.trgm_hit is False
    print(
        "[pg_trgm] keyword={!r} target_similarity={:.3f} target_ilike=false "
        "target_percent=true decoy_percent=false".format(
            keyword, float(target_probe.score)
        )
    )

    # 4. Capture the SQL the service really executes for the q request, then
    #    EXPLAIN ANALYZE that same statement on PostgreSQL.
    captured = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "ILIKE" in statement and "crm_companies.name %" in statement:
            captured.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        replay = client.get("/api/crm/memberships", params={"q": keyword, "page_size": 100})
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert replay.status_code == 200, replay.text
    assert captured, "the q request did not execute a pg_trgm % predicate"
    assert any("crm_companies.name %%" in sql for sql, _ in captured)
    assert any("LIMIT" in sql for sql, _ in captured)

    # 5. Execute and EXPLAIN the bare pg_trgm % predicate through the GIN index.
    #    The four-row fixture table would otherwise be seq-scanned, so disable
    #    sequential scans for this transaction only; the planner then uses the
    #    GIN index created by the migration and really returns the target row.
    gin_statement = select(Company.id, Company.name).where(Company.name.op("%")(keyword))
    gin_compiled = gin_statement.compile(dialect=engine.dialect)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL enable_seqscan = off"))
        gin_rows = conn.execute(gin_statement).all()
        assert [(row.id, row.name) for row in gin_rows] == [(target.id, target.name)]
        plan_lines = conn.exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + str(gin_compiled),
            gin_compiled.params,
        ).scalars().all()
    plan = "\n".join(plan_lines)
    assert "Bitmap Index Scan on " + PG_TRGM_INDEX in plan, plan
    assert "name" in plan and "%" in plan and "'Nebula Logistcs'" in plan, plan
    assert "Execution Time" in plan, plan
    print("[pg_trgm] service_sql_percent_predicate=true gin_rows=1")
    print("[pg_trgm] EXPLAIN (ANALYZE, BUFFERS, enable_seqscan=off for this transaction):")
    for line in plan_lines:
        print("[pg_trgm][plan] " + line.rstrip())

