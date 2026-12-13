"""create CRM company and membership tables

Revision ID: 0001
Revises:
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("site_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "crm_companies",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        *_audit_columns(),
    )
    op.create_table(
        "crm_memberships",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tier", sa.String(length=32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("seat_count", sa.Integer(), nullable=False),
        sa.Column("annual_fee_fen", sa.Integer(), nullable=False),
        sa.Column("renewal_of_id", sa.String(length=36), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["crm_companies.id"]),
        sa.ForeignKeyConstraint(["renewal_of_id"], ["crm_memberships.id"]),
    )
    op.create_index("ix_crm_companies_org_name", "crm_companies", ["org_id", "name"])
    op.create_index("ix_crm_memberships_org_end", "crm_memberships", ["org_id", "end_date"])
    op.create_index("ix_crm_memberships_org_status", "crm_memberships", ["org_id", "status"])
    op.create_index("ix_crm_memberships_org_tier", "crm_memberships", ["org_id", "tier"])
    op.create_index("ix_crm_memberships_company", "crm_memberships", ["company_id"])
    op.create_index("ix_crm_memberships_renewal_of", "crm_memberships", ["renewal_of_id"])
    op.create_index("ix_crm_memberships_org_deleted", "crm_memberships", ["org_id", "deleted_at"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        op.execute(
            "CREATE INDEX ix_crm_companies_name_trgm "
            "ON crm_companies USING gin (name gin_trgm_ops)"
        )


def downgrade() -> None:
    op.drop_table("crm_memberships")
    op.drop_table("crm_companies")