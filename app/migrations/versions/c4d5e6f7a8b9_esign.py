"""E-signature (DocuSign): connection and envelopes

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
"""

import sqlalchemy as sa
from alembic import op

revision = "c4d5e6f7a8b9"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None

_DT = sa.DateTime(timezone=True)


def _audit() -> list[sa.Column]:
    return [
        sa.Column("created_at", _DT, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _DT, nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "esign_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("environment", sa.String(16), nullable=False),
        sa.Column("integration_key", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("private_key_enc", sa.Text(), nullable=True),
        sa.Column("signer_name", sa.String(255), nullable=False),
        sa.Column("signer_email", sa.String(320), nullable=False),
        sa.Column("connected_at", _DT, nullable=True),
        sa.Column("connected_by", sa.String(320), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("needs_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_audit(),
    )
    op.create_table(
        "signature_envelopes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("sent_s3_key", sa.String(1024), nullable=True),
        sa.Column("envelope_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("signers", sa.JSON(), nullable=True),
        sa.Column("webhook_token_hash", sa.String(64), nullable=True),
        sa.Column("sent_at", _DT, nullable=True),
        sa.Column("completed_at", _DT, nullable=True),
        sa.Column("declined_reason", sa.Text(), nullable=True),
        sa.Column("signed_s3_key", sa.String(1024), nullable=True),
        sa.Column("certificate_s3_key", sa.String(1024), nullable=True),
        sa.Column("drive_file_id", sa.String(128), nullable=True),
        sa.Column("drive_url", sa.String(1024), nullable=True),
        sa.Column("drive_error", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.String(36), nullable=True),
        sa.Column("opportunity_id", sa.String(36), nullable=True),
        *_audit(),
    )
    for col in ("source_type", "source_id", "envelope_id", "status", "customer_id", "opportunity_id"):
        op.create_index(f"ix_signature_envelopes_{col}", "signature_envelopes", [col])


def downgrade() -> None:
    op.drop_table("signature_envelopes")
    op.drop_table("esign_connections")
