from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    subject_id: UUID | None = None
    mode: str = Field(default="tutor", pattern="^(tutor|explain|examples|revision)$")


class ChatMessageOut(BaseModel):
    id: UUID
    subject_id: UUID | None = None
    role: str
    content: str
    model_name: str | None = None
    sources_used: list[str] = []
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatHistoryOut(BaseModel):
    messages: list[ChatMessageOut]
    ollama_model: str
