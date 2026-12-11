from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.student import ParentEmailNotificationOut, StudyTaskOut


class ExamScheduleCreate(BaseModel):
    subject_id: UUID
    title: str = Field(min_length=1, max_length=200)
    exam_date: date
    target_score: float | None = Field(default=None, ge=0, le=100)
    notes: str = Field(default="", max_length=1000)


class ExamScheduleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    exam_date: date | None = None
    target_score: float | None = Field(default=None, ge=0, le=100)
    notes: str | None = Field(default=None, max_length=1000)


class ExamScheduleOut(BaseModel):
    id: UUID
    subject_id: UUID
    title: str
    exam_date: date
    target_score: float | None = None
    notes: str
    created_at: datetime

    model_config = {"from_attributes": True}


class GeneratePlanRequest(BaseModel):
    start_date: date | None = None
    horizon_days: int = Field(default=7, ge=1, le=30)
    daily_budget_minutes: int = Field(default=120, ge=30, le=600)
    preferred_start_hour: int = Field(default=16, ge=6, le=21)
    sleep_start_hour: int = Field(default=22, ge=20, le=23)
    break_minutes: int = Field(default=10, ge=5, le=30)
    replace_pending: bool = True
    include_revision_slots: bool = False


class GeneratePlanResponse(BaseModel):
    generated_count: int
    tasks: list[StudyTaskOut]
    prioritized_subjects: list[dict]


class RescheduleMissedResponse(BaseModel):
    rescheduled_count: int
    tasks: list[StudyTaskOut]


class SendRemindersResponse(BaseModel):
    tasks_notified: int
    fcm_status: str
    detail: str


class MockTestCreate(BaseModel):
    subject_id: UUID
    exam_schedule_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    chapter_name: str = Field(default="", max_length=200)
    score: float = Field(ge=0.0, le=1000.0)
    max_score: float = Field(default=100.0, gt=0.0, le=1000.0)
    total_questions: int | None = Field(default=None, ge=1, le=500)
    correct_answers: int | None = Field(default=None, ge=0, le=500)
    incorrect_answers: int | None = Field(default=None, ge=0, le=500)
    unanswered_questions: int | None = Field(default=None, ge=0, le=500)
    time_taken_seconds: int | None = Field(default=None, ge=0, le=86400)
    taken_date: date | None = None
    notes: str = Field(default="", max_length=1000)
    weak_topic_notes: str = Field(default="", max_length=500)
    auto_regenerate_timetable: bool = True


class MockTestOut(BaseModel):
    id: UUID
    subject_id: UUID
    title: str
    chapter_name: str = ""
    score: float
    max_score: float
    percentage: float
    total_questions: int | None = None
    correct_answers: int | None = None
    incorrect_answers: int | None = None
    unanswered_questions: int | None = None
    time_taken_seconds: int | None = None
    taken_date: date
    notes: str
    weak_topic_notes: str
    created_at: datetime

    model_config = {"from_attributes": True}


class MockTestAdaptResponse(BaseModel):
    mock_test: MockTestOut
    updated_subject: dict[str, Any]
    regenerated_tasks_count: int
    overall_readiness_score: float
    parent_email_notification: ParentEmailNotificationOut | None = None


class ExamAttemptStartRequest(BaseModel):
    subject_id: UUID
    exam_schedule_id: UUID | None = None
    title: str = Field(min_length=1, max_length=220)
    chapter_name: str = Field(default="", max_length=200)
    num_questions: int = Field(default=5, ge=2, le=20)


class ExamAttemptQuestionPublicOut(BaseModel):
    id: UUID
    question_index: int
    question_text: str
    topic_label: str
    options: list[str]


class ExamAttemptQuestionGradedOut(BaseModel):
    id: UUID
    question_index: int
    question_text: str
    topic_label: str
    options: list[str]
    correct_index: int
    student_answer_index: int | None = None
    is_correct: bool | None = None
    explanation: str


class ExamAttemptAnswerItem(BaseModel):
    question_id: UUID
    selected_index: int | None = Field(default=None, ge=0, le=3)


class ExamAttemptSubmitRequest(BaseModel):
    answers: list[ExamAttemptAnswerItem] = Field(default_factory=list)
    time_taken_seconds: int | None = Field(default=None, ge=0, le=86400)


class ExamAttemptOut(BaseModel):
    id: UUID
    subject_id: UUID
    subject_name: str = ""
    exam_schedule_id: UUID | None = None
    mock_test_id: UUID | None = None
    title: str
    chapter_name: str
    status: str
    generator_model: str
    total_questions: int
    correct_answers: int = 0
    incorrect_answers: int = 0
    unanswered_questions: int = 0
    total_marks: float
    marks_obtained: float | None = None
    percentage: float | None = None
    time_taken_seconds: int | None = None
    performance_summary: str = ""
    improvement_areas: list[str] = Field(default_factory=list)
    recommended_topics: list[str] = Field(default_factory=list)
    started_at: datetime
    paused_at: datetime | None = None
    completed_at: datetime | None = None
    questions: list[ExamAttemptQuestionPublicOut] = Field(default_factory=list)
    parent_email_notification: ParentEmailNotificationOut | None = None


class ExamAttemptResultOut(BaseModel):
    id: UUID
    subject_id: UUID
    subject_name: str = ""
    exam_schedule_id: UUID | None = None
    mock_test_id: UUID | None = None
    title: str
    chapter_name: str
    status: str
    total_questions: int
    correct_answers: int
    incorrect_answers: int
    unanswered_questions: int
    total_marks: float
    marks_obtained: float
    percentage: float
    time_taken_seconds: int
    performance_summary: str
    improvement_areas: list[str] = Field(default_factory=list)
    recommended_topics: list[str] = Field(default_factory=list)
    completed_at: datetime
    questions: list[ExamAttemptQuestionGradedOut] = Field(default_factory=list)
    parent_email_notification: ParentEmailNotificationOut | None = None


class PlannerSubjectAnalyticsOut(BaseModel):
    subject_id: str
    name: str
    code: str
    is_weak: bool
    difficulty: int
    total_syllabus_units: int
    completed_syllabus_pct: float
    previous_exam_marks: float | None = None
    confidence_rating: int
    revision_required_count: int
    revisions_completed: int
    latest_mock_pct: float | None = None
    avg_mock_pct: float | None = None
    mock_count: int = 0
    avg_quiz_percentage: float | None = None
    avg_attention_score: float | None = None
    days_until_exam: int | None = None
    nearest_exam_date: str | None = None
    predicted_marks: float
    proficiency_label: str
    cluster_pattern: str
    readiness_score: float
    ml_weakness_score: float
    prediction_source: str
    confidence_note: str


class PlannerMLStatusOut(BaseModel):
    model_available: bool
    model_status: str
    model_version: str | None = None
    schema_version: str
    load_error: str | None = None
    regressor_name: str | None = None
    classifier_name: str | None = None
    clustering_name: str | None = None
    dataset_samples: int
    validation_metrics: dict[str, Any] | None = None
    model_path: str


class PlannerDashboardOut(BaseModel):
    overall_readiness_score: float
    weak_subjects: list[str]
    strong_subjects: list[str]
    subjects: list[PlannerSubjectAnalyticsOut]
    mock_tests: list[MockTestOut]
    timetable: list[StudyTaskOut]
    ml_status: PlannerMLStatusOut


class PlannerDatasetContributeRequest(BaseModel):
    consent_given: bool = False
    subject_id: UUID
    final_exam_marks: float = Field(ge=0.0, le=100.0)


class PlannerDatasetContributeOut(BaseModel):
    recorded: bool
    participant_id: str
    total_dataset_rows: int
    dataset_path: str
