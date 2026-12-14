from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.models.notification import EmailDeliveryStatus, EmailReportType
from app.schemas.analytics import (
    PerformanceAnalyticsOut,
    SubjectPerformanceOut,
    TopicPerformanceOut,
)
from app.schemas.session import SessionOut


class EmailDeliveryLogOut(BaseModel):
    id: UUID
    parent_id: UUID | None = None
    student_id: UUID
    recipient_email: EmailStr
    report_type: EmailReportType
    subject_line: str
    status: EmailDeliveryStatus
    retry_count: int
    max_retries: int
    next_retry_at: datetime | None = None
    has_pdf_attachment: bool = False
    last_error: str | None = None
    sent_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class EmailDeliveryDetailOut(EmailDeliveryLogOut):
    body_html: str
    body_text: str


class ParentEmailPreferencesOut(BaseModel):
    email: EmailStr
    email_verified: bool
    email_frequency: str
    daily_summary_enabled: bool
    weekly_summary_enabled: bool
    receive_email_reports_any_link: bool


class ParentEmailOtpVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ParentEmailPreferencesUpdate(BaseModel):
    email_frequency: str | None = Field(
        default=None,
        pattern="^(immediate_and_daily|daily|weekly|unsubscribed)$",
    )
    daily_summary_enabled: bool | None = None
    weekly_summary_enabled: bool | None = None
    receive_email_reports_all_links: bool | None = None


class ParentStudentOverviewOut(BaseModel):
    student_id: UUID
    full_name: str
    email: EmailStr
    education_level: str
    curriculum: str
    course: str
    relationship_label: str
    receive_email_reports: bool
    total_sessions: int
    total_study_minutes: float
    average_attention_score: float | None
    average_quiz_percentage: float | None


class ParentalControlSettingsOut(BaseModel):
    student_id: UUID
    receive_email_reports: bool
    enforce_screen_pinning: bool
    max_daily_study_minutes: int
    distraction_alert_threshold: int
    notify_on_distraction_beep: bool
    allowed_study_start_hour: int
    allowed_study_end_hour: int


class ParentalControlSettingsUpdate(BaseModel):
    receive_email_reports: bool | None = None
    enforce_screen_pinning: bool | None = None
    max_daily_study_minutes: int | None = Field(default=None, ge=15, le=720)
    distraction_alert_threshold: int | None = Field(default=None, ge=1, le=5)
    notify_on_distraction_beep: bool | None = None
    allowed_study_start_hour: int | None = Field(default=None, ge=0, le=23)
    allowed_study_end_hour: int | None = Field(default=None, ge=0, le=23)


class ParentStudentReportOut(BaseModel):
    overview: ParentStudentOverviewOut
    recent_sessions: list[SessionOut]
    recent_quizzes: list[dict]
    weak_topics: list[dict]
    analytics_daily: PerformanceAnalyticsOut
    analytics_weekly: PerformanceAnalyticsOut
    subject_performance: list[SubjectPerformanceOut] = []
    topic_performance: list[TopicPerformanceOut] = []
    strong_subjects: list[str] = []
    weak_subjects: list[str] = []
    total_correct_answers: int = 0
    total_incorrect_answers: int = 0
    learning_improvement_pct: float | None = None
    parent_email_verified: bool = False
    email_frequency: str = "immediate_and_daily"
    recent_distractions: list[dict] = []
    parental_controls: ParentalControlSettingsOut
    email_logs: list[EmailDeliveryLogOut]


class TriggerSummaryRequest(BaseModel):
    report_type: EmailReportType = Field(
        default=EmailReportType.DAILY_SUMMARY,
        description="daily_summary, weekly_summary, or monthly_summary",
    )
