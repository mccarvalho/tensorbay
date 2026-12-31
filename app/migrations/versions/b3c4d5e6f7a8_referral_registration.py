"""Referral Registration (Schedule A): person at the partner, answers, 10 business-day clock, fee tier; partner contacts

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
"""

import sqlalchemy as sa
from alembic import op

revision = "b3c4d5e6f7a8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None

_DT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("leads", sa.Column("referral_person_name", sa.String(255), nullable=True))
    op.add_column("leads", sa.Column("referral_person_email", sa.String(320), nullable=True))
    op.add_column("leads", sa.Column("referral_registration", sa.JSON(), nullable=True))
    op.add_column("leads", sa.Column("referral_reg_status", sa.String(24), nullable=True))
    op.create_index("ix_leads_referral_reg_status", "leads", ["referral_reg_status"])
    for name in ("referral_complete_at", "referral_due_at", "referral_alerted_at", "referral_decided_at", "referral_protection_until"):
        op.add_column("leads", sa.Column(name, _DT, nullable=True))
    op.add_column("leads", sa.Column("referral_tier_proposed", sa.String(16), nullable=True))
    op.add_column("leads", sa.Column("referral_tier", sa.String(16), nullable=True))
    op.add_column("opportunities", sa.Column("referral_person", sa.String(255), nullable=True))
    op.add_column("opportunities", sa.Column("referral_tier", sa.String(16), nullable=True))
    op.create_table(
        "referral_contacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("partner_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", _DT, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _DT, nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
    )
    op.create_index("ix_referral_contacts_partner_id", "referral_contacts", ["partner_id"])
    op.create_index("ix_referral_contacts_email", "referral_contacts", ["email"])


def downgrade() -> None:
    op.drop_table("referral_contacts")
    op.drop_column("opportunities", "referral_tier")
    op.drop_column("opportunities", "referral_person")
    for name in ("referral_tier", "referral_tier_proposed", "referral_protection_until", "referral_decided_at",
                 "referral_alerted_at", "referral_due_at", "referral_complete_at"):
        op.drop_column("leads", name)
    op.drop_index("ix_leads_referral_reg_status", table_name="leads")
    for name in ("referral_reg_status", "referral_registration", "referral_person_email", "referral_person_name"):
        op.drop_column("leads", name)
