"""Add quiz evaluation metrics, email deduplication, PDF attachment flag, email verification, and frequency prefs.

Revision ID: 0006_quiz_metrics_and_email_prefs
Revises: 0005_firebase_prefs
Create Date: 2026-12-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_quiz_and_email"
down_revision: Union[str, Sequence[str], None] = "0005_firebase_prefs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("quizzes", sa.Column("correct_count", sa.Integer(), nullable=True))
    op.add_column("quizzes", sa.Column("incorrect_count", sa.Integer(), nullable=True))
    op.add_column("quizzes", sa.Column("completion_seconds", sa.Integer(), nullable=True))

    op.add_column(
        "email_delivery_logs",
        sa.Column("dedup_key", sa.String(length=180), nullable=True),
    )
    op.add_column(
        "email_delivery_logs",
        sa.Column("has_pdf_attachment", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_index(
        op.f("ix_email_delivery_logs_dedup_key"),
        "email_delivery_logs",
        ["dedup_key"],
        unique=False,
    )

    op.add_column(
        "notification_preferences",
        sa.Column(
            "email_frequency",
            sa.String(length=40),
            nullable=False,
            server_default="immediate_and_daily",
        ),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("daily_summary_enabled", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.add_column(
        "notification_preferences",
        sa.Column("weekly_summary_enabled", sa.Boolean(), nullable=False, server_default="true"),
    )

    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("users", "email_verified")

    op.drop_column("notification_preferences", "weekly_summary_enabled")
    op.drop_column("notification_preferences", "daily_summary_enabled")
    op.drop_column("notification_preferences", "email_frequency")

    op.drop_index(op.f("ix_email_delivery_logs_dedup_key"), table_name="email_delivery_logs")
    op.drop_column("email_delivery_logs", "has_pdf_attachment")
    op.drop_column("email_delivery_logs", "dedup_key")

    op.drop_column("quizzes", "completion_seconds")
    op.drop_column("quizzes", "incorrect_count")
    op.drop_column("quizzes", "correct_count")
