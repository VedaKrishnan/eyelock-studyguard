from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import Subject, Topic
from app.models.learning import LearningMaterial, SessionContentSegment
from app.models.notification import EmailDeliveryLog
from app.models.quiz import Quiz, QuizQuestion
from app.models.session import StudySession
from app.models.user import StudentProfile, User
from app.schemas.quiz import (
    QuizOut,
    QuizGenerateRequest,
    QuizQuestionGradedOut,
    QuizQuestionPublicOut,
    QuizResultOut,
    QuizSubmitRequest,
    QuizSummaryOut,
)
from app.schemas.student import ParentEmailNotificationOut
from app.services.email_service import (
    build_email_status_summary,
    resend_failed_submission_email_async,
    send_quiz_report_to_parents_async,
)
from app.services.ollama_service import OllamaUnavailableError, generate_topic_quiz
from app.services.quiz_bank_service import (
    generate_fallback_topic_quiz,
    validate_generated_quiz,
)

router = APIRouter(tags=["quizzes"])


def _session_study_context(
    db: Session,
    session: StudySession,
    student_id: UUID,
) -> str:
    segments = list(
        db.scalars(
            select(SessionContentSegment)
            .where(
                SessionContentSegment.session_id == session.id,
                SessionContentSegment.student_id == student_id,
            )
            .order_by(SessionContentSegment.segment_index.asc())
            .limit(20)
        ).all()
    )

    material_filters = [
        LearningMaterial.session_id == session.id,
        LearningMaterial.subject_id == session.subject_id,
    ]
    if session.topic_id is not None:
        material_filters.append(LearningMaterial.topic_id == session.topic_id)
    material_scope = or_(*material_filters)
    materials = list(
        db.scalars(
            select(LearningMaterial)
            .where(
                LearningMaterial.student_id == student_id,
                material_scope,
            )
            .order_by(
                case((LearningMaterial.session_id == session.id, 0), else_=1),
                LearningMaterial.created_at.desc(),
            )
            .limit(10)
        ).all()
    )

    sections = [
        (f"[Session content: {segment.title}]", segment.content_text)
        for segment in segments
    ]
    sections.extend(
        (f"[Study material: {material.title}]", material.content_text)
        for material in materials
    )

    context_lines: list[str] = []
    remaining_chars = 12000
    for label, content in sections:
        clean_content = content.strip()
        if not clean_content or remaining_chars <= 0:
            continue
        section = f"{label}\n{clean_content[:remaining_chars]}"
        context_lines.append(section)
        remaining_chars -= len(section)
    return "\n\n".join(context_lines)


def _to_quiz_out(quiz: Quiz) -> QuizOut:
    return QuizOut(
        id=quiz.id,
        session_id=quiz.session_id,
        subject_id=quiz.subject_id,
        topic_id=quiz.topic_id,
        chapter_name=quiz.chapter_name,
        title=quiz.title,
        generator_model=quiz.generator_model,
        total_questions=quiz.total_questions,
        max_score=quiz.max_score,
        score=quiz.score,
        percentage=quiz.percentage,
        correct_count=quiz.correct_count,
        incorrect_count=quiz.incorrect_count,
        unanswered_count=quiz.unanswered_count,
        completion_seconds=quiz.completion_seconds,
        weak_topics=quiz.weak_topics_json or [],
        submitted_at=quiz.submitted_at,
        created_at=quiz.created_at,
        questions=[
            QuizQuestionPublicOut(
                id=q.id,
                question_index=q.question_index,
                question_text=q.question_text,
                topic_label=q.topic_label,
                options=q.options_json,
                difficulty=q.difficulty,
            )
            for q in quiz.questions
        ],
    )


def _to_quiz_result_out(
    quiz: Quiz,
    parent_email_notification: dict | None = None,
) -> QuizResultOut:
    correct = quiz.correct_count if quiz.correct_count is not None else int(quiz.score or 0)
    unanswered = quiz.unanswered_count or 0
    incorrect = (
        quiz.incorrect_count
        if quiz.incorrect_count is not None
        else max(0, quiz.total_questions - correct - unanswered)
    )
    return QuizResultOut(
        id=quiz.id,
        session_id=quiz.session_id,
        title=quiz.title,
        score=quiz.score or 0.0,
        max_score=quiz.max_score,
        percentage=quiz.percentage or 0.0,
        correct_count=correct,
        incorrect_count=incorrect,
        unanswered_count=unanswered,
        completion_seconds=quiz.completion_seconds or 0,
        weak_topics=quiz.weak_topics_json or [],
        submitted_at=quiz.submitted_at or datetime.now(timezone.utc),
        questions=[
            QuizQuestionGradedOut(
                id=q.id,
                question_index=q.question_index,
                question_text=q.question_text,
                topic_label=q.topic_label,
                options=q.options_json,
                difficulty=q.difficulty,
                correct_index=q.correct_index,
                student_answer_index=q.student_answer_index,
                is_correct=q.is_correct,
                explanation=q.explanation,
            )
            for q in quiz.questions
        ],
        parent_email_notification=(
            ParentEmailNotificationOut(**parent_email_notification)
            if parent_email_notification is not None
            else None
        ),
    )


@router.get("/quizzes", response_model=list[QuizSummaryOut])
def list_student_quizzes(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return real quiz history for the authenticated student."""
    quizzes = list(
        db.scalars(
            select(Quiz).where(Quiz.student_id == student.id).order_by(Quiz.created_at.desc()).limit(30)
        ).all()
    )
    subjects = {
        s.id: s.name
        for s in db.scalars(select(Subject).where(Subject.student_id == student.id)).all()
    }
    return [
        QuizSummaryOut(
            id=q.id,
            session_id=q.session_id,
            subject_id=q.subject_id,
            subject_name=subjects.get(q.subject_id),
            chapter_name=q.chapter_name,
            title=q.title,
            generator_model=q.generator_model,
            total_questions=q.total_questions,
            score=q.score,
            max_score=q.max_score,
            percentage=q.percentage,
            correct_count=q.correct_count,
            incorrect_count=q.incorrect_count,
            unanswered_count=q.unanswered_count,
            completion_seconds=q.completion_seconds,
            weak_topics=q.weak_topics_json or [],
            submitted_at=q.submitted_at,
            created_at=q.created_at,
        )
        for q in quizzes
    ]


@router.get("/sessions/{session_id}/quiz", response_model=QuizOut)
def get_session_quiz(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(
        select(Quiz)
        .where(Quiz.session_id == session_id, Quiz.student_id == student.id)
        .order_by(Quiz.created_at.desc())
    )
    if quiz is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No quiz generated for this session yet")
    return _to_quiz_out(quiz)


@router.post("/sessions/{session_id}/quiz/generate", response_model=QuizOut)
async def generate_quiz_for_session(
    session_id: UUID,
    payload: QuizGenerateRequest = QuizGenerateRequest(),
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(StudySession).where(
            StudySession.id == session_id, StudySession.student_id == student.id
        )
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    existing = db.scalar(
        select(Quiz)
        .where(
            Quiz.session_id == session.id,
            Quiz.student_id == student.id,
            Quiz.total_questions == payload.question_count,
        )
        .order_by(Quiz.created_at.desc())
    )
    if existing is not None:
        return _to_quiz_out(existing)

    subject = db.get(Subject, session.subject_id)
    topic = db.get(Topic, session.topic_id) if session.topic_id else None
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    subject_name = subject.name if subject else "General Study"
    study_context = _session_study_context(db, session, student.id)

    try:
        generated_items, model_name = await generate_topic_quiz(
            subject_name=subject_name,
            chapter_name=session.chapter_name,
            topic_title=topic.title if topic else None,
            education_level=profile.education_level if profile else "",
            curriculum=profile.curriculum if profile else "",
            num_questions=payload.question_count,
            study_context=study_context,
        )
        generated_items = validate_generated_quiz(
            generated_items, payload.question_count
        )
    except (OllamaUnavailableError, ValueError):
        generated_items, model_name = generate_fallback_topic_quiz(
            subject_name=subject_name,
            chapter_name=session.chapter_name,
            topic_title=topic.title if topic else None,
            num_questions=payload.question_count,
            study_context=study_context,
        )
        try:
            generated_items = validate_generated_quiz(
                generated_items, payload.question_count
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="A complete valid quiz could not be generated. Please retry.",
            ) from exc

    quiz = Quiz(
        session_id=session.id,
        student_id=student.id,
        subject_id=session.subject_id,
        topic_id=session.topic_id,
        chapter_name=session.chapter_name,
        title=f"{subject_name} — {session.chapter_name} Quiz",
        generator_model=model_name,
        total_questions=payload.question_count,
        max_score=float(payload.question_count),
    )
    db.add(quiz)
    db.flush()

    for idx, item in enumerate(generated_items):
        db.add(
            QuizQuestion(
                quiz_id=quiz.id,
                question_index=idx,
                question_text=item["question_text"],
                topic_label=item["topic_label"],
                options_json=item["options"],
                difficulty=item["difficulty"],
                correct_index=item["correct_index"],
                explanation=item["explanation"],
            )
        )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Quiz)
            .where(
                Quiz.session_id == session.id,
                Quiz.student_id == student.id,
                Quiz.total_questions == payload.question_count,
            )
            .order_by(Quiz.created_at.desc())
        )
        if existing is None:
            raise
        return _to_quiz_out(existing)
    db.refresh(quiz)
    return _to_quiz_out(quiz)


@router.get("/quizzes/{quiz_id}", response_model=QuizOut)
def get_quiz(
    quiz_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.student_id == student.id))
    if quiz is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    return _to_quiz_out(quiz)


@router.get("/quizzes/{quiz_id}/result", response_model=QuizResultOut)
def get_quiz_result(
    quiz_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.student_id == student.id))
    if quiz is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    if quiz.submitted_at is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz has not been submitted yet")
    latest_log = db.scalar(
        select(EmailDeliveryLog)
        .where(
            EmailDeliveryLog.student_id == student.id,
            EmailDeliveryLog.exam_submission_id == str(quiz.id),
        )
        .order_by(EmailDeliveryLog.created_at.desc())
    )
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    rec = (
        latest_log.recipient_email
        if latest_log is not None
        else (profile.parent_email if profile is not None else None)
    )
    summary = build_email_status_summary(
        log=latest_log, recipient_email=rec, exam_submission_id=str(quiz.id)
    )
    return _to_quiz_result_out(quiz, parent_email_notification=summary)


@router.post("/quizzes/{quiz_id}/submit", response_model=QuizResultOut)
async def submit_quiz(
    quiz_id: UUID,
    payload: QuizSubmitRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.student_id == student.id))
    if quiz is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    if quiz.submitted_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz already submitted")

    answer_map = {item.question_id: item.selected_index for item in payload.answers}
    correct_count = 0
    incorrect_count = 0
    unanswered_count = 0
    topic_stats: dict[str, dict[str, int]] = {}

    for question in quiz.questions:
        selected = answer_map.get(question.id)
        question.student_answer_index = selected
        if selected is None:
            question.is_correct = None
            unanswered_count += 1
            is_correct = False
        else:
            is_correct = selected == question.correct_index
            question.is_correct = is_correct
            if is_correct:
                correct_count += 1
            else:
                incorrect_count += 1

        stats = topic_stats.setdefault(question.topic_label, {"correct": 0, "total": 0})
        stats["total"] += 1
        if is_correct:
            stats["correct"] += 1

    percentage = round((correct_count / max(quiz.total_questions, 1)) * 100.0, 2)
    weak_topics = []
    for label, stats in topic_stats.items():
        topic_pct = round((stats["correct"] / max(stats["total"], 1)) * 100.0, 2)
        if topic_pct < 70.0:
            weak_topics.append(
                {
                    "topic_label": label,
                    "correct": stats["correct"],
                    "total": stats["total"],
                    "accuracy_percentage": topic_pct,
                }
            )

    now = datetime.now(timezone.utc)
    created_at = (
        quiz.created_at if quiz.created_at.tzinfo is not None else quiz.created_at.replace(tzinfo=timezone.utc)
    )
    elapsed_seconds = (
        payload.completion_seconds
        if payload.completion_seconds is not None
        else max(1, int((now - created_at).total_seconds()))
    )

    quiz.score = float(correct_count)
    quiz.percentage = percentage
    quiz.correct_count = correct_count
    quiz.incorrect_count = incorrect_count
    quiz.unanswered_count = unanswered_count
    quiz.completion_seconds = elapsed_seconds
    quiz.weak_topics_json = weak_topics
    quiz.submitted_at = now

    # Update linked Topic mastery & weakness flag if applicable
    if quiz.topic_id is not None:
        topic = db.get(Topic, quiz.topic_id)
        if topic is not None:
            topic.mastery_score = percentage
            topic.is_weak = percentage < 70.0

    # Mark subject weak if recent quiz percentage is below 60%
    subject = db.get(Subject, quiz.subject_id)
    if subject is not None and percentage < 60.0:
        subject.is_weak = True

    db.commit()
    db.refresh(quiz)

    # Automatically send quiz results (with progress graph + PDF) to parent without failing saved result
    _, email_summary = await send_quiz_report_to_parents_async(db, quiz)

    return _to_quiz_result_out(quiz, parent_email_notification=email_summary)


@router.post("/quizzes/{quiz_id}/resend-email", response_model=ParentEmailNotificationOut)
async def resend_quiz_email(
    quiz_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.student_id == student.id))
    if quiz is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    if quiz.submitted_at is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz has not been submitted yet")

    try:
        _, summary = await resend_failed_submission_email_async(
            db, student_id=student.id, exam_submission_id=str(quiz.id)
        )
        return ParentEmailNotificationOut(**summary)
    except LookupError:
        _, summary = await send_quiz_report_to_parents_async(db, quiz)
        return ParentEmailNotificationOut(**summary)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
