"""Price per GPU-hour on a deal: MRR is calculated from it, and the availability list sets the price range."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.sales import commitment, models

_CENT = Decimal("0.01")


def monthly_revenue(quantity: int, price: Decimal) -> Decimal:
    """GPUs x price per GPU-hour x 730 hours."""
    return (Decimal(quantity) * Decimal(price) * models.HOURS_PER_MONTH).quantize(_CENT, ROUND_HALF_UP)


async def lines_for(session: AsyncSession, gpu_model: str) -> list[AvailabilityOffer]:
    rows = (await session.execute(select(AvailabilityOffer))).scalars().all()
    return [o for o in rows if commitment.same_platform(gpu_model, o.gpu_model)]


def range_of(lines: list[AvailabilityOffer]) -> tuple[Decimal | None, Decimal | None]:
    """Lowest minimum and highest maximum among the lines (lines with free GPUs first, else all)."""
    pool = [o for o in lines if o.available_qty > 0] or lines
    mins = [o.min_price_per_gpu_hour for o in pool if o.min_price_per_gpu_hour is not None]
    maxs = [o.max_price_per_gpu_hour for o in pool if o.max_price_per_gpu_hour is not None]
    return (min(mins) if mins else None, max(maxs) if maxs else None)


async def floor_for(session: AsyncSession, opp: models.Opportunity) -> Decimal | None:
    """The lowest price the deal may have without approval: the chosen line's minimum, else the lowest minimum."""
    lines = await lines_for(session, opp.gpu_model)
    chosen = next((o for o in lines if o.id == opp.availability_offer_id), None)
    if chosen is not None and chosen.min_price_per_gpu_hour is not None:
        return chosen.min_price_per_gpu_hour
    return range_of(lines)[0]
