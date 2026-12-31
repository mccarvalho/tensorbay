"""Sales & Opportunity pydantic schemas (pydantic v2)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from neocloud.domains.sales.models import GPUS_PER_SERVER, QuoteStatus, SalesStage

# --------------------------------------------------------------------------- #
# Opportunity
# --------------------------------------------------------------------------- #


def _whole_servers(v: int | None) -> int | None:
    if v is not None and v % GPUS_PER_SERVER:
        raise ValueError(f"GPUs are sold in whole servers: use a multiple of {GPUS_PER_SERVER}")
    return v


class OpportunityBase(BaseModel):
    customer_id: str
    short_name: str | None = Field(default=None, max_length=60)
    gpu_model: str
    sku_id: str | None = None
    quantity: int = Field(gt=0)
    expected_start: date | None = None
    duration_months: int = Field(gt=0)
    commercial_model: str
    expected_mrr: Decimal
    probability: int = Field(default=0, ge=0, le=100)
    sales_stage: SalesStage = SalesStage.NEW_LEAD
    region: str | None = Field(default=None, max_length=64)
    assigned_to: str | None = Field(default=None, max_length=255)
    next_action: str | None = Field(default=None, max_length=255)
    escrow_required: bool = True
    upfront_pct: Decimal | None = Field(default=None, gt=0, lt=100)
    node_spec: str | None = Field(default=None, max_length=500)
    payment_structure: Literal["A", "B", "C", "D"] | None = None
    first_delivery_date: date | None = None
    latest_delivery_date: date | None = None
    account_owner: str | None = None
    account_owner_email: str | None = None
    account_owner_sub: str | None = None
    msa_date: date | None = None
    ae_id: str | None = Field(default=None, max_length=36)
    am_id: str | None = Field(default=None, max_length=36)
    referral_id: str | None = Field(default=None, max_length=36)
    referral_person: str | None = Field(default=None, max_length=255)
    price_per_gpu_hour: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    payment_status: Literal["UNPAID", "PARTIAL", "PAID"] | None = None
    paid_amount: Decimal | None = Field(default=None, ge=0)
    paid_date: date | None = None


class OpportunityCreate(OpportunityBase):
    # With a price per GPU-hour the MRR is calculated, so it may be left out.
    expected_mrr: Decimal | None = None  # type: ignore[assignment]

    @model_validator(mode="after")
    def _price_or_mrr(self) -> "OpportunityCreate":
        if self.expected_mrr is None and self.price_per_gpu_hour is None:
            raise ValueError("Give the price per GPU-hour (the MRR is calculated) or the MRR")
        return self

    # Only new and edited deals: older deals with other sizes must still be listed.
    _servers = field_validator("quantity")(_whole_servers)


class OpportunityUpdate(BaseModel):
    customer_id: str | None = None
    short_name: str | None = Field(default=None, max_length=60)
    gpu_model: str | None = None
    sku_id: str | None = None
    quantity: int | None = Field(default=None, gt=0)
    availability_offer_id: str | None = Field(default=None, max_length=36)
    expected_start: date | None = None
    duration_months: int | None = Field(default=None, gt=0)
    commercial_model: str | None = None
    expected_mrr: Decimal | None = None
    probability: int | None = Field(default=None, ge=0, le=100)
    sales_stage: SalesStage | None = None
    region: str | None = Field(default=None, max_length=64)
    assigned_to: str | None = Field(default=None, max_length=255)
    next_action: str | None = Field(default=None, max_length=255)
    escrow_required: bool | None = None
    upfront_pct: Decimal | None = Field(default=None, gt=0, lt=100)
    node_spec: str | None = Field(default=None, max_length=500)
    payment_structure: Literal["A", "B", "C", "D"] | None = None
    first_delivery_date: date | None = None
    latest_delivery_date: date | None = None
    account_owner: str | None = None
    account_owner_email: str | None = None
    account_owner_sub: str | None = None
    msa_date: date | None = None
    ae_id: str | None = Field(default=None, max_length=36)
    am_id: str | None = Field(default=None, max_length=36)
    referral_id: str | None = Field(default=None, max_length=36)
    referral_person: str | None = Field(default=None, max_length=255)
    price_per_gpu_hour: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    payment_status: Literal["UNPAID", "PARTIAL", "PAID"] | None = None
    paid_amount: Decimal | None = Field(default=None, ge=0)
    paid_date: date | None = None

    _servers = field_validator("quantity")(_whole_servers)


class InventoryLane(BaseModel):
    gpu_model: str
    physical: int
    allocated: int
    reserved: int
    available: int
    incoming: int
    open_demand: int


class OpportunityRead(OpportunityBase):
    # The fee tier TensorBay confirmed for the partner (set from the lead; read-only here).
    referral_tier: str | None = None
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str | None = None
    stage_before_hold: str | None = None
    availability_offer_id: str | None = None
    committed_qty: int | None = None
    price_status: str | None = None
    price_approved_by: str | None = None
    payment_status: str = "UNPAID"  # type: ignore[assignment]
    min_order_status: str | None = None
    min_order_approved_by: str | None = None
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------- #
# QuoteItem
# --------------------------------------------------------------------------- #


class QuoteItemBase(BaseModel):
    sku_id: str
    quantity: int = Field(gt=0)
    unit_price: Decimal
    discount_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class QuoteItemCreate(QuoteItemBase):
    pass


class QuoteItemRead(QuoteItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    quote_id: str


# --------------------------------------------------------------------------- #
# Quote
# --------------------------------------------------------------------------- #


class QuoteBase(BaseModel):
    opportunity_id: str
    quote_number: str
    status: QuoteStatus = QuoteStatus.DRAFT
    term_months: int = Field(gt=0)
    commitment: Decimal | None = None
    sla: str | None = None
    valid_until: date | None = None
    total_amount: Decimal = Decimal("0")


class QuoteCreate(QuoteBase):
    items: list[QuoteItemCreate] = Field(default_factory=list)


class QuoteUpdate(BaseModel):
    quote_number: str | None = None
    status: QuoteStatus | None = None
    term_months: int | None = Field(default=None, gt=0)
    commitment: Decimal | None = None
    sla: str | None = None
    valid_until: date | None = None
    total_amount: Decimal | None = None


class QuoteRead(QuoteBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str | None = None
    created_at: datetime
    updated_at: datetime
    items: list[QuoteItemRead] = Field(default_factory=list)
