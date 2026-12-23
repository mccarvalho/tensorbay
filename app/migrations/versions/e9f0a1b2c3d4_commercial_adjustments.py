"""Commercial adjustments: AE/AM/referral, price per GPU-hour, paid, price range, data center address

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
"""

import sqlalchemy as sa
from alembic import op

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for col in ("ae_id", "am_id", "referral_id"):
        op.add_column("opportunities", sa.Column(col, sa.String(36), nullable=True))
        op.create_index(f"ix_opportunities_{col}", "opportunities", [col])
    op.add_column("opportunities", sa.Column("price_per_gpu_hour", sa.Numeric(12, 4), nullable=True))
    op.add_column("opportunities", sa.Column("price_status", sa.String(10), nullable=True))
    op.add_column("opportunities", sa.Column("price_approved_by", sa.String(255), nullable=True))
    op.add_column("opportunities", sa.Column("payment_status", sa.String(8), nullable=False, server_default="UNPAID"))
    op.add_column("opportunities", sa.Column("paid_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("opportunities", sa.Column("paid_date", sa.Date(), nullable=True))
    op.add_column("capacity_availability", sa.Column("min_price_per_gpu_hour", sa.Numeric(12, 4), nullable=True))
    op.add_column("capacity_availability", sa.Column("max_price_per_gpu_hour", sa.Numeric(12, 4), nullable=True))
    op.add_column("capacity_availability", sa.Column("datacenter_id", sa.String(36), nullable=True))
    op.add_column("capacity_availability", sa.Column("address", sa.String(500), nullable=True))
    op.create_index("ix_capacity_availability_datacenter_id", "capacity_availability", ["datacenter_id"])
    op.add_column("inventory_datacenters", sa.Column("address_line", sa.String(255), nullable=True))
    op.add_column("inventory_datacenters", sa.Column("city", sa.String(128), nullable=True))
    op.add_column("inventory_datacenters", sa.Column("state", sa.String(128), nullable=True))
    op.add_column("inventory_datacenters", sa.Column("postal_code", sa.String(32), nullable=True))
    op.add_column("inventory_datacenters", sa.Column("country", sa.String(128), nullable=True))


def downgrade() -> None:
    for c in ("country", "postal_code", "state", "city", "address_line"):
        op.drop_column("inventory_datacenters", c)
    op.drop_index("ix_capacity_availability_datacenter_id", table_name="capacity_availability")
    for c in ("address", "datacenter_id", "max_price_per_gpu_hour", "min_price_per_gpu_hour"):
        op.drop_column("capacity_availability", c)
    for c in ("paid_date", "paid_amount", "payment_status", "price_approved_by", "price_status", "price_per_gpu_hour"):
        op.drop_column("opportunities", c)
    for col in ("referral_id", "am_id", "ae_id"):
        op.drop_index(f"ix_opportunities_{col}", table_name="opportunities")
        op.drop_column("opportunities", col)
