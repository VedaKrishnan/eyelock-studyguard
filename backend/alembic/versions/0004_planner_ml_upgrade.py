"""Add planner ML academic fields, timetable slots, skipped status, and mock_test_results table.

Revision ID: 0004_planner_ml_upgrade
Revises: 0003_chat_sources
Create Date: 2026-12-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_planner_ml_upgrade"
down_revision: Union[str, Sequence[str], None] = "0003_chat_sources"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE taskstatus ADD VALUE IF NOT EXISTS 'skipped'")

    op.add_column("subjects", sa.Column("total_syllabus_units", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("subjects", sa.Column("completed_syllabus_pct", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("subjects", sa.Column("previous_exam_marks", sa.Float(), nullable=True))
    op.add_column("subjects", sa.Column("confidence_rating", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("subjects", sa.Column("revision_required_count", sa.Integer(), nullable=False, server_default="2"))
    op.add_column("subjects", sa.Column("revisions_completed", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("subjects", sa.Column("predicted_marks", sa.Float(), nullable=True))
    op.add_column("subjects", sa.Column("proficiency_label", sa.String(length=24), nullable=True))
    op.add_column("subjects", sa.Column("cluster_pattern", sa.String(length=48), nullable=True))

    op.add_column("study_tasks", sa.Column("start_time_str", sa.String(length=10), nullable=False, server_default="16:00"))
    op.add_column("study_tasks", sa.Column("end_time_str", sa.String(length=10), nullable=False, server_default="16:45"))
    op.add_column("study_tasks", sa.Column("task_kind", sa.String(length=24), nullable=False, server_default="study"))

    op.create_table(
        "mock_test_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("max_score", sa.Float(), nullable=False),
        sa.Column("percentage", sa.Float(), nullable=False),
        sa.Column("taken_date", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("weak_topic_notes", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_mock_test_results_student_id"), "mock_test_results", ["student_id"], unique=False)
    op.create_index(op.f("ix_mock_test_results_subject_id"), "mock_test_results", ["subject_id"], unique=False)
    op.create_index(op.f("ix_mock_test_results_taken_date"), "mock_test_results", ["taken_date"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_mock_test_results_taken_date"), table_name="mock_test_results")
    op.drop_index(op.f("ix_mock_test_results_subject_id"), table_name="mock_test_results")
    op.drop_index(op.f("ix_mock_test_results_student_id"), table_name="mock_test_results")
    op.drop_table("mock_test_results")

    op.drop_column("study_tasks", "task_kind")
    op.drop_column("study_tasks", "end_time_str")
    op.drop_column("study_tasks", "start_time_str")

    op.drop_column("subjects", "cluster_pattern")
    op.drop_column("subjects", "proficiency_label")
    op.drop_column("subjects", "predicted_marks")
    op.drop_column("subjects", "revisions_completed")
    op.drop_column("subjects", "revision_required_count")
    op.drop_column("subjects", "confidence_rating")
    op.drop_column("subjects", "previous_exam_marks")
    op.drop_column("subjects", "completed_syllabus_pct")
    op.drop_column("subjects", "total_syllabus_units")
