"""Referral partners send leads by email and form: partner code/aliases, lead attribution, referral inbox flag

Revision ID: a2b3c4d5e6f7
Revises: f0a1b2c3d4e5
"""

import sqlalchemy as sa
from alembic import op

revision = "a2b3c4d5e6f7"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_reps", sa.Column("referral_code", sa.String(32), nullable=True))
    op.add_column("sales_reps", sa.Column("referral_aliases", sa.Text(), nullable=True))
    op.create_index("ix_sales_reps_referral_code", "sales_reps", ["referral_code"], unique=True)
    op.add_column("leads", sa.Column("referral_id", sa.String(36), nullable=True))
    op.add_column("leads", sa.Column("referral_registered_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leads", sa.Column("referral_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_leads_referral_id", "leads", ["referral_id"])
    op.add_column("mail_mailboxes", sa.Column("referral_inbox", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("mail_mailboxes", "referral_inbox")
    op.drop_index("ix_leads_referral_id", table_name="leads")
    op.drop_column("leads", "referral_pending")
    op.drop_column("leads", "referral_registered_at")
    op.drop_column("leads", "referral_id")
    op.drop_index("ix_sales_reps_referral_code", table_name="sales_reps")
    op.drop_column("sales_reps", "referral_aliases")
    op.drop_column("sales_reps", "referral_code")
