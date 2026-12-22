"""From the contract signature on, a deal holds its GPUs: they leave the availability list.

SIGNED needs an availability line with enough free units (otherwise the move is blocked). Going back before
SIGNED, losing the deal or deleting it gives the units back. ON_HOLD keeps whatever the deal holds.
"""

from __future__ import annotations

import math

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.catalog import ratecard
from neocloud.domains.sales import models

GPUS_PER_RACK = 72


def units_needed(opp: models.Opportunity, offer: AvailabilityOffer) -> int:
    if offer.quantity_unit == "RACKS":
        return math.ceil(opp.quantity / GPUS_PER_RACK)
    return opp.quantity


def same_platform(opp_model: str, offer_model: str) -> bool:
    a, b = ratecard.platform_key(opp_model), ratecard.platform_key(offer_model)
    return (a is not None and a == b) or opp_model.strip().lower() == offer_model.strip().lower()


async def committed_on(session: AsyncSession, offer_id: str, *, exclude: str | None = None) -> int:
    q = select(func.coalesce(func.sum(models.Opportunity.committed_qty), 0)).where(
        models.Opportunity.availability_offer_id == offer_id, models.Opportunity.committed_qty.is_not(None))
    if exclude:
        q = q.where(models.Opportunity.id != exclude)
    return int((await session.execute(q)).scalar_one())


async def _inventory(session: AsyncSession, offer_id: str | None) -> None:
    """GPUs already in Inventory follow the signed deals: ALLOCATED while held, AVAILABLE when released."""
    offer = await session.get(AvailabilityOffer, offer_id) if offer_id else None
    if offer is not None and offer.deployment_id:
        from neocloud.domains.deployments import handover
        await session.flush()
        await handover.reconcile(session, offer.deployment_id)


async def release(session: AsyncSession, opp: models.Opportunity) -> None:
    if opp.committed_qty and opp.availability_offer_id:
        offer = await session.get(AvailabilityOffer, opp.availability_offer_id)
        if offer is not None:
            offer.available_qty += opp.committed_qty
    opp.committed_qty = None
    await _inventory(session, opp.availability_offer_id)


async def sync(session: AsyncSession, opp: models.Opportunity, *, quantity_changed: bool,
               offer_changed: bool) -> None:
    """Bring the held units in line with the deal's stage, quantity and chosen line."""
    stage = str(getattr(opp.sales_stage, "value", opp.sales_stage))
    if stage == models.SalesStage.ON_HOLD.value:
        return
    wants = stage in models.COMMITTED_STAGES
    holding = opp.committed_qty is not None
    if holding and (not wants or quantity_changed or offer_changed):
        await release(session, opp)
        holding = False
    if not wants:
        return
    if holding:
        return
    if not opp.availability_offer_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "code": "AVAILABILITY_LINE_REQUIRED",
            "message": "Choose the availability line these GPUs come from before the contract is signed."})
    offer = await session.get(AvailabilityOffer, opp.availability_offer_id)
    if offer is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "code": "AVAILABILITY_LINE_REQUIRED", "message": "That availability line no longer exists. Choose another."})
    need = units_needed(opp, offer)
    if offer.available_qty < need:
        unit = "racks" if offer.quantity_unit == "RACKS" else "GPUs"
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "code": "AVAILABILITY_INSUFFICIENT",
            "message": f"Not enough availability: this deal needs {need} {unit} and {offer.gpu_model} at {offer.site} "
                       f"has {offer.available_qty}. Add capacity to the list or choose another line."})
    offer.available_qty -= need
    opp.committed_qty = need
    await _inventory(session, offer.id)
