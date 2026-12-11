from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.session import SessionStatus


class SessionStartRequest(BaseModel):
    subject_id: UUID
    topic_id: UUID | None = None
    chapter_name: str = Field(min_length=1, max_length=200)
    scheduled_date: date
    planned_duration_minutes: int = Field(ge=1, le=360)
    lock_mode_requested: str = Field(default="screen_pinning", max_length=40)
    lock_mode_actual: str = Field(default="none", max_length=40)


class SessionOut(BaseModel):
    id: UUID
    subject_id: UUID
    topic_id: UUID | None = None
    chapter_name: str
    scheduled_date: date
    planned_duration_minutes: int
    actual_duration_seconds: int
    status: SessionStatus
    lock_mode_requested: str
    lock_mode_actual: str
    average_attention_score: float | None = None
    distraction_count: int
    warning_count: int
    beep_count: int
    started_at: datetime
    ended_at: datetime | None = None

    model_config = {"from_attributes": True}


class LocalVisionMetrics(BaseModel):
    face_count: int = Field(ge=0, le=10)
    ear: float = Field(ge=0.0, le=1.0)
    ear_left: float | None = Field(default=None, ge=0.0, le=1.0)
    ear_right: float | None = Field(default=None, ge=0.0, le=1.0)
    yaw_deg: float = Field(ge=-90.0, le=90.0)
    pitch_deg: float = Field(ge=-90.0, le=90.0)
    roll_deg: float = Field(ge=-90.0, le=90.0)
    gaze_direction: str = Field(default="center", max_length=30)
    gaze_offset: float = Field(default=0.0, ge=0.0, le=1.5)
    gaze_x: float | None = Field(default=None, ge=-1.5, le=1.5)
    gaze_y: float | None = Field(default=None, ge=-1.5, le=1.5)
    center_offset: float = Field(default=0.0, ge=0.0, le=1.5)
    face_confidence: float = Field(default=0.92, ge=0.0, le=1.0)
    face_width: float = Field(default=0.35, ge=0.0, le=1.0)
    face_height: float = Field(default=0.40, ge=0.0, le=1.0)
    look_away_seconds: float = Field(default=0.0, ge=0.0)
    eye_closed_seconds: float = Field(default=0.0, ge=0.0)
    ear_rolling_mean: float | None = Field(default=None, ge=0.0, le=1.0)
    ear_variation: float | None = Field(default=None, ge=0.0, le=1.0)
    head_movement_variation: float | None = Field(default=None, ge=0.0, le=180.0)
    gaze_stability: float | None = Field(default=None, ge=0.0, le=1.0)
    yaw_delta: float | None = Field(default=None, ge=0.0, le=180.0)
    pitch_delta: float | None = Field(default=None, ge=0.0, le=180.0)
    gaze_delta: float | None = Field(default=None, ge=0.0, le=4.0)
    brightness_norm: float | None = Field(default=None, ge=0.0, le=1.0)
    vision_backend: str | None = Field(default=None, max_length=60)
    left_iris: dict[str, float] | None = None
    right_iris: dict[str, float] | None = None


class AttentionFrameRequest(BaseModel):
    frame_base64: str | None = None
    local_metrics: LocalVisionMetrics | None = None
    audio_level_db: float | None = Field(default=None, ge=-120.0, le=20.0)
    camera_permission_granted: bool = True
    mic_permission_granted: bool = False
    cooldown_seconds: float = Field(default=0.0, ge=0.0, le=300.0)
    min_look_away_seconds: float = Field(default=0.0, ge=0.0, le=120.0)
    min_eye_closed_seconds: float = Field(default=0.0, ge=0.0, le=120.0)
    min_no_face_seconds: float = Field(default=0.0, ge=0.0, le=120.0)
    beep_on_warning: bool = False
    client_reason: str | None = Field(default=None, max_length=200)


class AttentionSampleOut(BaseModel):
    id: UUID
    session_id: UUID
    recorded_at: datetime
    attention_score: float
    smoothed_score: float | None = None
    attention_band: str = "Focused"
    state_label: str
    predicted_class: str = "focused"
    prediction_confidence: float | None = None
    uncertain_prediction: bool = False
    class_probabilities: dict[str, float] = Field(default_factory=dict)
    model_status: str = "Rule-Based Baseline"
    model_version: str | None = None
    feature_schema_version: str = "2.0"
    inference_latency_ms: float = 0.0
    ear_rolling_mean: float = 0.0
    ear_variation: float = 0.0
    head_movement_variation: float = 0.0
    gaze_stability: float = 1.0
    face_detected: bool
    face_count: int = 0
    eyes_detected: bool
    eye_aspect_ratio: float | None = None
    ear_left: float = 0.0
    ear_right: float = 0.0
    eye_status: str = "unknown"
    center_offset: float
    audio_level_db: float | None = None
    head_pose_status: str = "unknown"
    head_yaw_deg: float = 0.0
    head_pitch_deg: float = 0.0
    head_roll_deg: float = 0.0
    gaze_x: float = 0.0
    gaze_y: float = 0.0
    face_width: float = 0.0
    face_height: float = 0.0
    face_confidence: float = 0.0
    gaze_direction: str = "unknown"
    look_away_seconds: float = 0.0
    eye_closed_seconds: float = 0.0
    cooldown_active: bool = False
    classifier_mode: str = "rule_baseline"
    disclaimer: str = ""
    warning_level: int = 0
    beep_triggered: bool = False
    warning_message: str | None = None
    distraction_count: int = 0
    warning_count: int = 0
    beep_count: int = 0
    calibration_version: int | None = None
    calibrated: bool = False
    focused_seconds: float = 0.0
    distracted_seconds: float = 0.0
    analysis_ms: float | None = None


class DistractionEventOut(BaseModel):
    id: UUID
    session_id: UUID
    occurred_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    reason: str
    warning_level: int
    beep_triggered: bool
    attention_score: float
    calibration_version: int | None = None
    model_version: str | None = None

    model_config = {"from_attributes": True}


class SessionEndRequest(BaseModel):
    actual_duration_seconds: int | None = Field(default=None, ge=0)
    aborted: bool = False
    lock_mode_released: bool = True


FocusViolationCategory = Literal[
    "tab_switch",
    "window_blur",
    "fullscreen_exit",
    "browser_minimized",
    "camera_interrupted",
]


class FocusViolationRequest(BaseModel):
    event_category: FocusViolationCategory
    detail: str = Field(default="", max_length=140)
    client_event_id: str | None = Field(default=None, max_length=56)
    warning_threshold: int = Field(default=3, ge=1, le=20)
    occurred_at: datetime | None = None
    current_attention_score: float | None = Field(default=None, ge=0.0, le=100.0)


class FocusViolationOut(BaseModel):
    recorded: bool
    deduplicated: bool = False
    session_id: UUID
    event_category: str
    reason: str
    occurred_at: datetime
    focus_violation_count: int
    session_warning_count: int
    threshold_reached: bool
    warning_threshold: int
    parent_notified: bool = False
    warning_message: str


class SessionDetailOut(BaseModel):
    session: SessionOut
    distraction_events: list[DistractionEventOut]


class SessionAttentionReportOut(BaseModel):
    session: SessionOut
    total_samples: int
    focused_samples: int
    distracted_samples: int
    min_attention_score: float | None = None
    max_attention_score: float | None = None
    gaze_breakdown: dict[str, int]
    head_pose_breakdown: dict[str, int]
    samples: list[AttentionSampleOut]
    distraction_events: list[DistractionEventOut]


class AttentionConfigOut(BaseModel):
    classifier_mode: str
    model_status: str
    selected_model_name: str | None = None
    model_version: str | None = None
    feature_schema_version: str = "2.0"
    confidence_threshold: float
    vision_backend: str
    ear_closed_threshold: float
    yaw_away_deg: float
    pitch_down_deg: float
    gaze_away_threshold: float
    eye_closed_alert_seconds: float
    look_away_alert_seconds: float
    warning_cooldown_seconds: float
    ema_alpha: float
    supported_classes: list[str]
    bands: dict[str, str]
    disclaimer: str


class AttentionModelStatusOut(BaseModel):
    model_available: bool
    classifier_mode: str
    model_status: str
    selected_model_name: str | None = None
    model_version: str | None = None
    feature_schema_version: str = "2.0"
    model_load_error: str | None = None
    model_path: str
    confidence_threshold: float
    supported_classes: list[str]
    feature_names: list[str]
    dataset_info: dict[str, Any] | None = None
    evaluation_metrics: dict[str, Any] | None = None
    confusion_matrix_available: bool
    disclaimer: str


class DatasetSampleIn(BaseModel):
    sample_id: str = Field(min_length=4, max_length=100)
    session_id: str = Field(min_length=3, max_length=100)
    timestamp: str = Field(min_length=10, max_length=64)
    lighting_condition: Literal["bright", "normal", "dim"] = "normal"
    camera_position: Literal["center", "low_angle", "high_angle", "side_offset"] = "center"
    ear_left: float = Field(ge=0.0, le=1.0)
    ear_right: float = Field(ge=0.0, le=1.0)
    ear_average: float = Field(ge=0.0, le=1.0)
    yaw: float = Field(ge=-90.0, le=90.0)
    pitch: float = Field(ge=-90.0, le=90.0)
    roll: float = Field(ge=-90.0, le=90.0)
    gaze_x: float = Field(ge=-1.5, le=1.5)
    gaze_y: float = Field(ge=-1.5, le=1.5)
    face_confidence: float = Field(ge=0.0, le=1.0)
    face_width: float = Field(ge=0.0, le=1.0)
    face_height: float = Field(ge=0.0, le=1.0)
    eye_closure_duration: float = Field(ge=0.0, le=86400.0)
    looking_away_duration: float = Field(ge=0.0, le=86400.0)
    ear_rolling_mean: float | None = Field(default=None, ge=0.0, le=1.0)
    ear_variation: float = Field(default=0.0, ge=0.0, le=1.0)
    head_movement_variation: float = Field(default=0.0, ge=0.0, le=180.0)
    gaze_stability: float = Field(default=1.0, ge=0.0, le=1.0)
    yaw_delta: float = Field(default=0.0, ge=0.0, le=180.0)
    pitch_delta: float = Field(default=0.0, ge=0.0, le=180.0)
    gaze_delta: float = Field(default=0.0, ge=0.0, le=4.0)
    label: str = Field(min_length=3, max_length=32)


class DatasetBatchSaveRequest(BaseModel):
    consent_given: bool = False
    participant_code: str | None = Field(default=None, max_length=64)
    samples: list[DatasetSampleIn] = Field(min_length=1, max_length=2000)


class DatasetSummaryOut(BaseModel):
    participant_id: str
    total_samples: int
    sessions_count: int
    participants_count: int
    class_counts: dict[str, int]
    participant_counts: dict[str, int] = Field(default_factory=dict)
    session_counts: dict[str, int] = Field(default_factory=dict)
    lighting_counts: dict[str, int] = Field(default_factory=dict)
    camera_position_counts: dict[str, int] = Field(default_factory=dict)
    imbalance_ratio: float | None = None
    imbalance_warning: str | None = None
    target_samples_per_class: int = 1000
    raw_file_path: str
    saved_now: int = 0
    skipped_duplicates: int = 0
    skipped_invalid: int = 0


class SessionSummaryOut(BaseModel):
    session: SessionOut
    subject_name: str
    topic_title: str | None = None
    topics_covered: list[str]
    actual_duration_seconds: int
    attention_percentage: float | None = None
    valid_observations_count: int
    total_observations_count: int
    distraction_events_count: int
    distraction_reason_counts: dict[str, int]
    focus_violations_count: int = 0
    focus_violation_counts: dict[str, int] = Field(default_factory=dict)
    distraction_events: list[DistractionEventOut]
    today_study_minutes: float
    daily_goal_minutes: int
    daily_goal_progress_pct: float
    suggestions: list[str]
