"""Add parent email verification columns on student_profiles and verification report enum.

Revision ID: 0010_parent_email_verification
Revises: 0009_exam_completion_email
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_parent_email_verification"
down_revision: Union[str, Sequence[str], None] = "0009_exam_completion_email"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE emailreporttype ADD VALUE IF NOT EXISTS 'parent_verification'")

    op.add_column(
        "student_profiles",
        sa.Column(
            "parent_email_verified",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.add_column(
        "student_profiles",
        sa.Column("parent_email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "student_profiles",
        sa.Column("parent_email_otp_hash", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "student_profiles",
        sa.Column("parent_email_otp_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "student_profiles",
        sa.Column("parent_email_token_hash", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "student_profiles",
        sa.Column("parent_email_last_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("student_profiles", "parent_email_last_sent_at")
    op.drop_column("student_profiles", "parent_email_token_hash")
    op.drop_column("student_profiles", "parent_email_otp_expires_at")
    op.drop_column("student_profiles", "parent_email_otp_hash")
    op.drop_column("student_profiles", "parent_email_verified_at")
    op.drop_column("student_profiles", "parent_email_verified")
