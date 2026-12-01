"""capacity_availability.supplier: who provides each line of the availability list

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
"""
import sqlalchemy as sa
from alembic import op

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("capacity_availability", sa.Column("supplier", sa.String(255), nullable=True))
    op.create_index("ix_capacity_availability_supplier", "capacity_availability", ["supplier"])


def downgrade() -> None:
    op.drop_index("ix_capacity_availability_supplier", "capacity_availability")
    op.drop_column("capacity_availability", "supplier")
