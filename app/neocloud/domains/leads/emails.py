"""Emails with a lead: kept on the lead until it converts, then moved to the customer's timeline."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.domains.leads.models import OPEN_STATUSES, Lead, LeadEmail


async def add_email(
    session: AsyncSession, lead: Lead, *, message_id: str, direction: str, from_addr: str,
    subject: str, body_text: str | None, sent_at: datetime, actor: str,
) -> bool:
    """Attach one email to the lead; returns False if it was already there."""
    exists = (await session.execute(select(LeadEmail.id).where(
        LeadEmail.lead_id == lead.id, LeadEmail.message_id == message_id))).first()
    if exists is not None:
        return False
    session.add(LeadEmail(lead_id=lead.id, message_id=message_id, direction=direction, from_addr=from_addr,
                          subject=subject, body_text=body_text, sent_at=sent_at, created_by=actor, updated_by=actor))
    return True


async def open_leads_for(session: AsyncSession, addresses: list[str]) -> list[Lead]:
    """Open leads whose email is one of the addresses (oldest first)."""
    if not addresses:
        return []
    return list((await session.execute(
        select(Lead).where(func.lower(Lead.email).in_([a.lower() for a in addresses]), Lead.status.in_(OPEN_STATUSES))
        .order_by(Lead.created_at.asc()))).scalars().all())
