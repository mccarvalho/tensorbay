"""Sales & Opportunity models (EPIC 03 / product plan section 9).

Models the commercial funnel: Opportunity -> Quote -> QuoteItem. A Quote is a
priced proposal derived from an Opportunity; QuoteItems are the per-SKU lines.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from neocloud.db.base import AuditMixin, Base, TenantMixin, UUIDMixin


class SalesStage(StrEnum):
    """Deal substages, in funnel order.

    The pipeline has five macro stages (see ``MACRO_STAGES``), each owned by a
    department; a deal stores only its substage and the macro stage is derived.
    ON_HOLD and LOST sit outside the flow. WON ("Won · Live/Billing") is the
    commission trigger. The escrow substages are skipped on deals with
    ``escrow_required = False``.
    """

    # 1. Lead
    NEW_LEAD = "NEW_LEAD"
    CONTACTED = "CONTACTED"
    INTRO_CALL = "INTRO_CALL"
    PROPOSAL_SENT = "PROPOSAL_SENT"
    POC = "POC"
    # 2. KYC & Contracts
    KYC_SCREENING = "KYC_SCREENING"
    DOCS_SENT = "DOCS_SENT"  # MSA / Order Form sent
    UNDER_REVIEW = "UNDER_REVIEW"
    SIGNED = "SIGNED"
    # 3. Payment
    ESCROW_SETUP = "ESCROW_SETUP"
    AWAITING_DEPOSIT = "AWAITING_DEPOSIT"
    ESCROW_FUNDED = "ESCROW_FUNDED"
    # 4. Deployment
    PROVISIONING = "PROVISIONING"
    READY_FOR_TESTING = "READY_FOR_TESTING"
    ACCEPTANCE_TESTING = "ACCEPTANCE_TESTING"
    ACCEPTED = "ACCEPTED"
    # 5. Active Contract
    WON = "WON"  # Live / Billing
    SUPPORT_SLA = "SUPPORT_SLA"
    RENEWAL = "RENEWAL"
    # Outside the flow
    ON_HOLD = "ON_HOLD"
    LOST = "LOST"


S = SalesStage

# macro stage -> (name, owning department, substages)
MACRO_STAGES: dict[int, tuple[str, str, tuple[SalesStage, ...]]] = {
    1: ("Lead", "Commercial - Sales & Partnerships", (S.NEW_LEAD, S.CONTACTED, S.INTRO_CALL, S.PROPOSAL_SENT, S.POC)),
    2: ("KYC & Contracts", "Legal & Compliance", (S.KYC_SCREENING, S.DOCS_SENT, S.UNDER_REVIEW, S.SIGNED)),
    3: ("Payment", "Finance", (S.ESCROW_SETUP, S.AWAITING_DEPOSIT, S.ESCROW_FUNDED)),
    4: ("Deployment", "Technical Operations", (S.PROVISIONING, S.READY_FOR_TESTING, S.ACCEPTANCE_TESTING, S.ACCEPTED)),
    5: ("Active Contract", "Customer Success", (S.WON, S.SUPPORT_SLA, S.RENEWAL)),
}

ESCROW_STAGES: tuple[SalesStage, ...] = (S.ESCROW_SETUP, S.AWAITING_DEPOSIT, S.ESCROW_FUNDED)

# Stages of a signed, running contract: these count for commissions.
ACTIVE_STAGES: tuple[SalesStage, ...] = MACRO_STAGES[5][2]

# Still being worked: everything except active contracts, on hold and lost.
# Commercial rules: GPUs are sold in whole 8-GPU servers, and an order has a minimum size (32 servers).
# Below it a deal is saved but waits for an administrator before it can go past the proposal.
HOURS_PER_MONTH = 730
GPUS_PER_SERVER = 8
MIN_ORDER_SERVERS = 32
MIN_ORDER_GPUS = GPUS_PER_SERVER * MIN_ORDER_SERVERS
STAGES_WITHOUT_APPROVAL: frozenset[str] = frozenset(
    {"NEW_LEAD", "CONTACTED", "INTRO_CALL", "PROPOSAL_SENT", "POC", "ON_HOLD", "LOST"}
)

# From the contract signature on, the deal's GPUs are taken out of the availability list.
COMMITTED_STAGES: frozenset[str] = frozenset(
    x.value for x in (S.SIGNED, S.ESCROW_SETUP, S.AWAITING_DEPOSIT, S.ESCROW_FUNDED, S.PROVISIONING,
                      S.READY_FOR_TESTING, S.ACCEPTANCE_TESTING, S.ACCEPTED, S.WON, S.SUPPORT_SLA, S.RENEWAL)
)

OPEN_STAGES: tuple[SalesStage, ...] = tuple(
    s for s in SalesStage if s not in ACTIVE_STAGES and s not in (S.ON_HOLD, S.LOST)
)

# Win probability a deal gets when it moves into a stage (editable per deal).
# ON_HOLD is absent on purpose: putting a deal on hold keeps its probability.
STAGE_PROBABILITY: dict[SalesStage, int] = {
    S.NEW_LEAD: 10, S.CONTACTED: 15, S.INTRO_CALL: 20, S.PROPOSAL_SENT: 35, S.POC: 50,
    S.KYC_SCREENING: 55, S.DOCS_SENT: 60, S.UNDER_REVIEW: 65, S.SIGNED: 80,
    S.ESCROW_SETUP: 82, S.AWAITING_DEPOSIT: 85, S.ESCROW_FUNDED: 90,
    S.PROVISIONING: 90, S.READY_FOR_TESTING: 92, S.ACCEPTANCE_TESTING: 94, S.ACCEPTED: 97,
    S.WON: 100, S.SUPPORT_SLA: 100, S.RENEWAL: 100,
    S.LOST: 0,
}


class QuoteStatus(StrEnum):
    DRAFT = "DRAFT"
    SENT = "SENT"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class Opportunity(Base, UUIDMixin, AuditMixin, TenantMixin):
    __tablename__ = "opportunities"

    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # Short label used to name the deal's Drive folder: "YYYY-MM-<short_name>".
    short_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    gpu_model: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    duration_months: Mapped[int] = mapped_column(Integer, nullable=False)
    commercial_model: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_mrr: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    probability: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sales_stage: Mapped[SalesStage] = mapped_column(
        String(32), nullable=False, default=SalesStage.NEW_LEAD
    )
    # Stage a deal was in before ON_HOLD, so resuming can put it back.
    stage_before_hold: Mapped[str | None] = mapped_column(String(32), nullable=True)
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Person currently responsible (the department comes from the macro stage).
    assigned_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    next_action: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # False for deals without an escrow account: the Payment substages are skipped.
    # V4 Order Form: the negotiated advance (greater than 0% and less than 100% of the
    # Committed Value), how the balance is paid (A-D) and the delivery targets.
    # What one node (or rack) is, in one line, for the Order Form. Written from the GPU spec sheet
    # the first time a document needs it, so every document of the deal says the same; editable.
    node_spec: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # null = meets the minimum order; PENDING = below it, waiting for an admin; APPROVED = an admin accepted it.
    min_order_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    min_order_approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Availability line the GPUs come from, and how many units (of that line) are held for this deal
    # while it is signed or later. Set at SIGNED, released if the deal goes back, is lost or deleted.
    availability_offer_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    committed_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # People credited on the deal (SalesRep ids: AE, AM and the referral partner, a FINDER).
    # Date of the MSA (the signature): set when the deal reaches SIGNED, editable. Fills the contract documents.
    msa_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ae_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    am_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    referral_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Who at the partner made the indication, and the fee tier confirmed by TensorBay (copied from the lead).
    referral_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    referral_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Price per GPU-hour; when set, expected_mrr = GPUs x price x 730 h. Below the availability floor it waits
    # for an administrator (price_status PENDING), like an order under the minimum.
    price_per_gpu_hour: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    price_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    price_approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # What the customer has paid so far, whatever the stage (a deal can be paid before it is deployed).
    payment_status: Mapped[str] = mapped_column(String(8), nullable=False, default="UNPAID", server_default="UNPAID")
    paid_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    upfront_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    payment_structure: Mapped[str | None] = mapped_column(String(1), nullable=True)
    first_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    latest_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    escrow_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    account_owner: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_owner_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_owner_sub: Mapped[str | None] = mapped_column(String(64), nullable=True)

    quotes: Mapped[list["Quote"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )


class Quote(Base, UUIDMixin, AuditMixin, TenantMixin):
    __tablename__ = "quotes"

    opportunity_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("opportunities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quote_number: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[QuoteStatus] = mapped_column(
        String(32), nullable=False, default=QuoteStatus.DRAFT
    )
    term_months: Mapped[int] = mapped_column(Integer, nullable=False)
    commitment: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    sla: Mapped[str | None] = mapped_column(String(255), nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0")
    )

    opportunity: Mapped["Opportunity"] = relationship(back_populates="quotes")
    items: Mapped[list["QuoteItem"]] = relationship(
        back_populates="quote", cascade="all, delete-orphan"
    )


class QuoteItem(Base, UUIDMixin, AuditMixin):
    __tablename__ = "quote_items"

    quote_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[str] = mapped_column(String(36), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0")
    )

    quote: Mapped["Quote"] = relationship(back_populates="items")
