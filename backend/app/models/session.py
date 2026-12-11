import enum
import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Enum, Float, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import utc_now


class SessionStatus(str, enum.Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ABORTED = "aborted"


class StudySession(Base):
    __tablename__ = "study_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("subjects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
    )
    chapter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    scheduled_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    planned_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, values_callable=lambda obj: [e.value for e in obj]),
        default=SessionStatus.ACTIVE,
        nullable=False,
    )
    lock_mode_requested: Mapped[str] = mapped_column(String(40), default="screen_pinning", nullable=False)
    lock_mode_actual: Mapped[str] = mapped_column(String(40), default="none", nullable=False)
    average_attention_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    distraction_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    warning_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    beep_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attention_samples: Mapped[list["AttentionSample"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    distraction_events: Mapped[list["DistractionEvent"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class AttentionSample(Base):
    __tablename__ = "attention_samples"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("study_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    attention_score: Mapped[float] = mapped_column(Float, nullable=False)
    state_label: Mapped[str] = mapped_column(String(60), nullable=False)
    face_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    eyes_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    center_offset: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    audio_level_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    gaze_state: Mapped[str | None] = mapped_column(String(60), nullable=True)
    head_pose_state: Mapped[str | None] = mapped_column(String(60), nullable=True)
    detection_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibration_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    features_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    session: Mapped["StudySession"] = relationship(back_populates="attention_samples")


class DistractionEvent(Base):
    __tablename__ = "distraction_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("study_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    warning_level: Mapped[int] = mapped_column(Integer, nullable=False)
    beep_triggered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attention_score: Mapped[float] = mapped_column(Float, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calibration_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(80), nullable=True)

    session: Mapped["StudySession"] = relationship(back_populates="distraction_events")


class StudentGazeCalibration(Base):
    __tablename__ = "student_gaze_calibrations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    calibration_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    baseline_gaze_x: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    baseline_gaze_y: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    left_gaze_x: Mapped[float] = mapped_column(Float, default=-0.30, nullable=False)
    right_gaze_x: Mapped[float] = mapped_column(Float, default=0.30, nullable=False)
    up_gaze_y: Mapped[float] = mapped_column(Float, default=-0.30, nullable=False)
    down_gaze_y: Mapped[float] = mapped_column(Float, default=0.30, nullable=False)
    baseline_yaw_deg: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    baseline_pitch_deg: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    yaw_threshold_deg: Mapped[float] = mapped_column(Float, default=18.0, nullable=False)
    pitch_down_threshold_deg: Mapped[float] = mapped_column(Float, default=16.0, nullable=False)
    pitch_up_threshold_deg: Mapped[float] = mapped_column(Float, default=-18.0, nullable=False)
    ear_open_baseline: Mapped[float] = mapped_column(Float, default=0.28, nullable=False)
    ear_closed_threshold: Mapped[float] = mapped_column(Float, default=0.21, nullable=False)
    lighting_note: Mapped[str] = mapped_column(String(80), default="normal", nullable=False)
    sample_counts_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
