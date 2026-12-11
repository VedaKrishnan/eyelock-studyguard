from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import Subject
from app.models.chat import ChatMessage
from app.models.user import StudentProfile, User
from app.schemas.chat import ChatHistoryOut, ChatMessageOut, ChatRequest
from app.services.ollama_service import OllamaUnavailableError, generate_tutor_reply
from app.services.recovery_rag_service import retrieve_rag_context

router = APIRouter(prefix="/chat", tags=["ai-chat"])


def _to_chat_out(msg: ChatMessage) -> ChatMessageOut:
    return ChatMessageOut(
        id=msg.id,
        subject_id=msg.subject_id,
        role=msg.role,
        content=msg.content,
        model_name=msg.model_name,
        sources_used=list(msg.sources_json or []),
        created_at=msg.created_at,
    )


@router.get("/messages", response_model=ChatHistoryOut)
def list_chat_messages(
    subject_id: UUID | None = None,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    stmt = select(ChatMessage).where(ChatMessage.student_id == student.id)
    if subject_id is not None:
        stmt = stmt.where(ChatMessage.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(ChatMessage.created_at.asc())).all()
    return ChatHistoryOut(
        messages=[_to_chat_out(r) for r in rows],
        ollama_model=get_settings().OLLAMA_MODEL,
    )


@router.post("/ask", response_model=ChatMessageOut)
async def ask_ai_tutor(
    payload: ChatRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject_name: str | None = None
    if payload.subject_id is not None:
        subj = db.scalar(
            select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
        )
        if subj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
        subject_name = subj.name

    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    history_rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.student_id == student.id)
        .order_by(ChatMessage.created_at.desc())
        .limit(8)
    ).all()
    recent_history = [
        {"role": msg.role, "content": msg.content} for msg in reversed(history_rows)
    ]
    rag_chunks = retrieve_rag_context(
        db=db,
        student_id=student.id,
        query=payload.message.strip(),
        subject_id=payload.subject_id,
    )

    try:
        reply_text, model_name = await generate_tutor_reply(
            student_message=payload.message.strip(),
            mode=payload.mode,
            education_level=profile.education_level if profile else "",
            curriculum=profile.curriculum if profile else "",
            course=profile.course if profile else "",
            subject_name=subject_name,
            recent_history=recent_history,
            rag_chunks=rag_chunks,
        )
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    sources_used = list(dict.fromkeys(chunk["title"] for chunk in rag_chunks))
    user_msg = ChatMessage(
        student_id=student.id,
        subject_id=payload.subject_id,
        role="user",
        content=payload.message.strip(),
        sources_json=[],
    )
    assistant_msg = ChatMessage(
        student_id=student.id,
        subject_id=payload.subject_id,
        role="assistant",
        content=reply_text,
        model_name=model_name,
        sources_json=sources_used,
    )
    db.add_all([user_msg, assistant_msg])
    db.commit()
    db.refresh(assistant_msg)
    return _to_chat_out(assistant_msg)
