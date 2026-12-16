"""Deployments: supply chain follow-up of the GPUs we buy (parties, milestones, costs, updates)

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
"""
import sqlalchemy as sa
from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def _audit() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "deployments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("phase", sa.String(16), nullable=False),
        sa.Column("gpu_model", sa.String(64), nullable=False),
        sa.Column("cooling", sa.String(8), nullable=True),
        sa.Column("quantity_unit", sa.String(8), nullable=False),
        sa.Column("units", sa.Integer, nullable=False),
        sa.Column("gpus_total", sa.Integer, nullable=False),
        sa.Column("country", sa.String(64), nullable=True),
        sa.Column("site_label", sa.String(255), nullable=False),
        sa.Column("datacenter_id", sa.String(36), sa.ForeignKey("inventory_datacenters.id"), nullable=True),
        sa.Column("owner", sa.String(255), nullable=True),
        sa.Column("target_rfs_date", sa.Date, nullable=True),
        sa.Column("commercial_release_date", sa.Date, nullable=True),
        sa.Column("power_required_kw", sa.Numeric(10, 1), nullable=True),
        sa.Column("power_contracted_kw", sa.Numeric(10, 1), nullable=True),
        sa.Column("power_energized_kw", sa.Numeric(10, 1), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        *_audit(),
    )
    op.create_index("ix_deployments_phase", "deployments", ["phase"])

    op.create_table(
        "deployment_parties",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("deployment_id", sa.String(36), sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier_id", sa.String(36), sa.ForeignKey("suppliers.id"), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("legal_entity", sa.String(255), nullable=True),
        sa.Column("contract_ref", sa.String(255), nullable=True),
        sa.Column("scope", sa.Text, nullable=True),
        sa.Column("contact", sa.String(512), nullable=True),
        *_audit(),
    )
    op.create_index("ix_deployment_parties_deployment_id", "deployment_parties", ["deployment_id"])

    op.create_table(
        "deployment_milestones",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("deployment_id", sa.String(36), sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("workstream", sa.String(24), nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("owner", sa.String(255), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("planned_date", sa.Date, nullable=True),
        sa.Column("forecast_date", sa.Date, nullable=True),
        sa.Column("actual_date", sa.Date, nullable=True),
        sa.Column("blocked_reason", sa.String(512), nullable=True),
        sa.Column("clause", sa.String(128), nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("doc_url", sa.String(1024), nullable=True),
        sa.Column("is_gate", sa.Boolean, nullable=False, server_default=sa.false()),
        *_audit(),
    )
    op.create_index("ix_deployment_milestones_deployment_id", "deployment_milestones", ["deployment_id"])

    op.create_table(
        "deployment_costs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("deployment_id", sa.String(36), sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("supplier_name", sa.String(255), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount_planned", sa.Numeric(18, 2), nullable=True),
        sa.Column("amount_paid", sa.Numeric(18, 2), nullable=True),
        sa.Column("due_date", sa.Date, nullable=True),
        sa.Column("paid_date", sa.Date, nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("milestone_code", sa.String(48), nullable=True),
        sa.Column("invoice_ref", sa.String(128), nullable=True),
        sa.Column("fx_note", sa.String(255), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        *_audit(),
    )
    op.create_index("ix_deployment_costs_deployment_id", "deployment_costs", ["deployment_id"])

    op.create_table(
        "deployment_updates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("deployment_id", sa.String(36), sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author", sa.String(320), nullable=True),
        sa.Column("body", sa.Text, nullable=False),
        *_audit(),
    )
    op.create_index("ix_deployment_updates_deployment_id", "deployment_updates", ["deployment_id"])

    op.add_column("capacity_supply_orders", sa.Column("deployment_id", sa.String(36), nullable=True))
    op.create_index("ix_capacity_supply_orders_deployment_id", "capacity_supply_orders", ["deployment_id"])
    op.add_column("capacity_availability", sa.Column("deployment_id", sa.String(36), nullable=True))
    op.create_index("ix_capacity_availability_deployment_id", "capacity_availability", ["deployment_id"])


def downgrade() -> None:
    op.drop_index("ix_capacity_availability_deployment_id", "capacity_availability")
    op.drop_column("capacity_availability", "deployment_id")
    op.drop_index("ix_capacity_supply_orders_deployment_id", "capacity_supply_orders")
    op.drop_column("capacity_supply_orders", "deployment_id")
    for t in ("deployment_updates", "deployment_costs", "deployment_milestones", "deployment_parties", "deployments"):
        op.drop_table(t)
