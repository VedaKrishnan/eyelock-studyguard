"""Add missed content recovery, RAG learning materials, and parental control settings.

Revision ID: 0002_recovery_rag_controls
Revises: 0001_initial_schema
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_recovery_rag_controls"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "parent_student_links",
        sa.Column("enforce_screen_pinning", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "parent_student_links",
        sa.Column("max_daily_study_minutes", sa.Integer(), nullable=False, server_default="180"),
    )
    op.add_column(
        "parent_student_links",
        sa.Column("distraction_alert_threshold", sa.Integer(), nullable=False, server_default="3"),
    )
    op.add_column(
        "parent_student_links",
        sa.Column("notify_on_distraction_beep", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "parent_student_links",
        sa.Column("allowed_study_start_hour", sa.Integer(), nullable=False, server_default="6"),
    )
    op.add_column(
        "parent_student_links",
        sa.Column("allowed_study_end_hour", sa.Integer(), nullable=False, server_default="22"),
    )

    op.create_table(
        "learning_materials",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "student_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subject_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("subjects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "topic_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "session_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("study_sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("source_type", sa.String(length=40), nullable=False, server_default="study_material"),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_learning_materials_student_id", "learning_materials", ["student_id"])
    op.create_index("ix_learning_materials_subject_id", "learning_materials", ["subject_id"])
    op.create_index("ix_learning_materials_session_id", "learning_materials", ["session_id"])

    op.create_table(
        "session_content_segments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("study_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("start_offset_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("end_offset_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("average_attention_at_segment", sa.Float(), nullable=True),
        sa.Column("is_missed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_session_content_segments_session_id", "session_content_segments", ["session_id"])
    op.create_index("ix_session_content_segments_student_id", "session_content_segments", ["student_id"])

    op.create_table(
        "missed_content_recoveries",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("study_sessions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "student_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_available", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("missed_segments_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("recovery_summary", sa.Text(), nullable=False),
        sa.Column("missed_topics_json", sa.JSON(), nullable=False),
        sa.Column("generator_model", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_missed_content_recoveries_student_id", "missed_content_recoveries", ["student_id"])


def downgrade() -> None:
    op.drop_index("ix_missed_content_recoveries_student_id", table_name="missed_content_recoveries")
    op.drop_table("missed_content_recoveries")
    op.drop_index("ix_session_content_segments_student_id", table_name="session_content_segments")
    op.drop_index("ix_session_content_segments_session_id", table_name="session_content_segments")
    op.drop_table("session_content_segments")
    op.drop_index("ix_learning_materials_session_id", table_name="learning_materials")
    op.drop_index("ix_learning_materials_subject_id", table_name="learning_materials")
    op.drop_index("ix_learning_materials_student_id", table_name="learning_materials")
    op.drop_table("learning_materials")
    op.drop_column("parent_student_links", "allowed_study_end_hour")
    op.drop_column("parent_student_links", "allowed_study_start_hour")
    op.drop_column("parent_student_links", "notify_on_distraction_beep")
    op.drop_column("parent_student_links", "distraction_alert_threshold")
    op.drop_column("parent_student_links", "max_daily_study_minutes")
    op.drop_column("parent_student_links", "enforce_screen_pinning")
