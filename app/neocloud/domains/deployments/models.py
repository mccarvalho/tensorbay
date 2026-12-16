"""Deployments: following GPUs we buy from the energy/data center contract to the first token.

A deployment is one program (for example 64 HGX B300 servers going to a data center in Brazil). It has
its parties (who does what), a checklist of milestones by workstream, its costs and a feed of updates.
The purchase itself is a ``SupplyOrder`` linked here; when the capacity is ready it feeds the sales
availability list (``AvailabilityOffer.deployment_id``).
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from neocloud.db.base import AuditMixin, Base, UUIDMixin


class DeploymentType(StrEnum):
    OWN_HARDWARE = "OWN_HARDWARE"
    CLOUD_PROVIDER = "CLOUD_PROVIDER"


class DeploymentPhase(StrEnum):
    PLANNING = "PLANNING"
    PROCUREMENT = "PROCUREMENT"
    MANUFACTURING = "MANUFACTURING"
    LOGISTICS = "LOGISTICS"
    INSTALLATION = "INSTALLATION"
    READY = "READY"  # Ready for Service
    CANCELLED = "CANCELLED"


class MilestoneStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"
    BLOCKED = "BLOCKED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class PartyRole(StrEnum):
    MANUFACTURER = "MANUFACTURER"
    SELLER_ASSEMBLER = "SELLER_ASSEMBLER"
    INSTALLER = "INSTALLER"
    DATACENTER = "DATACENTER"
    POWER = "POWER"
    LOGISTICS = "LOGISTICS"
    INSURER = "INSURER"
    SOFTWARE = "SOFTWARE"
    CLOUD_PROVIDER = "CLOUD_PROVIDER"
    OTHER = "OTHER"


class CostCategory(StrEnum):
    SERVER_PURCHASE = "SERVER_PURCHASE"
    DC_SETUP = "DC_SETUP"
    DC_MONTHLY = "DC_MONTHLY"
    POWER = "POWER"
    FREIGHT = "FREIGHT"
    INSURANCE = "INSURANCE"
    SOFTWARE_LICENSES = "SOFTWARE_LICENSES"
    WARRANTY = "WARRANTY"
    INSTALLATION = "INSTALLATION"
    TAXES_CUSTOMS = "TAXES_CUSTOMS"
    OTHER = "OTHER"


class CostStatus(StrEnum):
    PLANNED = "PLANNED"
    INVOICED = "INVOICED"
    PAID = "PAID"


class Deployment(Base, UUIDMixin, AuditMixin):
    __tablename__ = "deployments"

    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False, default=DeploymentType.OWN_HARDWARE)
    phase: Mapped[str] = mapped_column(String(16), nullable=False, default=DeploymentPhase.PLANNING, index=True)

    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    cooling: Mapped[str | None] = mapped_column(String(8), nullable=True)  # AIR | LIQUID
    quantity_unit: Mapped[str] = mapped_column(String(8), nullable=False, default="GPUS")  # GPUS | RACKS
    units: Mapped[int] = mapped_column(Integer, nullable=False)  # servers, or racks
    gpus_total: Mapped[int] = mapped_column(Integer, nullable=False)

    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    site_label: Mapped[str] = mapped_column(String(255), nullable=False)  # what sales sees: "Brazil (São Paulo)"
    datacenter_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("inventory_datacenters.id"), nullable=True
    )
    owner: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Internal target for Ready for Service, and the month sales may quote (blank: not offered yet).
    target_rfs_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    commercial_release_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # IT power in kW (estimated from the spec sheet; contracted/energized come from the data center).
    power_required_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 1), nullable=True)
    power_contracted_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 1), nullable=True)
    power_energized_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 1), nullable=True)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class DeploymentParty(Base, UUIDMixin, AuditMixin):
    __tablename__ = "deployment_parties"

    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    supplier_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("suppliers.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)  # kept even if the supplier is renamed
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    legal_entity: Mapped[str | None] = mapped_column(String(255), nullable=True)  # our entity on the contract
    contract_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact: Mapped[str | None] = mapped_column(String(512), nullable=True)


class DeploymentMilestone(Base, UUIDMixin, AuditMixin):
    __tablename__ = "deployment_milestones"

    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    workstream: Mapped[str] = mapped_column(String(24), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=MilestoneStatus.NOT_STARTED)
    planned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    forecast_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    clause: Mapped[str | None] = mapped_column(String(128), nullable=True)  # where the contract says it
    note: Mapped[str | None] = mapped_column(Text, nullable=True)  # guidance from the template
    doc_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    is_gate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class DeploymentCost(Base, UUIDMixin, AuditMixin):
    __tablename__ = "deployment_costs"

    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    amount_planned: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    amount_paid: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=CostStatus.PLANNED)
    milestone_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    invoice_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fx_note: Mapped[str | None] = mapped_column(String(255), nullable=True)  # e.g. "PTAX sell 06/10: 5.42"
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class DeploymentUpdate(Base, UUIDMixin, AuditMixin):
    """A note in the deployment's feed."""

    __tablename__ = "deployment_updates"

    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author: Mapped[str | None] = mapped_column(String(320), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
