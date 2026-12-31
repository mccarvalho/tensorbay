"""Referral partners send leads by email (to the CRM mailbox) or through a public form.

* ``identify_partner``: who sent it (partner code, then the sender address, then the sender's domain).
* ``parse_referral_text``: the referred company/contact from "Company: ..." lines or the message itself.
* ``create_or_attach``: one lead per referred contact. The whole team gets them in turn (round robin),
  an existing lead/customer is never duplicated, and the first registration keeps the attribution.
* Every referral is acknowledged in English with a reference number; problems are flagged to the managers.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

import boto3
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.audit.service import record_audit
from neocloud.core.config import Settings
from neocloud.core.logging import get_logger
from neocloud.core.mail import ses_source
from neocloud.domains.customers.models import Activity, ActivityType, Contact, Customer
from neocloud.domains.economics.models import RepStatus, RepType, SalesRep
from neocloud.domains.leads import emails as lead_emails
from neocloud.domains.leads import referral_registration as reg
from neocloud.domains.leads import service as lead_service
from neocloud.domains.leads.models import OPEN_STATUSES, Lead, LeadStatus, ReferralContact
from neocloud.domains.leads.parsing import clean, parse_gpu_count, split_region

logger = get_logger(__name__)

SOURCE_EMAIL = "referral_email"
SOURCE_FORM = "referral_form"
SOURCE_MANUAL = "referral_manual"

FREE_MAIL = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "icloud.com",
    "me.com", "proton.me", "protonmail.com", "aol.com", "uol.com.br", "bol.com.br", "terra.com.br", "yahoo.com.br",
}
CODE_RE = re.compile(r"\bREF-[A-Z0-9]{1,12}-[A-Z0-9]{3,6}\b")
LEAD_REF_RE = re.compile(r"\bRF-([0-9A-F]{8})\b")
ADDR_RE = re.compile(r"[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
SIGNAL_RE = re.compile(
    r"\b(referral|referring|referred|refer you|introduc\w*|intro to|indica[cç][aã]o|indicando|indico|apresent\w+)\b", re.I)
GPU_MODEL_RE = re.compile(r"\b(GB200|GB300|B200|B300|H100|H200|A100|VR200|MI300X?)\b", re.I)
GPU_COUNT_RE = re.compile(r"(?<![A-Za-z0-9])(\d[\d.,]*)\s*(?:x\s*)?(?:[A-Za-z]{1,2}\d{3}x?\s+)?(?:gpus?|nodes?|servers?|servidores)\b", re.I)
AUTOMATIC_RE = re.compile(
    r"^(auto(matic)?\s*reply|automatic reply|out of office|undeliverable|delivery status|failure notice|returned mail|"
    r"resposta autom[aá]tica|fora do escrit[oó]rio)", re.I)
NO_REPLY_RE = re.compile(r"(^|[._-])(no-?reply|donotreply|mailer-daemon|postmaster|bounce)", re.I)

_LABELS: dict[str, tuple[str, ...]] = {
    "company": ("company", "empresa", "customer", "client", "cliente", "organization", "organisation", "account"),
    "contact_name": ("contact", "contact name", "name", "contato", "nome", "contact person"),
    "email": ("email", "e-mail", "contact email", "email do contato", "e-mail do contato"),
    "phone": ("phone", "tel", "telephone", "telefone", "mobile", "celular", "whatsapp"),
    "gpu_model": ("gpu", "gpu model", "model", "sku", "modelo"),
    "gpu_count": ("gpus", "gpu count", "quantity", "qty", "quantidade", "number of gpus"),
    "region": ("region", "location", "região", "regiao", "localização", "localizacao", "city", "cidade"),
    "country": ("country", "país", "pais"),
    "notes": ("notes", "note", "message", "comments", "observações", "observacoes", "details", "detalhes"),
}
_LABEL_TO_FIELD = {label: key for key, labels in _LABELS.items() for label in labels}
_LINE_RE = re.compile(r"^\s*[-*•]?\s*([A-Za-zÀ-ÿ\-()/ ]{2,40}?)\s*[:：]\s*(.+?)\s*$")


# --------------------------------------------------------------------------- #
# Partner codes and recognition
# --------------------------------------------------------------------------- #
def make_code(name: str) -> str:
    base = re.sub(r"[^A-Z0-9]", "", name.upper())[:8] or "PARTNER"
    return f"REF-{base}-{secrets.token_hex(2).upper()}"


async def ensure_code(session: AsyncSession, rep: SalesRep) -> str:
    """Every referral partner has a code; it is made the first time it is needed."""
    if rep.referral_code:
        return rep.referral_code
    while True:
        code = make_code(rep.name)
        if (await session.execute(select(SalesRep.id).where(SalesRep.referral_code == code))).first() is None:
            rep.referral_code = code
            await session.flush()
            return code


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


def _identities(rep: SalesRep) -> tuple[set[str], set[str]]:
    """(addresses, domains) that identify a partner: its emails, plus the aliases on its card."""
    addrs: set[str] = set()
    domains: set[str] = set()
    for value in (rep.email, rep.signatory_email):
        if value and "@" in value:
            addrs.add(value.strip().lower())
    for token in re.split(r"[,;\s]+", rep.referral_aliases or ""):
        token = token.strip().lower()
        if not token:
            continue
        if "@" in token and not token.startswith("@"):
            addrs.add(token)
        else:
            domains.add(token.lstrip("@"))
    domains |= {_domain(a) for a in addrs}
    return addrs, {d for d in domains if d and d not in FREE_MAIL}


async def active_partners(session: AsyncSession) -> list[SalesRep]:
    return list((await session.execute(select(SalesRep).where(
        SalesRep.type == RepType.FINDER, SalesRep.status == RepStatus.ACTIVE))).scalars().all())


async def identify(session: AsyncSession, candidates: list[str], text: str, *, trusted: bool = True) -> tuple[SalesRep | None, str | None]:
    """The partner a message comes from, and how it was recognised: ``code``, ``address`` (a registered address or
    contact) or ``domain`` (only the company domain: the person still has to be confirmed). ``candidates`` are the sender addresses (the forwarded sender when a
    teammate forwards). Order: the partner code in the text, the exact address, then the company domain
    (only when exactly one partner owns it). An untrusted sender (failed DKIM/DMARC) is matched by code only."""
    reps = await active_partners(session)
    cands = [c.strip().lower() for c in candidates if c]
    if trusted:
        known = {r.id: r for r in reps}
        for cand in cands:
            for rep in reps:
                if cand in _identities(rep)[0]:
                    return rep, "address"
            contact = (await session.execute(select(ReferralContact).where(
                func.lower(ReferralContact.email) == cand, ReferralContact.confirmed.is_(True)))).scalars().first()
            if contact is not None and contact.partner_id in known:
                return known[contact.partner_id], "address"
    m = CODE_RE.search(text.upper())
    if m:
        for rep in reps:
            if rep.referral_code and rep.referral_code.upper() == m.group(0):
                return rep, "code"
    if not trusted:
        return None, None
    for cand in cands:
        dom = _domain(cand)
        if not dom or dom in FREE_MAIL:
            continue
        owners = [rep for rep in reps if dom in _identities(rep)[1]]
        if len(owners) == 1:
            return owners[0], "domain"
    return None, None


async def identify_partner(session: AsyncSession, candidates: list[str], text: str, *, trusted: bool = True) -> SalesRep | None:
    return (await identify(session, candidates, text, trusted=trusted))[0]


async def register_contact(session: AsyncSession, partner: SalesRep, name: str | None, email: str | None, *,
                           confirmed: bool, actor: str) -> None:
    """The person who sent an indication becomes a contact of the partner (to be confirmed when only the domain matched)."""
    email = (email or "").strip().lower()
    if not email:
        return
    row = (await session.execute(select(ReferralContact).where(
        ReferralContact.partner_id == partner.id, func.lower(ReferralContact.email) == email))).scalars().first()
    if row is None:
        session.add(ReferralContact(partner_id=partner.id, name=clean(name), email=email, confirmed=confirmed,
                                    created_by=actor, updated_by=actor))
    elif not row.name and name:
        row.name = clean(name)


# --------------------------------------------------------------------------- #
# Reading the referral
# --------------------------------------------------------------------------- #
@dataclass
class Referred:
    company: str | None = None
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    gpu_model: str | None = None
    gpu_count: int | None = None
    region: str | None = None
    country: str | None = None
    notes: str | None = None
    labeled: bool = False  # at least one "Label: value" line was found
    reg: dict[str, str] = field(default_factory=dict)  # the Schedule A answers found in the message


def parse_referral_text(subject: str, body: str, *, exclude: set[str], extra_addrs: list[str] | None = None) -> Referred:
    """Referred company and contact from labelled lines (English or Portuguese); the first outside address in the
    message (or in a forwarded header) is the contact when no email is labelled."""
    ref = Referred()
    found: dict[str, str] = {}
    answers: dict[str, str] = {}
    for line in (body or "").replace("\r", "").split("\n"):
        m = _LINE_RE.match(line)
        if not m:
            continue
        label = m.group(1).strip().lower()
        key = _LABEL_TO_FIELD.get(label)
        if key and key not in found:
            found[key] = m.group(2).strip()
        akey = reg.LABEL_TO_KEY.get(label)
        if akey and akey not in answers:
            answers[akey] = m.group(2).strip()
    ref.labeled = bool(found or answers)

    banned = {a.lower() for a in exclude}
    if found.get("email"):
        hit = next((a for a in ADDR_RE.findall(found["email"]) if a.lower() not in banned), None)
        ref.email = hit.lower() if hit else None
    if ref.email is None:
        for addr in [*ADDR_RE.findall(body or ""), *(extra_addrs or [])]:
            if addr.lower() not in banned:
                ref.email = addr.lower()
                break
    ref.company = clean(found.get("company"))
    ref.contact_name = clean(found.get("contact_name"))
    ref.phone = clean(found.get("phone"))
    model = found.get("gpu_model") or ""
    mm = GPU_MODEL_RE.search(model) or GPU_MODEL_RE.search(f"{subject}\n{body}")
    ref.gpu_model = mm.group(1).upper() if mm else clean(model)
    ref.gpu_count = parse_gpu_count(found.get("gpu_count")) if found.get("gpu_count") else None
    if ref.gpu_count is None:
        cm = GPU_COUNT_RE.search(f"{subject}\n{body}")
        ref.gpu_count = parse_gpu_count(cm.group(1)) if cm else None
    ref.region = clean(found.get("region"))
    ref.country = clean(found.get("country"))
    if ref.region and not ref.country:
        ref.region, ref.country = split_region(ref.region)
    ref.notes = clean(found.get("notes"))
    # Schedule A: what the partner labelled, completed from what was read above.
    answers.setdefault("buyer_legal_name", ref.company or "")
    answers.setdefault("gpu_model", ref.gpu_model or "")
    answers.setdefault("gpu_count", str(ref.gpu_count) if ref.gpu_count else "")
    answers.setdefault("region", ref.region or "")
    if found.get("country"):
        answers.setdefault("buyer_country", found["country"])
    ref.reg = reg.clean_registration(answers)
    return ref


def has_referral_signal(subject: str, body: str, referred: Referred) -> bool:
    """An unidentified sender only becomes a referral lead when the message looks like one."""
    return bool(CODE_RE.search(f"{subject}\n{body}".upper()) or referred.labeled or SIGNAL_RE.search(f"{subject}\n{body}"))


def should_auto_reply(from_addr: str, subject: str, internal: set[str]) -> bool:
    local = from_addr.split("@")[0]
    if _domain(from_addr) in internal or NO_REPLY_RE.search(local) or AUTOMATIC_RE.match(subject.strip()):
        return False
    return True


def reference_for(lead: Lead) -> str:
    return f"RF-{lead.id[:8].upper()}"


# --------------------------------------------------------------------------- #
# Mail out (SES, best effort)
# --------------------------------------------------------------------------- #
def send_plain(settings: Settings, to: list[str], subject: str, text: str) -> None:
    source = ses_source(settings)
    to = [t for t in to if t]
    if not source or not to:
        logger.info("referral_mail_skipped", subject=subject[:60])
        return
    try:
        kwargs: dict = {
            "Source": source, "Destination": {"ToAddresses": to},
            "Message": {"Subject": {"Data": subject.replace("\n", " ")[:200], "Charset": "UTF-8"},
                        "Body": {"Text": {"Data": text, "Charset": "UTF-8"}}},
        }
        if settings.ses_configuration_set:
            kwargs["ConfigurationSetName"] = settings.ses_configuration_set
        boto3.client("ses", region_name=settings.aws_region).send_email(**kwargs)
    except Exception as exc:  # noqa: BLE001 - mail never breaks the referral
        logger.warning("referral_mail_failed", error=str(exc))


def managers(settings: Settings) -> list[str]:
    return [e.strip() for e in settings.lead_alert_emails.split(",") if e.strip()]


def partner_reply_text(kind: str, partner_name: str | None, what: str, reference: str, when: datetime) -> tuple[str, str]:
    greeting = f"Hello {partner_name}," if partner_name else "Hello,"
    day = when.astimezone(timezone.utc).strftime("%Y-%m-%d")
    if kind == "created":
        body = (f"Thank you for your referral of {what}. We registered it on {day} under reference {reference}. "
                "A TensorBay account manager will get in touch with the contact.")
    elif kind == "pending":
        body = (f"Thank you for your referral of {what}. We received it on {day} under reference {reference}. "
                "Our team is confirming your partner details and a TensorBay account manager will get in touch with the contact.")
    else:
        body = (f"Thank you for your referral of {what}. We received it on {day} under reference {reference}. "
                "Our team will review it and come back to you if we need anything else.")
    text = (f"{greeting}\n\n{body}\n\nIf anything in this referral needs to be corrected, reply to this email and keep "
            f"the reference {reference} in the subject.\n\nTensorBay\n")
    return f"We received your referral [{reference}]", text


# --------------------------------------------------------------------------- #
# Creating the lead
# --------------------------------------------------------------------------- #
@dataclass
class MailMeta:
    message_id: str
    direction: str
    from_addr: str
    subject: str
    body_text: str | None
    sent_at: datetime


@dataclass
class Outcome:
    status: str  # created | attached | customer_exists | duplicate
    lead: Lead | None = None
    reference: str | None = None
    conflict: bool = False
    pending: bool = False
    tasks: list[tuple[Callable, tuple]] = field(default_factory=list)

    def deliver(self) -> None:
        for fn, args in self.tasks:
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001
                logger.warning("referral_task_failed", error=str(exc))


async def _existing_customer(session: AsyncSession, email: str, company: str | None) -> Customer | None:
    row = (await session.execute(select(Customer).join(Contact, Contact.customer_id == Customer.id)
                                 .where(func.lower(Contact.email) == email).limit(1))).scalars().first()
    if row is None and company:
        row = (await session.execute(select(Customer).where(
            func.lower(Customer.legal_name) == company.lower()).limit(1))).scalars().first()
    return row


async def _existing_lead(session: AsyncSession, email: str, company: str | None) -> Lead | None:
    stmt = select(Lead).where(func.lower(Lead.email) == email, Lead.status.in_(OPEN_STATUSES)).order_by(Lead.created_at.asc())
    row = (await session.execute(stmt.limit(1))).scalars().first()
    if row is None and company:
        row = (await session.execute(select(Lead).where(
            func.lower(Lead.company) == company.lower(), Lead.status.in_(OPEN_STATUSES))
            .order_by(Lead.created_at.asc()).limit(1))).scalars().first()
    return row


def _summary(referred: Referred) -> str:
    return referred.company or referred.contact_name or referred.email or "your contact"


def form_url(settings: Settings, partner: SalesRep | None) -> str:
    base = settings.app_base_url.rstrip("/")
    return f"{base}/refer/{partner.referral_code}" if partner is not None and partner.referral_code else f"{base}/refer"


def registration_reply(settings: Settings, lead: Lead, partner: SalesRep | None, event: str) -> tuple[str, str] | None:
    """The mail about the state of the Registration after new answers: what is missing, or that it is complete."""
    ref = reference_for(lead)
    name = lead.referral_person_name or (partner.name if partner else None)
    if lead.referral_reg_status == reg.INCOMPLETE or (event == "incomplete" and lead.referral_reg_status == reg.MORE_INFO):
        return reg.incomplete_reply(name, ref, reg.missing(lead.referral_registration), form_url(settings, partner))
    if event == "complete":
        return reg.complete_reply(name, ref, lead.referral_due_at)  # type: ignore[arg-type]
    return None


async def create_or_attach(
    session: AsyncSession, settings: Settings, *, partner: SalesRep | None, referred: Referred, source: str,
    registered_at: datetime, submission_id: str, actor: str, sender: str | None, reply_to: str | None,
    mail: MailMeta | None = None, partner_label: str | None = None, message: str | None = None,
    person_name: str | None = None, person_email: str | None = None, person_confirmed: bool = False,
) -> Outcome:
    """One lead for the referred contact; see the module docstring for the rules."""
    email = (referred.email or "").strip().lower()
    label = partner.name if partner else (partner_label or sender or "an unconfirmed partner")
    prior = (await session.execute(select(Lead).where(Lead.submission_id == submission_id))).scalars().first()
    if prior is not None:
        return Outcome("duplicate", lead=prior, reference=reference_for(prior))

    out = Outcome("created")
    when = registered_at
    if partner is not None and (person_email or sender):
        await register_contact(session, partner, person_name, person_email or sender, confirmed=person_confirmed, actor=actor)

    def reply(kind: str, ref: str) -> None:
        if reply_to:
            subject, text = partner_reply_text(kind, partner.name if partner else None, _summary(referred), ref, when)
            out.tasks.append((send_plain, (settings, [reply_to], subject, text)))

    def reply_registration(lead: Lead, event: str, fallback: str) -> None:
        """One mail to the partner: the state of the Registration when it needs attention, else the plain thanks."""
        msg = registration_reply(settings, lead, partner, event) if reply_to else None
        if msg is not None:
            out.tasks.append((send_plain, (settings, [reply_to], msg[0], msg[1])))
        else:
            reply(fallback, out.reference or "")

    def tell_managers(subject: str, text: str) -> None:
        out.tasks.append((send_plain, (settings, managers(settings), subject, text)))

    # 1. The company or contact is already a customer: nothing new to create, the managers decide.
    customer = await _existing_customer(session, email, referred.company)
    if customer is not None:
        ref = "RF-" + hashlib.sha1(submission_id.encode()).hexdigest()[:8].upper()
        dup = (await session.execute(select(Activity.id).where(
            Activity.customer_id == customer.id, Activity.external_id == submission_id))).first()
        if dup is None:
            session.add(Activity(
                customer_id=customer.id, type=ActivityType.NOTE, subject=f"Referral received from {label}",
                notes=f"{label} referred this customer ({email}) on {when:%Y-%m-%d}. Reference {ref}.\n\n{message or ''}".strip(),
                occurred_at=when, source="referral", external_id=submission_id, created_by=actor, updated_by=actor))
        out.status, out.reference, out.conflict = "customer_exists", ref, True
        tell_managers(f"[Referral] {label} referred an existing customer: {customer.legal_name}",
                      f"{label} sent a referral for {customer.legal_name} ({email}). The customer already exists in the CRM, "
                      f"so no lead was created. A note was added to its timeline. Reference {ref}.")
        reply("review", ref)
        return out

    # 2. An open lead already exists: the email joins it and the first registration keeps the attribution.
    lead = await _existing_lead(session, email, referred.company)
    if lead is not None:
        out.status, out.lead, out.reference = "attached", lead, reference_for(lead)
        if mail is not None:
            await lead_emails.add_email(session, lead, message_id=mail.message_id, direction=mail.direction,
                                        from_addr=mail.from_addr, subject=mail.subject, body_text=mail.body_text,
                                        sent_at=mail.sent_at, actor=actor)
        else:
            lead.notes = ((lead.notes + "\n\n") if lead.notes else "") + f"[{when:%Y-%m-%d}] Referral from {label}: {message or '-'}"
        if partner is not None and lead.referral_id is None:
            lead.referral_id, lead.referral_registered_at, lead.referral_pending = partner.id, when, False
            lead.referral_person_name, lead.referral_person_email = clean(person_name), person_email or sender
        elif partner is not None and lead.referral_id != partner.id:
            out.conflict = True
        event = "unchanged"
        if lead.referral_id == (partner.id if partner else None):
            event = reg.apply_answers(lead, referred.reg, when)
        if out.conflict or partner is None:
            tell_managers(f"[Referral] Confirm the partner for lead {lead.name}",
                          f"{label} referred {lead.name} ({lead.email}), who is already an open lead"
                          + (" and is credited to another partner" if out.conflict else "")
                          + f". The first registration keeps the credit. Review it on the Leads page. Reference {out.reference}.")
        lead.updated_by = actor
        await session.flush()
        reply_registration(lead, event, "created" if partner is not None else "pending")
        return out

    # 3. A new lead, handed to the next account manager in turn.
    name = referred.contact_name or referred.company or email.split("@")[0].replace(".", " ").replace("_", " ").title()
    assignee = await lead_service.pick_assignee(session, referred.region, referred.country, ignore_region=True)
    lead = Lead(
        submission_id=submission_id, source=source, name=name[:255], email=email, company=referred.company,
        sku_of_interest=referred.gpu_model, gpu_count=referred.gpu_count, region=referred.region, country=referred.country,
        message=((f"Referred by {label}. " + (message or referred.notes or "")).strip())[:5000],
        submitted_at=when, status=LeadStatus.NEW, assigned_rep_id=assignee.id if assignee else None,
        needs_review=referred.company is None, referral_id=partner.id if partner else None,
        referral_registered_at=when, referral_pending=partner is None,
        referral_person_name=clean(person_name), referral_person_email=(person_email or sender),
        raw_payload={"referral_sender": sender, "phone": referred.phone, "partner_label": partner_label},
        created_by=actor, updated_by=actor)
    session.add(lead)
    await session.flush()
    event = reg.apply_answers(lead, referred.reg, when)
    if mail is not None:
        await lead_emails.add_email(session, lead, message_id=mail.message_id, direction=mail.direction,
                                    from_addr=mail.from_addr, subject=mail.subject, body_text=mail.body_text,
                                    sent_at=mail.sent_at, actor=actor)
    await record_audit(session, action="create", entity_type="Lead", entity_id=lead.id, actor=actor,
                       new_value={"source": source, "referral_id": lead.referral_id, "assigned_rep_id": lead.assigned_rep_id},
                       source="referral")
    out.lead, out.reference, out.pending = lead, reference_for(lead), partner is None

    notice = lead_service.LeadNotice(
        lead_id=lead.id, name=lead.name, email=lead.email, company=lead.company, sku_of_interest=lead.sku_of_interest,
        gpu_count=lead.gpu_count, pricing_model_or_term=None, region=lead.region, country=lead.country,
        message=lead.message, assignee_name=assignee.name if assignee else None, is_repeat=False,
        needs_review=lead.needs_review, heading="New referral lead")
    out.tasks.append((lead_service.send_new_lead_email, (settings, notice,
                      lead_service.lead_recipients(settings, assignee.email if assignee else None))))
    if partner is None:
        tell_managers(f"[Referral] Partner to confirm for lead {lead.name}",
                      f"A referral from {label} could not be matched to a registered partner. The lead was created and "
                      f"assigned to {assignee.name if assignee else 'nobody'}; pick the partner on the Leads page "
                      f"(filter: Referral to confirm). Reference {out.reference}.")
    reply_registration(lead, event, "created" if partner is not None else "pending")
    return out


# --------------------------------------------------------------------------- #
# The referral mailbox
# --------------------------------------------------------------------------- #
async def process_referral_email(session: AsyncSession, settings: Settings, email, mailbox, internal: set[str]) -> int | None:
    """Handle one email read from the referral mailbox. Returns the number of emails logged, or ``None`` when
    the message is not a referral (the usual customer/lead/queue handling then applies)."""
    from neocloud.domains.emailsync.parsing import is_internal

    text = f"{email.subject}\n{email.body_text}"
    internal_sender = is_internal(email.from_addr, internal)
    actor = f"referral-mail:{mailbox.address}"
    from_name = getattr(email, "from_name", "") or ""

    # A reply to our mail carries the reference: it goes to that lead, and any answers in it complete the Registration.
    m = LEAD_REF_RE.search(text.upper())
    if m:
        lead = (await session.execute(select(Lead).where(Lead.id.like(m.group(1).lower() + "%")))).scalars().first()
        if lead is not None:
            added = await lead_emails.add_email(
                session, lead, message_id=email.message_id, direction="OUT" if internal_sender else "IN",
                from_addr=email.from_addr, subject=email.subject, body_text=email.body_text or None,
                sent_at=email.sent_at, actor=actor)
            if added and not internal_sender and lead.referral_reg_status is not None:
                answers = parse_referral_text(email.subject, email.body_text, exclude={email.from_addr.lower()}).reg
                # Only what the partner labelled in this reply: the buyer's own name/region are already on file.
                labelled = {k: v for k, v in answers.items() if k in reg.LABEL_TO_KEY.values()}
                if labelled:
                    event = reg.apply_answers(lead, labelled, email.sent_at)
                    partner = await session.get(SalesRep, lead.referral_id) if lead.referral_id else None
                    msg = registration_reply(settings, lead, partner, event) if email.auth_pass and should_auto_reply(
                        email.from_addr, email.subject, internal) else None
                    if msg is not None:
                        await asyncio.to_thread(send_plain, settings, [email.from_addr], msg[0], msg[1])
            return int(added)

    candidates = [a for a in email.forwarded_addrs if not is_internal(a, internal)] if internal_sender else [email.from_addr]
    partner, how = await identify(session, candidates, text, trusted=email.auth_pass)
    exclude = {mailbox.address.lower(), email.from_addr.lower(), *(a.lower() for a in email.participants if is_internal(a, internal))}
    if partner is not None:
        exclude |= _identities(partner)[0]
    referred = parse_referral_text(email.subject, email.body_text, exclude=exclude, extra_addrs=email.forwarded_addrs)
    if partner is None and (internal_sender or not has_referral_signal(email.subject, email.body_text, referred)):
        return None
    if referred.email is None:
        return None

    reply_to = email.from_addr if (not internal_sender and email.auth_pass and should_auto_reply(email.from_addr, email.subject, internal)) else None
    out = await create_or_attach(
        session, settings, partner=partner, referred=referred, source=SOURCE_EMAIL, registered_at=email.sent_at,
        submission_id=f"ref-email:{email.message_id}", actor=actor, sender=email.from_addr, reply_to=reply_to,
        mail=MailMeta(email.message_id, "OUT" if internal_sender else "IN", email.from_addr, email.subject,
                      email.body_text or None, email.sent_at),
        message=(email.body_text or "")[:3000],
        person_name=None if internal_sender else (from_name or None), person_email=None if internal_sender else email.from_addr,
        person_confirmed=how in ("address",))
    await asyncio.to_thread(out.deliver)
    return int(out.status in ("created", "attached"))
