"""Send documents for signature, follow the envelopes and file the signed copies."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone
from typing import Any

import boto3
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.core.config import Settings
from neocloud.core.logging import get_logger
from neocloud.domains.customers.models import Activity, ActivityType
from neocloud.domains.drive import service as drive_service
from neocloud.domains.emailsync import oauth
from neocloud.domains.esign import docusign, prepare
from neocloud.domains.esign.models import OPEN_STATUSES, EnvelopeStatus, EsignConnection, SignatureEnvelope

logger = get_logger(__name__)

PDF = "application/pdf"
_STATUS = {"sent": EnvelopeStatus.SENT, "delivered": EnvelopeStatus.DELIVERED, "completed": EnvelopeStatus.COMPLETED,
           "declined": EnvelopeStatus.DECLINED, "voided": EnvelopeStatus.VOIDED}
_ORDER = {s: i for i, s in enumerate((EnvelopeStatus.SENT, EnvelopeStatus.DELIVERED, EnvelopeStatus.COMPLETED))}


class EsignError(Exception):
    pass


# --------------------------------------------------------------------------- #
# Storage (S3) - small functions so tests can replace them
# --------------------------------------------------------------------------- #
async def put_object(settings: Settings, key: str, data: bytes, content_type: str) -> None:
    if not settings.documents_bucket:
        raise EsignError("The documents bucket is not configured.")
    await asyncio.to_thread(boto3.client("s3", region_name=settings.aws_region).put_object,
                            Bucket=settings.documents_bucket, Key=key, Body=data, ContentType=content_type)


async def get_object(settings: Settings, key: str) -> bytes:
    if not settings.documents_bucket:
        raise EsignError("The documents bucket is not configured.")
    obj = await asyncio.to_thread(boto3.client("s3", region_name=settings.aws_region).get_object,
                                  Bucket=settings.documents_bucket, Key=key)
    return await asyncio.to_thread(obj["Body"].read)


# --------------------------------------------------------------------------- #
# Connection
# --------------------------------------------------------------------------- #
async def get_connection(session: AsyncSession) -> EsignConnection | None:
    return (await session.execute(select(EsignConnection).limit(1))).scalars().first()


def make_client(settings: Settings, conn: EsignConnection | None) -> docusign.DocuSign | None:
    if conn is None or not conn.private_key_enc:
        return None
    key = oauth.decrypt_token(settings, conn.private_key_enc)
    if not key:
        return None
    return docusign.DocuSign(environment=conn.environment, integration_key=conn.integration_key, user_id=conn.user_id,
                             account_id=conn.account_id, private_key=key)


def normalize_key(pem: str) -> str:
    """A pasted private key may have lost its line breaks (``\\n`` typed out, or one long line)."""
    pem = pem.strip().replace("\\n", "\n")
    m = re.match(r"(-----BEGIN [A-Z ]+-----)\s*(.+?)\s*(-----END [A-Z ]+-----)", pem, re.S)
    if not m:
        raise EsignError("This is not a PEM private key (it should start with -----BEGIN RSA PRIVATE KEY-----).")
    body = re.sub(r"\s+", "", m.group(2))
    return m.group(1) + "\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + "\n" + m.group(3) + "\n"


# --------------------------------------------------------------------------- #
# Who signs
# --------------------------------------------------------------------------- #
def tensorbay_signer(conn: EsignConnection) -> dict[str, str]:
    return {"role": "tensorbay", "name": conn.signer_name, "email": conn.signer_email}


async def document_plan(session: AsyncSession, settings: Settings, doc) -> dict[str, Any]:
    """Roles found in the document and who is suggested for each."""
    prepared = prepare.prepare(await get_object(settings, doc.docx_s3_key))
    suggestions: dict[str, dict[str, str]] = {}
    if doc.opportunity_id:
        from neocloud.domains.intake import service as intake_service

        intake = await intake_service.latest_submitted(session, doc.opportunity_id)
        data = (intake.data or {}) if intake else {}
        if data.get("signatory_email"):
            suggestions["counterparty"] = {"name": data.get("signatory_name") or "", "email": data["signatory_email"]}
    return {"roles": prepared.roles, "suggestions": suggestions, "appended_signature_page": prepared.appended_signature_page,
            "placeholders": prepared.placeholders, "stale_signatory": prepared.stale_signatory}


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #
def _valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value or ""))


async def send(
    session: AsyncSession, settings: Settings, client, conn: EsignConnection, *, source_type: str, source_id: str, title: str,
    file_name: str, docx: bytes, signers: list[dict[str, str]], customer_id: str | None, opportunity_id: str | None, actor: str,
) -> SignatureEnvelope:
    by_role = {s["role"]: s for s in signers}
    prepared = prepare.prepare(docx, by_role)
    missing = [r for r in prepared.roles if r not in by_role or not by_role[r].get("name", "").strip() or not _valid_email(by_role[r].get("email", ""))]
    if missing:
        raise EsignError("Name and a valid email are needed for: " + ", ".join(prepare.ROLE_LABEL[r] for r in missing) + ".")
    chosen = [docusign.Signer(r, by_role[r]["name"].strip(), by_role[r]["email"].strip()) for r in prepared.roles]
    emails = [s.email.lower() for s in chosen]
    if len(set(emails)) != len(emails):
        raise EsignError("Each signer needs a different email.")

    token = secrets.token_urlsafe(24)
    row = SignatureEnvelope(
        source_type=source_type, source_id=source_id, title=title[:255], file_name=file_name[:255], status=EnvelopeStatus.SENT,
        signers=[{"role": s.role, "name": s.name, "email": s.email, "status": "created", "signed_at": None} for s in chosen],
        webhook_token_hash=hashlib.sha256(token.encode()).hexdigest(), customer_id=customer_id, opportunity_id=opportunity_id,
        created_by=actor, updated_by=actor)
    session.add(row)
    await session.flush()
    row.sent_s3_key = f"documents/esign/{row.id}/{file_name}"
    try:
        await put_object(settings, row.sent_s3_key, prepared.data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    except Exception as exc:  # noqa: BLE001 - storage problem: say so instead of a bare server error
        logger.error("esign_store_failed", error=str(exc))
        raise EsignError("Could not store the copy to send. Try again; if it persists, ask an administrator to check the documents bucket.") from exc
    url = f"{settings.app_base_url.rstrip('/')}/v1/public/esign/webhook/{row.id}?t={token}"
    body = docusign.build_envelope(
        subject=f"Please sign: {title}", file_name=file_name, docx=prepared.data, signers=chosen, webhook_url=url, status="created",
        message=f"{conn.signer_name} at TensorBay sent you \"{title}\" to sign. Please review it and sign electronically.")
    envelope_id: str | None = None
    try:
        envelope_id = await client.create_envelope(body)  # a draft first: initials are not needed where the signature is
        await drop_initials_on_signature_pages(client, envelope_id, [str(docusign.ROLE_NUMBER[s.role]) for s in chosen])
        await client.send_draft(envelope_id)
        row.envelope_id = envelope_id
    except docusign.DocuSignError as exc:
        row.status, row.error = EnvelopeStatus.FAILED, str(exc)
        await session.flush()
        if envelope_id:
            try:
                await client.discard(envelope_id)
            except docusign.DocuSignError:
                pass
        raise EsignError(str(exc)) from exc
    row.sent_at = datetime.now(timezone.utc)
    await session.flush()
    return row


async def drop_initials_on_signature_pages(client, envelope_id: str, recipient_ids: list[str]) -> dict[str, list[int]]:
    """Initials are asked on every page except the ones with a signature (the signature is enough there).
    Returns the pages that carry a signature and the pages initials were removed from."""
    tabs = {rid: await client.tab_list(envelope_id, rid) for rid in recipient_ids}
    signature_pages = {int(t["pageNumber"]) for per in tabs.values() for t in per.get("signHereTabs", [])}
    removed: set[int] = set()
    for rid, per in tabs.items():
        gone = [t for t in per.get("initialHereTabs", []) if int(t["pageNumber"]) in signature_pages]
        await client.delete_initials(envelope_id, rid, [t["tabId"] for t in gone])
        removed |= {int(t["pageNumber"]) for t in gone}
    return {"signature_pages": sorted(signature_pages), "initials_removed_on": sorted(removed)}


async def check(client, conn: EsignConnection, docx: bytes) -> dict[str, Any]:
    """Review how a document would go out, without sending anything: a draft envelope in DocuSign is created,
    read and thrown away. Tells which pages carry signatures and initials, and what looks wrong."""
    prepared = prepare.prepare(docx)
    signers = [docusign.Signer(r, conn.signer_name if r == "tensorbay" else f"Check {r}",
                               conn.signer_email if r == "tensorbay" else f"check-{r}@example.com") for r in prepared.roles]
    body = docusign.build_envelope(subject="Check", message="", file_name="check.docx", docx=prepared.data, signers=signers,
                                   webhook_url="https://example.com/none", status="created")
    envelope_id = await client.create_envelope(body)
    try:
        per = {str(docusign.ROLE_NUMBER[s.role]): await client.tab_list(envelope_id, str(docusign.ROLE_NUMBER[s.role])) for s in signers}
    finally:
        try:
            await client.discard(envelope_id)
        except docusign.DocuSignError:
            pass
    pages = lambda kind: {rid: sorted({int(t["pageNumber"]) for t in tabs.get(kind, [])}) for rid, tabs in per.items()}  # noqa: E731
    sign, initials, dates = pages("signHereTabs"), pages("initialHereTabs"), pages("dateSignedTabs")
    signature_pages = sorted({p for v in sign.values() for p in v})
    last_page = max([p for v in initials.values() for p in v] + signature_pages + [0])
    issues: list[str] = []
    if any(not v for v in sign.values()):
        issues.append("A signer has no signature field: the signature block was not found in the document.")
    if any(not v for v in initials.values()):
        issues.append("A signer has no initials fields.")
    for rid, v in initials.items():
        missing = [p for p in range(1, last_page + 1) if p not in v and p not in signature_pages]
        if missing:
            issues.append(f"Signer {rid} has no initials on pages {missing}.")
    if prepared.placeholders:
        issues.append("Fields still blank: " + ", ".join(prepared.placeholders))
    if prepared.stale_signatory:
        issues.append("The text still names the previous TensorBay signatory: generate the document again.")
    return {"roles": prepared.roles, "blocks": prepared.blocks, "appended_signature_page": prepared.appended_signature_page,
            "pages": last_page, "signature_pages": signature_pages, "sign_here": sign, "date_signed": dates,
            "initials_before_removal": initials, "placeholders": prepared.placeholders, "stale_signatory": prepared.stale_signatory,
            "issues": issues}


# --------------------------------------------------------------------------- #
# Following the envelope
# --------------------------------------------------------------------------- #
def token_ok(row: SignatureEnvelope, token: str) -> bool:
    return bool(row.webhook_token_hash) and hmac.compare_digest(hashlib.sha256((token or "").encode()).hexdigest(), row.webhook_token_hash)


def _parse_time(value: str | None) -> str | None:
    return value or None


async def refresh(session: AsyncSession, settings: Settings, client, row: SignatureEnvelope) -> SignatureEnvelope:
    """Ask DocuSign where the envelope stands (the webhook only tells us to look)."""
    if not row.envelope_id:
        return row
    info = await client.get_envelope(row.envelope_id)
    status = _STATUS.get(str(info.get("status", "")).lower())
    if status is not None and row.status not in (EnvelopeStatus.COMPLETED, EnvelopeStatus.VOIDED):
        row.status = status
    by_id = {str(s.get("recipientId")): s for s in info.get("signers", [])}
    updated = []
    for s in row.signers or []:
        remote = by_id.get(str(prepare.ROLE_NUMBER[s["role"]]), {})
        updated.append({**s, "status": str(remote.get("status") or s.get("status") or "").lower(),
                        "signed_at": _parse_time(remote.get("signedDateTime")) or s.get("signed_at")})
    row.signers = updated
    if row.status == EnvelopeStatus.DECLINED:
        row.declined_reason = info.get("declinedReason") or next((s.get("declinedReason") for s in info.get("signers", []) if s.get("declinedReason")), None) or row.declined_reason
    if row.status == EnvelopeStatus.COMPLETED and not row.signed_s3_key:
        await complete(session, settings, client, row)
    await session.flush()
    return row


async def complete(session: AsyncSession, settings: Settings, client, row: SignatureEnvelope) -> None:
    """Everybody signed: keep the signed PDF and the certificate, file it in Drive, note it on the customer."""
    row.completed_at = datetime.now(timezone.utc)
    pdf = await client.download(row.envelope_id, "combined")
    stem = re.sub(r"\.docx$", "", row.file_name, flags=re.I)
    row.signed_s3_key = f"documents/esign/{row.id}/{stem} (signed).pdf"
    await put_object(settings, row.signed_s3_key, pdf, PDF)
    try:
        cert = await client.download(row.envelope_id, "certificate")
        row.certificate_s3_key = f"documents/esign/{row.id}/{stem} (certificate).pdf"
        await put_object(settings, row.certificate_s3_key, cert, PDF)
    except Exception as exc:  # noqa: BLE001 - the signed copy is what matters
        logger.warning("esign_certificate_failed", error=str(exc))
    await save_signed_to_drive(session, settings, row, pdf)
    if row.customer_id:
        names = ", ".join(s["name"] for s in row.signers or [])
        session.add(Activity(customer_id=row.customer_id, type=ActivityType.NOTE, subject=f"Signed: {row.title}",
                             notes=f"All parties signed through DocuSign ({names}). Signed copy: {row.signed_s3_key.rsplit('/', 1)[-1]}.",
                             occurred_at=row.completed_at, source="esign", external_id=f"esign:{row.id}",
                             created_by="esign", updated_by="esign"))


async def save_signed_to_drive(session: AsyncSession, settings: Settings, row: SignatureEnvelope, pdf: bytes) -> None:
    """Next to the document it came from; problems are recorded, never raised."""
    row.drive_error = None
    try:
        conn = await drive_service.get_connection(session)
        drive = drive_service.make_drive(settings, conn)
        if conn is None or drive is None:
            row.drive_error = "Google Drive is not connected."
            return
        parts = await _drive_path(session, row)
        name = re.sub(r"\.docx$", "", row.file_name, flags=re.I) + " (signed).pdf"
        item = await drive_service.save_file(session, drive, conn, parts, name, pdf, PDF, "esign", replace=True)
        row.drive_file_id, row.drive_url = item.id, item.url
    except Exception as exc:  # noqa: BLE001
        logger.warning("esign_drive_failed", error=str(exc))
        row.drive_error = f"Could not save to Google Drive: {exc}"[:500]


async def _drive_path(session: AsyncSession, row: SignatureEnvelope) -> list[str]:
    if row.source_type == "referral":
        from neocloud.domains.economics.models import SalesRep

        rep = await session.get(SalesRep, row.source_id)
        return ["Referrals", (rep.legal_name or rep.name) if rep else "Partner"]
    from neocloud.domains.documents import deal, generator
    from neocloud.domains.documents.models import GeneratedDocument

    doc = await session.get(GeneratedDocument, row.source_id)
    if doc is None or not doc.opportunity_id:
        return ["Signed documents"]
    opp, customer, _contacts, _quote = await deal.load_deal(session, doc.opportunity_id)
    folder = drive_service.opportunity_folder_name(opp.created_at, opp.short_name, opp.gpu_model, opp.quantity)
    return drive_service.document_path(customer.legal_name, folder, generator.TYPE_FOLDER[doc.doc_type.value])


async def refresh_open(session: AsyncSession, settings: Settings) -> int:
    """Safety net next to the webhook: look at every open envelope."""
    conn = await get_connection(session)
    client = make_client(settings, conn)
    if client is None:
        return 0
    rows = (await session.execute(select(SignatureEnvelope).where(SignatureEnvelope.status.in_(OPEN_STATUSES)))).scalars().all()
    n = 0
    for row in rows:
        try:
            await refresh(session, settings, client, row)
            n += 1
        except Exception as exc:  # noqa: BLE001 - one envelope must not stop the rest
            logger.warning("esign_refresh_failed", envelope=row.id, error=str(exc))
    return n
