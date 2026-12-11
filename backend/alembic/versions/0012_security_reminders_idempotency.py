"""Add account security, password reset OTP, smart reminder preferences, and notification dedup columns.

Revision ID: 0012_security_reminders_idempotency
Revises: 0011_student_registration_otp
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_security_and_reminders"
down_revision: Union[str, Sequence[str], None] = "0011_student_registration_otp"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE emailreporttype ADD VALUE IF NOT EXISTS 'password_reset'")

    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("users", sa.Column("password_reset_otp_hash", sa.String(length=128), nullable=True))
    op.add_column(
        "users",
        sa.Column("password_reset_otp_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("password_reset_otp_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("password_reset_last_sent_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "notification_logs",
        sa.Column("dedup_key", sa.String(length=180), nullable=True),
    )
    op.create_index(op.f("ix_notification_logs_dedup_key"), "notification_logs", ["dedup_key"], unique=False)

    op.add_column(
        "notification_preferences",
        sa.Column("goal_reminders_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("missed_session_reminders_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("quiet_hours_enabled", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("quiet_hours_start", sa.Integer(), server_default="22", nullable=False),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("quiet_hours_end", sa.Integer(), server_default="7", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("notification_preferences", "quiet_hours_end")
    op.drop_column("notification_preferences", "quiet_hours_start")
    op.drop_column("notification_preferences", "quiet_hours_enabled")
    op.drop_column("notification_preferences", "missed_session_reminders_enabled")
    op.drop_column("notification_preferences", "goal_reminders_enabled")

    op.drop_index(op.f("ix_notification_logs_dedup_key"), table_name="notification_logs")
    op.drop_column("notification_logs", "dedup_key")

    op.drop_column("users", "password_reset_last_sent_at")
    op.drop_column("users", "password_reset_otp_attempts")
    op.drop_column("users", "password_reset_otp_expires_at")
    op.drop_column("users", "password_reset_otp_hash")
    op.drop_column("users", "token_version")
