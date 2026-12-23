"""Sales & Opportunity router (prefix /sales).

Reads require CUSTOMER_READ; writes require CUSTOMER_WRITE. Every write is
recorded in the audit trail using the current user's subject as the actor.
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from neocloud.audit.service import record_audit
from neocloud.auth.dependencies import CurrentUser, require_permission
from neocloud.auth.rbac import Permission
from neocloud.db.session import get_session
from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.economics.models import RepStatus, RepType, SalesRep
from neocloud.domains.sales import commitment, models, pricing, schemas

router = APIRouter(prefix="/sales", tags=["Sales"])


# --------------------------------------------------------------------------- #
# Opportunities
# --------------------------------------------------------------------------- #


@router.get("/inventory-lanes", response_model=list[schemas.InventoryLane])
async def inventory_lanes(
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> list[schemas.InventoryLane]:
    """Per GPU model: stock, committed incoming supply and the demand of open deals.

    Lets sales see whether Procurement can cover a deal before promising it.
    """
    from neocloud.domains.capacity import service as capacity_service

    rows = await session.execute(
        select(models.Opportunity.gpu_model, func.coalesce(func.sum(models.Opportunity.quantity), 0))
        .where(models.Opportunity.sales_stage.in_([s.value for s in models.OPEN_STAGES]))
        .group_by(models.Opportunity.gpu_model)
    )
    demand = {m: int(q) for m, q in rows.all()}
    models_seen = set(demand) | set(
        (await session.execute(select(models.Opportunity.gpu_model).distinct())).scalars().all()
    )
    lanes = []
    for model in sorted(models_seen):
        ledger = await capacity_service.compute_ledger(session, model)
        incoming = await capacity_service._incoming_quantity(session, model)
        lanes.append(
            schemas.InventoryLane(
                gpu_model=model, physical=ledger.physical, allocated=ledger.allocated,
                reserved=ledger.reserved, available=ledger.available, incoming=incoming,
                open_demand=demand.get(model, 0),
            )
        )
    return lanes


class PersonRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    type: str
    status: str


class ReferralCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    notes: str | None = Field(default=None, max_length=2000)


@router.get("/people", response_model=list[PersonRead])
async def list_people(
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> list[SalesRep]:
    """AE, AM and referral partners to pick on a deal (no pay data)."""
    rows = await session.execute(select(SalesRep).where(SalesRep.status == RepStatus.ACTIVE).order_by(SalesRep.name))
    return list(rows.scalars().all())


@router.post("/referrals", response_model=PersonRead, status_code=status.HTTP_201_CREATED)
async def create_referral(
    payload: ReferralCreate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> SalesRep:
    """Register a referral partner (a finder) from the deal form. Payment details are added later in Economics."""
    name = payload.name.strip()
    dup = (await session.execute(select(SalesRep).where(
        func.lower(SalesRep.name) == name.lower(), SalesRep.type == RepType.FINDER))).scalars().first()
    if dup is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A referral called {dup.name} already exists")
    rep = SalesRep(name=name, email=(payload.email or "").strip().lower() or None, type=RepType.FINDER,
                   status=RepStatus.ACTIVE, notes=payload.notes, created_by=user.subject, updated_by=user.subject)
    session.add(rep)
    await session.flush()
    await record_audit(session, action="create", entity_type="SalesRep", entity_id=rep.id, actor=user.subject,
                       new_value={"type": "FINDER", "name": name})
    await session.refresh(rep)
    return rep


@router.get("/opportunities", response_model=list[schemas.OpportunityRead])
async def list_opportunities(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> list[models.Opportunity]:
    result = await session.execute(
        select(models.Opportunity)
        .order_by(models.Opportunity.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


@router.get("/opportunities/{opportunity_id}", response_model=schemas.OpportunityRead)
async def get_opportunity(
    opportunity_id: str,
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> models.Opportunity:
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    return obj


def _apply_minimum_order(obj: models.Opportunity, user: CurrentUser, *, quantity_changed: bool) -> None:
    """Orders under 32 servers (256 GPUs) need an administrator. An admin saving one approves it;
    anyone else leaves it PENDING. An approval holds until the quantity changes."""
    if obj.quantity >= models.MIN_ORDER_GPUS:
        obj.min_order_status = obj.min_order_approved_by = None
    elif user.has_permission(Permission.USER_ADMIN):
        obj.min_order_status, obj.min_order_approved_by = "APPROVED", user.email or user.subject
    elif quantity_changed or obj.min_order_status is None:
        obj.min_order_status, obj.min_order_approved_by = "PENDING", None


async def _apply_price(session: AsyncSession, obj: models.Opportunity, user: CurrentUser, *, changed: bool) -> None:
    """MRR follows the price per GPU-hour; a price under the availability floor waits for an administrator."""
    if obj.price_per_gpu_hour is None:
        obj.price_status = obj.price_approved_by = None
        return
    obj.expected_mrr = pricing.monthly_revenue(obj.quantity, obj.price_per_gpu_hour)
    floor = await pricing.floor_for(session, obj)
    if floor is None or obj.price_per_gpu_hour >= floor:
        obj.price_status = obj.price_approved_by = None
    elif user.has_permission(Permission.USER_ADMIN):
        obj.price_status, obj.price_approved_by = "APPROVED", user.email or user.subject
    elif changed or obj.price_status is None:
        obj.price_status, obj.price_approved_by = "PENDING", None


def _apply_payment(obj: models.Opportunity) -> None:
    """Paid is tracked apart from the stage: a deal can be paid before it is deployed."""
    if obj.payment_status == "UNPAID":
        obj.paid_amount = obj.paid_date = None
        return
    total = (obj.expected_mrr or 0) * obj.duration_months
    if obj.payment_status == "PAID":
        obj.paid_amount = obj.paid_amount or total
    elif not obj.paid_amount or obj.paid_amount <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Partial payment needs the amount paid so far")
    obj.paid_date = obj.paid_date or date.today()


def _check_stage_allowed(obj: models.Opportunity, stage) -> None:  # noqa: ANN001
    if obj.price_status == "PENDING" and str(getattr(stage, "value", stage)) not in models.STAGES_WITHOUT_APPROVAL:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "The price per GPU-hour is below the minimum of the availability list. "
            "An administrator must approve it before the deal moves past the proposal.",
        )
    if obj.min_order_status == "PENDING" and str(getattr(stage, "value", stage)) not in models.STAGES_WITHOUT_APPROVAL:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"This order is below the minimum of {models.MIN_ORDER_SERVERS} servers ({models.MIN_ORDER_GPUS} GPUs). "
            "An administrator must approve it before it moves past the proposal.",
        )


@router.get("/opportunities/{opportunity_id}/availability-options")
async def availability_options(
    opportunity_id: str,
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> list[dict]:
    """Availability lines of the deal's GPU model, best fit first (the line it already holds comes first)."""
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    rows = (await session.execute(select(AvailabilityOffer))).scalars().all()
    out = []
    for o in rows:
        if not commitment.same_platform(obj.gpu_model, o.gpu_model):
            continue
        need = commitment.units_needed(obj, o)
        free = o.available_qty + ((obj.committed_qty or 0) if o.id == obj.availability_offer_id else 0)
        out.append({"id": o.id, "gpu_model": o.gpu_model, "cooling": o.cooling, "site": o.site,
                    "available_from": o.available_from, "available_qty": free, "quantity_unit": o.quantity_unit,
                    "needed": need, "fits": free >= need, "current": o.id == obj.availability_offer_id})
    out.sort(key=lambda r: (not r["current"], not r["fits"], r["available_from"] is not None, r["available_from"] or date.min))
    return out


@router.post("/opportunities/{opportunity_id}/approve-price", response_model=schemas.OpportunityRead)
async def approve_price(
    opportunity_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.USER_ADMIN)),
) -> models.Opportunity:
    """An administrator accepts a price below the availability minimum."""
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    if obj.price_status is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This price needs no approval")
    obj.price_status, obj.price_approved_by = "APPROVED", user.email or user.subject
    obj.updated_by = user.subject
    await session.flush()
    await record_audit(session, action="approve_price", entity_type="Opportunity", entity_id=obj.id, actor=user.subject,
                       new_value={"price_per_gpu_hour": str(obj.price_per_gpu_hour)})
    await session.refresh(obj)
    return obj


@router.post("/opportunities/{opportunity_id}/approve-minimum", response_model=schemas.OpportunityRead)
async def approve_minimum_order(
    opportunity_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.USER_ADMIN)),
) -> models.Opportunity:
    """An administrator accepts an order below the minimum size."""
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    if obj.min_order_status is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This order meets the minimum; nothing to approve")
    obj.min_order_status, obj.min_order_approved_by = "APPROVED", user.email or user.subject
    obj.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="approve_minimum_order", entity_type="Opportunity", entity_id=obj.id, actor=user.subject,
        new_value={"quantity": obj.quantity},
    )
    await session.refresh(obj)
    return obj


@router.post(
    "/opportunities",
    response_model=schemas.OpportunityRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_opportunity(
    payload: schemas.OpportunityCreate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> models.Opportunity:
    data = payload.model_dump()
    if data.get("payment_status") is None:
        data["payment_status"] = "UNPAID"
    if data.get("expected_mrr") is None:
        data["expected_mrr"] = pricing.monthly_revenue(data["quantity"], data["price_per_gpu_hour"])
    obj = models.Opportunity(
        **data,
        tenant_id=user.tenant_id,
        created_by=user.subject,
        updated_by=user.subject,
    )
    _apply_minimum_order(obj, user, quantity_changed=True)
    await _apply_price(session, obj, user, changed=True)
    _apply_payment(obj)
    _check_stage_allowed(obj, obj.sales_stage)
    session.add(obj)
    await session.flush()
    await record_audit(
        session,
        action="create",
        entity_type="Opportunity",
        entity_id=obj.id,
        actor=user.subject,
        new_value=payload.model_dump(mode="json"),
    )
    await session.refresh(obj)
    return obj


@router.patch("/opportunities/{opportunity_id}", response_model=schemas.OpportunityRead)
async def update_opportunity(
    opportunity_id: str,
    payload: schemas.OpportunityUpdate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> models.Opportunity:
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")

    changes = payload.model_dump(exclude_unset=True)
    old_quantity = obj.quantity
    old_offer = obj.availability_offer_id
    old_price = obj.price_per_gpu_hour
    old_model = obj.gpu_model
    # Moving a deal to another stage (e.g. dragging it on the board) resets its
    # probability to that stage's default, unless the caller set one explicitly.
    new_stage = changes.get("sales_stage")
    escrow = changes.get("escrow_required", obj.escrow_required)
    if new_stage is not None and new_stage != obj.sales_stage:
        stage = models.SalesStage(new_stage)
        if stage in models.ESCROW_STAGES and not escrow:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "This deal has no escrow account; the Payment substages do not apply",
            )
        if stage == models.SalesStage.ON_HOLD:
            # Remember where it was so it can be resumed; keep its probability.
            changes["stage_before_hold"] = obj.sales_stage
        else:
            if obj.sales_stage == models.SalesStage.ON_HOLD:
                changes["stage_before_hold"] = None
            if "probability" not in changes:
                changes["probability"] = models.STAGE_PROBABILITY[stage]
    for field, value in changes.items():
        setattr(obj, field, value)
    _apply_minimum_order(obj, user, quantity_changed="quantity" in changes and changes["quantity"] != old_quantity)
    if changes.get("payment_status") is None and "payment_status" in changes:
        obj.payment_status = "UNPAID"
    await _apply_price(session, obj, user, changed=obj.price_per_gpu_hour != old_price or obj.quantity != old_quantity
                       or obj.gpu_model != old_model)
    _apply_payment(obj)
    if "sales_stage" in changes:
        _check_stage_allowed(obj, changes["sales_stage"])
    await commitment.sync(
        session, obj, quantity_changed=obj.quantity != old_quantity,
        offer_changed=obj.availability_offer_id != old_offer)
    obj.updated_by = user.subject

    await session.flush()
    await record_audit(
        session,
        action="update",
        entity_type="Opportunity",
        entity_id=obj.id,
        actor=user.subject,
        new_value={
            **payload.model_dump(mode="json", exclude_unset=True),
            **({"probability": changes["probability"]} if "probability" in changes else {}),
        },
    )
    await session.refresh(obj)
    return obj


@router.delete("/opportunities/{opportunity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_opportunity(
    opportunity_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> None:
    obj = await session.get(models.Opportunity, opportunity_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    await commitment.release(session, obj)
    await session.delete(obj)
    await record_audit(
        session,
        action="delete",
        entity_type="Opportunity",
        entity_id=opportunity_id,
        actor=user.subject,
    )


# --------------------------------------------------------------------------- #
# Quotes
# --------------------------------------------------------------------------- #


@router.get("/quotes", response_model=list[schemas.QuoteRead])
async def list_quotes(
    opportunity_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> list[models.Quote]:
    stmt = (
        select(models.Quote)
        .options(selectinload(models.Quote.items))
        .order_by(models.Quote.created_at.desc())
    )
    if opportunity_id is not None:
        stmt = stmt.where(models.Quote.opportunity_id == opportunity_id)
    result = await session.execute(stmt.limit(limit).offset(offset))
    return list(result.scalars().all())


@router.get("/quotes/{quote_id}", response_model=schemas.QuoteRead)
async def get_quote(
    quote_id: str,
    session: AsyncSession = Depends(get_session),
    _: CurrentUser = Depends(require_permission(Permission.CUSTOMER_READ)),
) -> models.Quote:
    result = await session.execute(
        select(models.Quote)
        .options(selectinload(models.Quote.items))
        .where(models.Quote.id == quote_id)
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quote not found")
    return obj


@router.post(
    "/quotes", response_model=schemas.QuoteRead, status_code=status.HTTP_201_CREATED
)
async def create_quote(
    payload: schemas.QuoteCreate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> models.Quote:
    opportunity = await session.get(models.Opportunity, payload.opportunity_id)
    if opportunity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")

    data = payload.model_dump(exclude={"items"})
    obj = models.Quote(
        **data,
        tenant_id=user.tenant_id,
        created_by=user.subject,
        updated_by=user.subject,
    )
    for item in payload.items:
        obj.items.append(
            models.QuoteItem(
                **item.model_dump(), created_by=user.subject, updated_by=user.subject
            )
        )
    session.add(obj)
    await session.flush()
    await record_audit(
        session,
        action="create",
        entity_type="Quote",
        entity_id=obj.id,
        actor=user.subject,
        new_value=payload.model_dump(mode="json"),
    )
    result = await session.execute(
        select(models.Quote)
        .options(selectinload(models.Quote.items))
        .where(models.Quote.id == obj.id)
    )
    return result.scalar_one()


@router.patch("/quotes/{quote_id}", response_model=schemas.QuoteRead)
async def update_quote(
    quote_id: str,
    payload: schemas.QuoteUpdate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> models.Quote:
    obj = await session.get(models.Quote, quote_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quote not found")

    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(obj, field, value)
    obj.updated_by = user.subject

    await session.flush()
    await record_audit(
        session,
        action="update",
        entity_type="Quote",
        entity_id=obj.id,
        actor=user.subject,
        new_value=payload.model_dump(mode="json", exclude_unset=True),
    )
    result = await session.execute(
        select(models.Quote)
        .options(selectinload(models.Quote.items))
        .where(models.Quote.id == obj.id)
    )
    return result.scalar_one()


@router.delete("/quotes/{quote_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_quote(
    quote_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_permission(Permission.CUSTOMER_WRITE)),
) -> None:
    obj = await session.get(models.Quote, quote_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quote not found")
    await session.delete(obj)
    await record_audit(
        session,
        action="delete",
        entity_type="Quote",
        entity_id=quote_id,
        actor=user.subject,
    )
