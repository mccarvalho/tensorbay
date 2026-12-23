"""Email sync API: mailboxes (admin) and the unmatched-email triage queue."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neocloud.audit.service import record_audit
from neocloud.auth.dependencies import CurrentUser, require_permission
from neocloud.auth.rbac import Permission
from neocloud.core.config import Settings, get_settings
from neocloud.db.session import get_session
from neocloud.domains.customers.models import Activity, ActivityType, Contact, Customer
from neocloud.domains.emailsync import oauth, service
from neocloud.domains.emailsync.gmail import make_reader
from neocloud.domains.emailsync.models import Mailbox, UnmatchedEmail, UnmatchedStatus
from neocloud.domains.emailsync.schemas import (
    MailboxCreate,
    ConnectComplete,
    ConnectStart,
    MailboxRead,
    MailboxUpdate,
    SyncRunResult,
    SyncStatus,
    UnmatchedAssign,
    UnmatchedRead,
)

router = APIRouter(prefix="/email-sync", tags=["Email sync"])

Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[CurrentUser, Depends(require_permission(Permission.USER_ADMIN))]
Reader = Annotated[CurrentUser, Depends(require_permission(Permission.CUSTOMER_READ))]
Writer = Annotated[CurrentUser, Depends(require_permission(Permission.CUSTOMER_WRITE))]


# --------------------------------------------------------------------------- #
# Mailboxes (admin)
# --------------------------------------------------------------------------- #
@router.get("/status", response_model=SyncStatus)
async def sync_status(
    session: Session, _user: Reader, settings: Annotated[Settings, Depends(get_settings)]
):
    boxes = (await session.execute(select(Mailbox).order_by(Mailbox.address))).scalars().all()
    pending = (
        await session.execute(
            select(func.count(UnmatchedEmail.id)).where(
                UnmatchedEmail.status == UnmatchedStatus.PENDING
            )
        )
    ).scalar_one()
    return SyncStatus(
        configured=oauth.is_configured(settings),
        redirect_uri=oauth.redirect_uri(settings),
        mailboxes=list(boxes),
        pending_unmatched=pending,
    )


@router.post("/mailboxes", response_model=MailboxRead, status_code=status.HTTP_201_CREATED)
async def add_mailbox(payload: MailboxCreate, session: Session, user: Admin):
    address = str(payload.address).strip().lower()
    if (await session.execute(select(Mailbox.id).where(Mailbox.address == address))).first():
        raise HTTPException(status_code=409, detail="Mailbox already added")
    mb = Mailbox(
        address=address,
        capture_unmatched=payload.capture_unmatched,
        referral_inbox=payload.referral_inbox,
        created_by=user.subject,
        updated_by=user.subject,
    )
    session.add(mb)
    await session.flush()
    await record_audit(
        session, action="create", entity_type="mailbox", entity_id=mb.id,
        actor=user.subject, new_value={"address": address},
    )
    await session.refresh(mb)
    return mb


@router.patch("/mailboxes/{mailbox_id}", response_model=MailboxRead)
async def update_mailbox(mailbox_id: str, payload: MailboxUpdate, session: Session, user: Admin):
    mb = await session.get(Mailbox, mailbox_id)
    if mb is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(mb, k, v)
    mb.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="update", entity_type="mailbox", entity_id=mb.id,
        actor=user.subject, new_value=changes,
    )
    await session.refresh(mb)
    return mb


@router.delete("/mailboxes/{mailbox_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_mailbox(mailbox_id: str, session: Session, user: Admin) -> None:
    mb = await session.get(Mailbox, mailbox_id)
    if mb is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    await session.delete(mb)
    await record_audit(
        session, action="delete", entity_type="mailbox", entity_id=mailbox_id, actor=user.subject
    )


@router.post("/mailboxes/{mailbox_id}/sync", response_model=SyncRunResult)
async def sync_now(
    mailbox_id: str,
    session: Session,
    _user: Admin,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Run a sync for one mailbox right now (also a connectivity test)."""
    mb = await session.get(Mailbox, mailbox_id)
    if mb is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    if not oauth.is_configured(settings):
        raise HTTPException(status_code=409, detail="Google OAuth is not configured yet")
    reader = make_reader(settings, mb)
    if reader is None:
        raise HTTPException(
            status_code=409,
            detail="Mailbox is not connected. Use Connect Gmail first."
            if not mb.connected
            else "Google access was revoked. Reconnect this mailbox.",
        )
    res = await service.sync_mailbox(session, reader, mb, settings)
    return SyncRunResult(
        mailbox=mb.address, logged=res.logged, unmatched=res.unmatched,
        skipped=res.skipped, error=mb.last_error,
    )


# --------------------------------------------------------------------------- #
# Connect / disconnect a mailbox (Google OAuth)
# --------------------------------------------------------------------------- #
@router.post("/mailboxes/{mailbox_id}/connect", response_model=ConnectStart)
async def start_connect(
    mailbox_id: str,
    session: Session,
    user: Admin,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Begin connecting a mailbox: returns the Google consent URL to send the
    browser to. The person signing in must be the mailbox owner."""
    mb = await session.get(Mailbox, mailbox_id)
    if mb is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    if not oauth.is_configured(settings):
        raise HTTPException(status_code=409, detail="Google OAuth is not configured yet")
    state = oauth.make_state(settings, mb.id, user.subject)
    return ConnectStart(authorization_url=oauth.authorization_url(settings, mb.address, state))


@router.post("/oauth/callback")
async def finish_connect(
    payload: ConnectComplete,
    session: Session,
    user: Admin,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Called by the frontend after Google redirects back with ``code`` + ``state``.

    One Google redirect URI serves every Google connection; the signed state says
    which one this is (a mailbox, or the Drive used to file documents)."""
    try:
        kind, target = oauth.parse_state_kind(settings, payload.state, user.subject)
    except oauth.OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if kind == oauth.KIND_DRIVE:
        from neocloud.domains.drive.router import complete_connect

        try:
            st = await complete_connect(session, settings, user, payload.code)
        except oauth.OAuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"kind": "drive", "address": st.account_email, **st.model_dump(mode="json")}
    out = await _finish_mailbox(session, settings, user, payload, target)
    return {"kind": "mailbox", **MailboxRead.model_validate(out).model_dump(mode="json")}


async def _grant_in_use(session: AsyncSession, email: str, except_mailbox: str | None = None) -> bool:
    """True if another connection relies on this Google account's grant.

    Revoking a token at Google revokes the whole grant for that account + OAuth
    client, so it would also cut any other mailbox or the Drive connection."""
    from neocloud.domains.drive.service import get_connection

    email = email.lower()
    boxes = (await session.execute(select(Mailbox).where(func.lower(Mailbox.address) == email))).scalars().all()
    if any(b.refresh_token_enc and b.id != except_mailbox for b in boxes):
        return True
    drive = await get_connection(session)
    return bool(drive and drive.refresh_token_enc and drive.account_email.lower() == email)


async def _finish_mailbox(session, settings, user, payload, mailbox_id):  # noqa: ANN001, ANN202
    try:
        mb = await session.get(Mailbox, mailbox_id)
        if mb is None:
            raise oauth.OAuthError("That mailbox no longer exists.")
        result = await oauth.exchange_code(settings, payload.code)
        if result.email != mb.address.lower():
            # Revoke what we were just handed (wrong account), unless that account's
            # grant also powers another connection.
            if not await _grant_in_use(session, result.email):
                await oauth.revoke_token(result.refresh_token)
            raise oauth.OAuthError(
                f"You signed in as {result.email}, but this mailbox is {mb.address}. "
                "Sign in with the mailbox's own Google account."
            )
        mb.refresh_token_enc = oauth.encrypt_token(settings, result.refresh_token)
    except oauth.OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mb.connected_at = datetime.now(timezone.utc)
    mb.connected_by = user.email or user.subject
    mb.needs_reconnect = False
    mb.last_error = None
    mb.history_id = None  # fresh grant: start with a clean lookback
    mb.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="connect", entity_type="mailbox", entity_id=mb.id,
        actor=user.subject, new_value={"address": mb.address},
    )
    await session.refresh(mb)
    return mb


@router.post("/mailboxes/{mailbox_id}/disconnect", response_model=MailboxRead)
async def disconnect(
    mailbox_id: str,
    session: Session,
    user: Admin,
    settings: Annotated[Settings, Depends(get_settings)],
):
    mb = await session.get(Mailbox, mailbox_id)
    if mb is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    if mb.refresh_token_enc and not await _grant_in_use(session, mb.address, except_mailbox=mb.id):
        token = oauth.decrypt_token(settings, mb.refresh_token_enc)
        if token:
            await oauth.revoke_token(token)
    mb.refresh_token_enc = None
    mb.connected_at = None
    mb.connected_by = None
    mb.needs_reconnect = False
    mb.history_id = None
    mb.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="disconnect", entity_type="mailbox", entity_id=mb.id, actor=user.subject
    )
    await session.refresh(mb)
    return mb


# --------------------------------------------------------------------------- #
# Unmatched inbox
# --------------------------------------------------------------------------- #
@router.get("/unmatched", response_model=list[UnmatchedRead])
async def list_unmatched(
    session: Session,
    _user: Reader,
    status_filter: UnmatchedStatus = Query(default=UnmatchedStatus.PENDING, alias="status"),
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    stmt = (
        select(UnmatchedEmail)
        .where(UnmatchedEmail.status == status_filter)
        .order_by(UnmatchedEmail.sent_at.desc())
        .limit(limit)
    )
    return (await session.execute(stmt)).scalars().all()


async def _get_pending(session: AsyncSession, item_id: str) -> UnmatchedEmail:
    item = await session.get(UnmatchedEmail, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Email not found")
    if item.status != UnmatchedStatus.PENDING:
        raise HTTPException(status_code=409, detail=f"Email already {item.status.lower()}")
    return item


@router.post("/unmatched/{item_id}/assign", response_model=UnmatchedRead)
async def assign_unmatched(item_id: str, payload: UnmatchedAssign, session: Session, user: Writer):
    item = await _get_pending(session, item_id)
    customer = await session.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    externals = [a for a in item.external_addrs.split(",") if a]
    wanted = (str(payload.contact_email).lower() if payload.contact_email else None) or (
        externals[0] if externals else None
    )
    contact: Contact | None = None
    if wanted:
        contact = (
            await session.execute(
                select(Contact).where(
                    Contact.customer_id == customer.id, func.lower(Contact.email) == wanted
                )
            )
        ).scalars().first()
        if contact is None and payload.create_contact:
            contact = Contact(
                customer_id=customer.id,
                type=payload.contact_type,
                name=(payload.contact_name or wanted.split("@")[0]).strip(),
                role=(payload.contact_role or None),
                email=wanted,
                created_by=user.subject,
                updated_by=user.subject,
            )
            session.add(contact)
            await session.flush()

    dup = (
        await session.execute(
            select(Activity.id).where(
                Activity.customer_id == customer.id, Activity.external_id == item.message_id
            )
        )
    ).first()
    if dup is None:
        session.add(
            Activity(
                customer_id=customer.id,
                contact_id=contact.id if contact else None,
                type=ActivityType.EMAIL,
                subject=item.subject,
                notes=item.body_text,
                occurred_at=item.sent_at,
                source=service.SOURCE,
                direction=item.direction,
                external_id=item.message_id,
                created_by=user.subject,
                updated_by=user.subject,
            )
        )
    item.status = UnmatchedStatus.ASSIGNED
    item.resolved_customer_id = customer.id
    item.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="assign", entity_type="unmatched_email", entity_id=item.id,
        actor=user.subject, new_value={"customer_id": customer.id},
    )
    await session.refresh(item)
    return item


@router.post("/unmatched/{item_id}/dismiss", response_model=UnmatchedRead)
async def dismiss_unmatched(item_id: str, session: Session, user: Writer):
    item = await _get_pending(session, item_id)
    item.status = UnmatchedStatus.DISMISSED
    item.body_text = None  # not a customer email: don't keep the content around
    item.updated_by = user.subject
    await session.flush()
    await record_audit(
        session, action="dismiss", entity_type="unmatched_email", entity_id=item.id,
        actor=user.subject,
    )
    await session.refresh(item)
    return item
