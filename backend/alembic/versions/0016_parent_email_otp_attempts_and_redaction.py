"""Track parent-email OTP attempts and redact stored verification bodies.

Revision ID: 0016_parent_email_otp_attempts
Revises: 0015_quiz_size_difficulty
Create Date: 2026-12-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0016_parent_email_otp_attempts"
down_revision: Union[str, Sequence[str], None] = "0015_quiz_size_difficulty"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "student_profiles",
        sa.Column(
            "parent_email_otp_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.execute(
        sa.text(
            "UPDATE email_delivery_logs "
            "SET body_html = 'Parent verification email body redacted.', "
            "body_text = 'Parent verification email body redacted.' "
            "WHERE report_type = 'parent_verification'"
        )
    )


def downgrade() -> None:
    op.drop_column("student_profiles", "parent_email_otp_attempts")
