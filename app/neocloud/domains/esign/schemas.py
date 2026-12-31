from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ConnectionIn(BaseModel):
    environment: Literal["demo", "production"] = "demo"
    integration_key: str = Field(..., min_length=1, max_length=64)
    user_id: str = Field(..., min_length=1, max_length=64)
    account_id: str = Field(..., min_length=1, max_length=64)
    private_key: str | None = Field(default=None, max_length=8000)  # kept when left empty on an update
    signer_name: str = Field(..., min_length=1, max_length=255)
    signer_email: EmailStr


class ConnectionOut(BaseModel):
    configured: bool
    environment: str | None = None
    integration_key: str | None = None
    user_id: str | None = None
    account_id: str | None = None
    has_key: bool = False
    signer_name: str | None = None
    signer_email: str | None = None
    connected_at: datetime | None = None
    last_error: str | None = None
    needs_consent: bool = False
    consent_url: str | None = None
    webhook_note: str = "DocuSign reports back to this CRM by itself (each envelope carries its own private webhook link)."


class SignerIn(BaseModel):
    role: Literal["tensorbay", "counterparty", "escrow_agent"]
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr


class SendIn(BaseModel):
    signers: list[SignerIn] = Field(..., min_length=1, max_length=5)


class Plan(BaseModel):
    """Who has to sign this document and who is suggested for each role."""

    roles: list[str]
    suggestions: dict[str, dict[str, str]]
    appended_signature_page: bool = False
    placeholders: list[str] = []  # fields still blank in the document, e.g. "[address]"
    stale_signatory: bool = False  # generated before the signatory change: generate it again


class EnvelopeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_type: str
    source_id: str
    title: str
    file_name: str
    envelope_id: str | None
    status: str
    signers: list[dict] | None
    sent_at: datetime | None
    completed_at: datetime | None
    declined_reason: str | None
    has_signed_copy: bool = False
    drive_url: str | None
    drive_error: str | None
    error: str | None
    created_at: datetime
    created_by: str | None
