"""Add interactive exam attempts, unanswered metrics, and exam completion email logs.

Revision ID: 0009_exam_completion_email
Revises: 0008_gaze_calibration_alerts
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_exam_completion_email"
down_revision: Union[str, Sequence[str], None] = "0008_gaze_calibration_alerts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE emailreporttype ADD VALUE IF NOT EXISTS 'exam_completion'")
            op.execute("ALTER TYPE emaildeliverystatus ADD VALUE IF NOT EXISTS 'skipped'")

    op.add_column("quizzes", sa.Column("unanswered_count", sa.Integer(), nullable=True))

    op.add_column(
        "mock_test_results",
        sa.Column("chapter_name", sa.String(length=200), server_default="", nullable=False),
    )
    op.add_column("mock_test_results", sa.Column("total_questions", sa.Integer(), nullable=True))
    op.add_column("mock_test_results", sa.Column("correct_answers", sa.Integer(), nullable=True))
    op.add_column("mock_test_results", sa.Column("incorrect_answers", sa.Integer(), nullable=True))
    op.add_column("mock_test_results", sa.Column("unanswered_questions", sa.Integer(), nullable=True))
    op.add_column("mock_test_results", sa.Column("time_taken_seconds", sa.Integer(), nullable=True))

    op.add_column(
        "email_delivery_logs",
        sa.Column("exam_submission_id", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "email_delivery_logs",
        sa.Column("source_type", sa.String(length=40), nullable=True),
    )
    op.add_column(
        "email_delivery_logs",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_email_delivery_logs_exam_submission_id"),
        "email_delivery_logs",
        ["exam_submission_id"],
        unique=False,
    )

    op.create_table(
        "exam_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("student_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("subject_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("exam_schedule_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("mock_test_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=220), nullable=False),
        sa.Column("chapter_name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("generator_model", sa.String(length=80), nullable=False),
        sa.Column("total_questions", sa.Integer(), nullable=False),
        sa.Column("correct_answers", sa.Integer(), nullable=False),
        sa.Column("incorrect_answers", sa.Integer(), nullable=False),
        sa.Column("unanswered_questions", sa.Integer(), nullable=False),
        sa.Column("total_marks", sa.Float(), nullable=False),
        sa.Column("marks_obtained", sa.Float(), nullable=True),
        sa.Column("percentage", sa.Float(), nullable=True),
        sa.Column("time_taken_seconds", sa.Integer(), nullable=True),
        sa.Column("performance_summary", sa.Text(), nullable=False),
        sa.Column("improvement_areas_json", sa.JSON(), nullable=False),
        sa.Column("recommended_topics_json", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["exam_schedule_id"], ["exam_schedules.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mock_test_id"], ["mock_test_results.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_exam_attempts_student_id"), "exam_attempts", ["student_id"], unique=False)
    op.create_index(op.f("ix_exam_attempts_subject_id"), "exam_attempts", ["subject_id"], unique=False)

    op.create_table(
        "exam_attempt_questions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("attempt_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("question_index", sa.Integer(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("topic_label", sa.String(length=160), nullable=False),
        sa.Column("options_json", sa.JSON(), nullable=False),
        sa.Column("correct_index", sa.Integer(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("student_answer_index", sa.Integer(), nullable=True),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(["attempt_id"], ["exam_attempts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_exam_attempt_questions_attempt_id"),
        "exam_attempt_questions",
        ["attempt_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_exam_attempt_questions_attempt_id"), table_name="exam_attempt_questions")
    op.drop_table("exam_attempt_questions")

    op.drop_index(op.f("ix_exam_attempts_subject_id"), table_name="exam_attempts")
    op.drop_index(op.f("ix_exam_attempts_student_id"), table_name="exam_attempts")
    op.drop_table("exam_attempts")

    op.drop_index(op.f("ix_email_delivery_logs_exam_submission_id"), table_name="email_delivery_logs")
    op.drop_column("email_delivery_logs", "updated_at")
    op.drop_column("email_delivery_logs", "source_type")
    op.drop_column("email_delivery_logs", "exam_submission_id")

    op.drop_column("mock_test_results", "time_taken_seconds")
    op.drop_column("mock_test_results", "unanswered_questions")
    op.drop_column("mock_test_results", "incorrect_answers")
    op.drop_column("mock_test_results", "correct_answers")
    op.drop_column("mock_test_results", "total_questions")
    op.drop_column("mock_test_results", "chapter_name")

    op.drop_column("quizzes", "unanswered_count")
