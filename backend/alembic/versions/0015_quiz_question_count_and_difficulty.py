"""Support multiple quiz sizes per session and persist question difficulty.

Revision ID: 0015_quiz_size_difficulty
Revises: 0014_otp_body_redaction
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0015_quiz_size_difficulty"
down_revision: Union[str, Sequence[str], None] = "0014_otp_body_redaction"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for constraint in inspector.get_unique_constraints("quizzes"):
        if constraint.get("column_names") == ["session_id"]:
            op.drop_constraint(constraint["name"], "quizzes", type_="unique")

    op.create_index(op.f("ix_quizzes_session_id"), "quizzes", ["session_id"], unique=False)
    op.create_unique_constraint(
        "uq_quizzes_session_question_count",
        "quizzes",
        ["session_id", "total_questions"],
    )
    op.add_column(
        "quiz_questions",
        sa.Column("difficulty", sa.String(length=20), server_default="medium", nullable=False),
    )
    op.alter_column("quiz_questions", "difficulty", server_default=None)


def downgrade() -> None:
    op.drop_column("quiz_questions", "difficulty")
    op.drop_constraint(
        "uq_quizzes_session_question_count",
        "quizzes",
        type_="unique",
    )
    op.drop_index(op.f("ix_quizzes_session_id"), table_name="quizzes")
    op.create_unique_constraint("uq_quizzes_session_id", "quizzes", ["session_id"])
