"""MSA date on the opportunity; referral partner legal details on sales_reps

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
"""

import sqlalchemy as sa
from alembic import op

revision = "f0a1b2c3d4e5"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None

_REP_COLS = (("legal_name", 255), ("company_form", 128), ("jurisdiction", 255), ("registration_number", 128),
             ("registered_address", 1000), ("signatory_name", 255), ("signatory_title", 255), ("signatory_email", 320))


def upgrade() -> None:
    op.add_column("opportunities", sa.Column("msa_date", sa.Date(), nullable=True))
    for name, size in _REP_COLS:
        op.add_column("sales_reps", sa.Column(name, sa.String(size), nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_REP_COLS):
        op.drop_column("sales_reps", name)
    op.drop_column("opportunities", "msa_date")
