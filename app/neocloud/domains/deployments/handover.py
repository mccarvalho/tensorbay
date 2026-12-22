"""Handover to Inventory: when the servers are ready, their serial numbers become Inventory assets.

The CSV has one row per GPU: ``server_serial,gpu_serial`` and optionally ``rack``. Each server becomes a Server in a
Rack of a Cluster under the deployment's Datacenter (created when the deployment has none). GPUs held by signed deals
(see ``sales.commitment``) start as ALLOCATED, the rest as AVAILABLE. Purchase costs are never copied to Inventory.
"""

from __future__ import annotations

import csv
import io
import re
from collections import OrderedDict

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.deployments.models import Deployment, DeploymentParty
from neocloud.domains.inventory import models as inv

GPUS_PER_RACK = 72


def cluster_code(dep: Deployment) -> str:
    return f"CL-{dep.code}"[:32]


def parse(text: str) -> list[dict]:
    rows = list(csv.DictReader(io.StringIO(text.strip().lstrip("\ufeff")), skipinitialspace=True))
    out = []
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        if not r.get("server_serial"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Line {i}: server_serial is empty")
        out.append({"server": r["server_serial"], "gpu": r.get("gpu_serial") or None, "rack": r.get("rack") or None})
    return out


async def held_gpus(session: AsyncSession, offer: AvailabilityOffer) -> int:
    from neocloud.domains.sales.commitment import committed_on
    held = await committed_on(session, offer.id)
    return held * GPUS_PER_RACK if offer.quantity_unit == "RACKS" else held


async def reconcile(session: AsyncSession, dep_id: str) -> None:
    """Mark as many of the deployment's GPUs ALLOCATED as signed deals hold; the rest AVAILABLE (RESERVED is left alone)."""
    dep = await session.get(Deployment, dep_id)
    offer = (await session.execute(select(AvailabilityOffer).where(AvailabilityOffer.deployment_id == dep_id))).scalars().first()
    if dep is None or offer is None:
        return
    cl = (await session.execute(select(inv.Cluster).where(inv.Cluster.code == cluster_code(dep)))).scalars().first()
    if cl is None:
        return
    gpus = (await session.execute(
        select(inv.GpuAsset).join(inv.Server, inv.GpuAsset.server_id == inv.Server.id)
        .join(inv.Rack, inv.Server.rack_id == inv.Rack.id).where(inv.Rack.cluster_id == cl.id)
        .order_by(inv.Server.code, inv.GpuAsset.gpu_id))).scalars().all()
    want = await held_gpus(session, offer)
    for g in gpus:
        if g.commercial_status == inv.CommercialStatus.RESERVED:
            continue
        g.commercial_status = inv.CommercialStatus.ALLOCATED if want > 0 else inv.CommercialStatus.AVAILABLE
        want -= 1


async def run(session: AsyncSession, dep: Deployment, text: str, *, partial: bool, actor: str) -> dict:
    rows = parse(text)
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The file has no rows. Columns: server_serial,gpu_serial[,rack]")
    if await session.scalar(select(func.count()).select_from(inv.Cluster).where(inv.Cluster.code == cluster_code(dep))):
        raise HTTPException(status.HTTP_409_CONFLICT, "This deployment was already handed over to Inventory")
    if len(rows) > dep.gpus_total or (len(rows) < dep.gpus_total and not partial):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"The file has {len(rows)} GPUs and the deployment has {dep.gpus_total}. "
                            + ("Remove the extra rows." if len(rows) > dep.gpus_total else "Complete the list or confirm a partial handover."))
    gpu_serials = [r["gpu"] for r in rows if r["gpu"]]
    if len(set(gpu_serials)) != len(gpu_serials):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Duplicate gpu_serial in the file")
    if gpu_serials:
        taken = (await session.execute(select(inv.GpuAsset.serial_number).where(inv.GpuAsset.serial_number.in_(gpu_serials)))).scalars().all()
        if taken:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Serial already in Inventory: {taken[0]}")

    # Datacenter: the one linked to the deployment, else a new one named after the site.
    dc = await session.get(inv.Datacenter, dep.datacenter_id) if dep.datacenter_id else None
    if dc is None:
        rcode = re.sub(r"[^A-Z]", "", (dep.country or "XX").upper())[:3] or "XX"
        region = (await session.execute(select(inv.Region).where(inv.Region.code == rcode))).scalars().first()
        if region is None:
            region = inv.Region(code=rcode, name=dep.country or rcode, created_by=actor, updated_by=actor)
            session.add(region)
            await session.flush()
        dc = inv.Datacenter(region_id=region.id, code=f"DC-{dep.code}"[:32], name=dep.site_label, created_by=actor, updated_by=actor)
        session.add(dc)
        await session.flush()
        dep.datacenter_id = dc.id
    cl = inv.Cluster(datacenter_id=dc.id, code=cluster_code(dep), name=f"{dep.name}", gpu_model=dep.gpu_model, created_by=actor, updated_by=actor)
    session.add(cl)
    await session.flush()

    seller = (await session.execute(select(DeploymentParty).where(
        DeploymentParty.deployment_id == dep.id, DeploymentParty.role == "SELLER_ASSEMBLER"))).scalars().first()
    by_server: "OrderedDict[str, list[dict]]" = OrderedDict()
    for r in rows:
        by_server.setdefault(r["server"], []).append(r)
    racks: dict[str, inv.Rack] = {}
    n_gpus = 0
    for s_idx, (serial, items) in enumerate(by_server.items(), start=1):
        rname = items[0]["rack"] or "01"
        rcode = f"RK-{dep.code}-{rname}"[:32]
        if rcode not in racks:
            racks[rcode] = inv.Rack(cluster_id=cl.id, code=rcode, created_by=actor, updated_by=actor)
            session.add(racks[rcode])
            await session.flush()
        server = inv.Server(rack_id=racks[rcode].id, code=f"SV-{dep.code}-{s_idx:03d}"[:32], created_by=actor, updated_by=actor)
        session.add(server)
        await session.flush()
        for g_idx, item in enumerate(items, start=1):
            session.add(inv.GpuAsset(
                server_id=server.id, gpu_id=f"{server.code}-G{g_idx}", manufacturer="NVIDIA", model=dep.gpu_model,
                serial_number=item["gpu"] or (f"{serial}-G{g_idx}"), supplier=seller.name if seller else None,
                created_by=actor, updated_by=actor))
            n_gpus += 1
    await session.flush()
    await reconcile(session, dep.id)
    return {"datacenter": dc.code, "cluster": cl.code, "racks": len(racks), "servers": len(by_server), "gpus": n_gpus}
