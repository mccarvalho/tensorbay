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
from neocloud.domains.leads import referrals
from neocloud.domains.leads.parsing import clean, parse_gpu_count, split_region

public_router = APIRouter(prefix="/public/referral", tags=["Referral form (public)"])

Session = Annotated[AsyncSession, Depends(get_session)]
Cfg = Annotated[Settings, Depends(get_settings)]


class ReferralFormInfo(BaseModel):
    partner_name: str | None = None


class ReferralSubmission(BaseModel):
    code: str | None = Field(default=None, max_length=40)
    partner_name: str | None = Field(default=None, max_length=255)
    partner_email: EmailStr | None = None
    company: str = Field(..., min_length=1, max_length=255)
    contact_name: str = Field(..., min_length=1, max_length=255)
    contact_email: EmailStr
    phone: str | None = Field(default=None, max_length=64)
    gpu_model: str | None = Field(default=None, max_length=128)
    gpu_count: str | None = Field(default=None, max_length=32)
    region: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=128)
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
    if partner is None and not (payload.partner_name and payload.partner_email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please tell us who you are (your name and email).")

    contact_email = str(payload.contact_email).strip().lower()
    partner_email = str(payload.partner_email).strip().lower() if payload.partner_email else (partner.email if partner else None)
    region, country = clean(payload.region), clean(payload.country)
    if region and not country:
        region, country = split_region(region)
    referred = referrals.Referred(
        company=clean(payload.company), contact_name=clean(payload.contact_name), email=contact_email,
        phone=clean(payload.phone), gpu_model=clean(payload.gpu_model), gpu_count=parse_gpu_count(payload.gpu_count),
        region=region, country=country, notes=clean(payload.notes), labeled=True)
    now = datetime.now(timezone.utc)
    who = partner.id if partner else (partner_email or "")
    key = hashlib.sha256(f"{who}|{contact_email}|{(referred.company or '').lower()}|{now:%Y-%m-%d}".encode()).hexdigest()[:40]
    out = await referrals.create_or_attach(
        session, settings, partner=partner, referred=referred, source=referrals.SOURCE_FORM, registered_at=now,
        submission_id=f"ref-form:{key}", actor=f"referral-form:{partner_email or 'anonymous'}", sender=partner_email,
        reply_to=partner_email, partner_label=f"{payload.partner_name} <{partner_email}>" if not partner else None,
        message=referred.notes)
    background.add_task(out.deliver)
    return ReferralReceipt(reference=out.reference or "RF-00000000", message=thanks)
