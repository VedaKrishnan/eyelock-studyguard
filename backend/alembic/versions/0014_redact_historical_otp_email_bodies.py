"""Redact historical OTP values from persisted email delivery logs.

Revision ID: 0014_otp_body_redaction
Revises: 0013_webauthn_and_theme_pref
Create Date: 2026-12-13
"""

import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_otp_body_redaction"
down_revision: Union[str, Sequence[str], None] = "0013_webauthn_and_theme_pref"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SIX_DIGIT_CODE = re.compile(r"(?<!\d)\d{6}(?!\d)")


def upgrade() -> None:
    connection = op.get_bind()
    logs = connection.execute(
        sa.text(
            "SELECT id, body_html, body_text FROM email_delivery_logs "
            "WHERE report_type IN ('student_verification', 'password_reset')"
        )
    ).mappings().all()
    for log in logs:
        body_html = _SIX_DIGIT_CODE.sub("[redacted]", log["body_html"] or "")
        body_text = _SIX_DIGIT_CODE.sub("[redacted]", log["body_text"] or "")
        if body_html != log["body_html"] or body_text != log["body_text"]:
            connection.execute(
                sa.text(
                    "UPDATE email_delivery_logs SET body_html = :body_html, body_text = :body_text "
                    "WHERE id = :id"
                ),
                {"id": log["id"], "body_html": body_html, "body_text": body_text},
            )


def downgrade() -> None:
    pass
