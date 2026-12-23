"""Lead emails: keep emails with a lead until it becomes a customer

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
"""

import sqlalchemy as sa
from alembic import op

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lead_emails",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.String(255), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("from_addr", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_lead_emails_lead_id", "lead_emails", ["lead_id"])
    op.create_index("ix_lead_emails_message_id", "lead_emails", ["message_id"])
    op.create_index("ix_lead_emails_sent_at", "lead_emails", ["sent_at"])
    op.add_column("mail_unmatched", sa.Column("resolved_lead_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("mail_unmatched", "resolved_lead_id")
    op.drop_table("lead_emails")
