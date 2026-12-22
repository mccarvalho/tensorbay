"""Opportunity: availability line and units held from the contract signature

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
"""

import sqlalchemy as sa
from alembic import op

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("opportunities", sa.Column("availability_offer_id", sa.String(36), nullable=True))
    op.add_column("opportunities", sa.Column("committed_qty", sa.Integer(), nullable=True))
    op.create_index("ix_opportunities_availability_offer_id", "opportunities", ["availability_offer_id"])


def downgrade() -> None:
    op.drop_index("ix_opportunities_availability_offer_id", table_name="opportunities")
    op.drop_column("opportunities", "committed_qty")
    op.drop_column("opportunities", "availability_offer_id")
