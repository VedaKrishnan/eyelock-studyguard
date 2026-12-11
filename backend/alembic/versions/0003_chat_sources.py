"""Persist RAG sources_used on chat_messages.

Revision ID: 0003_chat_sources
Revises: 0002_recovery_rag_controls
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_chat_sources"
down_revision: Union[str, Sequence[str], None] = "0002_recovery_rag_controls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column("sources_json", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "sources_json")
