"""Capacity Management models (product plan section 12 / EPIC 06).

The capacity ledger is computed on demand from the GPU asset inventory. Future
supply is persisted as IncomingCapacity rows (Future Capacity): hardware ordered
but not yet installed. A SupplyOrder groups the delivery lots of one supplier
contract (e.g. 64 HGX B300 servers = 512 GPUs from Positivo) so the whole order
is registered once, by totals, without creating SKU-level assets.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from neocloud.db.base import AuditMixin, Base, UUIDMixin


class ProcurementStatus(StrEnum):
    """Lifecycle of an incoming-capacity (hardware procurement) record."""

    NEGOTIATING = "NEGOTIATING"
    ORDERED = "ORDERED"
    IN_TRANSIT = "IN_TRANSIT"
    DELIVERED = "DELIVERED"
    OPERATIONAL = "OPERATIONAL"


# Statuses that represent committed supply (counted in the capacity ledger as
# incoming). NEGOTIATING is pipeline-only and must NOT be counted as committed.
COMMITTED_PROCUREMENT_STATUSES = frozenset(
    {
        ProcurementStatus.ORDERED,
        ProcurementStatus.IN_TRANSIT,
        ProcurementStatus.DELIVERED,
        ProcurementStatus.OPERATIONAL,
    }
)


class IncomingCapacity(Base, UUIDMixin, AuditMixin):
    __tablename__ = "capacity_incoming"

    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("suppliers.id"), nullable=True, index=True
    )
    status: Mapped[ProcurementStatus] = mapped_column(
        String(16), nullable=False, default=ProcurementStatus.NEGOTIATING, index=True
    )
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # Estimated dates (while NEGOTIATING / ORDERED / IN_TRANSIT)
    expected_delivery: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_operational: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Official / actual dates (once DELIVERED / OPERATIONAL)
    actual_delivery: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_operational: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_order: Mapped[str | None] = mapped_column(String(128), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Delivery lot of a SupplyOrder (null = standalone incoming record).
    order_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("capacity_supply_orders.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    lot_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Shipment from the assembly site to the data center (Supply Chain).
    carrier: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tracking_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    shipped_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    received_at_dc: Mapped[date | None] = mapped_column(Date, nullable=True)


class SupplyOrder(Base, UUIDMixin, AuditMixin):
    """One supplier contract for GPU servers, recorded by totals.

    Its delivery lots are IncomingCapacity rows (``order_id``). The order holds
    what is contracted; the lots hold when it arrives. Individual servers and
    GPUs are added to Inventory later, when serial numbers are known.
    """

    __tablename__ = "capacity_supply_orders"

    reference: Mapped[str] = mapped_column(String(128), nullable=False)
    supplier_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("suppliers.id"), nullable=True, index=True
    )
    supplier_quote: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[ProcurementStatus] = mapped_column(
        String(16), nullable=False, default=ProcurementStatus.ORDERED, index=True
    )
    signed_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    server_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gpus_per_server: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    servers: Mapped[int] = mapped_column(Integer, nullable=False)
    gpus_total: Mapped[int] = mapped_column(Integer, nullable=False)

    unit_price_per_server: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    total_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)

    assembly_site: Mapped[str | None] = mapped_column(String(255), nullable=True)
    destination_site: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tax_regime: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_window: Mapped[str | None] = mapped_column(String(128), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The deployment this purchase belongs to (Supply Chain).
    deployment_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)


class AvailabilityOffer(Base, UUIDMixin, AuditMixin):
    """What TensorBay can offer a customer: a GPU model at a site, now or from a given month.

    This is the sales-facing list ("Immediate availability", "January", "February"...). It does not
    feed the capacity ledger: the ledger counts assets and procurement, this list is what sales may quote.
    ``available_from`` is the first day of the month the capacity can be delivered; null = immediate.
    """

    __tablename__ = "capacity_availability"

    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cooling: Mapped[str | None] = mapped_column(String(8), nullable=True)  # AIR | LIQUID
    quantity_unit: Mapped[str] = mapped_column(String(8), nullable=False, default="GPUS")  # GPUS | RACKS
    site: Mapped[str] = mapped_column(String(255), nullable=False)
    # Who provides the capacity (Oracle, Kona...). Internal: not in the text sent to customers.
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    available_from: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    total_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    price_per_gpu_hour: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    # Price range per GPU-hour: the maximum is what the opportunity form proposes; below the minimum a deal
    # needs an administrator.
    min_price_per_gpu_hour: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    max_price_per_gpu_hour: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    # Inventory data center this line sits in (its address is used when the line has none of its own).
    datacenter_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set when a deployment (Supply Chain) manages this line: edited there, not by hand.
    deployment_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
