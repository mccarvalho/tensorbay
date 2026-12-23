"""Deployment rules: phase, health, delivery window, cost totals and the link to the availability list."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.deployments import schemas, templates
from neocloud.domains.deployments.models import (
    CostStatus,
    Deployment,
    DeploymentCost,
    DeploymentMilestone,
    DeploymentParty,
    DeploymentPhase,
    MilestoneStatus,
)

CLOSED = {MilestoneStatus.DONE, MilestoneStatus.NOT_APPLICABLE}
SOON_DAYS = 14


def add_months(d: date, months: int) -> date:
    y, m0 = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m0 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _is_open(m: DeploymentMilestone) -> bool:
    return m.status not in CLOSED


def effective_date(m: DeploymentMilestone) -> date | None:
    return m.actual_date or m.forecast_date or m.planned_date


def delivery_window(ms: list[DeploymentMilestone]) -> schemas.Window | None:
    """The supplier delivers 6 to 13 months after the last of three conditions (all must be done)."""
    done = {m.code: m for m in ms if m.code in templates.CLOCK_CODES and m.status == MilestoneStatus.DONE and m.actual_date}
    if len(done) < len(templates.CLOCK_CODES):
        return None
    start = max(m.actual_date for m in done.values())  # type: ignore[type-var]
    lo, hi = templates.DELIVERY_MONTHS
    return schemas.Window(clock_start=start, earliest=add_months(start, lo), latest=add_months(start, hi))


def derive_phase(dep: Deployment, ms: list[DeploymentMilestone]) -> str:
    if dep.phase == DeploymentPhase.CANCELLED:
        return DeploymentPhase.CANCELLED
    if any(m.code == "RFS" and m.status == MilestoneStatus.DONE for m in ms):
        return DeploymentPhase.READY

    def started(workstreams: tuple[str, ...]) -> bool:
        return any(m.workstream in workstreams and m.status in (MilestoneStatus.DONE, MilestoneStatus.IN_PROGRESS) for m in ms)

    for ws, phase in (("INSTALLATION", DeploymentPhase.INSTALLATION), ("LOGISTICS", DeploymentPhase.LOGISTICS),
                      ("MANUFACTURING", DeploymentPhase.MANUFACTURING)):
        if started((ws,)):
            return phase
    if started(("PROCUREMENT", "COMPLIANCE")):
        return DeploymentPhase.PROCUREMENT
    return DeploymentPhase.PLANNING


def rfs_forecast(ms: list[DeploymentMilestone]) -> date | None:
    rfs = next((m for m in ms if m.code == "RFS"), None)
    return effective_date(rfs) if rfs else None


def health(dep: Deployment, ms: list[DeploymentMilestone], today: date) -> str:
    """READY / CANCELLED, else DELAYED (blocked, overdue, or later than the date promised to sales),
    AT_RISK (slipped against the plan or due within two weeks and not started), else ON_TRACK."""
    if dep.phase == DeploymentPhase.CANCELLED:
        return "CANCELLED"
    if dep.phase == DeploymentPhase.READY:
        return "READY"
    open_ms = [m for m in ms if _is_open(m)]
    promised = dep.commercial_release_date
    rfs = rfs_forecast(ms)
    if any(m.status == MilestoneStatus.BLOCKED for m in open_ms):
        return "DELAYED"
    if any((effective_date(m) or date.max) < today for m in open_ms):
        return "DELAYED"
    if promised and rfs and rfs > date(promised.year, promised.month, calendar.monthrange(promised.year, promised.month)[1]):
        return "DELAYED"  # later than the month promised to sales
    for m in open_ms:
        if m.planned_date and m.forecast_date and m.forecast_date > m.planned_date:
            return "AT_RISK"
        eff = effective_date(m)
        if eff and (eff - today).days <= SOON_DAYS and m.status == MilestoneStatus.NOT_STARTED:
            return "AT_RISK"
    return "ON_TRACK"


def summarize(dep: Deployment, ms: list[DeploymentMilestone], today: date) -> schemas.DeploymentSummary:
    applicable = [m for m in ms if m.status != MilestoneStatus.NOT_APPLICABLE]
    done = [m for m in applicable if m.status == MilestoneStatus.DONE]
    nxt = sorted((m for m in ms if _is_open(m)), key=lambda m: (effective_date(m) or date.max, m.seq))
    return schemas.DeploymentSummary(
        id=dep.id, code=dep.code, name=dep.name, type=dep.type, phase=dep.phase, health=health(dep, ms, today),
        gpu_model=dep.gpu_model, cooling=dep.cooling, units=dep.units, quantity_unit=dep.quantity_unit,
        gpus_total=dep.gpus_total, country=dep.country, site_label=dep.site_label, owner=dep.owner,
        target_rfs_date=dep.target_rfs_date, commercial_release_date=dep.commercial_release_date,
        rfs_forecast=rfs_forecast(ms), progress_pct=round(100 * len(done) / len(applicable)) if applicable else 0,
        open_blocked=sum(1 for m in ms if m.status == MilestoneStatus.BLOCKED),
        next_milestone=nxt[0].name if nxt else None, next_milestone_date=effective_date(nxt[0]) if nxt else None,
        window=delivery_window(ms), power_required_kw=dep.power_required_kw, power_contracted_kw=dep.power_contracted_kw,
        power_energized_kw=dep.power_energized_kw, datacenter_id=dep.datacenter_id, notes=dep.notes,
        created_at=dep.created_at,
    )


def cost_totals(costs: list[DeploymentCost]) -> list[schemas.CostTotal]:
    planned: dict[str, Decimal] = defaultdict(Decimal)
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for c in costs:
        planned[c.currency] += Decimal(c.amount_planned or 0)
        paid[c.currency] += Decimal(c.amount_paid or 0)
    return [schemas.CostTotal(currency=cur, planned=planned[cur], paid=paid[cur]) for cur in sorted(planned)]


async def load(session: AsyncSession, deployment_id: str) -> tuple[Deployment, list[DeploymentMilestone]]:
    dep = await session.get(Deployment, deployment_id)
    if dep is None:
        raise LookupError("Deployment not found")
    ms = list((await session.execute(
        select(DeploymentMilestone).where(DeploymentMilestone.deployment_id == deployment_id)
        .order_by(DeploymentMilestone.seq)
    )).scalars().all())
    return dep, ms


async def refresh(session: AsyncSession, dep: Deployment, ms: list[DeploymentMilestone] | None = None) -> None:
    """After any change: derive the phase and keep the sales availability line in step."""
    if ms is None:
        ms = list((await session.execute(
            select(DeploymentMilestone).where(DeploymentMilestone.deployment_id == dep.id))).scalars().all())
    dep.phase = derive_phase(dep, ms)
    await sync_availability(session, dep, ms)


async def sync_availability(session: AsyncSession, dep: Deployment, ms: list[DeploymentMilestone]) -> None:
    """One line in the availability list per deployment: GPUs, location and month. Sales sees no supplier or cost."""
    offer = (await session.execute(
        select(AvailabilityOffer).where(AvailabilityOffer.deployment_id == dep.id))).scalars().first()
    if dep.phase == DeploymentPhase.CANCELLED or dep.commercial_release_date is None:
        if offer is not None:
            from neocloud.domains.sales.commitment import committed_on
            held = await committed_on(session, offer.id)
            if held:
                raise HTTPException(status_code=409, detail=f"{held} units of this line are held by signed deals: "
                                    "release them in the Sales Pipeline before cancelling or removing the release date")
            await session.delete(offer)
        return
    parties = list((await session.execute(
        select(DeploymentParty).where(DeploymentParty.deployment_id == dep.id))).scalars().all())
    holder = next((p for p in parties if p.role in ("DATACENTER", "CLOUD_PROVIDER")), None) \
        or next((p for p in parties if p.role == "SELLER_ASSEMBLER"), None)
    qty = dep.units if dep.quantity_unit == "RACKS" else dep.gpus_total
    values = dict(
        gpu_model=dep.gpu_model, cooling=dep.cooling, quantity_unit=dep.quantity_unit, site=dep.site_label,
        supplier=holder.name if holder else None, total_qty=qty, available_qty=qty, currency="USD",
        available_from=None if dep.phase == DeploymentPhase.READY else dep.commercial_release_date.replace(day=1),
        notes=f"Managed by deployment {dep.code}",
    )
    if dep.datacenter_id:
        values["datacenter_id"] = dep.datacenter_id
    if offer is None:
        session.add(AvailabilityOffer(deployment_id=dep.id, **values))
    else:
        from neocloud.domains.sales.commitment import committed_on
        values["available_qty"] = max(qty - await committed_on(session, offer.id), 0)  # keep what signed deals hold
        for k, v in values.items():
            setattr(offer, k, v)


async def costs_for_milestone(session: AsyncSession, dep_id: str, code: str) -> list[DeploymentCost]:
    return list((await session.execute(select(DeploymentCost).where(
        DeploymentCost.deployment_id == dep_id, DeploymentCost.milestone_code == code))).scalars().all())


async def sync_costs_from_milestone(session: AsyncSession, dep: Deployment, m: DeploymentMilestone,
                                    *, was_done: bool, old_actual: date | None) -> list[str]:
    """A payment step marked done pays its linked cost lines; reopening it undoes what that did (and only that)."""
    notes: list[str] = []
    for c in await costs_for_milestone(session, dep.id, m.code):
        if m.status == "DONE" and c.status != "PAID":
            c.status, c.paid_date = "PAID", m.actual_date or date.today()
            if c.amount_paid is None:
                c.amount_paid = c.amount_planned
            notes.append(c.description)
        elif m.status != "DONE" and was_done and c.status == "PAID" and c.paid_date == old_actual and c.amount_paid == c.amount_planned:
            c.status, c.paid_date, c.amount_paid = "PLANNED", None, None
    return notes


async def sync_milestone_from_cost(session: AsyncSession, dep: Deployment, ms: list[DeploymentMilestone], c: DeploymentCost) -> bool:
    """Paying a cost line closes the step it belongs to (Installment 1 paid, Setup fee paid...)."""
    if c.status != "PAID" or not c.milestone_code:
        return False
    m = next((x for x in ms if x.code == c.milestone_code), None)
    if m is None or m.status == "DONE":
        return False
    m.status, m.actual_date = "DONE", c.paid_date or date.today()
    return True


# Lot date -> logistics step. A step closes on the latest date once every lot of the linked orders has it.
_LOT_STEPS = (("actual_delivery", "DELIVERED_MAO"), ("shipped_on", "SHIPPED"), ("received_at_dc", "AT_DC"))


async def sync_from_lots(session: AsyncSession, dep_id: str, actor: str) -> None:
    from neocloud.domains.capacity.models import IncomingCapacity, SupplyOrder
    lots = list((await session.execute(
        select(IncomingCapacity).join(SupplyOrder, IncomingCapacity.order_id == SupplyOrder.id)
        .where(SupplyOrder.deployment_id == dep_id))).scalars().all())
    if not lots:
        return
    dep, ms = await load(session, dep_id)
    changed = False
    for attr, code in _LOT_STEPS:
        m = next((x for x in ms if x.code == code), None)
        dates = [getattr(lot, attr) for lot in lots]
        if m is None or m.status == "DONE" or any(d is None for d in dates):
            continue
        m.status, m.actual_date, m.updated_by = "DONE", max(dates), actor
        changed = True
    if changed:
        await session.flush()
        await refresh(session, dep, ms)
