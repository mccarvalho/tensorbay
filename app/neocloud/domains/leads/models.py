"""Inbound lead model.

A Lead is the inbox stage *before* a Customer/Opportunity exists: an unqualified
inquiry from the website pricing form. It is routed to an Account Manager by
region, worked (NEW -> CONTACTED -> QUALIFIED), and then either converted into
a Customer (+ optional Opportunity) or disqualified.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import false, true, JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from neocloud.db.base import AuditMixin, Base, UUIDMixin


class LeadStatus(StrEnum):
    NEW = "NEW"
    CONTACTED = "CONTACTED"
    QUALIFIED = "QUALIFIED"
    CONVERTED = "CONVERTED"
    DISQUALIFIED = "DISQUALIFIED"


# Statuses that still count as "open" work for routing load and duplicate checks.
OPEN_STATUSES = (LeadStatus.NEW, LeadStatus.CONTACTED, LeadStatus.QUALIFIED)


class Lead(Base, UUIDMixin, AuditMixin):
    __tablename__ = "leads"

    # Idempotency key supplied by the website; a retry with the same value never
    # creates a second lead.
    submission_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True, index=True
    )
    source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="website_pricing_request"
    )

    # Contact
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Request details
    sku_of_interest: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gpu_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pricing_model_or_term: Mapped[str | None] = mapped_column(String(255), nullable=True)
    site_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    region: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Workflow
    status: Mapped[LeadStatus] = mapped_column(
        String(16), nullable=False, default=LeadStatus.NEW, index=True
    )
    assigned_rep_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_reps.id"), nullable=True, index=True
    )
    # True when the submission was missing something we'd expect (e.g. no
    # recognisable region) so a human should look at it.
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Set when an open lead from the same email already exists.
    duplicate_of_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    disqualified_reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Conversion links
    converted_customer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    converted_opportunity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    # Referral: the partner (a FINDER SalesRep) that sent this lead, when the email/form was received and
    # whether the partner is still to be confirmed by a manager.
    referral_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    referral_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # Who at the partner made the indication, and the Registration (Schedule A of the Referral Agreement):
    # its answers, where it stands, the 10 business-day clock and the fee tier.
    referral_person_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    referral_person_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    referral_registration: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    referral_reg_status: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    referral_complete_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_protection_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referral_tier_proposed: Mapped[str | None] = mapped_column(String(16), nullable=True)
    referral_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Everything the website sent, verbatim (incl. unknown extra fields).
    raw_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class LeadEmail(Base, UUIDMixin, AuditMixin):
    """An email exchanged with a lead, kept on the lead until it converts (then it moves to the customer)."""

    __tablename__ = "lead_emails"

    lead_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    from_addr: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class ReferralContact(Base, UUIDMixin, AuditMixin):
    """A person at a referral partner who sends indications (the partner is a FINDER ``SalesRep``)."""

    __tablename__ = "referral_contacts"

    partner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    # False until a manager confirms a sender that was only recognised by the partner's domain or code.
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
