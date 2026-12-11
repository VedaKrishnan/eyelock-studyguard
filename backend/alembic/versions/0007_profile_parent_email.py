"""Add student_profiles.parent_email and nullable email_delivery_logs.parent_id.

Revision ID: 0007_profile_parent_email
Revises: 0006_quiz_and_email
Create Date: 2026-12-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_profile_parent_email"
down_revision: Union[str, Sequence[str], None] = "0006_quiz_and_email"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "student_profiles",
        sa.Column("parent_email", sa.String(length=255), nullable=True),
    )
    op.alter_column(
        "email_delivery_logs",
        "parent_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "email_delivery_logs",
        "parent_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.drop_column("student_profiles", "parent_email")
