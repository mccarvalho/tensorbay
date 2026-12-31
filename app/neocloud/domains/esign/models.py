"""E-signature (DocuSign): the account connection and one envelope per document sent for signature."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, Boolean, DateTime, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from neocloud.db.base import AuditMixin, Base, UUIDMixin


class EnvelopeStatus(StrEnum):
    SENT = "SENT"
    DELIVERED = "DELIVERED"  # a signer opened it
    COMPLETED = "COMPLETED"  # everybody signed
    DECLINED = "DECLINED"
    VOIDED = "VOIDED"
    FAILED = "FAILED"  # DocuSign refused it


OPEN_STATUSES = (EnvelopeStatus.SENT, EnvelopeStatus.DELIVERED)


class EsignConnection(Base, UUIDMixin, AuditMixin):
    """The DocuSign account (one row). The RSA private key is encrypted like the Gmail refresh tokens."""

    __tablename__ = "esign_connections"

    environment: Mapped[str] = mapped_column(String(16), nullable=False, default="demo")  # demo | production
    integration_key: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    private_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Who signs for TensorBay on every document.
    signer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    signer_email: Mapped[str] = mapped_column(String(320), nullable=False)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    connected_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    needs_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())


class SignatureEnvelope(Base, UUIDMixin, AuditMixin):
    __tablename__ = "signature_envelopes"

    source_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # document | referral
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sent_s3_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)  # the DOCX exactly as sent
    envelope_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=EnvelopeStatus.SENT, index=True)
    # [{"role", "name", "email", "status", "signed_at"}]
    signers: Mapped[list | None] = mapped_column(JSON, nullable=True)
    webhook_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    declined_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    signed_s3_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    certificate_s3_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    drive_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    drive_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    opportunity_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
