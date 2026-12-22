"""Delivery lots: carrier, tracking, shipped and received-at-DC dates

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
"""

import sqlalchemy as sa
from alembic import op

revision = "c7d8e9f0a1b2"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("capacity_incoming", sa.Column("carrier", sa.String(128), nullable=True))
    op.add_column("capacity_incoming", sa.Column("tracking_ref", sa.String(128), nullable=True))
    op.add_column("capacity_incoming", sa.Column("shipped_on", sa.Date(), nullable=True))
    op.add_column("capacity_incoming", sa.Column("received_at_dc", sa.Date(), nullable=True))


def downgrade() -> None:
    for c in ("received_at_dc", "shipped_on", "tracking_ref", "carrier"):
        op.drop_column("capacity_incoming", c)
