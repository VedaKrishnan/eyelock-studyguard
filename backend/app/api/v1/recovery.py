from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import Subject
from app.models.learning import LearningMaterial, MissedContentRecovery, SessionContentSegment
from app.models.session import StudySession
from app.models.user import User
from app.schemas.recovery import (
    LearningMaterialCreate,
    LearningMaterialOut,
    MissedContentRecoveryOut,
    SessionContentSegmentOut,
    SessionSegmentsBatchCreate,
)
from app.services.recovery_rag_service import capture_session_segments, generate_missed_content_recovery

router = APIRouter(tags=["learning-and-recovery"])


def _to_recovery_out(row: MissedContentRecovery) -> MissedContentRecoveryOut:
    return MissedContentRecoveryOut(
        id=row.id,
        session_id=row.session_id,
        source_available=row.source_available,
        missed_segments_count=row.missed_segments_count,
        recovery_summary=row.recovery_summary,
        missed_topics=row.missed_topics_json or [],
        generator_model=row.generator_model,
        created_at=row.created_at,
    )


@router.get("/learning/materials", response_model=list[LearningMaterialOut])
def list_learning_materials(
    subject_id: UUID | None = None,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """List student study materials / notes stored for RAG tutoring and session recovery."""
    stmt = select(LearningMaterial).where(LearningMaterial.student_id == student.id)
    if subject_id is not None:
        stmt = stmt.where(LearningMaterial.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(LearningMaterial.created_at.desc())).all()
    return [LearningMaterialOut.model_validate(r) for r in rows]


@router.post("/learning/materials", response_model=LearningMaterialOut, status_code=status.HTTP_201_CREATED)
def create_learning_material(
    payload: LearningMaterialCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Store study material, notes, or transcript for RAG-grounded tutoring and recovery."""
    if payload.subject_id is not None:
        subj = db.scalar(
            select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
        )
        if subj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    if payload.session_id is not None:
        sess = db.scalar(
            select(StudySession).where(
                StudySession.id == payload.session_id, StudySession.student_id == student.id
            )
        )
        if sess is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    mat = LearningMaterial(
        student_id=student.id,
        subject_id=payload.subject_id,
        topic_id=payload.topic_id,
        session_id=payload.session_id,
        title=payload.title.strip(),
        source_type=payload.source_type,
        content_text=payload.content_text.strip(),
    )
    db.add(mat)
    db.commit()
    db.refresh(mat)
    return LearningMaterialOut.model_validate(mat)


@router.delete("/learning/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning_material(
    material_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    mat = db.scalar(
        select(LearningMaterial).where(
            LearningMaterial.id == material_id, LearningMaterial.student_id == student.id
        )
    )
    if mat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learning material not found")
    db.delete(mat)
    db.commit()


@router.get("/sessions/{session_id}/segments", response_model=list[SessionContentSegmentOut])
def list_session_segments(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    rows = db.scalars(
        select(SessionContentSegment)
        .where(SessionContentSegment.session_id == session.id)
        .order_by(SessionContentSegment.segment_index.asc())
    ).all()
    return [SessionContentSegmentOut.model_validate(r) for r in rows]


@router.post(
    "/sessions/{session_id}/segments",
    response_model=list[SessionContentSegmentOut],
    status_code=status.HTTP_201_CREATED,
)
def add_session_segments(
    session_id: UUID,
    payload: SessionSegmentsBatchCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Attach captured learning-session content/transcript segments and flag missed sections."""
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    created = capture_session_segments(db, student.id, session, payload.segments)
    return [SessionContentSegmentOut.model_validate(r) for r in created]


@router.post("/sessions/{session_id}/recover", response_model=MissedContentRecoveryOut)
async def trigger_missed_content_recovery(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Identify missed/unattended sections from captured session content and generate a recovery summary."""
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    rec = await generate_missed_content_recovery(db, student.id, session)
    return _to_recovery_out(rec)


@router.get("/sessions/{session_id}/recovery", response_model=MissedContentRecoveryOut)
def get_missed_content_recovery(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    rec = db.scalar(
        select(MissedContentRecovery).where(MissedContentRecovery.session_id == session.id)
    )
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No missed content recovery generated for this session yet",
        )
    return _to_recovery_out(rec)
