"""Document fields filled from the new CRM data: price, MSA date, business days, installments, facility, bank, referral."""
import io
from datetime import date
from decimal import Decimal

import docx
from httpx import AsyncClient

from neocloud.domains.customers.models import Customer
from neocloud.domains.documents import businessdays, deal, forms, kb
from neocloud.domains.sales.models import Opportunity

V1 = "/v1"


def _opp(**over) -> Opportunity:
    base = dict(customer_id="c", short_name="Acme", gpu_model="HGX B300", quantity=512, duration_months=36,
                commercial_model="GPU_MONTHLY", expected_mrr=Decimal("2541568.00"), sales_stage="SIGNED", escrow_required=True,
                upfront_pct=Decimal("30"), payment_structure="A", price_per_gpu_hour=Decimal("6.8000"), msa_date=date(2027, 6, 30),
                payment_status="PARTIAL", paid_amount=Decimal("1000000"))
    base.update(over)
    return Opportunity(**base)


def _ctx(**over) -> dict:
    return deal.build_context(_opp(**over), Customer(legal_name="Acme Inc", country="US"), [], None)


def test_business_days_skip_weekends_and_us_federal_holidays():
    assert date(2027, 7, 5) in businessdays.us_federal_holidays(2027)     # July 4 is a Sunday: taken on Monday
    assert date(2027, 6, 18) in businessdays.us_federal_holidays(2027)    # June 19 is a Saturday: taken on Friday
    assert date(2027, 12, 31) in businessdays.us_federal_holidays(2027)   # Jan 1, 2028 is a Saturday: taken on Friday
    assert businessdays.add_business_days(date(2027, 6, 30), 5) == date(2027, 7, 8)   # Jul 1, 2, (5 off), 6, 7, 8
    assert businessdays.add_business_days(date(2027, 11, 22), 3) == date(2027, 11, 26)  # Nov 25 is Thanksgiving
    assert businessdays.add_business_days(date(2027, 11, 23), 3) == date(2027, 11, 29)  # then the weekend


def test_context_uses_the_price_the_msa_date_and_the_payments():
    o = _ctx()["opportunity"]
    assert o["implied_rate_usd_per_gpu_hour"] == "6.80" and o["price_per_gpu_hour_usd"] == "6.80"
    assert o["order_effective_date"] == "2027-06-30" and o["receipt_due_5_business_days"] == "2027-07-08"
    assert o["cutoff_30_business_days"] == businessdays.add_business_days(date(2027, 6, 30), 30).isoformat()
    assert o["payment"] == {"status": "PARTIAL", "paid_usd": "1,000,000.00", "outstanding_usd": "90,496,448.00", "paid_date": None}
    assert o["installments"] == {"count": 36, "amount_usd": "1,779,097.60", "unit": "month"}
    assert _ctx(payment_structure="B")["opportunity"]["installments"] == {"count": 12, "amount_usd": "5,337,292.80", "unit": "quarter"}
    assert _ctx(payment_structure="D")["opportunity"]["installments"] is None
    unpaid = _ctx(payment_status="UNPAID", paid_amount=None)["opportunity"]["payment"]
    assert unpaid["paid_usd"] == "0.00" and unpaid["outstanding_usd"] == "91,496,448.00"
    no_msa = _ctx(msa_date=None)["opportunity"]
    assert no_msa["order_effective_date"] is None and no_msa["cutoff_30_business_days"] is None


def _order_form() -> bytes:
    d = docx.Document()
    d.add_paragraph("Order Form No. ______ under the Master Services Agreement dated ____ / ____ / ______ between TensorBay Technology, LLC and Customer.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Item", "Specification"
    for k, v in (
        ("Facility", "One of TensorBay's available sites. Region (if agreed): __________"),
        ("Mandatory upfront route", "Order Effective Date: ______. Cutoff (30th Business Day): ______. Required route: ☐ Direct wire ☐ Escrow (after cutoff). Escrow amount: US$ ______ (= advance); agent: ______."),
        ("Remaining payment schedule", "Committed Value less Upfront Payment = US$ ______. ______ installments of US$ ______ per ☐ month ☐ quarter per tranche."),
        ("Payment instructions", "Direct upfront: operating account. Bank: ______ · Account: ______ · SWIFT: ______. Escrow: D-1. Ref.: Order Form No. ______."),
    ):
        r = t.add_row().cells
        r[0].text, r[1].text = k, v
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _all_text(data: bytes) -> str:
    d = docx.Document(io.BytesIO(data))
    out = [p.text for p in d.paragraphs]
    for t in d.tables:
        out += [c.text for r in t.rows for c in r.cells]
    return "\n".join(out)


def test_order_form_gets_dates_installments_bank_and_facility_but_not_the_escrow_account():
    ctx = _ctx()
    ctx["facility"] = {"name": "Ascenty SP1", "address": "Rua X, 100, Sao Paulo, SP, 01000-000, Brazil", "site": "Brazil", "available_from": None}
    text = _all_text(forms.fill_order_form(_order_form(), ctx, None, None))
    assert "Master Services Agreement dated 06/30/2027" in text
    assert "Order Effective Date: 06/30/2027" in text and "Cutoff (30th Business Day): " in text and "[draft]" in text
    assert "36 installments of US$ 1,779,097.60 [draft] per ☒ month ☐ quarter" in text
    assert "Bank: JPMorgan Chase Bank (Checking), routing number 021000021 · Account: 2909569025 · SWIFT: CHASUS33" in text
    assert "site: Ascenty SP1, Rua X, 100, Sao Paulo, SP, 01000-000, Brazil" in text
    assert "agent: ______" in text  # the escrow agent stays blank


def test_without_an_msa_date_the_dates_stay_blank():
    text = _all_text(forms.fill_order_form(_order_form(), _ctx(msa_date=None), None, None))
    assert "dated ____ / ____ / ______" in text and "Order Effective Date: ______" in text


def test_referral_agreement_is_filled_from_the_partner_card():
    d = docx.Document()
    d.add_paragraph("[PARTNER LEGAL NAME]")
    d.add_paragraph("Date: ____ / ____ / ______")
    d.add_paragraph("Reference: TB-PARTNER-______-______")
    d.add_paragraph('by TensorBay and [Partner legal name], a [company form] organized under the laws of [jurisdiction], registration number [●], '
                    'with its registered office at [address], represented by [name], [title] ("Partner").')
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "For and on behalf of\nTENSORBAY TECHNOLOGY, LLC\nName: Bruno"   # the real form breaks the line after "of"
    t.rows[0].cells[1].text = "For and on behalf of\n[PARTNER LEGAL NAME]\nSignature:  ______\nName:  ________\nTitle:  ________\nEmail:  ________"
    buf = io.BytesIO()
    d.save(buf)
    partner = {"legal_name": "Finder Ltda", "company_form": "limited company", "jurisdiction": "Brazil", "registration_number": "12.345",
               "registered_address": "Rua A, 1", "signatory_name": "Joana", "signatory_title": "Director", "signatory_email": "j@finder.io"}
    text = _all_text(forms.fill_referral(buf.getvalue(), partner, "2026-12-23", "FINDERLT"))
    assert "FINDER LTDA" in text and "Date: 12/23/2026" in text and "TB-PARTNER-FINDERLT-202612" in text
    assert "Finder Ltda, a limited company organized under the laws of Brazil, registration number 12.345" in text
    assert "represented by Joana, Director" in text and "Name: Joana" in text and "Email: j@finder.io" in text


async def test_referral_card_and_agreement_download(client: AsyncClient, monkeypatch):
    r = await client.post(f"{V1}/sales/referrals", json={"name": "Finder One", "legal_name": "Finder One Ltda", "company_form": "limited company",
                                                          "jurisdiction": "Brazil", "signatory_name": "Joana", "signatory_title": "Director"})
    assert r.status_code == 201 and r.json()["legal_name"] == "Finder One Ltda"
    rid = r.json()["id"]
    assert (await client.patch(f"{V1}/sales/referrals/{rid}", json={"registered_address": "Rua A, 1", "signatory_email": "j@f.io"})).json()["registered_address"] == "Rua A, 1"
    assert [x["name"] for x in (await client.get(f"{V1}/sales/referrals")).json()] == ["Finder One"]
    assert (await client.get(f"{V1}/sales/referrals/nope/agreement")).status_code == 404

    d = docx.Document()
    d.add_paragraph("Reference: TB-PARTNER-______-______")
    d.add_paragraph("Partner [Partner legal name] at [address].")
    buf = io.BytesIO()
    d.save(buf)

    class Fake:
        def template(self, name):
            assert name == "REFERRAL"
            return buf.getvalue()
    monkeypatch.setattr(kb, "get_kb", lambda: Fake())
    resp = await client.get(f"{V1}/sales/referrals/{rid}/agreement")
    assert resp.status_code == 200 and "attachment" in resp.headers["content-disposition"]
    assert "Partner Finder One Ltda at Rua A, 1." in _all_text(resp.content)


async def test_msa_date_is_set_when_the_deal_is_signed(client: AsyncClient):
    cid = (await client.post(f"{V1}/customers", json={"legal_name": "MSA Date Co", "status": "PROSPECT"})).json()["id"]
    opp = (await client.post(f"{V1}/sales/opportunities", json={"customer_id": cid, "gpu_model": "B300", "quantity": 256, "duration_months": 36,
                                                                  "commercial_model": "GPU_MONTHLY", "expected_mrr": "1000"})).json()
    assert opp["msa_date"] is None
    line = (await client.post(f"{V1}/capacity/availability", json={"gpu_model": "B300", "site": "X", "total_qty": 512, "available_qty": 512})).json()
    signed = (await client.patch(f"{V1}/sales/opportunities/{opp['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})).json()
    assert signed["msa_date"] == date.today().isoformat()
    edited = (await client.patch(f"{V1}/sales/opportunities/{opp['id']}", json={"msa_date": "2027-01-15"})).json()
    assert edited["msa_date"] == "2027-01-15"


def test_tensorbay_always_signs_as_the_ceo_in_every_form():
    from neocloud.domains.documents import signatory

    d = docx.Document()
    d.add_paragraph("represented by its Chief Operating Officer, Bruno da Cruz Ramos (“TensorBay”). Send the Registration to crm@tensorbay.io.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = ("TENSORBAY TECHNOLOGY, LLC\nSignature:  ______\nName: Bruno da Cruz Ramos\n"
                               "Title: Chief Operating Officer\nEmail: crm@tensorbay.io")
    t.rows[0].cells[1].text = "ACME\nSignature:  ______\nName:  ______\nEmail:  ______"
    signatory.apply(d)
    text = _all_text_doc(d)
    assert "Bruno" not in text and "Chief Operating Officer" not in text
    assert "represented by its Chief Executive Officer, Mauricio Cesar de Carvalho" in text
    assert "Name: Mauricio Cesar de Carvalho" in text and "Title: Chief Executive Officer" in text
    assert "Email: mcarvalho@tensorbay.io" in text  # the signature block
    assert "Send the Registration to crm@tensorbay.io" in text  # where partners register stays


def _all_text_doc(d) -> str:
    out = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            for c in r.cells:
                out.append(c.text)
    return "\n".join(out)


def test_replaced_signatory_text_is_not_set_in_bold():
    from neocloud.domains.documents import signatory

    d = docx.Document()
    par = d.add_paragraph()
    par.add_run("Title: Chief Operating Officer")
    signatory.apply(d)
    assert d.paragraphs[0].text == "Title: Chief Executive Officer"
    assert not any(r.bold for r in d.paragraphs[0].runs)


def test_tensorbay_block_blank_lines_are_filled_with_the_ceo():
    from neocloud.domains.documents import signatory

    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Order Form accepted for TensorBay Technology, LLC"
    for line in ("Signature:  ______", "Name and title:  ______", "Date:  ______"):
        t.rows[0].cells[0].add_paragraph(line)
    t.rows[0].cells[1].text = "Order Form accepted for Customer"
    for line in ("Signature:  ______", "Name and title:  ______"):
        t.rows[0].cells[1].add_paragraph(line)
    signatory.apply(d)
    left, right = (c.text for c in t.rows[0].cells)
    assert "Name and title: Mauricio Cesar de Carvalho, Chief Executive Officer" in left
    assert "Name and title:  ______" in right  # the customer's own lines are not TensorBay's to fill
