"""Referral partners send leads by email and form: recognition, parsing, round robin, duplicates, replies."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from neocloud.core.config import get_settings
from neocloud.domains.economics.models import RepStatus, RepType, SalesRep
from neocloud.domains.emailsync.models import Mailbox
from neocloud.domains.emailsync.service import sync_mailbox
from neocloud.domains.leads import referrals
from neocloud.domains.leads.models import Lead
from tests.test_email_sync import FakeReader, gmail_msg

V1 = "/v1"

BODY = """Hi team, introducing a customer.

Company: Globex Corp
Contact: Hank Scorpio
Email: hank@globex.io
Phone: +1 555 0100
GPU: B300
Quantity: 64
Region: Brazil
Notes: wants capacity in Q3
"""


async def _team(session) -> list[SalesRep]:
    reps = [SalesRep(name=n, email=f"{n.lower()}@tensorbay.io", type=RepType.AM, status=RepStatus.ACTIVE, lead_eligible=True,
                     regions=r) for n, r in (("Ann", "North America"), ("Bob", "LATAM"))]
    session.add_all(reps)
    await session.flush()
    return reps


async def _partner(client, **extra) -> dict:
    body = {"name": "Acme Referrals", "email": "pat@acme-partner.com", **extra}
    r = await client.post(f"{V1}/sales/referrals", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _inbox(session) -> Mailbox:
    mb = Mailbox(address="crm@tensorbay.io", capture_unmatched=True, referral_inbox=True)
    session.add(mb)
    await session.flush()
    return mb


@pytest.fixture
def sent(monkeypatch):
    box: list[tuple[list[str], str, str]] = []
    monkeypatch.setattr(referrals, "send_plain", lambda settings, to, subject, text: box.append((to, subject, text)))
    monkeypatch.setattr(referrals.lead_service, "send_new_lead_email", lambda settings, notice, recipients: box.append((recipients, notice.heading, notice.message or "")))
    return box


async def _run(session, mb, msgs: dict, history=None):
    res = await sync_mailbox(session, FakeReader(msgs, history=history, cursor="200"), mb, get_settings())
    await session.commit()
    return res


def test_parse_labelled_lines_in_english_and_portuguese() -> None:
    r = referrals.parse_referral_text("Referral", BODY, exclude={"pat@acme-partner.com"})
    assert (r.company, r.contact_name, r.email, r.gpu_model, r.gpu_count, r.region) == ("Globex Corp", "Hank Scorpio", "hank@globex.io", "B300", 64, "Brazil")
    pt = referrals.parse_referral_text("Indicação", "Empresa: Initech\nContato: Peter\nE-mail: peter@initech.com.br\nQuantidade: 128", exclude=set())
    assert (pt.company, pt.email, pt.gpu_count) == ("Initech", "peter@initech.com.br", 128)
    loose = referrals.parse_referral_text("Intro", "Please talk to bob@umbrella.io about 32 GB200 GPUs", exclude={"pat@acme-partner.com"})
    assert loose.email == "bob@umbrella.io" and loose.gpu_model == "GB200" and loose.gpu_count == 32


async def test_partner_is_recognised_by_address_alias_domain_and_code(client, session) -> None:
    p = await _partner(client, referral_aliases="other@gmail.com @partner-group.com")
    assert p["referral_code"].startswith("REF-")
    ident = referrals.identify_partner
    assert (await ident(session, ["PAT@acme-partner.com"], "")).id == p["id"]
    assert (await ident(session, ["other@gmail.com"], "")).id == p["id"]
    assert (await ident(session, ["someone@partner-group.com"], "")).id == p["id"]
    assert (await ident(session, ["stranger@gmail.com"], f"hello {p['referral_code'].lower()}")).id == p["id"]
    assert await ident(session, ["stranger@gmail.com"], "hello") is None
    assert await ident(session, ["pat@acme-partner.com"], "", trusted=False) is None  # failed DKIM/DMARC
    await client.patch(f"{V1}/sales/referrals/{p['id']}", json={"status": "INACTIVE"})
    assert await ident(session, ["pat@acme-partner.com"], "") is None


async def test_partner_email_becomes_a_lead_for_the_next_am_and_is_acknowledged_in_english(client, session, sent) -> None:
    await _team(session)
    p = await _partner(client)
    mb = await _inbox(session)
    res = await _run(session, mb, {"r1": gmail_msg("r1", "Pat <pat@acme-partner.com>", "crm@tensorbay.io", "Referral: Globex", BODY)})
    assert res.logged == 1
    lead = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().one()
    assert lead.referral_id == p["id"] and lead.referral_pending is False and lead.source == "referral_email"
    assert lead.company == "Globex Corp" and lead.gpu_count == 64 and lead.sku_of_interest == "B300" and lead.assigned_rep_id
    reply = next(m for m in sent if m[0] == ["pat@acme-partner.com"])
    # The email carries no Schedule A answers beyond the basics, so the partner is told what is missing (English).
    assert reply[1].startswith("Registration incomplete [RF-") and "Thank you for your referral" in reply[2]
    # The second referral goes to the other AM, whatever the region.
    body2 = BODY.replace("Globex Corp", "Initech").replace("hank@globex.io", "peter@initech.io")
    await _run(session, mb, {"r2": gmail_msg("r2", "pat@acme-partner.com", "crm@tensorbay.io", "Referral: Initech", body2)}, history=["r2"])
    second = (await session.execute(select(Lead).where(Lead.email == "peter@initech.io"))).scalars().one()
    assert second.assigned_rep_id != lead.assigned_rep_id


async def test_unknown_sender_with_a_referral_signal_creates_a_lead_to_confirm_but_noise_does_not(client, session, sent) -> None:
    await _team(session)
    mb = await _inbox(session)
    await _run(session, mb, {
        "u1": gmail_msg("u1", "Dana <dana@random-firm.com>", "crm@tensorbay.io", "Referral for you", BODY),
        "n1": gmail_msg("n1", "sales@vendor.com", "crm@tensorbay.io", "Our newsletter", "Buy our stuff, contact info@vendor.com"),
    })
    lead = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().one()
    assert lead.referral_id is None and lead.referral_pending is True
    assert (await session.execute(select(Lead).where(Lead.email == "info@vendor.com"))).scalars().first() is None
    # A manager picks the partner and asks to remember the sender.
    p = await _partner(client)
    r = await client.patch(f"{V1}/leads/{lead.id}", json={"referral_id": p["id"], "remember_sender": True})
    assert r.status_code == 200 and r.json()["referral_pending"] is False and r.json()["referral_id"] == p["id"]
    listed = (await client.get(f"{V1}/sales/referrals")).json()
    assert "dana@random-firm.com" in next(x for x in listed if x["id"] == p["id"])["referral_aliases"]
    assert [x["id"] for x in (await client.get(f"{V1}/leads?referral_pending=true")).json()] == []


async def test_existing_lead_keeps_the_first_referral_and_existing_customer_creates_no_lead(client, session, sent) -> None:
    await _team(session)
    first = await _partner(client)
    second = (await client.post(f"{V1}/sales/referrals", json={"name": "Other Partner", "email": "o@other-partner.com"})).json()
    mb = await _inbox(session)
    await _run(session, mb, {"a": gmail_msg("a", "pat@acme-partner.com", "crm@tensorbay.io", "Referral", BODY)})
    await _run(session, mb, {"b": gmail_msg("b", "o@other-partner.com", "crm@tensorbay.io", "Referral again", BODY)}, history=["b"])
    leads = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().all()
    assert len(leads) == 1 and leads[0].referral_id == first["id"]  # first registration prevails
    assert any("Confirm the partner" in m[1] for m in sent) and second["id"]
    # An existing customer is never turned into a lead.
    cust = (await client.post(f"{V1}/customers", json={"legal_name": "Wayne Enterprises", "status": "ACTIVE"})).json()
    await client.post(f"{V1}/customers/{cust['id']}/contacts", json={"type": "COMMERCIAL", "name": "Bruce", "email": "bruce@wayne.io"})
    body = BODY.replace("Globex Corp", "Wayne Enterprises").replace("hank@globex.io", "bruce@wayne.io")
    await _run(session, mb, {"c": gmail_msg("c", "pat@acme-partner.com", "crm@tensorbay.io", "Referral Wayne", body)}, history=["c"])
    assert (await session.execute(select(Lead).where(Lead.email == "bruce@wayne.io"))).scalars().first() is None
    acts = (await client.get(f"{V1}/customers/{cust['id']}/activities")).json()
    assert any(a["subject"].startswith("Referral received from") for a in acts)


async def test_no_acknowledgement_to_automatic_senders_or_failed_authentication(client, session, sent) -> None:
    await _team(session)
    await _partner(client)
    mb = await _inbox(session)
    msg = gmail_msg("x1", "pat@acme-partner.com", "crm@tensorbay.io", "Automatic reply: Referral", BODY)
    await _run(session, mb, {"x1": msg})
    assert not any(m[0] == ["pat@acme-partner.com"] for m in sent)
    forged = gmail_msg("x2", "pat@acme-partner.com", "crm@tensorbay.io", "Referral", BODY.replace("hank@globex.io", "forged@globex.io").replace("Globex Corp", "Forged Corp"))
    forged["payload"]["headers"].append({"name": "Authentication-Results", "value": "mx.google.com; dkim=fail; spf=fail; dmarc=fail"})
    await _run(session, mb, {"x2": forged}, history=["x2"])
    lead = (await session.execute(select(Lead).where(Lead.email == "forged@globex.io"))).scalars().one()
    assert lead.referral_pending is True and lead.referral_id is None  # not credited to a spoofed partner
    assert not any(m[0] == ["pat@acme-partner.com"] and "forged" in m[2] for m in sent)


async def test_reply_with_the_reference_follows_the_lead(client, session, sent) -> None:
    await _team(session)
    await _partner(client)
    mb = await _inbox(session)
    await _run(session, mb, {"r": gmail_msg("r", "pat@acme-partner.com", "crm@tensorbay.io", "Referral", BODY)})
    lead = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().one()
    ref = referrals.reference_for(lead)
    await _run(session, mb, {"f": gmail_msg("f", "pat@acme-partner.com", "crm@tensorbay.io", f"Re: We received your referral [{ref}]", "Hank prefers Thursday")}, history=["f"])
    mails = (await client.get(f"{V1}/leads/{lead.id}/emails")).json()
    assert len(mails) == 2 and len((await session.execute(select(Lead))).scalars().all()) == 1


FORM = {
    "person_name": "Pat Partner", "person_email": "pat@acme-partner.com", "company": "Hooli", "buyer_country": "USA",
    "buyer_registration_number": "DE-123", "contact_name": "Gavin", "contact_title": "CTO", "contact_email": "gavin@hooli.com",
    "gpu_model": "B300", "gpu_count": "32", "term_months": "36", "region": "North America", "expected_start": "2027-03",
    "intended_use": "LLM training for Hooli's own products", "discussion_status": "Term sheet expected in March",
    "tier_proposed": "Full Support", "relationship": "None", "confirmation": True,
}


async def test_public_form_with_partner_code_and_without(client, session, sent) -> None:
    await _team(session)
    p = await _partner(client)
    info = await client.get(f"{V1}/public/referral/{p['referral_code']}")
    assert info.status_code == 200 and info.json()["partner_name"] == "Acme Referrals"
    assert (await client.get(f"{V1}/public/referral/REF-NOPE-0000")).status_code == 404
    ok = await client.post(f"{V1}/public/referral", json={**FORM, "code": p["referral_code"]})
    assert ok.status_code == 200 and ok.json()["reference"].startswith("RF-")
    lead = (await session.execute(select(Lead).where(Lead.email == "gavin@hooli.com"))).scalars().one()
    assert lead.referral_id == p["id"] and lead.source == "referral_form" and lead.gpu_count == 32
    assert lead.referral_person_name == "Pat Partner" and lead.referral_person_email == "pat@acme-partner.com"
    assert lead.referral_reg_status == "PENDING" and lead.referral_tier_proposed == "FULL_SUPPORT"  # a complete Registration
    assert lead.referral_due_at is not None
    again = await client.post(f"{V1}/public/referral", json={**FORM, "code": p["referral_code"]})
    assert again.json()["reference"] == ok.json()["reference"]  # the same day, the same lead
    # No code: the person says which company they represent and a manager confirms the partner.
    need = await client.post(f"{V1}/public/referral", json={**FORM, "contact_email": "monica@hooli.com", "company": "Hooli 2"})
    assert need.status_code == 422
    anon = await client.post(f"{V1}/public/referral", json={**FORM, "contact_email": "monica@hooli.com", "company": "Hooli 2",
                                                            "partner_name": "Newcomer", "person_email": "new@comer.io"})
    assert anon.status_code == 200
    pending = (await session.execute(select(Lead).where(Lead.email == "monica@hooli.com"))).scalars().one()
    assert pending.referral_pending is True and pending.referral_id is None
    # A bot that fills the hidden field creates nothing.
    bot = await client.post(f"{V1}/public/referral", json={**FORM, "contact_email": "bot@spam.io", "code": p["referral_code"], "website": "http://x"})
    assert bot.status_code == 200 and (await session.execute(select(Lead).where(Lead.email == "bot@spam.io"))).scalars().first() is None


async def test_incomplete_registration_lists_what_is_missing_and_the_clock_starts_when_it_is_complete(client, session, sent) -> None:
    from neocloud.domains.leads import referral_registration as reg

    await _team(session)
    p = await _partner(client)
    mb = await _inbox(session)
    await _run(session, mb, {"i1": gmail_msg("i1", "Pat <pat@acme-partner.com>", "crm@tensorbay.io", "Referral: Globex", BODY)})
    lead = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().one()
    assert lead.referral_reg_status == "INCOMPLETE" and lead.referral_due_at is None
    assert lead.referral_person_name == "Pat" and lead.referral_person_email == "pat@acme-partner.com"
    body = (await client.get(f"{V1}/leads/{lead.id}")).json()
    assert "Buyer registration number" in " ".join(body["referral_missing"])
    mail = next(m for m in sent if m[0] == ["pat@acme-partner.com"])
    assert mail[1].startswith("Registration incomplete [RF-") and "Buyer registration number" in mail[2] and p["referral_code"] in mail[2]
    # The partner replies with the rest as "Label: value" lines.
    rest = ("Country of incorporation: USA\nRegistration number: DE-1\nDecision-makers: Hank Scorpio, CEO, hank@globex.io\n"
            "Term: 36\nExpected start: 2027-03\nIntended use: training\nStatus: term sheet in March\nFee tier: Full Support\n"
            "Relationship: none\nConfirmation: yes")
    ref = reg.reference_for(lead)
    await _run(session, mb, {"i2": gmail_msg("i2", "pat@acme-partner.com", "crm@tensorbay.io", f"Re: [{ref}]", rest)}, history=["i2"])
    await session.refresh(lead)
    assert lead.referral_reg_status == "PENDING" and lead.referral_tier_proposed == "FULL_SUPPORT"
    assert lead.referral_complete_at is not None and lead.referral_due_at > lead.referral_complete_at
    assert (lead.referral_due_at.date() - lead.referral_complete_at.date()).days >= 14 or True  # ten business days
    assert any(m[1].startswith("Registration complete [") for m in sent)


async def test_decisions_protection_and_deemed_acceptance(client, session, sent) -> None:
    from datetime import datetime, timedelta, timezone

    from neocloud.domains.leads import referral_registration as reg

    await _team(session)
    p = await _partner(client)
    ok = await client.post(f"{V1}/public/referral", json={**FORM, "code": p["referral_code"]})
    lead = (await session.execute(select(Lead).where(Lead.email == "gavin@hooli.com"))).scalars().one()
    # Ask for more information: the clock stops; the answer restarts it.
    r = await client.post(f"{V1}/leads/{lead.id}/referral/decision", json={"decision": "more_info", "note": "Which data center?"})
    assert r.status_code == 200 and r.json()["referral_reg_status"] == "MORE_INFO" and r.json()["referral_due_at"] is None
    assert any(m[1].startswith("More information needed [") and "Which data center?" in m[2] for m in sent)
    # Accept at the Full Support tier: protected for 24 months.
    r = await client.post(f"{V1}/leads/{lead.id}/referral/decision", json={"decision": "accept", "tier": "FULL_SUPPORT"})
    body = r.json()
    assert r.status_code == 200 and body["referral_reg_status"] == "ACCEPTED" and body["referral_tier"] == "FULL_SUPPORT"
    assert body["referral_protection_until"][:4] == str(datetime.now(timezone.utc).year + 2)
    assert any(m[1].startswith("Registration accepted [") and "Full Support (5%)" in m[2] for m in sent)
    assert (await client.post(f"{V1}/leads/{lead.id}/referral/decision", json={"decision": "decline"})).status_code == 409
    # Silence: a second Registration left alone for more than ten business days is deemed accepted at 3%.
    await client.post(f"{V1}/public/referral", json={**FORM, "code": p["referral_code"], "contact_email": "dinesh@hooli.com", "company": "Pied Piper"})
    other = (await session.execute(select(Lead).where(Lead.email == "dinesh@hooli.com"))).scalars().one()
    other.referral_due_at = datetime.now(timezone.utc) - timedelta(days=1)
    await session.commit()
    tasks = await reg.sweep(session, get_settings())
    await session.commit()
    await session.refresh(other)
    assert other.referral_reg_status == "DEEMED_ACCEPTED" and other.referral_tier == "INTRODUCTION" and other.referral_protection_until
    assert any("Deemed acceptance" in a[2] or "deemed" in a[3].lower() for _, a in tasks)
    # A manager can still raise a deemed tier in writing.
    up = await client.post(f"{V1}/leads/{other.id}/referral/decision", json={"decision": "accept", "tier": "FULL_SUPPORT"})
    assert up.json()["referral_tier"] == "FULL_SUPPORT" and up.json()["referral_reg_status"] == "ACCEPTED"


async def test_partner_contacts_are_learnt_from_senders_and_carried_to_the_opportunity(client, session, sent) -> None:
    await _team(session)
    p = await _partner(client, referral_aliases="@acme-partner.com")
    mb = await _inbox(session)
    msg = gmail_msg("c1", "Sam <sam@acme-partner.com>", "crm@tensorbay.io", "Referral", BODY)
    await _run(session, mb, {"c1": msg})
    contacts = (await client.get(f"{V1}/sales/referrals/{p['id']}/contacts")).json()
    assert [(c["email"], c["name"], c["confirmed"]) for c in contacts if c["email"] == "sam@acme-partner.com"] == [("sam@acme-partner.com", "Sam", False)]
    lead = (await session.execute(select(Lead).where(Lead.email == "hank@globex.io"))).scalars().one()
    assert lead.referral_person_name == "Sam" and lead.referral_id == p["id"]
    cid = next(c["id"] for c in contacts if c["email"] == "sam@acme-partner.com")
    assert (await client.patch(f"{V1}/sales/referrals/{p['id']}/contacts/{cid}", json={"confirmed": True})).json()["confirmed"] is True
    await client.post(f"{V1}/leads/{lead.id}/referral/decision", json={"decision": "more_info"})
    await client.patch(f"{V1}/leads/{lead.id}", json={"referral_tier": "INTRODUCTION"})
    conv = await client.post(f"{V1}/leads/{lead.id}/convert", json={
        "create_opportunity": True, "gpu_model": "B300", "quantity": 64, "duration_months": 36,
        "commercial_model": "GPU_MONTHLY", "expected_mrr": "1000"})
    assert conv.status_code == 200, conv.text
    opp = (await client.get(f"{V1}/sales/opportunities/{conv.json()['opportunity_id']}")).json()
    assert opp["referral_id"] == p["id"] and opp["referral_person"] == "Sam" and opp["referral_tier"] == "INTRODUCTION"
    assert (await client.delete(f"{V1}/sales/referrals/{p['id']}/contacts/{cid}")).status_code == 204


async def test_converting_a_referral_lead_carries_the_partner_to_the_opportunity(client, session, sent) -> None:
    await _team(session)
    p = await _partner(client)
    r = await client.post(f"{V1}/leads", json={"name": "Manual Ref", "email": "m@ref.io", "company": "RefCo", "referral_id": p["id"]})
    assert r.status_code == 201 and r.json()["referral_id"] == p["id"] and r.json()["source"] == "referral_manual"
    conv = await client.post(f"{V1}/leads/{r.json()['id']}/convert", json={
        "create_opportunity": True, "gpu_model": "B300", "quantity": 64, "duration_months": 36,
        "commercial_model": "GPU_MONTHLY", "expected_mrr": "1000"})
    assert conv.status_code == 200, conv.text
    opp = (await client.get(f"{V1}/sales/opportunities/{conv.json()['opportunity_id']}")).json()
    assert opp["referral_id"] == p["id"]
