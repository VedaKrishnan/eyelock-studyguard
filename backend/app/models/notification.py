import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.user import utc_now


class EmailReportType(str, enum.Enum):
    SESSION_REPORT = "session_report"
    QUIZ_RESULT = "quiz_result"
    EXAM_COMPLETION = "exam_completion"
    PARENT_VERIFICATION = "parent_verification"
    STUDENT_VERIFICATION = "student_verification"
    PASSWORD_RESET = "password_reset"
    DAILY_SUMMARY = "daily_summary"
    WEEKLY_SUMMARY = "weekly_summary"
    MONTHLY_SUMMARY = "monthly_summary"


class EmailDeliveryStatus(str, enum.Enum):
    PENDING = "pending"
    RETRYING = "retrying"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"
    SKIPPED_UNCONFIGURED = "skipped_unconfigured"


class EmailDeliveryLog(Base):
    __tablename__ = "email_delivery_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    report_type: Mapped[EmailReportType] = mapped_column(
        Enum(EmailReportType, values_callable=lambda obj: [e.value for e in obj]),
        nullable=False,
    )
    subject_line: Mapped[str] = mapped_column(String(255), nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[EmailDeliveryStatus] = mapped_column(
        Enum(EmailDeliveryStatus, values_callable=lambda obj: [e.value for e in obj]),
        default=EmailDeliveryStatus.PENDING,
        nullable=False,
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dedup_key: Mapped[str | None] = mapped_column(String(180), index=True, nullable=True)
    exam_submission_id: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    has_pdf_attachment: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    dedup_key: Mapped[str | None] = mapped_column(String(180), index=True, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    push_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    study_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    exam_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mock_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    parent_report_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    attention_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    firestore_sync_consent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_frequency: Mapped[str] = mapped_column(
        String(40), default="immediate_and_daily", server_default="immediate_and_daily", nullable=False
    )
    daily_summary_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    weekly_summary_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    goal_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    missed_session_reminders_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    quiet_hours_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    quiet_hours_start: Mapped[int] = mapped_column(Integer, default=22, server_default="22", nullable=False)
    quiet_hours_end: Mapped[int] = mapped_column(Integer, default=7, server_default="7", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
