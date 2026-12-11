from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class LearningMaterialCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    subject_id: UUID | None = None
    topic_id: UUID | None = None
    session_id: UUID | None = None
    source_type: str = Field(default="study_material", pattern="^(study_material|session_notes|transcript)$")
    content_text: str = Field(min_length=10, max_length=50000)


class LearningMaterialOut(BaseModel):
    id: UUID
    subject_id: UUID | None = None
    topic_id: UUID | None = None
    session_id: UUID | None = None
    title: str
    source_type: str
    content_text: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SessionSegmentCreateItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content_text: str = Field(min_length=5, max_length=20000)
    start_offset_seconds: int = Field(ge=0, le=86400)
    end_offset_seconds: int = Field(ge=1, le=86400)


class SessionSegmentsBatchCreate(BaseModel):
    segments: list[SessionSegmentCreateItem] = Field(min_length=1, max_length=50)


class SessionContentSegmentOut(BaseModel):
    id: UUID
    session_id: UUID
    segment_index: int
    title: str
    content_text: str
    start_offset_seconds: int
    end_offset_seconds: int
    average_attention_at_segment: float | None = None
    is_missed: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class MissedContentRecoveryOut(BaseModel):
    id: UUID
    session_id: UUID
    source_available: bool
    missed_segments_count: int
    recovery_summary: str
    missed_topics: list[dict]
    generator_model: str | None = None
    created_at: datetime
