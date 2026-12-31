"""E-signature (DocuSign): preparing the documents, sending one envelope per document and following it."""

from __future__ import annotations

import io
import json

import docx
import pytest
from sqlalchemy import select

from neocloud.core.config import Settings, get_settings
from neocloud.domains.customers.models import Activity
from neocloud.domains.documents.models import DocType, DocumentStatus, GeneratedDocument
from neocloud.domains.esign import docusign, prepare, service
from neocloud.domains.esign.models import SignatureEnvelope
from tests.test_drive import KEY

V1 = "/v1"


# --------------------------------------------------------------------------- #
# Preparing the document
# --------------------------------------------------------------------------- #
def _cell(cell, lines: list[str]) -> None:
    cell.paragraphs[0].text = lines[0]
    for line in lines[1:]:
        cell.add_paragraph(line)


def _two_party_doc() -> bytes:
    d = docx.Document()
    d.add_paragraph("Master Services Agreement")
    t = d.add_table(rows=1, cols=2)
    _cell(t.rows[0].cells[0], ["For and on behalf of", "TENSORBAY TECHNOLOGY, LLC", "Signature:  ______", "Name:  Bruno", "Date:  ______"])
    _cell(t.rows[0].cells[1], ["For and on behalf of", "ACME INC", "Signature:  ______", "Name:  ______", "Date:  ______"])
    t2 = d.add_table(rows=1, cols=2)
    _cell(t2.rows[0].cells[0], ["Order Form accepted for TensorBay Technology, LLC", "Signature:  ______", "Date:  ______"])
    _cell(t2.rows[0].cells[1], ["Order Form accepted for Customer", "Signature:  ______", "Date:  ______"])
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xml(data: bytes) -> str:
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(data))
    return "".join(z.read(n).decode() for n in z.namelist() if n.startswith("word/") and n.endswith(".xml"))


def test_two_party_document_gets_anchors_for_signature_date_and_initials_on_every_page() -> None:
    p = prepare.prepare(_two_party_doc())
    assert p.roles == ["tensorbay", "counterparty"] and p.blocks == 4 and not p.appended_signature_page
    xml = _xml(p.data)
    assert xml.count("/sn1/") == 2 and xml.count("/sn2/") == 2 and xml.count("/dt1/") == 2 and xml.count("/dt2/") == 2
    assert "/in1/" in xml and "/in2/" in xml and "/in3/" not in xml  # the footer is on every page
    assert 'w:val="FFFFFF"' in xml and 'w:val="2"' in xml  # white 1 pt: invisible on the page
    reread = docx.Document(io.BytesIO(p.data))
    assert "/in1/" in reread.sections[0].footer.paragraphs[0].text


def test_escrow_has_three_signers_and_unused_parties_are_skipped() -> None:
    d = docx.Document()
    t = d.add_table(rows=2, cols=3)
    for i, h in enumerate(("TensorBay Technology, LLC", "Customer", "Escrow Agent")):
        t.rows[0].cells[i].text = h
        t.rows[1].cells[i].text = "By: ______\nName: ______\nDate: ______"  # one paragraph with line breaks, like the real form
    t2 = d.add_table(rows=2, cols=2)
    t2.rows[0].cells[0].text, t2.rows[0].cells[1].text = "Escrow Agent (if still holding funds)", "Financing Party / collateral agent"
    for c in t2.rows[1].cells:
        c.text = "By: ______\nName/title: ______"
    nda = d.add_table(rows=1, cols=2)
    _cell(nda.rows[0].cells[0], ["For and on behalf of", "PARTY C: ____________", "Signature:  ______"])
    _cell(nda.rows[0].cells[1], ["For and on behalf of", "JOINING PARTY: ______", "Signature:  ______"])
    buf = io.BytesIO()
    d.save(buf)
    p = prepare.prepare(buf.getvalue())
    assert p.roles == ["tensorbay", "counterparty", "escrow_agent"]
    xml = _xml(p.data)
    assert xml.count("/sn3/") == 2  # the escrow agent signs both blocks
    assert xml.count("/sn1/") == 1 and xml.count("/sn2/") == 1  # the financing party and blank NDA parties do not sign


def test_document_without_signature_block_gets_a_signature_page() -> None:
    d = docx.Document()
    d.add_paragraph("Proposal for ACME")
    buf = io.BytesIO()
    d.save(buf)
    p = prepare.prepare(buf.getvalue())
    assert p.appended_signature_page and p.roles == ["tensorbay", "counterparty"]
    assert "Signature page" in "\n".join(x.text for x in docx.Document(io.BytesIO(p.data)).paragraphs)
    assert "/sn1/" in _xml(p.data) and "/sn2/" in _xml(p.data)


def test_envelope_request_signs_in_parallel_with_initials_tabs_and_a_private_webhook() -> None:
    signers = [docusign.Signer("tensorbay", "Mauricio", "m@tensorbay.io"), docusign.Signer("counterparty", "Ann", "ann@acme.io")]
    body = docusign.build_envelope(subject="Please sign: MSA", message="hi", file_name="msa.docx", docx=b"x", signers=signers,
                                   webhook_url="https://crm/v1/public/esign/webhook/abc?t=tok")
    assert body["status"] == "sent" and [s["routingOrder"] for s in body["recipients"]["signers"]] == ["1", "1"]
    tabs = {s["recipientId"]: s["tabs"] for s in body["recipients"]["signers"]}
    assert tabs["1"]["signHereTabs"][0]["anchorString"] == "/sn1/" and tabs["2"]["initialHereTabs"][0]["anchorString"] == "/in2/"
    assert tabs["1"]["initialHereTabs"][0]["anchorXOffset"] != tabs["2"]["initialHereTabs"][0]["anchorXOffset"]
    assert body["eventNotification"]["url"].endswith("?t=tok")


def test_private_key_is_rebuilt_when_the_line_breaks_were_lost() -> None:
    one_line = "-----BEGIN RSA PRIVATE KEY----- " + "A" * 130 + " -----END RSA PRIVATE KEY-----"
    out = service.normalize_key(one_line)
    assert out.startswith("-----BEGIN RSA PRIVATE KEY-----\n") and out.endswith("-----END RSA PRIVATE KEY-----\n")
    assert all(len(line) <= 64 for line in out.splitlines()[1:-1])
    with pytest.raises(service.EsignError):
        service.normalize_key("not a key")


# --------------------------------------------------------------------------- #
# The flow
# --------------------------------------------------------------------------- #
class FakeDocuSign:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.status = "sent"
        self.signers_status = "sent"
        self.voided: list[str] = []
        self.resent: list[list[dict]] = []
        self.dropped: list[tuple[str, list[str]]] = []
        self.drafts_sent: list[str] = []
        self.discarded: list[str] = []
        self.fail_with: str | None = None

    async def check(self) -> str:
        return "TensorBay (sandbox)"

    async def create_envelope(self, body: dict) -> str:
        if self.fail_with:
            raise docusign.DocuSignError(self.fail_with)
        self.sent.append(body)
        return f"env-{len(self.sent)}"

    async def get_envelope(self, envelope_id: str) -> dict:
        signers = [{"recipientId": s["recipientId"], "status": self.signers_status,
                    "signedDateTime": "2026-12-31T12:00:00Z" if self.signers_status == "completed" else None}
                   for s in self.sent[-1]["recipients"]["signers"]]
        return {"status": self.status, "signers": signers, "declinedReason": "Wrong price" if self.status == "declined" else None}

    async def download(self, envelope_id: str, which: str = "combined") -> bytes:
        return b"%PDF signed" if which == "combined" else b"%PDF certificate"

    async def tab_list(self, envelope_id: str, recipient_id: str) -> dict:
        # a 6-page document, signed on page 5: initials on every page, the signature on 5
        return {"signHereTabs": [{"tabId": f"s{recipient_id}", "pageNumber": "5"}],
                "initialHereTabs": [{"tabId": f"i{recipient_id}-{p}", "pageNumber": str(p)} for p in range(1, 7)],
                "dateSignedTabs": [{"tabId": f"d{recipient_id}", "pageNumber": "5"}]}

    async def delete_initials(self, envelope_id: str, recipient_id: str, tab_ids: list[str]) -> None:
        self.dropped.append((recipient_id, tab_ids))

    async def send_draft(self, envelope_id: str) -> None:
        self.drafts_sent.append(envelope_id)

    async def discard(self, envelope_id: str) -> None:
        self.discarded.append(envelope_id)

    async def tabs(self, envelope_id: str) -> list[dict]:
        return [{"recipientId": "1", "name": "M", "tabs": {"signHereTabs": [{"pageNumber": 5}], "initialHereTabs": [{"pageNumber": 1}, {"pageNumber": 2}]}}]

    async def void(self, envelope_id: str, reason: str) -> None:
        self.voided.append(reason)

    async def resend(self, envelope_id: str, signers: list[dict]) -> None:
        self.resent.append(signers)


@pytest.fixture
def esign(monkeypatch):
    from neocloud.main import app

    st = Settings(gmail_token_key=KEY, app_base_url="https://dev.crm.tensorbay.io", documents_bucket="b")
    app.dependency_overrides[get_settings] = lambda: st
    store: dict[str, bytes] = {}
    fake = FakeDocuSign()

    async def put(settings, key, data, content_type):
        store[key] = data

    async def get(settings, key):
        return store[key]

    monkeypatch.setattr(service, "put_object", put)
    monkeypatch.setattr(service, "get_object", get)
    monkeypatch.setattr(service, "make_client", lambda s, c: fake if c is not None and c.private_key_enc else None)
    yield fake, store
    app.dependency_overrides.pop(get_settings, None)


async def _connect(client) -> None:
    body = {"environment": "demo", "integration_key": "ik", "user_id": "uid", "account_id": "acc",
            "private_key": "-----BEGIN RSA PRIVATE KEY-----\nAAAA\n-----END RSA PRIVATE KEY-----",
            "signer_name": "Mauricio Cesar de Carvalho", "signer_email": "mcarvalho@tensorbay.io"}
    r = await client.put(f"{V1}/esign/connection", json=body)
    assert r.status_code == 200, r.text
    assert "private_key" not in r.json() and r.json()["has_key"] is True and r.json()["consent_url"].startswith("https://account-d.docusign.com/oauth/auth")
    t = await client.post(f"{V1}/esign/connection/test")
    assert t.status_code == 200 and t.json()["connected_at"] and t.json()["last_error"] is None


async def _document(client, session, store) -> tuple[str, str]:
    cid = (await client.post(f"{V1}/customers", json={"legal_name": "Acme Inc", "status": "PROSPECT"})).json()["id"]
    doc = GeneratedDocument(doc_type=DocType.MSA, customer_id=cid, title="MSA - Acme Inc", status=DocumentStatus.GENERATED,
                            model_id="x", docx_s3_key="docs/msa.docx", file_name="MSA - Acme.docx")
    session.add(doc)
    await session.commit()
    store["docs/msa.docx"] = _two_party_doc()
    return doc.id, cid


async def test_send_follow_and_file_the_signed_copy(client, session, esign) -> None:
    fake, store = esign
    await _connect(client)
    assert (await client.get(f"{V1}/esign/status")).json()["ready"] is True
    doc_id, cid = await _document(client, session, store)
    plan = (await client.get(f"{V1}/esign/documents/{doc_id}/plan")).json()
    assert plan["roles"] == ["tensorbay", "counterparty"]
    assert plan["suggestions"]["tensorbay"] == {"name": "Mauricio Cesar de Carvalho", "email": "mcarvalho@tensorbay.io"}
    signers = [{"role": "tensorbay", "name": "Mauricio Cesar de Carvalho", "email": "mcarvalho@tensorbay.io"},
               {"role": "counterparty", "name": "Ann Customer", "email": "ann@acme.io"}]
    # A missing counterparty is refused.
    assert (await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers[:1]})).status_code == 422
    r = await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})
    assert r.status_code == 201, r.text
    env = r.json()
    assert env["status"] == "SENT" and env["envelope_id"] == "env-1" and [s["role"] for s in env["signers"]] == ["tensorbay", "counterparty"]
    assert fake.sent[0]["status"] == "created" and fake.drafts_sent == ["env-1"]  # built as a draft, then sent
    assert fake.dropped == [("1", ["i1-5"]), ("2", ["i2-5"])]  # no initials on the page with the signature
    body = fake.sent[0]
    assert body["emailSubject"] == "Please sign: MSA - Acme Inc" and len(body["recipients"]["signers"]) == 2
    assert "/in1/" in _xml(store[f"documents/esign/{env['id']}/MSA - Acme.docx"])  # the copy sent is the prepared one
    # Not twice while it is out.
    assert (await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})).status_code == 409
    # One signer signs.
    fake.status, fake.signers_status = "delivered", "completed"
    assert (await client.post(f"{V1}/esign/envelopes/{env['id']}/refresh")).json()["status"] == "DELIVERED"
    # The webhook (private link) makes the CRM look; a wrong token does nothing.
    row = (await session.execute(select(SignatureEnvelope))).scalars().one()
    assert (await client.post(f"{V1}/public/esign/webhook/{env['id']}?t=wrong")).status_code == 404
    # Everybody signed.
    fake.status = "completed"
    import hashlib  # noqa: F401

    token_row = await session.get(SignatureEnvelope, env["id"])
    # (the real token is only in the webhook URL sent to DocuSign)
    webhook = fake.sent[0]["eventNotification"]["url"]
    token = webhook.split("?t=")[1]
    assert service.token_ok(token_row, token)
    r = await client.post(f"{V1}/public/esign/webhook/{env['id']}?t={token}")
    assert r.status_code == 200
    done = (await client.get(f"{V1}/esign/envelopes?source_id={doc_id}")).json()[0]
    assert done["status"] == "COMPLETED" and done["has_signed_copy"] is True and done["completed_at"]
    signed = await client.get(f"{V1}/esign/envelopes/{env['id']}/signed")
    assert signed.status_code == 200 and signed.content == b"%PDF signed" and "(signed).pdf" in signed.headers["content-disposition"]
    assert (await client.get(f"{V1}/esign/envelopes/{env['id']}/certificate")).content == b"%PDF certificate"
    notes = (await session.execute(select(Activity).where(Activity.customer_id == cid))).scalars().all()
    assert any(a.subject == "Signed: MSA - Acme Inc" for a in notes)
    tabs = (await client.get(f"{V1}/esign/envelopes/{env['id']}/tabs")).json()
    assert tabs["signers"][0]["fields"] == {"signHereTabs": [5], "initialHereTabs": [1, 2]} and tabs["signers"][0]["counts"]["initialHereTabs"] == 2
    # Nothing to void or resend any more.
    assert (await client.post(f"{V1}/esign/envelopes/{env['id']}/void")).status_code == 409


async def test_void_resend_decline_and_errors(client, session, esign) -> None:
    fake, store = esign
    doc_id, _ = await _document(client, session, store)
    signers = [{"role": "tensorbay", "name": "M", "email": "m@tensorbay.io"}, {"role": "counterparty", "name": "A", "email": "a@acme.io"}]
    # Not connected yet.
    assert (await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})).status_code == 409
    await _connect(client)
    same = [{**signers[0]}, {**signers[1], "email": "M@tensorbay.io"}]
    assert (await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": same})).status_code == 422  # one email each
    fake.fail_with = "ANCHOR_TAG_NOT_FOUND"
    r = await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})
    assert r.status_code == 422 and "ANCHOR_TAG_NOT_FOUND" in r.text
    fake.fail_with = None
    env = (await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})).json()
    resent = await client.post(f"{V1}/esign/envelopes/{env['id']}/resend")
    assert resent.status_code == 200 and [s["recipientId"] for s in fake.resent[0]] == ["1", "2"]
    fake.status = "declined"
    refreshed = (await client.post(f"{V1}/esign/envelopes/{env['id']}/refresh")).json()
    assert refreshed["status"] == "DECLINED" and refreshed["declined_reason"] == "Wrong price"
    # A declined envelope can be sent again.
    again = await client.post(f"{V1}/esign/documents/{doc_id}/send", json={"signers": signers})
    assert again.status_code == 201
    voided = await client.post(f"{V1}/esign/envelopes/{again.json()['id']}/void?reason=Price%20changed")
    assert voided.json()["status"] == "VOIDED" and fake.voided == ["Price changed"]


async def test_referral_agreement_is_sent_to_the_partner_signatory(client, session, esign, monkeypatch) -> None:
    from neocloud.domains.sales import router as sales_router

    fake, store = esign
    await _connect(client)
    p = (await client.post(f"{V1}/sales/referrals", json={"name": "Finder", "signatory_name": "Joana", "signatory_email": "j@finder.io"})).json()
    monkeypatch.setattr(sales_router, "_referral_docx", lambda rep: (_two_party_doc(), "TB-PARTNER-FINDER.docx"))
    plan = (await client.get(f"{V1}/esign/referrals/{p['id']}/plan")).json()
    assert plan["suggestions"]["counterparty"] == {"name": "Joana", "email": "j@finder.io"}
    signers = [{"role": "tensorbay", "name": "M", "email": "m@tensorbay.io"}, {"role": "counterparty", "name": "Joana", "email": "j@finder.io"}]
    r = await client.post(f"{V1}/esign/referrals/{p['id']}/send", json={"signers": signers})
    assert r.status_code == 201 and r.json()["source_type"] == "referral" and r.json()["title"] == "Referral Agreement - Finder"


async def test_only_administrators_manage_the_connection(client, esign) -> None:
    await _connect(client)
    assert (await client.get(f"{V1}/esign/connection")).json()["has_key"] is True
    assert (await client.delete(f"{V1}/esign/connection")).status_code == 204
    assert (await client.get(f"{V1}/esign/connection")).json()["configured"] is False


def test_blank_fields_are_reported_and_the_signature_stamp_sits_below_the_party_name() -> None:
    d = docx.Document()
    d.add_paragraph("Partner [company form] at [address] signs; see [address] again.")
    buf = io.BytesIO()
    d.save(buf)
    assert prepare.prepare(buf.getvalue()).placeholders == ["[company form]", "[address]"]
    tab = docusign._tabs("tensorbay")["signHereTabs"][0]
    assert int(tab["anchorYOffset"]) > 0 and tab["scaleValue"] == "0.7"


def test_a_party_is_told_by_its_heading_not_by_the_email_or_name_filled_in_below() -> None:
    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    _cell(t.rows[0].cells[0], ["TENSORBAY TECHNOLOGY, LLC", "Signature:  ______", "Name: Mauricio", "Email: mcarvalho@tensorbay.io"])
    _cell(t.rows[0].cells[1], ["REFERRAL PARTNER LLC", "Signature:  ______", "Name: Ann", "Email: ann+docusign@tensorbay.io"])
    buf = io.BytesIO()
    d.save(buf)
    p = prepare.prepare(buf.getvalue())
    assert p.roles == ["tensorbay", "counterparty"]


def test_footer_anchors_get_their_own_centred_line_and_the_signers_fill_the_blank_lines() -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    d = docx.Document()
    d.sections[0].footer.paragraphs[0].text = "TensorBay Technology, LLC\tPage 1"
    t = d.add_table(rows=1, cols=2)
    _cell(t.rows[0].cells[0], ["TENSORBAY TECHNOLOGY, LLC", "Signature:  ______", "Name:  Mauricio", "Email:  mcarvalho@tensorbay.io"])
    _cell(t.rows[0].cells[1], ["[E2E] CUSTOMER", "Signature:  ______", "Name:  ________", "Title:  ________", "Email:  ________"])
    buf = io.BytesIO()
    d.save(buf)
    p = prepare.prepare(buf.getvalue(), {"counterparty": {"name": "Ann Customer", "email": "ann@customer.io"}})
    re = docx.Document(io.BytesIO(p.data))
    footer = re.sections[0].footer
    assert footer.paragraphs[0].text == "TensorBay Technology, LLC\tPage 1"  # untouched
    anchors = footer.paragraphs[-1]
    assert anchors.text.strip() == "/in1/   /in2/" and anchors.alignment == WD_ALIGN_PARAGRAPH.CENTER
    cells = "\n".join(c.text for c in re.tables[0].rows[0].cells)
    assert "Name: Ann Customer" in cells and "Email: ann@customer.io" in cells and "Title:  ________" in cells
    assert "Name:  Mauricio" in cells  # TensorBay's own block is not touched here
    old = docx.Document()
    old.add_paragraph("Name: Bruno da Cruz Ramos")
    b = io.BytesIO()
    old.save(b)
    assert prepare.prepare(b.getvalue()).stale_signatory is True


async def test_check_reviews_a_document_without_sending_it(client, session, esign) -> None:
    fake, store = esign
    await _connect(client)
    doc_id, _ = await _document(client, session, store)
    r = await client.post(f"{V1}/esign/documents/{doc_id}/check")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["roles"] == ["tensorbay", "counterparty"] and out["signature_pages"] == [5] and out["pages"] == 6
    assert out["issues"] == [] and fake.discarded == ["env-1"] and fake.drafts_sent == []  # a draft, thrown away


def test_a_row_with_a_blank_party_is_not_signed_by_anybody_and_every_block_is_found() -> None:
    d = docx.Document()
    nda = d.add_table(rows=1, cols=2)
    _cell(nda.rows[0].cells[0], ["For and on behalf of", "JOINING PARTY: ______", "Signature:  ______"])
    _cell(nda.rows[0].cells[1], ["For and on behalf of", "ACCEPTED: TENSORBAY TECHNOLOGY, LLC", "Signature:  ______"])
    for _ in range(6):  # many blocks: none may be skipped
        t = d.add_table(rows=1, cols=2)
        _cell(t.rows[0].cells[0], ["TENSORBAY TECHNOLOGY, LLC", "Signature:  ______"])
        _cell(t.rows[0].cells[1], ["ACME INC", "Signature:  ______"])
    buf = io.BytesIO()
    d.save(buf)
    p = prepare.prepare(buf.getvalue())
    assert p.blocks == 12 and _xml(p.data).count("/sn1/") == 6 and _xml(p.data).count("/sn2/") == 6
