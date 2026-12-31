"""Facts about a deal, gathered from the CRM, used to fill and ground documents."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from neocloud.domains.customers.models import Contact, Customer
from neocloud.domains.documents import gpu_specs
from neocloud.domains.documents.businessdays import add_business_days
from neocloud.domains.sales.models import Opportunity, Quote

GPU_HOURS_PER_MONTH = 730  # TensorBay billing basis
TENSORBAY = {
    # Where customers wire the upfront payment (Order Form, "Payment instructions").
    "bank": "JPMorgan Chase Bank (Checking)",
    "bank_routing": "021000021",
    "bank_account": "2909569025",
    "bank_swift": "CHASUS33",
    "legal_name": "TensorBay Technology, LLC",
    "jurisdiction": "Delaware, USA",
    "registered_office": "8 The Green, Suite R, Dover, Delaware 19901",
    "principal_office": "7345 W Sand Lake Road, Suite 210, Orlando, Florida 32819",
    "signatory": "Mauricio Cesar de Carvalho, Chief Executive Officer",
    "email": "tensorbay@tensorbay.io",
}

COUNTRIES = {
    "BR": "Brazil", "US": "the United States of America", "CN": "the People's Republic of China",
    "SG": "Singapore", "ID": "Indonesia", "GB": "the United Kingdom", "CA": "Canada", "DE": "Germany",
}


def money(value: Decimal | float | int, places: int = 2) -> str:
    q = Decimal(1).scaleb(-places)
    return f"{Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP):,.{places}f}"


def reconciled_rate(committed: Decimal, gpus: int, term_months: int) -> str:
    """The GPU-hour rate with the fewest decimals (2 to 6) for which GPUs x hours x Rate
    reproduces the Committed Value to within US$5, so the Order Form adds up on its face.
    A negotiated rate such as 5.06 comes out exact; a rate derived from an MRR may need 6."""
    hours = GPU_HOURS_PER_MONTH * term_months
    if not gpus or not hours:
        return "0.00"
    exact = committed / (gpus * hours)
    for places in range(2, 7):
        r = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if abs(r * gpus * hours - committed) <= 5:
            return f"{r:.{places}f}"
    return f"{exact.quantize(Decimal(1).scaleb(-6), rounding=ROUND_HALF_UP):.6f}"


def rate_text(price: Decimal) -> str:
    """A price per GPU-hour as typed: at least 2 decimals, no useless trailing zeros (6.8000 -> 6.80)."""
    text = f"{Decimal(price).normalize():f}"
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.ljust(2, '0')}"


def installments(structure: str | None, balance: Decimal, term_months: int) -> dict[str, Any] | None:
    """The remaining payment schedule of a monthly (A, C) or quarterly (B) structure; None for D or unknown."""
    if structure in ("A", "C"):
        n, unit = term_months, "month"
    elif structure == "B":
        n, unit = -(-term_months // 3), "quarter"
    else:
        return None
    if n <= 0:
        return None
    return {"count": n, "amount_usd": money(balance / n), "unit": unit}


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def gpus_per_unit(gpu_model: str) -> int:
    """GPUs in one node (8) or one NVL72 rack (72)."""
    spec = gpu_specs.lookup(gpu_model)
    if spec:
        return spec.gpus_per_unit
    m = gpu_model.upper().replace(" ", "")
    return 72 if "NVL72" in m or m.startswith(("GB200", "GB300")) else 8


def short_code(opp: Opportunity, customer: Customer) -> str:
    base = (opp.short_name or customer.trading_name or customer.legal_name or "DEAL").upper()
    code = re.sub(r"[^A-Z0-9]", "", base)[:8]
    return code or "DEAL"


async def load_deal(session: AsyncSession, opportunity_id: str) -> tuple[Opportunity, Customer, list[Contact], Quote | None]:
    opp = await session.get(Opportunity, opportunity_id)
    if opp is None:
        raise LookupError("Opportunity not found")
    customer = await session.get(Customer, opp.customer_id)
    if customer is None:
        raise LookupError("Customer not found")
    contacts = list(
        (await session.execute(select(Contact).where(Contact.customer_id == customer.id).order_by(Contact.created_at)))
        .scalars().all()
    )
    quote = (
        await session.execute(
            select(Quote).where(Quote.opportunity_id == opp.id).options(selectinload(Quote.items))
            .order_by(Quote.created_at.desc()).limit(1)
        )
    ).scalars().first()
    return opp, customer, contacts, quote


def build_context(opp: Opportunity, customer: Customer, contacts: list[Contact], quote: Quote | None) -> dict[str, Any]:
    qty = opp.quantity
    term = quote.term_months if quote else opp.duration_months
    per_unit = gpus_per_unit(opp.gpu_model)
    mrr = Decimal(opp.expected_mrr)
    rate = (mrr / (qty * GPU_HOURS_PER_MONTH)) if qty else Decimal(0)
    committed = Decimal(quote.total_amount) if quote and quote.total_amount else mrr * term
    price = Decimal(opp.price_per_gpu_hour) if opp.price_per_gpu_hour is not None else None
    paid = Decimal(opp.paid_amount or 0) if opp.payment_status != "UNPAID" else Decimal(0)
    balance = committed - committed * Decimal(opp.upfront_pct) / 100 if opp.upfront_pct is not None else None
    # The Order Effective Date is the MSA date (one signing); the cutoff and the receipt deadline count business days from it.
    effective = opp.msa_date
    ctx: dict[str, Any] = {
        "tensorbay": TENSORBAY,
        "customer": {
            "legal_name": customer.legal_name, "trading_name": customer.trading_name,
            "tax_id": customer.tax_id, "country": customer.country,
            "country_name": COUNTRIES.get((customer.country or "").upper()), "industry": customer.industry,
        },
        "contacts": [
            {"name": c.name, "role": c.role, "type": str(c.type), "email": c.email, "phone": c.phone}
            for c in contacts
        ],
        "opportunity": {
            "short_name": opp.short_name, "gpu_model": opp.gpu_model, "gpus": qty,
            "nodes_or_racks": -(-qty // per_unit), "gpus_per_node_or_rack": per_unit,
            "term_months": term, "commercial_model": opp.commercial_model, "region": opp.region,
            "expected_start": opp.expected_start.isoformat() if opp.expected_start else None,
            "expected_mrr_usd": money(mrr), "implied_rate_usd_per_gpu_hour": rate_text(price) if price is not None else reconciled_rate(committed, qty, term),
            "price_per_gpu_hour_usd": rate_text(price) if price is not None else None,
            "msa_date": _iso(opp.msa_date), "order_effective_date": _iso(effective),
            "cutoff_30_business_days": _iso(add_business_days(effective, 30)) if effective else None,
            "receipt_due_5_business_days": _iso(add_business_days(effective, 5)) if effective else None,
            "installments": installments(opp.payment_structure, balance, term) if balance is not None else None,
            "payment": {"status": opp.payment_status or "UNPAID", "paid_usd": money(paid), "outstanding_usd": money(committed - paid),
                        "paid_date": _iso(opp.paid_date)},
            "gpu_hours_per_month_basis": GPU_HOURS_PER_MONTH,
            "committed_value_usd": money(committed),
            "escrow_required": opp.escrow_required, "stage": str(opp.sales_stage),
            "first_delivery_date": (opp.first_delivery_date or opp.expected_start).isoformat() if (opp.first_delivery_date or opp.expected_start) else None,
            "latest_delivery_date": (opp.latest_delivery_date or opp.first_delivery_date or opp.expected_start).isoformat()
            if (opp.latest_delivery_date or opp.first_delivery_date or opp.expected_start) else None,
            "payment_structure": opp.payment_structure,
            "node_spec": opp.node_spec,
            "upfront_pct": f"{Decimal(opp.upfront_pct).normalize():f}" if opp.upfront_pct is not None else None,
            "upfront_usd": money(committed * Decimal(opp.upfront_pct) / 100) if opp.upfront_pct is not None else None,
            "balance_usd": money(committed - committed * Decimal(opp.upfront_pct) / 100) if opp.upfront_pct is not None else None,
            "account_owner": opp.account_owner, "next_action": opp.next_action,
        },
        "today": date.today().isoformat(),
        "reference": f"TB-{{kind}}-{short_code(opp, customer)}-{date.today():%Y%m}",
    }
    if quote:
        ctx["quote"] = {
            "number": quote.quote_number, "status": str(quote.status), "term_months": quote.term_months,
            "total_usd": money(quote.total_amount), "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
            "sla": quote.sla,
            "items": [
                {"quantity": i.quantity, "unit_price_usd": money(i.unit_price), "discount_pct": str(i.discount_pct)}
                for i in quote.items
            ],
        }
    return ctx



async def enrich(session: AsyncSession, ctx: dict[str, Any], opp: Opportunity) -> dict[str, Any]:
    """Facts that need the database: the facility of the chosen availability line and TensorBay's own contacts.
    Referral partners, suppliers, costs and the price range never go into a customer document."""
    from neocloud.domains.capacity.models import AvailabilityOffer
    from neocloud.domains.economics.models import SalesRep
    from neocloud.domains.inventory.models import Datacenter

    facility = None
    line = await session.get(AvailabilityOffer, opp.availability_offer_id) if opp.availability_offer_id else None
    if line is not None:
        dc = await session.get(Datacenter, line.datacenter_id) if line.datacenter_id else None
        parts = [dc.address_line, dc.city, dc.state, dc.postal_code, dc.country] if dc else []
        address = line.address or ", ".join(p for p in parts if p) or None
        facility = {"name": dc.name if dc else None, "address": address, "site": line.site,
                    "available_from": _iso(line.available_from)}
    people: dict[str, dict[str, str | None]] = {}
    for role, rep_id in (("am", opp.am_id), ("ae", opp.ae_id)):
        rep = await session.get(SalesRep, rep_id) if rep_id else None
        if rep is not None:
            people[role] = {"name": rep.name, "email": rep.email}
    ctx["facility"] = facility
    ctx["tensorbay_contacts"] = people
    return ctx
