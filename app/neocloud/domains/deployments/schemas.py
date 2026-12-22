from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TypeLit = Literal["OWN_HARDWARE", "CLOUD_PROVIDER"]
RoleLit = Literal["MANUFACTURER", "SELLER_ASSEMBLER", "INSTALLER", "DATACENTER", "POWER", "LOGISTICS",
                  "INSURER", "SOFTWARE", "CLOUD_PROVIDER", "OTHER"]
StatusLit = Literal["NOT_STARTED", "IN_PROGRESS", "DONE", "BLOCKED", "NOT_APPLICABLE"]
CategoryLit = Literal["SERVER_PURCHASE", "DC_SETUP", "DC_MONTHLY", "POWER", "FREIGHT", "INSURANCE",
                      "SOFTWARE_LICENSES", "WARRANTY", "INSTALLATION", "TAXES_CUSTOMS", "OTHER"]
CostStatusLit = Literal["PLANNED", "INVOICED", "PAID"]


class PartyIn(BaseModel):
    supplier_id: str | None = Field(default=None, max_length=36)
    name: str = Field(..., min_length=1, max_length=255)
    role: RoleLit
    legal_entity: str | None = Field(default=None, max_length=255)
    contract_ref: str | None = Field(default=None, max_length=255)
    scope: str | None = None
    contact: str | None = Field(default=None, max_length=512)


class PartyUpdate(BaseModel):
    supplier_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)
    role: RoleLit | None = None
    legal_entity: str | None = None
    contract_ref: str | None = None
    scope: str | None = None
    contact: str | None = None


class PartyRead(PartyIn):
    model_config = ConfigDict(from_attributes=True)
    id: str


class DeploymentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    type: TypeLit = "OWN_HARDWARE"
    gpu_model: str = Field(..., min_length=1, max_length=64)
    cooling: Literal["AIR", "LIQUID"] | None = None
    units: int = Field(..., gt=0, description="Servers (or racks for NVL72 platforms)")
    country: str | None = Field(default=None, max_length=64)
    site_label: str = Field(..., min_length=1, max_length=255)
    owner: str | None = Field(default=None, max_length=255)
    target_rfs_date: date | None = None
    commercial_release_date: date | None = None
    parties: list[PartyIn] = []
    # Purchase price in USD (the Positivo contract): adds the two installment cost lines.
    purchase_total_usd: Decimal | None = Field(default=None, gt=0)
    first_installment_pct: Decimal = Field(default=Decimal("40"), gt=0, lt=100)
    notes: str | None = None


class DeploymentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    owner: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=64)
    site_label: str | None = Field(default=None, min_length=1, max_length=255)
    cooling: Literal["AIR", "LIQUID"] | None = None
    target_rfs_date: date | None = None
    commercial_release_date: date | None = None
    power_required_kw: Decimal | None = Field(default=None, ge=0)
    power_contracted_kw: Decimal | None = Field(default=None, ge=0)
    power_energized_kw: Decimal | None = Field(default=None, ge=0)
    datacenter_id: str | None = Field(default=None, max_length=36)
    notes: str | None = None
    cancelled: bool | None = None


class MilestoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    owner: str | None = Field(default=None, max_length=255)
    status: StatusLit | None = None
    planned_date: date | None = None
    forecast_date: date | None = None
    actual_date: date | None = None
    blocked_reason: str | None = Field(default=None, max_length=512)
    doc_url: str | None = Field(default=None, max_length=1024)
    note: str | None = None


class MilestoneCreate(BaseModel):
    workstream: str = Field(..., max_length=24)
    name: str = Field(..., min_length=1, max_length=255)
    owner: str | None = Field(default=None, max_length=255)
    planned_date: date | None = None


class MilestoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    code: str
    workstream: str
    seq: int
    name: str
    owner: str | None
    status: str
    planned_date: date | None
    forecast_date: date | None
    actual_date: date | None
    blocked_reason: str | None
    clause: str | None
    note: str | None
    doc_url: str | None
    is_gate: bool


class CostIn(BaseModel):
    category: CategoryLit
    description: str = Field(..., min_length=1, max_length=255)
    supplier_name: str | None = Field(default=None, max_length=255)
    currency: Literal["USD", "BRL", "EUR"] = "USD"
    amount_planned: Decimal | None = Field(default=None, ge=0)
    amount_paid: Decimal | None = Field(default=None, ge=0)
    due_date: date | None = None
    paid_date: date | None = None
    status: CostStatusLit = "PLANNED"
    milestone_code: str | None = Field(default=None, max_length=48)
    invoice_ref: str | None = Field(default=None, max_length=128)
    fx_note: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class CostUpdate(BaseModel):
    category: CategoryLit | None = None
    description: str | None = Field(default=None, min_length=1, max_length=255)
    supplier_name: str | None = None
    currency: Literal["USD", "BRL", "EUR"] | None = None
    amount_planned: Decimal | None = Field(default=None, ge=0)
    amount_paid: Decimal | None = Field(default=None, ge=0)
    due_date: date | None = None
    paid_date: date | None = None
    status: CostStatusLit | None = None
    milestone_code: str | None = None
    invoice_ref: str | None = None
    fx_note: str | None = None
    notes: str | None = None


class CostRead(CostIn):
    model_config = ConfigDict(from_attributes=True)
    id: str


class UpdateIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=4000)


class UpdateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    author: str | None
    body: str
    created_at: datetime


class OrderLink(BaseModel):
    id: str
    reference: str
    status: str
    servers: int
    gpus_total: int
    next_delivery: date | None = None
    total_value: Decimal | None = None  # only with the cost permission
    currency: str | None = None


class Window(BaseModel):
    clock_start: date
    earliest: date
    latest: date


class DeploymentSummary(BaseModel):
    id: str
    code: str
    name: str
    type: str
    phase: str
    health: str  # ON_TRACK | AT_RISK | DELAYED | READY | CANCELLED
    gpu_model: str
    cooling: str | None
    units: int
    quantity_unit: str
    gpus_total: int
    country: str | None
    site_label: str
    owner: str | None
    target_rfs_date: date | None
    commercial_release_date: date | None
    rfs_forecast: date | None
    progress_pct: int
    open_blocked: int
    next_milestone: str | None
    next_milestone_date: date | None
    window: Window | None = None
    power_required_kw: Decimal | None = None
    power_contracted_kw: Decimal | None = None
    power_energized_kw: Decimal | None = None
    datacenter_id: str | None = None
    notes: str | None = None
    created_at: datetime


class CostTotal(BaseModel):
    currency: str
    planned: Decimal
    paid: Decimal


class DeploymentDetail(DeploymentSummary):
    parties: list[PartyRead]
    milestones: list[MilestoneRead]
    workstreams: list[tuple[str, str]]
    updates: list[UpdateRead]
    orders: list[OrderLink]
    managed_availability: bool = False
    costs: list[CostRead] | None = None  # None: the user may not see costs
    cost_totals: list[CostTotal] | None = None


class HandoverIn(BaseModel):
    csv: str = Field(..., min_length=1, description="server_serial,gpu_serial[,rack] with one row per GPU")
    partial: bool = False
