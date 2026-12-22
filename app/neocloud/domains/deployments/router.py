"""Deployments API. Costs need ``supply.cost.read`` (Supply Chain, Finance, admins); everything else ``deployment.read``."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.audit.service import record_audit
from neocloud.auth.dependencies import CurrentUser, require_permission
from neocloud.auth.rbac import Permission
from neocloud.core.config import Settings, get_settings
from neocloud.db.session import get_session
from neocloud.domains.drive import service as drive_service
from neocloud.domains.capacity.models import AvailabilityOffer, IncomingCapacity, SupplyOrder
from neocloud.domains.deployments import handover, schemas, service, templates
from neocloud.domains.deployments.models import (
    Deployment,
    DeploymentCost,
    DeploymentMilestone,
    DeploymentParty,
    DeploymentPhase,
    DeploymentUpdate,
    MilestoneStatus,
)
from neocloud.domains.documents import gpu_specs

router = APIRouter(prefix="/deployments", tags=["Deployments"])

Session = Annotated[AsyncSession, Depends(get_session)]
ReadUser = Annotated[CurrentUser, Depends(require_permission(Permission.DEPLOYMENT_READ))]
WriteUser = Annotated[CurrentUser, Depends(require_permission(Permission.DEPLOYMENT_WRITE))]
CostUser = Annotated[CurrentUser, Depends(require_permission(Permission.SUPPLY_COST_READ))]
ENTITY = "deployments.deployment"
_CENT = Decimal("0.01")


async def _dep(session: AsyncSession, deployment_id: str) -> tuple[Deployment, list[DeploymentMilestone]]:
    try:
        return await service.load(session, deployment_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


def _need_costs(user: CurrentUser) -> None:
    """Costs also need write rights to change them."""
    if not user.has_permission(Permission.DEPLOYMENT_WRITE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {Permission.DEPLOYMENT_WRITE.value}")


async def _detail(session: AsyncSession, dep: Deployment, ms: list[DeploymentMilestone], user: CurrentUser) -> schemas.DeploymentDetail:
    base = service.summarize(dep, ms, date.today())
    can_cost = user.has_permission(Permission.SUPPLY_COST_READ)
    parties = (await session.execute(select(DeploymentParty).where(DeploymentParty.deployment_id == dep.id)
                                     .order_by(DeploymentParty.created_at))).scalars().all()
    updates = (await session.execute(select(DeploymentUpdate).where(DeploymentUpdate.deployment_id == dep.id)
                                     .order_by(DeploymentUpdate.created_at.desc()).limit(100))).scalars().all()
    orders = (await session.execute(select(SupplyOrder).where(SupplyOrder.deployment_id == dep.id))).scalars().all()
    order_links = []
    for o in orders:
        lots = (await session.execute(select(IncomingCapacity).where(IncomingCapacity.order_id == o.id))).scalars().all()
        upcoming = [x.expected_delivery for x in lots if x.expected_delivery and x.status not in ("DELIVERED", "OPERATIONAL")]
        order_links.append(schemas.OrderLink(
            id=o.id, reference=o.reference, status=str(o.status), servers=o.servers, gpus_total=o.gpus_total,
            next_delivery=min(upcoming) if upcoming else None,
            total_value=o.total_value if can_cost else None, currency=o.currency if can_cost else None,
        ))
    costs = None
    totals = None
    if can_cost:
        rows = list((await session.execute(select(DeploymentCost).where(DeploymentCost.deployment_id == dep.id)
                                           .order_by(DeploymentCost.created_at))).scalars().all())
        costs = [schemas.CostRead.model_validate(c) for c in rows]
        totals = service.cost_totals(rows)
    managed = (await session.execute(select(func.count()).select_from(AvailabilityOffer)
                                     .where(AvailabilityOffer.deployment_id == dep.id))).scalar_one() > 0
    return schemas.DeploymentDetail(
        **base.model_dump(),
        parties=[schemas.PartyRead.model_validate(p) for p in parties],
        milestones=[schemas.MilestoneRead.model_validate(m) for m in ms],
        workstreams=templates.WORKSTREAMS,
        updates=[schemas.UpdateRead.model_validate(u) for u in updates],
        orders=order_links, managed_availability=managed, costs=costs, cost_totals=totals,
    )


async def _next_code(session: AsyncSession) -> str:
    codes = (await session.execute(select(Deployment.code))).scalars().all()
    nums = [int(c.rsplit("-", 1)[1]) for c in codes if c.startswith("DEP-") and c.rsplit("-", 1)[1].isdigit()]
    return f"DEP-{(max(nums) + 1) if nums else 1:03d}"


# --------------------------------------------------------------------------- #
# Deployments
# --------------------------------------------------------------------------- #
@router.get("", response_model=list[schemas.DeploymentSummary])
async def list_deployments(session: Session, _user: ReadUser):
    deps = (await session.execute(select(Deployment).order_by(Deployment.created_at.desc()))).scalars().all()
    ms_all = (await session.execute(select(DeploymentMilestone).order_by(DeploymentMilestone.seq))).scalars().all()
    by_dep: dict[str, list[DeploymentMilestone]] = {}
    for m in ms_all:
        by_dep.setdefault(m.deployment_id, []).append(m)
    today = date.today()
    return [service.summarize(d, by_dep.get(d.id, []), today) for d in deps]


@router.post("", response_model=schemas.DeploymentDetail, status_code=status.HTTP_201_CREATED)
async def create_deployment(payload: schemas.DeploymentCreate, session: Session, user: WriteUser):
    spec = gpu_specs.lookup(payload.gpu_model)
    per_unit = spec.gpus_per_unit if spec else 8
    unit = "RACKS" if spec and spec.unit == "rack" else "GPUS"
    cooling = payload.cooling
    if cooling is None and spec is not None:
        cooling = "LIQUID" if spec.key in ("GB200", "VR200", "B300LIQ") else "AIR"
    dep = Deployment(
        code=await _next_code(session), name=payload.name.strip(), type=payload.type, phase=DeploymentPhase.PLANNING,
        gpu_model=payload.gpu_model.strip(), cooling=cooling, quantity_unit=unit, units=payload.units,
        gpus_total=payload.units * per_unit, country=payload.country, site_label=payload.site_label.strip(),
        owner=payload.owner, target_rfs_date=payload.target_rfs_date,
        commercial_release_date=payload.commercial_release_date,
        power_required_kw=(Decimal(str(p)) if (p := gpu_specs.power_kw(spec, payload.units)) is not None else None),
        notes=payload.notes, created_by=user.subject, updated_by=user.subject,
    )
    session.add(dep)
    await session.flush()
    for p in payload.parties:
        session.add(DeploymentParty(deployment_id=dep.id, created_by=user.subject, updated_by=user.subject, **p.model_dump()))
    ms = []
    for i, m in enumerate(templates.TEMPLATES[payload.type]):
        row = DeploymentMilestone(
            deployment_id=dep.id, code=m.code, workstream=m.workstream, seq=i * 10, name=m.name, owner=m.owner,
            clause=m.clause, note=m.note, is_gate=m.gate, created_by=user.subject, updated_by=user.subject,
        )
        session.add(row)
        ms.append(row)
    seller = next((p.name for p in payload.parties if p.role == "SELLER_ASSEMBLER"), None)
    if payload.purchase_total_usd:
        total = payload.purchase_total_usd.quantize(_CENT, ROUND_HALF_UP)
        first = (total * payload.first_installment_pct / 100).quantize(_CENT, ROUND_HALF_UP)
        pct1 = f"{payload.first_installment_pct.normalize():f}"
        pct2 = f"{(Decimal(100) - payload.first_installment_pct).normalize():f}"
        for desc, amount, code in ((f"Server purchase, installment 1 ({pct1}%)", first, "P1_PAID"),
                                   (f"Server purchase, installment 2 ({pct2}%)", total - first, "P2_PAID")):
            session.add(DeploymentCost(deployment_id=dep.id, category="SERVER_PURCHASE", description=desc, supplier_name=seller,
                                       currency="USD", amount_planned=amount, milestone_code=code,
                                       fx_note="Paid in BRL at the PTAX sell rate of the previous business day",
                                       created_by=user.subject, updated_by=user.subject))
    for cat, desc, cur, sup, code in templates.COST_TEMPLATES[payload.type]:
        session.add(DeploymentCost(deployment_id=dep.id, category=cat, description=desc, currency=cur, supplier_name=sup,
                                   milestone_code=code, created_by=user.subject, updated_by=user.subject))
    await session.flush()
    await service.refresh(session, dep, ms)
    await session.refresh(dep)
    await record_audit(session, action="create", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json"))
    return await _detail(session, dep, ms, user)


@router.get("/{deployment_id}", response_model=schemas.DeploymentDetail)
async def get_deployment(deployment_id: str, session: Session, user: ReadUser):
    dep, ms = await _dep(session, deployment_id)
    return await _detail(session, dep, ms, user)


@router.patch("/{deployment_id}", response_model=schemas.DeploymentDetail)
async def update_deployment(deployment_id: str, payload: schemas.DeploymentUpdate, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    changes = payload.model_dump(exclude_unset=True)
    cancelled = changes.pop("cancelled", None)
    for key in ("name", "site_label"):
        if key in changes and changes[key] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{key} cannot be empty")
    for k, v in changes.items():
        setattr(dep, k, v)
    if cancelled is True:
        dep.phase = DeploymentPhase.CANCELLED
    elif cancelled is False and dep.phase == DeploymentPhase.CANCELLED:
        dep.phase = DeploymentPhase.PLANNING
    dep.updated_by = user.subject
    await service.refresh(session, dep, ms)
    await record_audit(session, action="update", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json", exclude_unset=True))
    return await _detail(session, dep, ms, user)


# --------------------------------------------------------------------------- #
# Parties
# --------------------------------------------------------------------------- #
@router.post("/{deployment_id}/parties", response_model=schemas.DeploymentDetail, status_code=status.HTTP_201_CREATED)
async def add_party(deployment_id: str, payload: schemas.PartyIn, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    session.add(DeploymentParty(deployment_id=dep.id, created_by=user.subject, updated_by=user.subject, **payload.model_dump()))
    await session.flush()
    await service.refresh(session, dep, ms)
    await record_audit(session, action="add_party", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json"))
    return await _detail(session, dep, ms, user)


@router.patch("/{deployment_id}/parties/{party_id}", response_model=schemas.DeploymentDetail)
async def update_party(deployment_id: str, party_id: str, payload: schemas.PartyUpdate, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    party = await session.get(DeploymentParty, party_id)
    if party is None or party.deployment_id != dep.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Party not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if k in ("name", "role") and v is None:
            continue
        setattr(party, k, v)
    party.updated_by = user.subject
    await session.flush()
    await service.refresh(session, dep, ms)
    return await _detail(session, dep, ms, user)


@router.delete("/{deployment_id}/parties/{party_id}", response_model=schemas.DeploymentDetail)
async def delete_party(deployment_id: str, party_id: str, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    party = await session.get(DeploymentParty, party_id)
    if party is None or party.deployment_id != dep.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Party not found")
    await session.delete(party)
    await session.flush()
    await service.refresh(session, dep, ms)
    return await _detail(session, dep, ms, user)


# --------------------------------------------------------------------------- #
# Milestones
# --------------------------------------------------------------------------- #
@router.patch("/{deployment_id}/milestones/{milestone_id}", response_model=schemas.DeploymentDetail)
async def update_milestone(deployment_id: str, milestone_id: str, payload: schemas.MilestoneUpdate, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    m = next((x for x in ms if x.id == milestone_id), None)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    changes = payload.model_dump(exclude_unset=True)
    was_done, old_actual = m.status == MilestoneStatus.DONE, m.actual_date
    for k, v in changes.items():
        if k in ("name", "status") and v is None:
            continue
        setattr(m, k, v)
    # A date of completion means it is done; marking it done without a date uses today.
    if "actual_date" in changes and m.actual_date and m.status != MilestoneStatus.DONE and "status" not in changes:
        m.status = MilestoneStatus.DONE
    if m.status == MilestoneStatus.DONE and m.actual_date is None:
        m.actual_date = date.today()
    if m.status != MilestoneStatus.DONE and "status" in changes and "actual_date" not in changes:
        m.actual_date = None
    if m.status != MilestoneStatus.BLOCKED:
        m.blocked_reason = None
    m.updated_by = user.subject
    paid = await service.sync_costs_from_milestone(session, dep, m, was_done=was_done, old_actual=old_actual)
    if paid:
        session.add(DeploymentUpdate(deployment_id=dep.id, author=user.email or user.subject, created_by=user.subject, updated_by=user.subject,
                                     body=f"{m.name}: marked as paid in Costs ({', '.join(paid)})."))
    await session.flush()
    await service.refresh(session, dep, ms)
    await record_audit(session, action="update_milestone", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value={"milestone": m.code, **payload.model_dump(mode="json", exclude_unset=True)})
    return await _detail(session, dep, ms, user)


@router.post("/{deployment_id}/milestones", response_model=schemas.DeploymentDetail, status_code=status.HTTP_201_CREATED)
async def add_milestone(deployment_id: str, payload: schemas.MilestoneCreate, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    seq = max((m.seq for m in ms if m.workstream == payload.workstream), default=max((m.seq for m in ms), default=0)) + 1
    row = DeploymentMilestone(deployment_id=dep.id, code=f"CUSTOM_{len(ms) + 1}", workstream=payload.workstream, seq=seq,
                              name=payload.name.strip(), owner=payload.owner, planned_date=payload.planned_date,
                              created_by=user.subject, updated_by=user.subject)
    session.add(row)
    ms.append(row)
    await session.flush()
    await service.refresh(session, dep, ms)
    return await _detail(session, dep, ms, user)


@router.delete("/{deployment_id}/milestones/{milestone_id}", response_model=schemas.DeploymentDetail)
async def delete_milestone(deployment_id: str, milestone_id: str, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    m = next((x for x in ms if x.id == milestone_id), None)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    if m.code == "RFS":
        raise HTTPException(status.HTTP_409_CONFLICT, "Ready for Service closes the deployment and cannot be removed")
    await session.delete(m)
    ms.remove(m)
    await session.flush()
    await service.refresh(session, dep, ms)
    return await _detail(session, dep, ms, user)


# --------------------------------------------------------------------------- #
# Costs (Supply Chain, Finance, admins)
# --------------------------------------------------------------------------- #
@router.post("/{deployment_id}/costs", response_model=schemas.DeploymentDetail, status_code=status.HTTP_201_CREATED)
async def add_cost(deployment_id: str, payload: schemas.CostIn, session: Session, user: CostUser):
    _need_costs(user)
    dep, ms = await _dep(session, deployment_id)
    session.add(DeploymentCost(deployment_id=dep.id, created_by=user.subject, updated_by=user.subject, **payload.model_dump()))
    await session.flush()
    await record_audit(session, action="add_cost", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json"))
    return await _detail(session, dep, ms, user)


@router.patch("/{deployment_id}/costs/{cost_id}", response_model=schemas.DeploymentDetail)
async def update_cost(deployment_id: str, cost_id: str, payload: schemas.CostUpdate, session: Session, user: CostUser):
    _need_costs(user)
    dep, ms = await _dep(session, deployment_id)
    cost = await session.get(DeploymentCost, cost_id)
    if cost is None or cost.deployment_id != dep.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cost not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if k in ("category", "description", "currency", "status") and v is None:
            continue
        setattr(cost, k, v)
    if cost.status == "PAID" and cost.paid_date is None:
        cost.paid_date = date.today()
    if cost.status == "PAID" and cost.amount_paid is None:
        cost.amount_paid = cost.amount_planned
    cost.updated_by = user.subject
    if await service.sync_milestone_from_cost(session, dep, ms, cost):
        await session.flush()
        await service.refresh(session, dep, ms)
    await session.flush()
    await record_audit(session, action="update_cost", entity_type=ENTITY, entity_id=dep.id, actor=user.subject,
                       new_value={"cost": cost.id, **payload.model_dump(mode="json", exclude_unset=True)})
    return await _detail(session, dep, ms, user)


@router.delete("/{deployment_id}/costs/{cost_id}", response_model=schemas.DeploymentDetail)
async def delete_cost(deployment_id: str, cost_id: str, session: Session, user: CostUser):
    _need_costs(user)
    dep, ms = await _dep(session, deployment_id)
    cost = await session.get(DeploymentCost, cost_id)
    if cost is None or cost.deployment_id != dep.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cost not found")
    await session.delete(cost)
    await session.flush()
    return await _detail(session, dep, ms, user)


# --------------------------------------------------------------------------- #
# Updates feed
# --------------------------------------------------------------------------- #
@router.post("/{deployment_id}/updates", response_model=schemas.DeploymentDetail, status_code=status.HTTP_201_CREATED)
async def add_update(deployment_id: str, payload: schemas.UpdateIn, session: Session, user: WriteUser):
    dep, ms = await _dep(session, deployment_id)
    session.add(DeploymentUpdate(deployment_id=dep.id, author=user.email or user.subject, body=payload.body.strip(),
                                 created_by=user.subject, updated_by=user.subject))
    await session.flush()
    return await _detail(session, dep, ms, user)


# --------------------------------------------------------------------------- #
# Handover to Inventory
# --------------------------------------------------------------------------- #
@router.post("/{deployment_id}/handover")
async def hand_over_to_inventory(deployment_id: str, payload: schemas.HandoverIn, session: Session, user: WriteUser) -> dict:
    """Turn the serial-number list into Inventory assets (Datacenter > Cluster > Rack > Server > GPU)."""
    dep, _ms = await _dep(session, deployment_id)
    if dep.type != "OWN_HARDWARE":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only own-hardware deployments are handed over to Inventory")
    res = await handover.run(session, dep, payload.csv, partial=payload.partial, actor=user.subject)
    session.add(DeploymentUpdate(deployment_id=dep.id, author=user.email or user.subject, created_by=user.subject, updated_by=user.subject,
                                 body=f"Handed over to Inventory: {res['servers']} servers, {res['gpus']} GPUs in cluster {res['cluster']}."))
    await record_audit(session, action="handover", entity_type=ENTITY, entity_id=dep.id, actor=user.subject, new_value=res)
    return res


# --------------------------------------------------------------------------- #
# Drive folders: Supply Chain/<deployment>/<party>/
# --------------------------------------------------------------------------- #
SUPPLY_CHAIN_FOLDER = "Supply Chain"
_DRIVE_URL = "https://drive.google.com/drive/folders/"


@router.post("/{deployment_id}/drive-folder")
async def ensure_drive_folders(deployment_id: str, session: Session, user: WriteUser, cfg: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Find or create the deployment's folder and one subfolder per party (and one for general documents)."""
    dep, _ms = await _dep(session, deployment_id)
    parties = (await session.execute(select(DeploymentParty).where(DeploymentParty.deployment_id == dep.id)
                                     .order_by(DeploymentParty.created_at))).scalars().all()
    conn = await drive_service.get_connection(session)
    drive = drive_service.make_drive(cfg, conn)
    if conn is None or drive is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Google Drive is not connected. Connect it on the Documents page first.")
    if not conn.root_folder_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose the Drive root folder on the Documents page first.")
    base = [SUPPLY_CHAIN_FOLDER, drive_service.safe_name(f"{dep.code} {dep.name}")]
    try:
        main = await drive_service.ensure_path(session, drive, conn.root_folder_id, base, user.subject)
        out = [{"name": "All documents", "url": _DRIVE_URL + main}]
        for name in ["General", *dict.fromkeys(p.name for p in parties)]:
            fid = await drive_service.ensure_path(session, drive, conn.root_folder_id, [*base, name], user.subject)
            out.append({"name": name, "url": _DRIVE_URL + fid})
    except drive_service.DriveError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        if drive_service.is_revoked(exc):
            conn.needs_reconnect = True
            raise HTTPException(status.HTTP_409_CONFLICT, "Google access was revoked or expired. Reconnect Google Drive.") from exc
        from neocloud.domains.drive.router import _google_message
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not reach Google Drive: {_google_message(exc)}") from exc
    return {"folders": out}
