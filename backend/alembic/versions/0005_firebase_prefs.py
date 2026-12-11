"""Add notification_preferences table for FCM consent and per-category opt-in.

Revision ID: 0005_firebase_prefs
Revises: 0004_planner_ml_upgrade
Create Date: 2026-12-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_firebase_prefs"
down_revision: Union[str, Sequence[str], None] = "0004_planner_ml_upgrade"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("push_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("study_reminders_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("exam_reminders_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("mock_reminders_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("parent_report_alerts_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("attention_alerts_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("firestore_sync_consent", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(
        op.f("ix_notification_preferences_user_id"),
        "notification_preferences",
        ["user_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_notification_preferences_user_id"), table_name="notification_preferences")
    op.drop_table("notification_preferences")
