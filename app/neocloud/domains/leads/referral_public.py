"""Public referral form (no login): a partner's private link carries its code.

  GET  /public/referral/{code}   the partner's name for the page header
  POST /public/referral          the indication; creates the same lead an email would
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.core.config import Settings, get_settings
from neocloud.db.session import get_session
from neocloud.domains.economics.models import RepStatus, RepType, SalesRep
from neocloud.domains.leads import referral_registration as reg
from neocloud.domains.leads import referrals
from neocloud.domains.leads.parsing import clean, parse_gpu_count, split_region

public_router = APIRouter(prefix="/public/referral", tags=["Referral form (public)"])

Session = Annotated[AsyncSession, Depends(get_session)]
Cfg = Annotated[Settings, Depends(get_settings)]


class ReferralFormInfo(BaseModel):
    partner_name: str | None = None


class ReferralSubmission(BaseModel):
    """Schedule A of the Referral Agreement, plus who is sending it."""

    code: str | None = Field(default=None, max_length=40)
    partner_name: str | None = Field(default=None, max_length=255)  # without a code: the partner company
    person_name: str = Field(..., min_length=1, max_length=255)  # who at the partner makes the indication
    person_email: EmailStr
    # The buyer (Schedule A)
    company: str = Field(..., min_length=1, max_length=255)
    buyer_country: str | None = Field(default=None, max_length=128)
    buyer_registration_number: str | None = Field(default=None, max_length=128)
    ultimate_owners: str | None = Field(default=None, max_length=1000)
    contact_name: str = Field(..., min_length=1, max_length=255)  # first decision-maker (becomes the lead)
    contact_email: EmailStr
    contact_title: str | None = Field(default=None, max_length=128)
    other_decision_makers: str | None = Field(default=None, max_length=1000)
    phone: str | None = Field(default=None, max_length=64)
    gpu_model: str | None = Field(default=None, max_length=128)
    gpu_count: str | None = Field(default=None, max_length=32)
    term_months: str | None = Field(default=None, max_length=32)
    region: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=128)
    expected_start: str | None = Field(default=None, max_length=128)
    intended_use: str | None = Field(default=None, max_length=1000)
    discussion_status: str | None = Field(default=None, max_length=1000)
    tier_proposed: str | None = Field(default=None, max_length=32)
    relationship: str | None = Field(default=None, max_length=1000)
    confirmation: bool = False
    notes: str | None = Field(default=None, max_length=3000)
    website: str | None = Field(default=None, max_length=200)  # honeypot: people leave it empty


class ReferralReceipt(BaseModel):
    reference: str
    message: str


async def _partner_by_code(session: AsyncSession, code: str | None) -> SalesRep | None:
    if not code:
        return None
    return (await session.execute(select(SalesRep).where(
        SalesRep.referral_code == code.strip().upper(), SalesRep.type == RepType.FINDER,
        SalesRep.status == RepStatus.ACTIVE))).scalars().first()


@public_router.get("/{code}", response_model=ReferralFormInfo)
async def form_info(code: str, session: Session) -> ReferralFormInfo:
    partner = await _partner_by_code(session, code)
    if partner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is not valid.")
    return ReferralFormInfo(partner_name=partner.name)


@public_router.post("", response_model=ReferralReceipt)
async def submit(payload: ReferralSubmission, session: Session, settings: Cfg, background: BackgroundTasks) -> ReferralReceipt:
    thanks = "Thank you. We received your referral and will confirm it by email."
    if payload.website:  # a bot filled the hidden field
        return ReferralReceipt(reference="RF-00000000", message=thanks)
    partner = await _partner_by_code(session, payload.code)
    if payload.code and partner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is not valid.")
    if partner is None and not payload.partner_name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please tell us which company you represent.")

    contact_email = str(payload.contact_email).strip().lower()
    person_email = str(payload.person_email).strip().lower()
    region, country = clean(payload.region), clean(payload.country)
    if region and not country:
        region, country = split_region(region)
    decision_makers = "\n".join(x for x in (
        f"{payload.contact_name.strip()}, {(payload.contact_title or '').strip()}, {contact_email}".replace(",  ,", ","),
        (payload.other_decision_makers or "").strip()) if x)
    answers = {
        "buyer_legal_name": payload.company, "buyer_country": payload.buyer_country,
        "buyer_registration_number": payload.buyer_registration_number, "ultimate_owners": payload.ultimate_owners,
        "decision_makers": decision_makers, "gpu_model": payload.gpu_model, "gpu_count": payload.gpu_count,
        "term_months": payload.term_months, "region": payload.region, "expected_start": payload.expected_start,
        "intended_use": payload.intended_use, "discussion_status": payload.discussion_status,
        "tier_proposed": payload.tier_proposed, "relationship": payload.relationship,
        "confirmation": "yes" if payload.confirmation else "no"}
    referred = referrals.Referred(
        company=clean(payload.company), contact_name=clean(payload.contact_name), email=contact_email,
        phone=clean(payload.phone), gpu_model=clean(payload.gpu_model), gpu_count=parse_gpu_count(payload.gpu_count),
        region=region, country=country, notes=clean(payload.notes), labeled=True, reg=reg.clean_registration(answers))
    now = datetime.now(timezone.utc)
    who = partner.id if partner else (clean(payload.partner_name) or "").lower()
    key = hashlib.sha256(f"{who}|{contact_email}|{(referred.company or '').lower()}|{now:%Y-%m-%d}".encode()).hexdigest()[:40]
    out = await referrals.create_or_attach(
        session, settings, partner=partner, referred=referred, source=referrals.SOURCE_FORM, registered_at=now,
        submission_id=f"ref-form:{key}", actor=f"referral-form:{person_email}", sender=person_email,
        reply_to=person_email, partner_label=f"{payload.partner_name} <{person_email}>" if not partner else None,
        message=referred.notes, person_name=payload.person_name, person_email=person_email, person_confirmed=False)
    background.add_task(out.deliver)
    return ReferralReceipt(reference=out.reference or "RF-00000000", message=thanks)
