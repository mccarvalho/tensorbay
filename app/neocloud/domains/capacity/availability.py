"""Availability list: what sales can offer now and in the coming months, by GPU model and site."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.audit.service import record_audit
from neocloud.auth.dependencies import CurrentUser, require_permission
from neocloud.auth.rbac import Permission
from neocloud.db.session import get_session
from neocloud.domains.capacity.models import AvailabilityOffer
from neocloud.domains.catalog import ratecard
from neocloud.domains.inventory.models import Datacenter
from neocloud.domains.catalog.models import RateCard

router = APIRouter(prefix="/capacity/availability", tags=["Capacity"])

ReadUser = Annotated[CurrentUser, Depends(require_permission(Permission.CAPACITY_READ))]
WriteUser = Annotated[CurrentUser, Depends(require_permission(Permission.INVENTORY_WRITE))]
Session = Annotated[AsyncSession, Depends(get_session)]
ENTITY = "capacity.availability"
# What can still be edited by hand on a line a deployment manages.
_PRICING_FIELDS = {"price_per_gpu_hour", "min_price_per_gpu_hour", "max_price_per_gpu_hour", "datacenter_id", "address"}


class OfferBase(BaseModel):
    gpu_model: str = Field(..., min_length=1, max_length=64)
    cooling: Literal["AIR", "LIQUID"] | None = None
    quantity_unit: Literal["GPUS", "RACKS"] = "GPUS"
    site: str = Field(..., min_length=1, max_length=255)
    supplier: str | None = Field(default=None, max_length=255)
    available_from: date | None = None  # null = immediate; stored as the 1st of the month
    total_qty: int | None = Field(default=None, ge=0)
    available_qty: int = Field(..., ge=0)
    price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    min_price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    max_price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    datacenter_id: str | None = Field(default=None, max_length=36)
    address: str | None = Field(default=None, max_length=500)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    notes: str | None = None

    @model_validator(mode="after")
    def _range(self) -> "OfferBase":
        if (self.min_price_per_gpu_hour is not None and self.max_price_per_gpu_hour is not None
                and self.min_price_per_gpu_hour > self.max_price_per_gpu_hour):
            raise ValueError("The minimum price cannot be above the maximum")
        return self

    @field_validator("available_from")
    @classmethod
    def _first_of_month(cls, v: date | None) -> date | None:
        return v.replace(day=1) if v else v


class OfferCreate(OfferBase):
    pass


class OfferUpdate(BaseModel):
    gpu_model: str | None = Field(default=None, min_length=1, max_length=64)
    cooling: Literal["AIR", "LIQUID"] | None = None
    quantity_unit: Literal["GPUS", "RACKS"] | None = None
    site: str | None = Field(default=None, min_length=1, max_length=255)
    supplier: str | None = Field(default=None, max_length=255)
    available_from: date | None = None
    total_qty: int | None = Field(default=None, ge=0)
    available_qty: int | None = Field(default=None, ge=0)
    price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    min_price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    max_price_per_gpu_hour: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    datacenter_id: str | None = Field(default=None, max_length=36)
    address: str | None = Field(default=None, max_length=500)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    notes: str | None = None

    @field_validator("available_from")
    @classmethod
    def _first_of_month(cls, v: date | None) -> date | None:
        return v.replace(day=1) if v else v


class RateTier(BaseModel):
    term_months: int
    upfront_pct: Decimal
    price_per_gpu_hour: Decimal


class OfferRead(OfferBase):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: datetime
    updated_at: datetime
    # List price tiers of this platform (rate card); orders of 32 servers or more.
    rates: list[RateTier] = []
    deployment_id: str | None = None  # managed by a deployment: edit it there
    datacenter_name: str | None = None  # of the linked Inventory data center


class OfferText(BaseModel):
    text: str


def _check_servers(unit: str | None, *quantities: int | None) -> None:
    if unit == "GPUS" and any(q is not None and q % 8 for q in quantities):
        raise HTTPException(status_code=422, detail="GPUs are sold in whole servers: use a multiple of 8")


def _check(total: int | None, available: int | None) -> None:
    if total is not None and available is not None and available > total:
        raise HTTPException(status_code=422, detail="Available quantity cannot exceed the total")


def _label(o: AvailabilityOffer) -> str:
    cooling = {"AIR": " - Air Cooling", "LIQUID": " - Liquid Cooling"}.get(o.cooling or "", "")
    return f"{o.gpu_model}{cooling}"


def _qty(n: int, unit: str) -> str:
    return f"{n:,} racks" if unit == "RACKS" else f"{n:,} GPUs"


def _price(o: AvailabilityOffer) -> str | None:
    if o.price_per_gpu_hour is None:
        return None
    return f"{o.currency} {Decimal(o.price_per_gpu_hour):.2f} per GPU-hour" if o.currency != "USD" else \
        f"US$ {Decimal(o.price_per_gpu_hour):.2f} per GPU-hour"


def _rate_lines(tiers: list[RateTier]) -> list[str]:
    by_term: dict[int, list[str]] = {}
    for t in tiers:
        by_term.setdefault(t.term_months, []).append(f"{Decimal(t.upfront_pct).normalize():f}% upfront US$ {Decimal(t.price_per_gpu_hour):.2f}")
    return [f"{term}-month term: " + " | ".join(parts) for term, parts in sorted(by_term.items(), reverse=True)]


def render_text(offers: list[AvailabilityOffer], rates: dict[str, list[RateTier]] | None = None) -> str:
    """The list in the form sales sends to customers, prices included where they are set.

    The supplier is internal and is left out on purpose."""
    groups: dict[date | None, list[AvailabilityOffer]] = {}
    for o in sorted(offers, key=lambda x: (x.available_from or date.min, x.gpu_model, x.site)):
        groups.setdefault(o.available_from, []).append(o)
    blocks = []
    for month, rows in groups.items():
        head = "Immediate Availability" if month is None else f"{month:%B %Y}"
        lines = [head, ""]
        for o in rows:
            lines.append(_label(o))
            if o.total_qty is not None:
                lines.append(_qty(o.total_qty, o.quantity_unit))
            lines.append(f"Available at the moment: {_qty(o.available_qty, o.quantity_unit)}")
            lines.append(f"Site: {o.site}")
            if (price := _price(o)):
                lines.append(f"Price: {price}")
            elif rates and rates.get(o.id):
                lines.append("Price per GPU-hour (orders of 32 servers or more):")
                lines += [f"  {x}" for x in _rate_lines(rates[o.id])]
            lines.append("")
        blocks.append("\n".join(lines).rstrip())
    if rates and any(rates.values()):
        blocks.append("Minimum order: 32 servers (256 GPUs). Smaller orders need approval.")
    return "\n\n".join(blocks)


def format_address(dc: Datacenter) -> str | None:
    """"Street, City, State, Postal code, Country" from the data center's own fields."""
    parts = [dc.address_line, dc.city, dc.state, dc.postal_code, dc.country]
    return ", ".join(p for p in parts if p) or None


class PriceRange(BaseModel):
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    lines: int = 0


@router.get("/price-range", response_model=PriceRange)
async def price_range(session: Session, _user: ReadUser, gpu_model: str):
    """The price range per GPU-hour of the availability lines of a GPU model (maximum proposes the deal price)."""
    from neocloud.domains.sales import pricing
    lines = await pricing.lines_for(session, gpu_model)
    lo, hi = pricing.range_of(lines)
    return PriceRange(min_price=lo, max_price=hi, lines=len(lines))


async def _get(session: AsyncSession, offer_id: str, *, editing: bool = False) -> AvailabilityOffer:
    o = await session.get(AvailabilityOffer, offer_id)
    if o is None:
        raise HTTPException(status_code=404, detail="Availability entry not found")
    if editing and o.deployment_id:
        raise HTTPException(status_code=409, detail="This line is managed by a deployment: change it in Supply Chain > Deployments")
    return o


async def _with_rates(session: AsyncSession, offers: list[AvailabilityOffer], user: CurrentUser | None = None) -> list[OfferRead]:
    cache: dict[str, list[RateCard]] = {}
    ids = {o.datacenter_id for o in offers if o.datacenter_id}
    dcs = {d.id: d for d in (await session.execute(select(Datacenter).where(Datacenter.id.in_(ids)))).scalars().all()} if ids else {}
    out = []
    for o in offers:
        key = ratecard.platform_key(o.gpu_model) or ""
        if key not in cache:
            cache[key] = await ratecard.rates_for(session, o.gpu_model)
        read = OfferRead.model_validate(o)
        dc = dcs.get(o.datacenter_id) if o.datacenter_id else None
        if dc is not None:
            read.datacenter_name = dc.name
            read.address = o.address or format_address(dc)
        if user is not None and not user.has_permission(Permission.SUPPLIER_READ):
            read.supplier = None  # the supplier is internal: sales sees GPUs, location, month and price only
        read.rates = [RateTier(term_months=r.term_months, upfront_pct=r.upfront_pct, price_per_gpu_hour=r.price_per_gpu_hour) for r in cache[key]]
        out.append(read)
    return out


async def _all(session: AsyncSession) -> list[AvailabilityOffer]:
    rows = await session.execute(
        select(AvailabilityOffer).order_by(
            AvailabilityOffer.available_from.is_(None).desc(), AvailabilityOffer.available_from,
            AvailabilityOffer.gpu_model, AvailabilityOffer.site,
        )
    )
    return list(rows.scalars().all())


@router.get("", response_model=list[OfferRead])
async def list_offers(session: Session, user: ReadUser):
    return await _with_rates(session, await _all(session), user)


@router.get("/text", response_model=OfferText)
async def offers_text(session: Session, _user: ReadUser):
    offers = await _all(session)
    rates = {o.id: r.rates for o, r in zip(offers, await _with_rates(session, offers), strict=True)}
    return OfferText(text=render_text(offers, rates))


@router.post("", response_model=OfferRead, status_code=status.HTTP_201_CREATED)
async def create_offer(payload: OfferCreate, session: Session, user: WriteUser):
    _check(payload.total_qty, payload.available_qty)
    _check_servers(payload.quantity_unit, payload.total_qty, payload.available_qty)
    if payload.datacenter_id and await session.get(Datacenter, payload.datacenter_id) is None:
        raise HTTPException(status_code=422, detail="Data center not found")
    o = AvailabilityOffer(**payload.model_dump(), created_by=user.subject, updated_by=user.subject)
    o.currency = o.currency.upper()
    session.add(o)
    await session.flush()
    await record_audit(session, action="create", entity_type=ENTITY, entity_id=o.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json"))
    await session.refresh(o)
    return (await _with_rates(session, [o], user))[0]


@router.patch("/{offer_id}", response_model=OfferRead)
async def update_offer(offer_id: str, payload: OfferUpdate, session: Session, user: WriteUser):
    o = await _get(session, offer_id)
    changes = payload.model_dump(exclude_unset=True)
    if o.deployment_id and set(changes) - _PRICING_FIELDS:
        raise HTTPException(status_code=409, detail="This line is managed by a deployment: change quantities and dates in Supply Chain > Deployments (prices, data center and address can be edited here)")
    for key in ("gpu_model", "site", "available_qty", "quantity_unit", "currency"):
        if key in changes and changes[key] is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be empty")
    for k, v in changes.items():
        setattr(o, k, v.upper() if k == "currency" and v else v)
    _check(o.total_qty, o.available_qty)
    _check_servers(o.quantity_unit, o.total_qty, o.available_qty)
    if (o.min_price_per_gpu_hour is not None and o.max_price_per_gpu_hour is not None
            and o.min_price_per_gpu_hour > o.max_price_per_gpu_hour):
        raise HTTPException(status_code=422, detail="The minimum price cannot be above the maximum")
    if o.datacenter_id and await session.get(Datacenter, o.datacenter_id) is None:
        raise HTTPException(status_code=422, detail="Data center not found")
    o.updated_by = user.subject
    await session.flush()
    await record_audit(session, action="update", entity_type=ENTITY, entity_id=o.id, actor=user.subject,
                       new_value=payload.model_dump(mode="json", exclude_unset=True))
    await session.refresh(o)
    return (await _with_rates(session, [o], user))[0]


@router.delete("/{offer_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_offer(offer_id: str, session: Session, user: WriteUser) -> None:
    o = await _get(session, offer_id, editing=True)
    from neocloud.domains.sales.commitment import committed_on
    held = await committed_on(session, o.id)
    if held:
        raise HTTPException(status_code=409, detail=f"{held} units of this line are held by signed deals; release them first")
    await session.delete(o)
    await record_audit(session, action="delete", entity_type=ENTITY, entity_id=offer_id, actor=user.subject)
