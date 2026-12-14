from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.student import ParentEmailNotificationOut


class QuizQuestionPublicOut(BaseModel):
    id: UUID
    question_index: int
    question_text: str
    topic_label: str
    options: list[str]
    difficulty: Literal["easy", "medium", "difficult"]


class QuizQuestionGradedOut(BaseModel):
    id: UUID
    question_index: int
    question_text: str
    topic_label: str
    options: list[str]
    difficulty: Literal["easy", "medium", "difficult"]
    correct_index: int
    student_answer_index: int | None = None
    is_correct: bool | None = None
    explanation: str


class QuizOut(BaseModel):
    id: UUID
    session_id: UUID
    subject_id: UUID
    topic_id: UUID | None = None
    chapter_name: str
    title: str
    generator_model: str
    total_questions: int
    max_score: float
    score: float | None = None
    percentage: float | None = None
    correct_count: int | None = None
    incorrect_count: int | None = None
    unanswered_count: int | None = None
    completion_seconds: int | None = None
    weak_topics: list[dict] = []
    submitted_at: datetime | None = None
    created_at: datetime
    questions: list[QuizQuestionPublicOut]


class QuizGenerateRequest(BaseModel):
    question_count: Literal[10, 15, 20] = 10


class QuizSummaryOut(BaseModel):
    id: UUID
    session_id: UUID
    subject_id: UUID
    subject_name: str | None = None
    chapter_name: str
    title: str
    generator_model: str
    total_questions: int
    score: float | None = None
    max_score: float
    percentage: float | None = None
    correct_count: int | None = None
    incorrect_count: int | None = None
    unanswered_count: int | None = None
    completion_seconds: int | None = None
    weak_topics: list[dict] = []
    submitted_at: datetime | None = None
    created_at: datetime


class QuizAnswerSubmitItem(BaseModel):
    question_id: UUID
    selected_index: int | None = Field(default=None, ge=0, le=3)


class QuizSubmitRequest(BaseModel):
    answers: list[QuizAnswerSubmitItem] = Field(default_factory=list)
    completion_seconds: int | None = Field(default=None, ge=0, le=86400)


class QuizResultOut(BaseModel):
    id: UUID
    session_id: UUID
    title: str
    score: float
    max_score: float
    percentage: float
    correct_count: int
    incorrect_count: int
    unanswered_count: int = 0
    completion_seconds: int
    weak_topics: list[dict]
    submitted_at: datetime
    questions: list[QuizQuestionGradedOut]
    parent_email_notification: ParentEmailNotificationOut | None = None
