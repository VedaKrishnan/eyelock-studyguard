"""Add student registration email OTP columns on users and verification report enum.

Revision ID: 0011_student_registration_otp
Revises: 0010_parent_email_verification
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_student_registration_otp"
down_revision: Union[str, Sequence[str], None] = "0010_parent_email_verification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE emailreporttype ADD VALUE IF NOT EXISTS 'student_verification'")

    op.add_column("users", sa.Column("email_otp_hash", sa.String(length=128), nullable=True))
    op.add_column("users", sa.Column("email_otp_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column("email_otp_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("users", sa.Column("email_otp_last_sent_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "email_otp_last_sent_at")
    op.drop_column("users", "email_otp_attempts")
    op.drop_column("users", "email_otp_expires_at")
    op.drop_column("users", "email_otp_hash")
