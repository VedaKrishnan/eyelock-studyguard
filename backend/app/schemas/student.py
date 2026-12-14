from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.academic import TaskStatus
from app.schemas.auth import LinkedAccountOut, UserOut


class StudentProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    education_level: str | None = Field(default=None, max_length=120)
    curriculum: str | None = Field(default=None, max_length=120)
    course: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=1000)
    daily_study_goal_minutes: int | None = Field(default=None, ge=15, le=720)
    parent_email: EmailStr | None = None
    alert_sound_enabled: bool | None = None
    alert_volume: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("parent_email", mode="before")
    @classmethod
    def normalize_parent_email(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed.lower() if trimmed else None
        return value


class StudentProfileOut(BaseModel):
    user: UserOut
    education_level: str
    curriculum: str
    course: str
    bio: str
    link_code: str
    parent_email: str | None = None
    parent_email_verified: bool = False
    parent_email_verified_at: datetime | None = None
    parent_email_status: str = "not_set"
    parent_email_last_sent_at: datetime | None = None
    last_email_status: str | None = None
    last_email_sent_at: datetime | None = None
    last_email_error: str | None = None
    last_email_log_id: UUID | None = None
    last_email_can_resend: bool = False
    daily_study_goal_minutes: int
    alert_sound_enabled: bool = True
    alert_volume: float = 0.85
    linked_parents: list[LinkedAccountOut] = []


class ParentEmailVerifyConfirmRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ParentEmailVerificationOut(BaseModel):
    sent: bool
    already_verified: bool = False
    parent_email_verified: bool = False
    parent_email_status: str
    masked_recipient: str | None = None
    delivery_status: str
    message: str
    failure_reason: str | None = None
    sent_at: datetime | None = None
    expires_in_seconds: int = 300
    cooldown_seconds: int = 60


class ParentEmailNotificationOut(BaseModel):
    status: str  # sent | pending | failed | skipped
    delivery_status: str
    masked_recipient: str | None = None
    recipient_configured: bool = False
    smtp_configured: bool = False
    email_log_id: UUID | None = None
    exam_submission_id: str | None = None
    can_resend: bool = False
    message: str
    failure_reason: str | None = None
    sent_at: datetime | None = None


class SmtpConfigurationStatusOut(BaseModel):
    configured: bool
    email_delivery_configured: bool = False
    resend_configured: bool = False
    resend_fallback_configured: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    port: int
    tls_enabled: bool
    from_name: str


class StudentEmailDeliveryOut(BaseModel):
    id: UUID
    report_type: str
    source_type: str | None = None
    exam_submission_id: str | None = None
    subject_line: str
    masked_recipient: str | None = None
    status: str
    retry_count: int
    max_retries: int
    failure_reason: str | None = None
    can_resend: bool = False
    sent_at: datetime | None = None
    created_at: datetime


class StudentEmailStatusOut(BaseModel):
    smtp: SmtpConfigurationStatusOut
    parent_email_configured: bool
    parent_email_valid: bool
    parent_email_verified: bool = False
    parent_email_verified_at: datetime | None = None
    parent_email_status: str = "not_set"
    masked_parent_email: str | None = None
    recent_deliveries: list[StudentEmailDeliveryOut] = Field(default_factory=list)


class CalibrationObservationIn(BaseModel):
    target: str = Field(pattern="^(center|left|right|up|down)$")
    gaze_x: float = Field(ge=-1.5, le=1.5)
    gaze_y: float = Field(ge=-1.5, le=1.5)
    yaw_deg: float = Field(ge=-90.0, le=90.0)
    pitch_deg: float = Field(ge=-90.0, le=90.0)
    ear: float = Field(ge=0.0, le=1.0)
    face_confidence: float = Field(ge=0.0, le=1.0)


class StudentCalibrationRequest(BaseModel):
    observations: list[CalibrationObservationIn] = Field(min_length=10, max_length=120)
    lighting_note: str = Field(default="normal", max_length=80)


class StudentCalibrationOut(BaseModel):
    calibrated: bool
    calibration_version: int | None = None
    baseline_gaze_x: float = 0.0
    baseline_gaze_y: float = 0.0
    left_gaze_x: float = -0.30
    right_gaze_x: float = 0.30
    up_gaze_y: float = -0.30
    down_gaze_y: float = 0.30
    baseline_yaw_deg: float = 0.0
    baseline_pitch_deg: float = 0.0
    yaw_threshold_deg: float = 18.0
    pitch_down_threshold_deg: float = 16.0
    pitch_up_threshold_deg: float = -18.0
    ear_open_baseline: float = 0.28
    ear_closed_threshold: float = 0.21
    lighting_note: str = "normal"
    sample_counts: dict[str, int] = Field(default_factory=dict)
    updated_at: datetime | None = None


class SubjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=40)
    color_hex: str = Field(default="#2563EB", max_length=16)
    is_weak: bool = False
    manual_priority: int = Field(default=3, ge=1, le=5)
    total_syllabus_units: int = Field(default=10, ge=1, le=200)
    completed_syllabus_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    previous_exam_marks: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence_rating: int = Field(default=3, ge=1, le=5)
    revision_required_count: int = Field(default=2, ge=0, le=20)
    revisions_completed: int = Field(default=0, ge=0, le=50)


class SubjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=40)
    color_hex: str | None = Field(default=None, max_length=16)
    is_weak: bool | None = None
    manual_priority: int | None = Field(default=None, ge=1, le=5)
    total_syllabus_units: int | None = Field(default=None, ge=1, le=200)
    completed_syllabus_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    previous_exam_marks: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence_rating: int | None = Field(default=None, ge=1, le=5)
    revision_required_count: int | None = Field(default=None, ge=0, le=20)
    revisions_completed: int | None = Field(default=None, ge=0, le=50)


class SubjectOut(BaseModel):
    id: UUID
    name: str
    code: str
    color_hex: str
    is_weak: bool
    manual_priority: int
    ml_weakness_score: float | None = None
    total_syllabus_units: int = 10
    completed_syllabus_pct: float = 0.0
    previous_exam_marks: float | None = None
    confidence_rating: int = 3
    revision_required_count: int = 2
    revisions_completed: int = 0
    predicted_marks: float | None = None
    proficiency_label: str | None = None
    cluster_pattern: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TopicCreate(BaseModel):
    subject_id: UUID
    title: str = Field(min_length=1, max_length=200)
    chapter_name: str = Field(default="", max_length=200)
    estimated_minutes: int = Field(default=45, ge=10, le=480)
    difficulty: int = Field(default=3, ge=1, le=5)
    is_weak: bool = False


class TopicUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    chapter_name: str | None = Field(default=None, max_length=200)
    estimated_minutes: int | None = Field(default=None, ge=10, le=480)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    is_weak: bool | None = None
    is_completed: bool | None = None


class TopicOut(BaseModel):
    id: UUID
    subject_id: UUID
    title: str
    chapter_name: str
    estimated_minutes: int
    difficulty: int
    mastery_score: float | None = None
    is_weak: bool
    is_completed: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class StudyTaskCreate(BaseModel):
    subject_id: UUID | None = None
    topic_id: UUID | None = None
    exam_id: UUID | None = None
    title: str = Field(min_length=1, max_length=220)
    description: str = Field(default="", max_length=1000)
    scheduled_date: date
    start_time_str: str = "16:00"
    end_time_str: str = "16:45"
    task_kind: str = "study"
    planned_duration_minutes: int = Field(default=45, ge=5, le=480)
    is_todo: bool = True


class StudyTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=220)
    description: str | None = Field(default=None, max_length=1000)
    scheduled_date: date | None = None
    planned_duration_minutes: int | None = Field(default=None, ge=5, le=480)
    status: TaskStatus | None = None
    is_todo: bool | None = None


class StudyTaskOut(BaseModel):
    id: UUID
    subject_id: UUID | None = None
    topic_id: UUID | None = None
    exam_id: UUID | None = None
    title: str
    description: str
    scheduled_date: date
    start_time_str: str = "16:00"
    end_time_str: str = "16:45"
    task_kind: str = "study"
    planned_duration_minutes: int
    priority_score: float
    status: TaskStatus
    is_todo: bool
    reminder_sent_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class HomeDashboardOut(BaseModel):
    today: date
    daily_todos: list[StudyTaskOut]
    upcoming_tasks: list[StudyTaskOut]
    subjects: list[SubjectOut]
    upcoming_exams_count: int
    completed_today_count: int
    total_today_minutes_studied: int


class PrivacyOverviewOut(BaseModel):
    raw_camera_video_stored: bool = False
    raw_microphone_audio_stored: bool = False
    study_sessions_count: int
    attention_samples_count: int
    distraction_events_count: int
    quizzes_count: int
    chat_messages_count: int
    learning_materials_count: int
    email_logs_count: int
    camera_usage_note: str
    microphone_usage_note: str
    stored_data_notes: list[str]


class PrivacyPurgeRequest(BaseModel):
    delete_chat_history: bool = False
    delete_attention_samples: bool = False
    delete_learning_materials: bool = False


class PrivacyPurgeResultOut(BaseModel):
    deleted_chat_messages: int
    deleted_attention_samples: int
    deleted_learning_materials: int
    message: str
