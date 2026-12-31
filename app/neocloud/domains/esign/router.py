"""E-signature endpoints.

Staff:
  GET/PUT/DELETE /esign/connection, POST /esign/connection/test   the DocuSign account (administrators)
  GET  /esign/status                                              is sending possible, and who signs for TensorBay
  GET  /esign/documents/{id}/plan, POST /esign/documents/{id}/send
  GET  /esign/referrals/{id}/plan, POST /esign/referrals/{id}/send
  GET  /esign/envelopes, POST /esign/envelopes/{id}/refresh|resend|void, GET /esign/envelopes/{id}/signed|certificate
Public:
  POST /public/esign/webhook/{id}?t=<token>                       DocuSign says an envelope changed
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.audit.service import record_audit
from neocloud.auth.dependencies import CurrentUser, require_permission
from neocloud.auth.rbac import Permission
from neocloud.core.config import Settings, get_settings
from neocloud.db.session import get_session
from neocloud.domains.documents.models import DocumentStatus, GeneratedDocument
from neocloud.domains.economics.models import RepType, SalesRep
from neocloud.domains.emailsync import oauth
from neocloud.domains.esign import docusign, prepare, service
from neocloud.domains.esign.models import OPEN_STATUSES, EnvelopeStatus, EsignConnection, SignatureEnvelope
from neocloud.domains.esign.schemas import ConnectionIn, ConnectionOut, EnvelopeOut, Plan, SendIn

router = APIRouter(prefix="/esign", tags=["E-signature"])
public_router = APIRouter(prefix="/public/esign", tags=["E-signature (public)"])

Session = Annotated[AsyncSession, Depends(get_session)]
Cfg = Annotated[Settings, Depends(get_settings)]
Admin = Annotated[CurrentUser, Depends(require_permission(Permission.USER_ADMIN))]
Sender = Annotated[CurrentUser, Depends(require_permission(Permission.DOCUMENT_GENERATE))]
Reader = Annotated[CurrentUser, Depends(require_permission(Permission.CONTRACT_READ))]


# --------------------------------------------------------------------------- #
# The DocuSign account
# --------------------------------------------------------------------------- #
def _connection_out(conn: EsignConnection | None) -> ConnectionOut:
    if conn is None:
        return ConnectionOut(configured=False)
    return ConnectionOut(
        configured=True, environment=conn.environment, integration_key=conn.integration_key, user_id=conn.user_id,
        account_id=conn.account_id, has_key=bool(conn.private_key_enc), signer_name=conn.signer_name,
        signer_email=conn.signer_email, connected_at=conn.connected_at, last_error=conn.last_error,
        needs_consent=conn.needs_consent, consent_url=docusign.consent_url(conn.environment, conn.integration_key))


@router.get("/connection", response_model=ConnectionOut)
async def get_connection(session: Session, _user: Admin) -> ConnectionOut:
    return _connection_out(await service.get_connection(session))


@router.put("/connection", response_model=ConnectionOut)
async def save_connection(payload: ConnectionIn, session: Session, settings: Cfg, user: Admin) -> ConnectionOut:
    conn = await service.get_connection(session)
    if conn is None:
        if not payload.private_key:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Paste the RSA private key of the integration key.")
        conn = EsignConnection(created_by=user.subject, environment="demo", integration_key="", user_id="", account_id="",
                               signer_name="", signer_email="")
        session.add(conn)
    conn.environment, conn.integration_key = payload.environment, payload.integration_key.strip()
    conn.user_id, conn.account_id = payload.user_id.strip(), payload.account_id.strip()
    conn.signer_name, conn.signer_email = payload.signer_name.strip(), str(payload.signer_email).strip()
    if payload.private_key:
        try:
            conn.private_key_enc = oauth.encrypt_token(settings, service.normalize_key(payload.private_key))
        except (service.EsignError, oauth.OAuthError) as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    conn.updated_by = user.subject
    conn.last_error, conn.connected_at, conn.needs_consent = None, None, False
    await session.flush()
    await record_audit(session, action="update", entity_type="EsignConnection", entity_id=conn.id, actor=user.subject,
                       new_value={"environment": conn.environment, "signer_email": conn.signer_email})
    return _connection_out(conn)


@router.post("/connection/test", response_model=ConnectionOut)
async def test_connection(session: Session, settings: Cfg, user: Admin) -> ConnectionOut:
    conn = await service.get_connection(session)
    if conn is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "DocuSign is not configured yet.")
    client = service.make_client(settings, conn)
    if client is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The private key is missing or cannot be read. Paste it again.")
    try:
        await client.check()
        conn.connected_at, conn.connected_by, conn.last_error, conn.needs_consent = datetime.now(timezone.utc), user.email or user.subject, None, False
    except docusign.DocuSignError as exc:
        conn.last_error, conn.connected_at, conn.needs_consent = str(exc), None, exc.consent_required
    await session.flush()
    return _connection_out(conn)


@router.delete("/connection", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(session: Session, user: Admin):
    conn = await service.get_connection(session)
    if conn is not None:
        await session.delete(conn)
        await record_audit(session, action="delete", entity_type="EsignConnection", entity_id=conn.id, actor=user.subject)


@router.get("/status")
async def esign_status(session: Session, _user: Sender) -> dict:
    conn = await service.get_connection(session)
    ready = bool(conn and conn.private_key_enc and conn.connected_at)
    return {"ready": ready, "configured": conn is not None, "environment": conn.environment if conn else None,
            "signer": {"name": conn.signer_name, "email": conn.signer_email} if conn else None}


async def _ready(session: AsyncSession, settings: Settings):
    conn = await service.get_connection(session)
    client = service.make_client(settings, conn)
    if conn is None or client is None or not conn.connected_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "DocuSign is not connected. An administrator sets it up in Admin, then tests the connection.")
    return conn, client


# --------------------------------------------------------------------------- #
# Documents and referral agreements
# --------------------------------------------------------------------------- #
async def _document(session: AsyncSession, document_id: str) -> GeneratedDocument:
    doc = await session.get(GeneratedDocument, document_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    if doc.status in (DocumentStatus.GENERATING, DocumentStatus.FAILED) or not doc.docx_s3_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document has no file yet.")
    return doc


async def _plan(conn: EsignConnection | None, roles: list[str], suggestions: dict[str, dict[str, str]], appended: bool,
                placeholders: list[str] | None = None, stale: bool = False) -> Plan:
    if conn is not None:
        suggestions = {**suggestions, "tensorbay": {"name": conn.signer_name, "email": conn.signer_email}}
    return Plan(roles=roles, suggestions=suggestions, appended_signature_page=appended, placeholders=placeholders or [], stale_signatory=stale)


@router.get("/documents/{document_id}/plan", response_model=Plan)
async def document_plan(document_id: str, session: Session, settings: Cfg, _user: Sender) -> Plan:
    doc = await _document(session, document_id)
    plan = await service.document_plan(session, settings, doc)
    return await _plan(await service.get_connection(session), plan["roles"], plan["suggestions"], plan["appended_signature_page"], plan["placeholders"], plan["stale_signatory"])


@router.post("/documents/{document_id}/check")
async def check_document(document_id: str, session: Session, settings: Cfg, _user: Admin) -> dict:
    """Review how this document would go out for signature (nothing is sent): pages with signatures and initials, blanks."""
    doc = await _document(session, document_id)
    conn, client = await _ready(session, settings)
    try:
        return await service.check(client, conn, await service.get_object(settings, doc.docx_s3_key))
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.post("/referrals/{rep_id}/check")
async def check_referral(rep_id: str, session: Session, settings: Cfg, _user: Admin) -> dict:
    from neocloud.domains.sales.router import _referral_docx

    rep = await _referral(session, rep_id)
    conn, client = await _ready(session, settings)
    try:
        return await service.check(client, conn, _referral_docx(rep)[0])
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.post("/documents/{document_id}/send", response_model=EnvelopeOut, status_code=status.HTTP_201_CREATED)
async def send_document(document_id: str, payload: SendIn, session: Session, settings: Cfg, user: Sender) -> EnvelopeOut:
    doc = await _document(session, document_id)
    conn, client = await _ready(session, settings)
    open_one = (await session.execute(select(SignatureEnvelope).where(
        SignatureEnvelope.source_type == "document", SignatureEnvelope.source_id == doc.id,
        SignatureEnvelope.status.in_(OPEN_STATUSES)))).scalars().first()
    if open_one is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document is already out for signature. Void that envelope first to send it again.")
    try:
        row = await service.send(
            session, settings, client, conn, source_type="document", source_id=doc.id, title=doc.title,
            file_name=doc.file_name or "document.docx", docx=await service.get_object(settings, doc.docx_s3_key),
            signers=[s.model_dump(mode="json") for s in payload.signers], customer_id=doc.customer_id,
            opportunity_id=doc.opportunity_id, actor=user.subject)
    except service.EsignError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await record_audit(session, action="send", entity_type="SignatureEnvelope", entity_id=row.id, actor=user.subject,
                       new_value={"document_id": doc.id, "envelope": row.envelope_id})
    return _out(row)


async def _referral(session: AsyncSession, rep_id: str) -> SalesRep:
    rep = await session.get(SalesRep, rep_id)
    if rep is None or rep.type != RepType.FINDER:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral not found")
    return rep


@router.get("/referrals/{rep_id}/plan", response_model=Plan)
async def referral_plan(rep_id: str, session: Session, _user: Sender) -> Plan:
    from neocloud.domains.sales.router import _referral_docx

    rep = await _referral(session, rep_id)
    data, _name = _referral_docx(rep)
    prepared = prepare.prepare(data)
    email = rep.signatory_email or rep.email or ""
    suggestions = {"counterparty": {"name": rep.signatory_name or "", "email": email}} if email else {}
    return await _plan(await service.get_connection(session), prepared.roles, suggestions, prepared.appended_signature_page, prepared.placeholders, prepared.stale_signatory)


@router.post("/referrals/{rep_id}/send", response_model=EnvelopeOut, status_code=status.HTTP_201_CREATED)
async def send_referral(rep_id: str, payload: SendIn, session: Session, settings: Cfg, user: Sender) -> EnvelopeOut:
    from neocloud.domains.sales.router import _referral_docx

    rep = await _referral(session, rep_id)
    conn, client = await _ready(session, settings)
    open_one = (await session.execute(select(SignatureEnvelope).where(
        SignatureEnvelope.source_type == "referral", SignatureEnvelope.source_id == rep.id,
        SignatureEnvelope.status.in_(OPEN_STATUSES)))).scalars().first()
    if open_one is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This agreement is already out for signature. Void that envelope first to send it again.")
    data, name = _referral_docx(rep)
    try:
        row = await service.send(
            session, settings, client, conn, source_type="referral", source_id=rep.id,
            title=f"Referral Agreement - {rep.legal_name or rep.name}", file_name=name, docx=data,
            signers=[s.model_dump(mode="json") for s in payload.signers], customer_id=None, opportunity_id=None, actor=user.subject)
    except service.EsignError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await record_audit(session, action="send", entity_type="SignatureEnvelope", entity_id=row.id, actor=user.subject,
                       new_value={"referral_id": rep.id, "envelope": row.envelope_id})
    return _out(row)


# --------------------------------------------------------------------------- #
# Envelopes
# --------------------------------------------------------------------------- #
def _out(row: SignatureEnvelope) -> EnvelopeOut:
    out = EnvelopeOut.model_validate(row)
    out.has_signed_copy = bool(row.signed_s3_key)
    return out


async def _envelope(session: AsyncSession, envelope_id: str) -> SignatureEnvelope:
    row = await session.get(SignatureEnvelope, envelope_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Envelope not found")
    return row


@router.get("/envelopes", response_model=list[EnvelopeOut])
async def list_envelopes(
    session: Session, _user: Reader, source_type: Annotated[str | None, Query()] = None,
    source_id: Annotated[str | None, Query()] = None, opportunity_id: Annotated[str | None, Query()] = None,
) -> list[EnvelopeOut]:
    stmt = select(SignatureEnvelope).order_by(SignatureEnvelope.created_at.desc()).limit(200)
    if source_type:
        stmt = stmt.where(SignatureEnvelope.source_type == source_type)
    if source_id:
        stmt = stmt.where(SignatureEnvelope.source_id == source_id)
    if opportunity_id:
        stmt = stmt.where(SignatureEnvelope.opportunity_id == opportunity_id)
    return [_out(r) for r in (await session.execute(stmt)).scalars().all()]


@router.post("/envelopes/{envelope_id}/refresh", response_model=EnvelopeOut)
async def refresh_envelope(envelope_id: str, session: Session, settings: Cfg, _user: Sender) -> EnvelopeOut:
    row = await _envelope(session, envelope_id)
    _conn, client = await _ready(session, settings)
    try:
        await service.refresh(session, settings, client, row)
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return _out(row)


@router.get("/envelopes/{envelope_id}/tabs")
async def envelope_tabs(envelope_id: str, session: Session, settings: Cfg, _user: Sender) -> dict:
    """Where DocuSign put the signature, date and initials fields (pages), per signer: to check a document is signable."""
    row = await _envelope(session, envelope_id)
    _conn, client = await _ready(session, settings)
    if not row.envelope_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "This envelope was never created in DocuSign.")
    try:
        signers = await client.tabs(row.envelope_id)
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    summary = [{"recipientId": s["recipientId"], "name": s["name"],
                "fields": {kind: sorted({t["pageNumber"] for t in items}) for kind, items in s["tabs"].items()},
                "counts": {kind: len(items) for kind, items in s["tabs"].items()}} for s in signers]
    return {"signers": summary}


@router.post("/envelopes/{envelope_id}/resend", response_model=EnvelopeOut)
async def resend_envelope(envelope_id: str, session: Session, settings: Cfg, _user: Sender) -> EnvelopeOut:
    row = await _envelope(session, envelope_id)
    if row.status not in OPEN_STATUSES or not row.envelope_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an envelope that is waiting for signatures can be sent again.")
    _conn, client = await _ready(session, settings)
    pending = [{"recipientId": str(prepare.ROLE_NUMBER[s["role"]]), "name": s["name"], "email": s["email"]}
               for s in row.signers or [] if s.get("status") != "completed"]
    try:
        await client.resend(row.envelope_id, pending)
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return _out(row)


@router.post("/envelopes/{envelope_id}/void", response_model=EnvelopeOut)
async def void_envelope(envelope_id: str, session: Session, settings: Cfg, user: Sender, reason: str = Query(default="Withdrawn by TensorBay", max_length=200)) -> EnvelopeOut:
    row = await _envelope(session, envelope_id)
    if row.status not in OPEN_STATUSES or not row.envelope_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an envelope that is waiting for signatures can be voided.")
    _conn, client = await _ready(session, settings)
    try:
        await client.void(row.envelope_id, reason)
    except docusign.DocuSignError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    row.status, row.declined_reason, row.updated_by = EnvelopeStatus.VOIDED, reason, user.subject
    await record_audit(session, action="void", entity_type="SignatureEnvelope", entity_id=row.id, actor=user.subject, new_value={"reason": reason})
    return _out(row)


async def _file(session: AsyncSession, settings: Settings, envelope_id: str, which: str) -> Response:
    row = await _envelope(session, envelope_id)
    key = row.signed_s3_key if which == "signed" else row.certificate_s3_key
    if not key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available yet: the document has not been signed by everybody.")
    name = key.rsplit("/", 1)[-1].replace('"', "")
    return Response(content=await service.get_object(settings, key), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/envelopes/{envelope_id}/signed")
async def download_signed(envelope_id: str, session: Session, settings: Cfg, _user: Reader) -> Response:
    return await _file(session, settings, envelope_id, "signed")


@router.get("/envelopes/{envelope_id}/certificate")
async def download_certificate(envelope_id: str, session: Session, settings: Cfg, _user: Reader) -> Response:
    return await _file(session, settings, envelope_id, "certificate")


# --------------------------------------------------------------------------- #
# DocuSign calls back
# --------------------------------------------------------------------------- #
@public_router.post("/webhook/{envelope_id}")
async def webhook(envelope_id: str, session: Session, settings: Cfg, t: Annotated[str, Query(max_length=100)] = "") -> dict:
    """DocuSign only tells us to look: the status is read from DocuSign itself, never taken from this request."""
    row = await session.get(SignatureEnvelope, envelope_id)
    if row is None or not service.token_ok(row, t):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    conn = await service.get_connection(session)
    client = service.make_client(settings, conn)
    if client is not None:
        try:
            await service.refresh(session, settings, client, row)
        except Exception:  # noqa: BLE001 - DocuSign retries; the periodic check also catches up
            pass
    return {"ok": True}
