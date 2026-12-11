"""Add student gaze calibration table, alert sound prefs, and telemetry persistence columns.

Revision ID: 0008_gaze_calibration_alerts
Revises: 0007_profile_parent_email
Create Date: 2026-12-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_gaze_calibration_alerts"
down_revision: Union[str, Sequence[str], None] = "0007_profile_parent_email"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "student_profiles",
        sa.Column("alert_sound_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "student_profiles",
        sa.Column("alert_volume", sa.Float(), server_default="0.85", nullable=False),
    )

    op.add_column("attention_samples", sa.Column("gaze_state", sa.String(length=60), nullable=True))
    op.add_column("attention_samples", sa.Column("head_pose_state", sa.String(length=60), nullable=True))
    op.add_column("attention_samples", sa.Column("detection_confidence", sa.Float(), nullable=True))
    op.add_column("attention_samples", sa.Column("calibration_version", sa.Integer(), nullable=True))
    op.add_column("attention_samples", sa.Column("model_version", sa.String(length=80), nullable=True))

    op.add_column("distraction_events", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("distraction_events", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("distraction_events", sa.Column("calibration_version", sa.Integer(), nullable=True))
    op.add_column("distraction_events", sa.Column("model_version", sa.String(length=80), nullable=True))

    op.create_table(
        "student_gaze_calibrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("calibration_version", sa.Integer(), nullable=False),
        sa.Column("baseline_gaze_x", sa.Float(), nullable=False),
        sa.Column("baseline_gaze_y", sa.Float(), nullable=False),
        sa.Column("left_gaze_x", sa.Float(), nullable=False),
        sa.Column("right_gaze_x", sa.Float(), nullable=False),
        sa.Column("up_gaze_y", sa.Float(), nullable=False),
        sa.Column("down_gaze_y", sa.Float(), nullable=False),
        sa.Column("baseline_yaw_deg", sa.Float(), nullable=False),
        sa.Column("baseline_pitch_deg", sa.Float(), nullable=False),
        sa.Column("yaw_threshold_deg", sa.Float(), nullable=False),
        sa.Column("pitch_down_threshold_deg", sa.Float(), nullable=False),
        sa.Column("pitch_up_threshold_deg", sa.Float(), nullable=False),
        sa.Column("ear_open_baseline", sa.Float(), nullable=False),
        sa.Column("ear_closed_threshold", sa.Float(), nullable=False),
        sa.Column("lighting_note", sa.String(length=80), nullable=False),
        sa.Column("sample_counts_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id"),
    )
    op.create_index(
        op.f("ix_student_gaze_calibrations_student_id"),
        "student_gaze_calibrations",
        ["student_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_student_gaze_calibrations_student_id"), table_name="student_gaze_calibrations")
    op.drop_table("student_gaze_calibrations")

    op.drop_column("distraction_events", "model_version")
    op.drop_column("distraction_events", "calibration_version")
    op.drop_column("distraction_events", "ended_at")
    op.drop_column("distraction_events", "started_at")

    op.drop_column("attention_samples", "model_version")
    op.drop_column("attention_samples", "calibration_version")
    op.drop_column("attention_samples", "detection_confidence")
    op.drop_column("attention_samples", "head_pose_state")
    op.drop_column("attention_samples", "gaze_state")

    op.drop_column("student_profiles", "alert_volume")
    op.drop_column("student_profiles", "alert_sound_enabled")
