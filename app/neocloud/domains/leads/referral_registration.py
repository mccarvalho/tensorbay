"""The Registration of the Referral Agreement (Clause 3 and Schedule A).

A partner registers a buyer with the Schedule A answers. The ten business-day period of Clause 3.2 starts only
when the Registration is complete (Clause 3.3). TensorBay accepts, declines or asks for more information; silence
for ten business days is Deemed Acceptance at the Introduction rate (3%). An accepted buyer is protected for
24 months.

Statuses (``Lead.referral_reg_status``): INCOMPLETE, PENDING, MORE_INFO, ACCEPTED, DECLINED, DEEMED_ACCEPTED.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.core.config import Settings
from neocloud.domains.documents.businessdays import add_business_days
from neocloud.domains.economics.models import SalesRep
from neocloud.domains.leads.models import Lead

INCOMPLETE, PENDING, MORE_INFO, ACCEPTED, DECLINED, DEEMED = (
    "INCOMPLETE", "PENDING", "MORE_INFO", "ACCEPTED", "DECLINED", "DEEMED_ACCEPTED")
INTRODUCTION, FULL_SUPPORT = "INTRODUCTION", "FULL_SUPPORT"
TIER_NAME = {INTRODUCTION: "Introduction (3%)", FULL_SUPPORT: "Full Support (5%)"}
REVIEW_DAYS = 10
PROTECTION_MONTHS = 24
ALERT_BUSINESS_DAYS = 2

# (key, label, required). The answers of Schedule A; the ultimate owner is "to the extent known".
FIELDS: list[tuple[str, str, bool]] = [
    ("buyer_legal_name", "Buyer legal name", True),
    ("buyer_country", "Buyer country of incorporation", True),
    ("buyer_registration_number", "Buyer registration number", True),
    ("ultimate_owners", "Ultimate owner(s) and headquarters (to the extent known)", False),
    ("decision_makers", "Decision-makers (name, title, email)", True),
    ("gpu_model", "GPU model", True),
    ("gpu_count", "Number of GPUs or nodes", True),
    ("term_months", "Term (months)", True),
    ("region", "Deployment region", True),
    ("expected_start", "Expected start", True),
    ("intended_use", "Intended use and end users of the capacity", True),
    ("discussion_status", "Status of discussions and expected signing date", True),
    ("tier_proposed", "Fee tier proposed (Introduction 3% or Full Support 5%)", True),
    ("relationship", "Any relationship between Partner (or its affiliates, owners or staff) and the buyer (write \"none\" if there is none)", True),
    ("confirmation", "Partner confirmation: the buyer is not a restricted or sanctioned party, there is no prohibited end use and the buyer will contract and pay TensorBay directly (yes/no)", True),
]
KEYS = [k for k, _, _ in FIELDS]
LABEL = {k: label for k, label, _ in FIELDS}

# Words partners use in emails ("Label: value" lines), by field.
LABELS: dict[str, tuple[str, ...]] = {
    "buyer_legal_name": ("buyer", "buyer legal name", "buyer name", "company", "empresa", "customer", "client", "cliente"),
    "buyer_country": ("country of incorporation", "incorporation country", "incorporation", "buyer country"),
    "buyer_registration_number": ("registration number", "registration no", "registration", "cnpj", "tax id", "ein", "company number"),
    "ultimate_owners": ("ultimate owner", "ultimate owners", "owners", "owner", "beneficial owner", "headquarters"),
    "decision_makers": ("decision-makers", "decision makers", "decision-maker", "decision maker", "decisores"),
    "gpu_model": ("gpu", "gpu model", "model", "sku", "modelo"),
    "gpu_count": ("gpus", "gpu count", "quantity", "qty", "quantidade", "number of gpus", "nodes"),
    "term_months": ("term", "term (months)", "duration", "prazo"),
    "region": ("region", "deployment region", "location", "região", "regiao", "city", "cidade"),
    "expected_start": ("expected start", "start", "start date", "início", "inicio"),
    "intended_use": ("intended use", "use case", "end users", "uso", "use"),
    "discussion_status": ("status", "status of discussions", "discussion status", "expected signing date", "signing date"),
    "tier_proposed": ("fee tier", "tier", "fee tier proposed", "role", "partner role"),
    "relationship": ("relationship", "relation", "relationship with buyer", "conflict of interest", "conflicts"),
    "confirmation": ("confirmation", "partner confirmation", "compliance confirmation", "compliance"),
}
LABEL_TO_KEY = {w: k for k, words in LABELS.items() for w in words}


def normalize_tier(text: str | None) -> str | None:
    t = (text or "").lower()
    if "full" in t or "5%" in t or "5 %" in t:
        return FULL_SUPPORT
    if "intro" in t or "3%" in t or "3 %" in t:
        return INTRODUCTION
    return None


def normalize_confirmation(text: str | None) -> str | None:
    t = (text or "").strip().lower()
    if not t:
        return None
    return "yes" if re.match(r"^(yes|y|true|confirm|confirmed|ok|agree|agreed|sim|✓|✔|x)\b", t) or "confirm" in t else "no"


def clean_registration(raw: dict[str, object]) -> dict[str, str]:
    """Keep only the Schedule A keys, trimmed; ``tier_proposed`` and ``confirmation`` are normalised."""
    out: dict[str, str] = {}
    for key in KEYS:
        value = raw.get(key)
        if value is None:
            continue
        value = " ".join(str(value).split()) if key != "decision_makers" else "\n".join(
            " ".join(line.split()) for line in str(value).replace("\r", "").split("\n") if line.strip())
        if not value:
            continue
        if key == "tier_proposed":
            value = normalize_tier(value) or ""
        elif key == "confirmation":
            value = normalize_confirmation(value) or ""
        if value:
            out[key] = value[:2000]
    return out


def missing(reg: dict[str, str] | None) -> list[str]:
    """Labels of the required answers still missing (a confirmation of "no" counts as missing)."""
    reg = reg or {}
    gaps = [label for key, label, required in FIELDS if required and not reg.get(key)]
    if reg.get("confirmation") == "no" and LABEL["confirmation"] not in gaps:
        gaps.append(LABEL["confirmation"])
    return gaps


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def due_from(received: datetime) -> datetime:
    """Ten business days (US federal holidays excluded) after the complete Registration, at the same time of day."""
    received = _utc(received)
    return datetime.combine(add_business_days(received.date(), REVIEW_DAYS), received.timetz())


def add_months(dt: datetime, months: int) -> datetime:
    y, m = divmod(dt.month - 1 + months, 12)
    year, month = dt.year + y, m + 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return dt.replace(year=year, month=month, day=min(dt.day, last))


def apply_answers(lead: Lead, answers: dict[str, object], now: datetime) -> str:
    """Merge new answers into the Registration and move its status. Returns ``"incomplete"`` when answers are
    still missing, ``"complete"`` when the Registration just became complete (the 10-day period starts) and
    ``"unchanged"`` otherwise."""
    new = clean_registration(answers)
    merged = {**(lead.referral_registration or {}), **new}
    lead.referral_registration = merged
    lead.referral_tier_proposed = merged.get("tier_proposed") or lead.referral_tier_proposed
    gaps = missing(merged)
    status = lead.referral_reg_status
    if status in (ACCEPTED, DECLINED, DEEMED):
        return "unchanged"
    if gaps:
        lead.referral_reg_status = status if status == MORE_INFO else INCOMPLETE
        return "incomplete"
    # Complete: the period starts now. After a request for more information it restarts from the reply.
    lead.referral_reg_status = PENDING
    lead.referral_complete_at = _utc(now)
    lead.referral_due_at = due_from(now)
    lead.referral_alerted_at = None
    return "complete" if status != PENDING else "unchanged"


# --------------------------------------------------------------------------- #
# Emails to the partner (English)
# --------------------------------------------------------------------------- #
def _day(dt: datetime | None) -> str:
    return _utc(dt).strftime("%Y-%m-%d") if dt else "-"


def incomplete_reply(partner_name: str | None, reference: str, gaps: list[str], form_url: str) -> tuple[str, str]:
    lines = "\n".join(f"  - {g}" for g in gaps)
    text = (f"{'Hello ' + partner_name + ',' if partner_name else 'Hello,'}\n\n"
            f"Thank you for your referral (reference {reference}). Under Clause 3.3 of the Referral Agreement the ten (10) "
            f"business day review period starts only when the Registration is complete. We still need:\n\n{lines}\n\n"
            f"You can reply to this email with the missing items as \"Label: value\" lines, keeping {reference} in the subject, "
            f"or complete the registration form: {form_url}\n\nTensorBay\n")
    return f"Registration incomplete [{reference}]", text


def complete_reply(partner_name: str | None, reference: str, due: datetime) -> tuple[str, str]:
    text = (f"{'Hello ' + partner_name + ',' if partner_name else 'Hello,'}\n\n"
            f"Your Registration {reference} is complete. TensorBay will accept it, decline it or ask for more information "
            f"by {_day(due)} (ten business days, Clause 3.2).\n\nTensorBay\n")
    return f"Registration complete [{reference}]", text


def decision_reply(partner_name: str | None, reference: str, decision: str, tier: str | None,
                   protection_until: datetime | None, note: str | None) -> tuple[str, str]:
    hello = f"Hello {partner_name}," if partner_name else "Hello,"
    extra = f"\n\n{note.strip()}" if note and note.strip() else ""
    if decision == ACCEPTED:
        body = (f"TensorBay accepted your Registration {reference} at the {TIER_NAME.get(tier or INTRODUCTION)} rate. "
                f"The buyer is protected until {_day(protection_until)}.{extra}")
        subject = f"Registration accepted [{reference}]"
    elif decision == DEEMED:
        body = (f"Your Registration {reference} was not answered within ten business days, so under Clause 3.4 it is "
                f"deemed accepted at the Introduction rate (3%). The buyer is protected until {_day(protection_until)}. "
                f"A higher tier requires TensorBay's written confirmation.{extra}")
        subject = f"Registration deemed accepted [{reference}]"
    elif decision == DECLINED:
        body = f"TensorBay declined your Registration {reference}.{extra}"
        subject = f"Registration declined [{reference}]"
    else:
        body = (f"TensorBay needs more information on your Registration {reference}. The review period restarts when "
                f"you reply with it.{extra}")
        subject = f"More information needed [{reference}]"
    return subject, f"{hello}\n\n{body}\n\nTensorBay\n"


# --------------------------------------------------------------------------- #
# Decisions and the clock
# --------------------------------------------------------------------------- #
def reference_for(lead: Lead) -> str:
    return f"RF-{lead.id[:8].upper()}"


def partner_address(lead: Lead, partner: SalesRep | None) -> str | None:
    return lead.referral_person_email or (partner.email if partner else None) or (lead.raw_payload or {}).get("referral_sender")


class DecisionError(ValueError):
    pass


def decide(lead: Lead, *, decision: str, tier: str | None, note: str | None, now: datetime) -> str:
    """Record TensorBay's answer to the Registration. Returns the status it ends in."""
    now = _utc(now)
    status = lead.referral_reg_status
    if status is None:
        raise DecisionError("This lead has no partner Registration.")
    if decision == "accept":
        if status in (INCOMPLETE,):
            raise DecisionError("The Registration is incomplete: ask the partner for the missing items first.")
        if status == DECLINED:
            raise DecisionError("The Registration was declined.")
        chosen = tier or lead.referral_tier or INTRODUCTION
        if chosen not in TIER_NAME:
            raise DecisionError("Unknown fee tier.")
        lead.referral_tier = chosen
        lead.referral_reg_status = ACCEPTED
        lead.referral_decided_at = now
        if lead.referral_protection_until is None:
            lead.referral_protection_until = add_months(now, PROTECTION_MONTHS)
        lead.referral_due_at = None
        return ACCEPTED
    if decision == "decline":
        if status in (ACCEPTED, DEEMED):
            raise DecisionError("The Registration was already accepted.")
        lead.referral_reg_status = DECLINED
        lead.referral_decided_at = now
        lead.referral_due_at = None
        if note:
            lead.notes = ((lead.notes + "\n\n") if lead.notes else "") + f"[{_day(now)}] Registration declined: {note.strip()}"
        return DECLINED
    if decision == "more_info":
        if status in (ACCEPTED, DECLINED, DEEMED):
            raise DecisionError("The Registration is already decided.")
        lead.referral_reg_status = MORE_INFO
        lead.referral_due_at = None  # the period restarts from the partner's reply
        return MORE_INFO
    raise DecisionError("Unknown decision.")


async def sweep(session: AsyncSession, settings: Settings, now: datetime | None = None) -> list[tuple[Callable, tuple]]:
    """Deemed Acceptance after ten business days of silence, and a warning two business days before.
    Returns the mails to send once the transaction is committed."""
    from neocloud.domains.leads import referrals  # lazy: referrals imports this module

    now = _utc(now or datetime.now(timezone.utc))
    tasks: list[tuple[Callable, tuple]] = []
    warn_before = datetime.combine(add_business_days(now.date(), ALERT_BUSINESS_DAYS), now.timetz())
    rows = (await session.execute(select(Lead).where(
        Lead.referral_reg_status == PENDING, Lead.referral_due_at.is_not(None), Lead.referral_due_at <= warn_before))).scalars().all()
    managers = referrals.managers(settings)
    for lead in rows:
        partner = await session.get(SalesRep, lead.referral_id) if lead.referral_id else None
        ref = reference_for(lead)
        due = _utc(lead.referral_due_at)
        if due <= now:
            lead.referral_reg_status = DEEMED
            lead.referral_tier = INTRODUCTION
            lead.referral_decided_at = due
            lead.referral_protection_until = lead.referral_protection_until or add_months(due, PROTECTION_MONTHS)
            lead.referral_due_at = None
            to = partner_address(lead, partner)
            if to:
                subject, text = decision_reply(lead.referral_person_name or (partner.name if partner else None), ref, DEEMED,
                                               INTRODUCTION, lead.referral_protection_until, None)
                tasks.append((referrals.send_plain, (settings, [to], subject, text)))
            tasks.append((referrals.send_plain, (settings, managers, f"[Referral] Deemed acceptance: {lead.name} ({ref})",
                         f"The ten business days passed without an answer, so {lead.name} ({lead.email}), referred by "
                         f"{partner.name if partner else 'an unconfirmed partner'}, is deemed accepted at the Introduction rate (3%). "
                         f"Protected until {_day(lead.referral_protection_until)}.")))
        elif lead.referral_alerted_at is None:
            lead.referral_alerted_at = now
            tasks.append((referrals.send_plain, (settings, managers, f"[Referral] Answer due {_day(due)}: {lead.name} ({ref})",
                         f"The Registration of {lead.name} ({lead.email}), referred by {partner.name if partner else 'an unconfirmed partner'}, "
                         f"must be accepted, declined or answered with a request for more information by {_day(due)}. "
                         f"After that it is deemed accepted at 3% (Clause 3.4). Open it on the Leads page.")))
    await session.flush()
    return tasks
