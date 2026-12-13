import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import (
    ExamAttempt,
    ExamAttemptQuestion,
    ExamSchedule,
    MockTestResult,
    StudyTask,
    Subject,
    TaskStatus,
    Topic,
)
from app.models.notification import EmailDeliveryLog
from app.models.user import StudentProfile, User
from app.schemas.planner import (
    ExamAttemptOut,
    ExamAttemptQuestionGradedOut,
    ExamAttemptQuestionPublicOut,
    ExamAttemptResultOut,
    ExamAttemptStartRequest,
    ExamAttemptSubmitRequest,
    ExamScheduleCreate,
    ExamScheduleOut,
    ExamScheduleUpdate,
    GeneratePlanRequest,
    GeneratePlanResponse,
    MockTestAdaptResponse,
    MockTestCreate,
    MockTestOut,
    PlannerDashboardOut,
    PlannerDatasetContributeOut,
    PlannerDatasetContributeRequest,
    PlannerMLStatusOut,
    PlannerSubjectAnalyticsOut,
    RescheduleMissedResponse,
    SendRemindersResponse,
)
from app.schemas.student import ParentEmailNotificationOut, StudyTaskOut
from app.services.email_service import (
    build_email_status_summary,
    resend_failed_submission_email_async,
    send_exam_completion_report_async,
)
from app.services.fcm_service import send_push_to_user
from app.services.ollama_service import OllamaUnavailableError, generate_topic_quiz
from app.services.quiz_bank_service import generate_fallback_topic_quiz
from app.services.planner_ml_service import (
    PLANNER_DATASET_COLUMNS,
    PLANNER_RAW_DATASET_PATH,
    label_proficiency_from_score,
    planner_ml_service,
)
from app.services.planner_service import (
    compute_subject_priorities,
    generate_daily_study_plan,
    record_mock_test_and_adapt,
    reschedule_missed_tasks,
)

router = APIRouter(prefix="/planner", tags=["planner"])


@router.get("/dashboard", response_model=PlannerDashboardOut)
def get_planner_dashboard(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return predicted marks, weak/strong classification, timetable, mock history, readiness, and ML status."""
    today = date.today()
    ranked = compute_subject_priorities(db, student.id, today)
    db.commit()

    mocks = list(
        db.scalars(
            select(MockTestResult)
            .where(MockTestResult.student_id == student.id)
            .order_by(MockTestResult.taken_date.asc(), MockTestResult.created_at.asc())
        ).all()
    )
    tasks = list(
        db.scalars(
            select(StudyTask)
            .where(StudyTask.student_id == student.id)
            .order_by(StudyTask.scheduled_date.asc(), StudyTask.start_time_str.asc(), StudyTask.priority_score.desc())
        ).all()
    )

    readiness_vals = [float(item["readiness_score"]) for item in ranked]
    overall_readiness = round(sum(readiness_vals) / len(readiness_vals), 1) if readiness_vals else 0.0
    weak_subjects = [item["name"] for item in ranked if item["proficiency_label"] == "Weak"]
    strong_subjects = [item["name"] for item in ranked if item["proficiency_label"] == "Strong"]

    return PlannerDashboardOut(
        overall_readiness_score=overall_readiness,
        weak_subjects=weak_subjects,
        strong_subjects=strong_subjects,
        subjects=[PlannerSubjectAnalyticsOut(**item) for item in ranked],
        mock_tests=[MockTestOut.model_validate(m) for m in mocks],
        timetable=[StudyTaskOut.model_validate(t) for t in tasks],
        ml_status=PlannerMLStatusOut(**planner_ml_service.get_status()),
    )


@router.get("/predictions", response_model=list[PlannerSubjectAnalyticsOut])
def get_subject_predictions(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Recompute and return ML/rule predictions and proficiency classification per subject."""
    ranked = compute_subject_priorities(db, student.id, date.today())
    db.commit()
    return [PlannerSubjectAnalyticsOut(**item) for item in ranked]


@router.get("/ml/status", response_model=PlannerMLStatusOut)
def get_planner_ml_status():
    """Return honest ML training status, validation metrics, and dataset sample counts."""
    return PlannerMLStatusOut(**planner_ml_service.get_status())


@router.post("/ml/contribute", response_model=PlannerDatasetContributeOut, status_code=status.HTTP_201_CREATED)
def contribute_anonymized_planner_record(
    payload: PlannerDatasetContributeRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Store an anonymized, consent-verified subject outcome record for future model training."""
    if not payload.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit student consent is required to record anonymized performance metrics.",
        )

    ranked = compute_subject_priorities(db, student.id, date.today())
    info = next((r for r in ranked if r["subject_id"] == str(payload.subject_id)), None)
    if info is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    pid = "p_" + hashlib.sha256(str(student.id).encode("utf-8")).hexdigest()[:10]
    PLANNER_RAW_DATASET_PATH.parent.mkdir(parents=True, exist_ok=True)
    file_exists = PLANNER_RAW_DATASET_PATH.is_file()

    mocks = list(
        db.scalars(
            select(MockTestResult)
            .where(MockTestResult.student_id == student.id, MockTestResult.subject_id == payload.subject_id)
            .order_by(MockTestResult.taken_date.asc())
        ).all()
    )
    mock_trend = round(mocks[-1].percentage - mocks[-2].percentage, 2) if len(mocks) >= 2 else 0.0

    row = {
        "record_id": str(uuid4()),
        "participant_id": pid,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "completed_syllabus_pct": info["completed_syllabus_pct"],
        "total_syllabus_units": info["total_syllabus_units"],
        "previous_exam_marks": info["previous_exam_marks"] if info["previous_exam_marks"] is not None else (info["avg_mock_pct"] or 55.0),
        "latest_mock_pct": info["latest_mock_pct"] if info["latest_mock_pct"] is not None else (info["previous_exam_marks"] or 55.0),
        "avg_mock_pct": info["avg_mock_pct"] if info["avg_mock_pct"] is not None else (info["previous_exam_marks"] or 55.0),
        "mock_trend": mock_trend,
        "difficulty": info["difficulty"],
        "confidence_rating": info["confidence_rating"],
        "avg_attention_score": info["avg_attention_score"] if info["avg_attention_score"] is not None else 68.0,
        "final_exam_marks": round(payload.final_exam_marks, 2),
        "proficiency_class": label_proficiency_from_score(payload.final_exam_marks),
    }

    with PLANNER_RAW_DATASET_PATH.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(PLANNER_DATASET_COLUMNS))
        if not file_exists or PLANNER_RAW_DATASET_PATH.stat().st_size == 0:
            writer.writeheader()
        writer.writerow(row)

    with PLANNER_RAW_DATASET_PATH.open("r", encoding="utf-8") as handle:
        total_rows = max(0, sum(1 for _ in handle) - 1)

    return PlannerDatasetContributeOut(
        recorded=True,
        participant_id=pid,
        total_dataset_rows=total_rows,
        dataset_path=str(PLANNER_RAW_DATASET_PATH),
    )


@router.get("/mock-tests", response_model=list[MockTestOut])
def list_mock_tests(
    subject_id: UUID | None = None,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    stmt = select(MockTestResult).where(MockTestResult.student_id == student.id)
    if subject_id is not None:
        stmt = stmt.where(MockTestResult.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(MockTestResult.taken_date.asc(), MockTestResult.created_at.asc())).all()
    return [MockTestOut.model_validate(r) for r in rows]


@router.post("/mock-tests", response_model=MockTestAdaptResponse, status_code=status.HTTP_201_CREATED)
async def log_mock_test(
    payload: MockTestCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Log mock test marks, recalculate predictions & weak subjects, adapt timetable, and email parent."""
    subj = db.scalar(
        select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
    )
    if subj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    mock, updated_subject, regen_count = record_mock_test_and_adapt(
        db=db,
        student_id=student.id,
        subject_id=payload.subject_id,
        title=payload.title,
        score=payload.score,
        max_score=payload.max_score,
        taken_date=payload.taken_date or date.today(),
        notes=payload.notes,
        weak_topic_notes=payload.weak_topic_notes,
        auto_regenerate=payload.auto_regenerate_timetable,
    )
    mock.chapter_name = payload.chapter_name.strip()
    mock.total_questions = payload.total_questions
    mock.correct_answers = payload.correct_answers
    mock.incorrect_answers = payload.incorrect_answers
    mock.unanswered_questions = payload.unanswered_questions
    mock.time_taken_seconds = payload.time_taken_seconds
    ranked = compute_subject_priorities(db, student.id, date.today())
    db.commit()
    db.refresh(mock)
    overall_readiness = round(
        sum(float(r["readiness_score"]) for r in ranked) / max(1, len(ranked)), 1
    )

    total_q = mock.total_questions if mock.total_questions is not None else max(1, int(round(mock.max_score)))
    corr = mock.correct_answers if mock.correct_answers is not None else int(round(mock.score))
    unans = mock.unanswered_questions or 0
    inc = mock.incorrect_answers if mock.incorrect_answers is not None else max(0, total_q - corr - unans)
    weak_notes_list = [
        item.strip() for item in mock.weak_topic_notes.split(",") if item.strip()
    ]
    rec_topics = weak_notes_list or [
        t.title
        for t in db.scalars(
            select(Topic).where(Topic.subject_id == subj.id, Topic.student_id == student.id, Topic.is_weak.is_(True))
        ).all()
    ]
    perf_summary = (
        f"Scored {mock.score:.1f}/{mock.max_score:.1f} ({mock.percentage:.1f}%). "
        f"Planner proficiency updated to {updated_subject.get('proficiency_label', 'Evaluated')} "
        f"with overall readiness {overall_readiness}%."
    )
    improvements = [f"Revise weak topic: {t}" for t in rec_topics] or [
        f"Strong performance ({mock.percentage:.1f}%) — continue scheduled spaced revision."
    ]
    if mock.notes.strip():
        improvements.append(f"Notes: {mock.notes.strip()}")

    _, email_summary = await send_exam_completion_report_async(
        db,
        student_id=student.id,
        exam_submission_id=str(mock.id),
        source_type="mock_test",
        subject_id=subj.id,
        exam_name=mock.title,
        chapter_name=mock.chapter_name or "Full Syllabus Mock",
        completed_at=mock.created_at,
        total_questions=total_q,
        correct_answers=corr,
        incorrect_answers=inc,
        unanswered_questions=unans,
        total_marks=mock.max_score,
        marks_obtained=mock.score,
        percentage=mock.percentage,
        time_taken_seconds=mock.time_taken_seconds or 0,
        performance_summary=perf_summary,
        improvement_areas=improvements,
        recommended_topics=rec_topics or [subj.name],
    )

    return MockTestAdaptResponse(
        mock_test=MockTestOut.model_validate(mock),
        updated_subject=updated_subject,
        regenerated_tasks_count=regen_count,
        overall_readiness_score=overall_readiness,
        parent_email_notification=ParentEmailNotificationOut(**email_summary),
    )


@router.post("/mock-tests/{mock_test_id}/resend-email", response_model=ParentEmailNotificationOut)
async def resend_mock_test_email(
    mock_test_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    mock = db.scalar(
        select(MockTestResult).where(MockTestResult.id == mock_test_id, MockTestResult.student_id == student.id)
    )
    if mock is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mock test result not found")
    try:
        _, summary = await resend_failed_submission_email_async(
            db, student_id=student.id, exam_submission_id=str(mock.id)
        )
        return ParentEmailNotificationOut(**summary)
    except LookupError:
        subj = db.get(Subject, mock.subject_id)
        total_q = mock.total_questions or max(1, int(round(mock.max_score)))
        corr = mock.correct_answers if mock.correct_answers is not None else int(round(mock.score))
        unans = mock.unanswered_questions or 0
        inc = mock.incorrect_answers if mock.incorrect_answers is not None else max(0, total_q - corr - unans)
        rec = [x.strip() for x in mock.weak_topic_notes.split(",") if x.strip()] or [subj.name if subj else "Revision"]
        _, summary = await send_exam_completion_report_async(
            db,
            student_id=student.id,
            exam_submission_id=str(mock.id),
            source_type="mock_test",
            subject_id=mock.subject_id,
            exam_name=mock.title,
            chapter_name=mock.chapter_name or "Full Syllabus Mock",
            completed_at=mock.created_at,
            total_questions=total_q,
            correct_answers=corr,
            incorrect_answers=inc,
            unanswered_questions=unans,
            total_marks=mock.max_score,
            marks_obtained=mock.score,
            percentage=mock.percentage,
            time_taken_seconds=mock.time_taken_seconds or 0,
            performance_summary=f"Scored {mock.score:.1f}/{mock.max_score:.1f} ({mock.percentage:.1f}%).",
            improvement_areas=[f"Revise {r}" for r in rec],
            recommended_topics=rec,
            force_resend=True,
        )
        return ParentEmailNotificationOut(**summary)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


def _build_exam_notification_for_attempt(db: Session, student_id: UUID, attempt_id: UUID) -> dict | None:
    latest_log = db.scalar(
        select(EmailDeliveryLog)
        .where(
            EmailDeliveryLog.student_id == student_id,
            EmailDeliveryLog.exam_submission_id == str(attempt_id),
        )
        .order_by(EmailDeliveryLog.created_at.desc())
    )
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    rec = (
        latest_log.recipient_email
        if latest_log is not None
        else (profile.parent_email if profile is not None else None)
    )
    return build_email_status_summary(
        log=latest_log,
        recipient_email=rec,
        exam_submission_id=str(attempt_id),
    )


def _to_exam_attempt_out(db: Session, attempt: ExamAttempt, subject_name: str = "") -> ExamAttemptOut:
    notif = (
        _build_exam_notification_for_attempt(db, attempt.student_id, attempt.id)
        if attempt.status == "completed"
        else None
    )
    return ExamAttemptOut(
        id=attempt.id,
        subject_id=attempt.subject_id,
        subject_name=subject_name,
        exam_schedule_id=attempt.exam_schedule_id,
        mock_test_id=attempt.mock_test_id,
        title=attempt.title,
        chapter_name=attempt.chapter_name,
        status=attempt.status,
        generator_model=attempt.generator_model,
        total_questions=attempt.total_questions,
        correct_answers=attempt.correct_answers,
        incorrect_answers=attempt.incorrect_answers,
        unanswered_questions=attempt.unanswered_questions,
        total_marks=attempt.total_marks,
        marks_obtained=attempt.marks_obtained,
        percentage=attempt.percentage,
        time_taken_seconds=attempt.time_taken_seconds,
        performance_summary=attempt.performance_summary,
        improvement_areas=attempt.improvement_areas_json or [],
        recommended_topics=attempt.recommended_topics_json or [],
        started_at=attempt.started_at,
        paused_at=attempt.paused_at,
        completed_at=attempt.completed_at,
        questions=[
            ExamAttemptQuestionPublicOut(
                id=q.id,
                question_index=q.question_index,
                question_text=q.question_text,
                topic_label=q.topic_label,
                options=q.options_json,
            )
            for q in attempt.questions
        ],
        parent_email_notification=ParentEmailNotificationOut(**notif) if notif else None,
    )


def _to_exam_attempt_result_out(
    attempt: ExamAttempt,
    *,
    subject_name: str,
    notification: dict | None,
) -> ExamAttemptResultOut:
    return ExamAttemptResultOut(
        id=attempt.id,
        subject_id=attempt.subject_id,
        subject_name=subject_name,
        exam_schedule_id=attempt.exam_schedule_id,
        mock_test_id=attempt.mock_test_id,
        title=attempt.title,
        chapter_name=attempt.chapter_name,
        status=attempt.status,
        total_questions=attempt.total_questions,
        correct_answers=attempt.correct_answers,
        incorrect_answers=attempt.incorrect_answers,
        unanswered_questions=attempt.unanswered_questions,
        total_marks=attempt.total_marks,
        marks_obtained=attempt.marks_obtained or 0.0,
        percentage=attempt.percentage or 0.0,
        time_taken_seconds=attempt.time_taken_seconds or 0,
        performance_summary=attempt.performance_summary,
        improvement_areas=attempt.improvement_areas_json or [],
        recommended_topics=attempt.recommended_topics_json or [],
        completed_at=attempt.completed_at or datetime.now(timezone.utc),
        questions=[
            ExamAttemptQuestionGradedOut(
                id=q.id,
                question_index=q.question_index,
                question_text=q.question_text,
                topic_label=q.topic_label,
                options=q.options_json,
                correct_index=q.correct_index,
                student_answer_index=q.student_answer_index,
                is_correct=q.is_correct,
                explanation=q.explanation,
            )
            for q in attempt.questions
        ],
        parent_email_notification=ParentEmailNotificationOut(**notification) if notification else None,
    )


@router.get("/exam-attempts", response_model=list[ExamAttemptOut])
def list_exam_attempts(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    rows = list(
        db.scalars(
            select(ExamAttempt)
            .where(ExamAttempt.student_id == student.id)
            .order_by(ExamAttempt.started_at.desc())
            .limit(30)
        ).all()
    )
    subjects_map = {
        s.id: s.name
        for s in db.scalars(select(Subject).where(Subject.student_id == student.id)).all()
    }
    return [_to_exam_attempt_out(db, r, subject_name=subjects_map.get(r.subject_id, "")) for r in rows]


@router.post("/exam-attempts/start", response_model=ExamAttemptOut, status_code=status.HTTP_201_CREATED)
async def start_exam_attempt(
    payload: ExamAttemptStartRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Start an interactive exam attempt (in_progress). Does NOT send parent emails on start."""
    subj = db.scalar(
        select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
    )
    if subj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    if payload.exam_schedule_id is not None:
        sched = db.scalar(
            select(ExamSchedule).where(
                ExamSchedule.id == payload.exam_schedule_id,
                ExamSchedule.student_id == student.id,
            )
        )
        if sched is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam schedule not found")

    chapter = payload.chapter_name.strip() or subj.name
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    topics = list(
        db.scalars(
            select(Topic).where(Topic.subject_id == subj.id, Topic.student_id == student.id)
        ).all()
    )
    topic_hint = ", ".join(t.title for t in topics[:3]) if topics else None

    try:
        items, model_name = await generate_topic_quiz(
            subject_name=subj.name,
            chapter_name=chapter,
            topic_title=topic_hint,
            education_level=profile.education_level if profile else "",
            curriculum=profile.curriculum if profile else "",
            num_questions=payload.num_questions,
        )
    except OllamaUnavailableError:
        items, model_name = generate_fallback_topic_quiz(
            subject_name=subj.name,
            chapter_name=chapter,
            topic_title=topic_hint,
            num_questions=payload.num_questions,
        )

    if len(items) < payload.num_questions:
        fallback_items, _ = generate_fallback_topic_quiz(
            subject_name=subj.name,
            chapter_name=chapter,
            topic_title=topic_hint,
            num_questions=max(payload.num_questions, 20),
        )
        existing_questions = {item["question_text"].casefold() for item in items}
        for item in fallback_items:
            if item["question_text"].casefold() in existing_questions:
                continue
            items.append(item)
            existing_questions.add(item["question_text"].casefold())
            if len(items) >= payload.num_questions:
                break

    if len(items) < payload.num_questions:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not generate the requested number of exam questions.",
        )

    attempt = ExamAttempt(
        student_id=student.id,
        subject_id=subj.id,
        exam_schedule_id=payload.exam_schedule_id,
        title=payload.title.strip(),
        chapter_name=chapter,
        status="in_progress",
        generator_model=model_name,
        total_questions=len(items),
        total_marks=float(len(items)),
    )
    db.add(attempt)
    db.flush()

    for idx, item in enumerate(items):
        db.add(
            ExamAttemptQuestion(
                attempt_id=attempt.id,
                question_index=idx,
                question_text=item["question_text"],
                topic_label=item["topic_label"],
                options_json=item["options"],
                correct_index=item["correct_index"],
                explanation=item["explanation"],
            )
        )

    db.commit()
    db.refresh(attempt)
    return _to_exam_attempt_out(db, attempt, subject_name=subj.name)


@router.post("/exam-attempts/{attempt_id}/pause", response_model=ExamAttemptOut)
def pause_exam_attempt(
    attempt_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Pause an in-progress exam. Never sends parent emails."""
    attempt = db.scalar(
        select(ExamAttempt).where(ExamAttempt.id == attempt_id, ExamAttempt.student_id == student.id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")
    if attempt.status == "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Completed exams cannot be paused")
    if attempt.status == "abandoned":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Abandoned exams cannot be paused")
    attempt.status = "paused"
    attempt.paused_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(attempt)
    subj = db.get(Subject, attempt.subject_id)
    return _to_exam_attempt_out(db, attempt, subject_name=subj.name if subj else "")


@router.post("/exam-attempts/{attempt_id}/abandon", response_model=ExamAttemptOut)
def abandon_exam_attempt(
    attempt_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Mark an unsubmitted exam as abandoned. Never sends parent emails."""
    attempt = db.scalar(
        select(ExamAttempt).where(ExamAttempt.id == attempt_id, ExamAttempt.student_id == student.id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")
    if attempt.status == "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Completed exams cannot be abandoned")
    attempt.status = "abandoned"
    db.commit()
    db.refresh(attempt)
    subj = db.get(Subject, attempt.subject_id)
    return _to_exam_attempt_out(db, attempt, subject_name=subj.name if subj else "")


@router.post("/exam-attempts/{attempt_id}/submit", response_model=ExamAttemptResultOut)
async def submit_exam_attempt(
    attempt_id: UUID,
    payload: ExamAttemptSubmitRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Grade exam answers, persist results in PostgreSQL first, then asynchronously email parent."""
    attempt = db.scalar(
        select(ExamAttempt).where(ExamAttempt.id == attempt_id, ExamAttempt.student_id == student.id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")
    if attempt.status == "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam already submitted")
    if attempt.status == "abandoned":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Abandoned exam cannot be submitted")

    answer_map = {item.question_id: item.selected_index for item in payload.answers}
    correct_count = 0
    incorrect_count = 0
    unanswered_count = 0
    topic_stats: dict[str, dict[str, int]] = {}

    for question in attempt.questions:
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

    total_q = max(attempt.total_questions, len(attempt.questions), 1)
    total_marks = float(attempt.total_marks or total_q)
    marks_obtained = round((correct_count / total_q) * total_marks, 2)
    percentage = round((marks_obtained / max(total_marks, 1e-6)) * 100.0, 2)

    recommended_topics: list[str] = []
    improvement_areas: list[str] = []
    for label, stats in topic_stats.items():
        pct_topic = round((stats["correct"] / max(stats["total"], 1)) * 100.0, 1)
        if pct_topic < 70.0:
            recommended_topics.append(label)
            improvement_areas.append(
                f"Revise '{label}' ({stats['correct']}/{stats['total']} correct — {pct_topic}% accuracy)."
            )
    if unanswered_count > 0:
        improvement_areas.append(
            f"Complete all questions within exam time ({unanswered_count} unanswered)."
        )
    if not improvement_areas:
        improvement_areas.append("Strong mastery demonstrated across all tested exam topics.")

    now = datetime.now(timezone.utc)
    started_at = (
        attempt.started_at
        if attempt.started_at.tzinfo is not None
        else attempt.started_at.replace(tzinfo=timezone.utc)
    )
    elapsed_seconds = (
        payload.time_taken_seconds
        if payload.time_taken_seconds is not None
        else max(1, int((now - started_at).total_seconds()))
    )

    if percentage >= 80.0:
        band_summary = "Strong exam performance with high concept accuracy."
    elif percentage >= 60.0:
        band_summary = "Satisfactory performance; targeted revision recommended on missed topics."
    else:
        band_summary = "Needs focused revision; prioritize weak topics before the upcoming exam."

    perf_summary = (
        f"Obtained {marks_obtained:.1f}/{total_marks:.1f} ({percentage:.1f}%): "
        f"{correct_count} correct, {incorrect_count} incorrect, {unanswered_count} unanswered. {band_summary}"
    )

    mock, _, _ = record_mock_test_and_adapt(
        db=db,
        student_id=student.id,
        subject_id=attempt.subject_id,
        title=attempt.title,
        score=marks_obtained,
        max_score=total_marks,
        taken_date=now.date(),
        notes=perf_summary,
        weak_topic_notes=", ".join(recommended_topics),
        auto_regenerate=True,
    )
    mock.chapter_name = attempt.chapter_name
    mock.total_questions = total_q
    mock.correct_answers = correct_count
    mock.incorrect_answers = incorrect_count
    mock.unanswered_questions = unanswered_count
    mock.time_taken_seconds = elapsed_seconds

    attempt.mock_test_id = mock.id
    attempt.status = "completed"
    attempt.correct_answers = correct_count
    attempt.incorrect_answers = incorrect_count
    attempt.unanswered_questions = unanswered_count
    attempt.marks_obtained = marks_obtained
    attempt.percentage = percentage
    attempt.time_taken_seconds = elapsed_seconds
    attempt.performance_summary = perf_summary
    attempt.improvement_areas_json = improvement_areas
    attempt.recommended_topics_json = recommended_topics or [attempt.chapter_name or "Spaced Revision"]
    attempt.completed_at = now

    # Persist and commit exam results in PostgreSQL BEFORE dispatching email
    db.commit()
    db.refresh(attempt)

    subj = db.get(Subject, attempt.subject_id)
    subject_name = subj.name if subj else ""

    _, email_summary = await send_exam_completion_report_async(
        db,
        student_id=student.id,
        exam_submission_id=str(attempt.id),
        source_type="exam_attempt",
        subject_id=attempt.subject_id,
        exam_name=attempt.title,
        chapter_name=attempt.chapter_name,
        completed_at=attempt.completed_at or now,
        total_questions=total_q,
        correct_answers=correct_count,
        incorrect_answers=incorrect_count,
        unanswered_questions=unanswered_count,
        total_marks=total_marks,
        marks_obtained=marks_obtained,
        percentage=percentage,
        time_taken_seconds=elapsed_seconds,
        performance_summary=perf_summary,
        improvement_areas=improvement_areas,
        recommended_topics=attempt.recommended_topics_json,
    )

    return _to_exam_attempt_result_out(
        attempt, subject_name=subject_name, notification=email_summary
    )


@router.get("/exam-attempts/{attempt_id}", response_model=ExamAttemptResultOut)
def get_exam_attempt_report(
    attempt_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    attempt = db.scalar(
        select(ExamAttempt).where(ExamAttempt.id == attempt_id, ExamAttempt.student_id == student.id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")
    if attempt.status != "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam has not been submitted yet")
    subj = db.get(Subject, attempt.subject_id)
    notif = _build_exam_notification_for_attempt(db, student.id, attempt.id)
    return _to_exam_attempt_result_out(
        attempt, subject_name=subj.name if subj else "", notification=notif
    )


@router.post("/exam-attempts/{attempt_id}/resend-email", response_model=ParentEmailNotificationOut)
async def resend_exam_attempt_email(
    attempt_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    attempt = db.scalar(
        select(ExamAttempt).where(ExamAttempt.id == attempt_id, ExamAttempt.student_id == student.id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")
    if attempt.status != "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam has not been submitted yet")

    try:
        _, summary = await resend_failed_submission_email_async(
            db, student_id=student.id, exam_submission_id=str(attempt.id)
        )
        return ParentEmailNotificationOut(**summary)
    except LookupError:
        _, summary = await send_exam_completion_report_async(
            db,
            student_id=student.id,
            exam_submission_id=str(attempt.id),
            source_type="exam_attempt",
            subject_id=attempt.subject_id,
            exam_name=attempt.title,
            chapter_name=attempt.chapter_name,
            completed_at=attempt.completed_at or datetime.now(timezone.utc),
            total_questions=attempt.total_questions,
            correct_answers=attempt.correct_answers,
            incorrect_answers=attempt.incorrect_answers,
            unanswered_questions=attempt.unanswered_questions,
            total_marks=attempt.total_marks,
            marks_obtained=attempt.marks_obtained or 0.0,
            percentage=attempt.percentage or 0.0,
            time_taken_seconds=attempt.time_taken_seconds or 0,
            performance_summary=attempt.performance_summary,
            improvement_areas=attempt.improvement_areas_json or [],
            recommended_topics=attempt.recommended_topics_json or [],
            force_resend=True,
        )
        return ParentEmailNotificationOut(**summary)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/exams", response_model=list[ExamScheduleOut])
def list_exams(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(ExamSchedule)
        .where(ExamSchedule.student_id == student.id)
        .order_by(ExamSchedule.exam_date.asc())
    ).all()
    return [ExamScheduleOut.model_validate(r) for r in rows]


@router.post("/exams", response_model=ExamScheduleOut, status_code=status.HTTP_201_CREATED)
def create_exam(
    payload: ExamScheduleCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = db.scalar(
        select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
    )
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    exam = ExamSchedule(
        student_id=student.id,
        subject_id=subject.id,
        title=payload.title.strip(),
        exam_date=payload.exam_date,
        target_score=payload.target_score,
        notes=payload.notes.strip(),
    )
    db.add(exam)
    db.commit()
    db.refresh(exam)
    return ExamScheduleOut.model_validate(exam)


@router.patch("/exams/{exam_id}", response_model=ExamScheduleOut)
def update_exam(
    exam_id: UUID,
    payload: ExamScheduleUpdate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    exam = db.scalar(
        select(ExamSchedule).where(ExamSchedule.id == exam_id, ExamSchedule.student_id == student.id)
    )
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    if payload.title is not None:
        exam.title = payload.title.strip()
    if payload.exam_date is not None:
        exam.exam_date = payload.exam_date
    if payload.target_score is not None:
        exam.target_score = payload.target_score
    if payload.notes is not None:
        exam.notes = payload.notes.strip()
    db.commit()
    db.refresh(exam)
    return ExamScheduleOut.model_validate(exam)


@router.delete("/exams/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exam(
    exam_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    exam = db.scalar(
        select(ExamSchedule).where(ExamSchedule.id == exam_id, ExamSchedule.student_id == student.id)
    )
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    db.delete(exam)
    db.commit()


@router.post("/generate", response_model=GeneratePlanResponse)
def generate_plan(
    payload: GeneratePlanRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    start = payload.start_date or date.today()
    tasks, ranked_subjects = generate_daily_study_plan(
        db=db,
        student_id=student.id,
        start_date=start,
        horizon_days=payload.horizon_days,
        daily_budget_minutes=payload.daily_budget_minutes,
        preferred_start_hour=payload.preferred_start_hour,
        sleep_start_hour=payload.sleep_start_hour,
        break_minutes=payload.break_minutes,
        replace_pending=payload.replace_pending,
        include_revision_slots=payload.include_revision_slots,
    )
    return GeneratePlanResponse(
        generated_count=len(tasks),
        tasks=[StudyTaskOut.model_validate(t) for t in tasks],
        prioritized_subjects=ranked_subjects,
    )


@router.post("/reschedule-missed", response_model=RescheduleMissedResponse)
def reschedule_missed(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    tasks = reschedule_missed_tasks(db=db, student_id=student.id, today=date.today())
    return RescheduleMissedResponse(
        rescheduled_count=len(tasks),
        tasks=[StudyTaskOut.model_validate(t) for t in tasks],
    )


@router.post("/send-reminders", response_model=SendRemindersResponse)
def send_reminders(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    today = date.today()
    due_tasks = list(
        db.scalars(
            select(StudyTask).where(
                StudyTask.student_id == student.id,
                StudyTask.scheduled_date <= today,
                StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.RESCHEDULED]),
            )
        ).all()
    )
    if not due_tasks:
        return SendRemindersResponse(
            tasks_notified=0,
            fcm_status="none_due",
            detail="No pending study tasks due today.",
        )

    fcm_status, detail = send_push_to_user(
        db=db,
        user_id=student.id,
        title=f"StudyGuard Reminder: {len(due_tasks)} task(s) due",
        body="You have scheduled study timetable tasks waiting today in EyeLock StudyGuard.",
        category="study_reminder",
    )
    now = datetime.now(timezone.utc)
    for task in due_tasks:
        task.reminder_sent_at = now
    db.commit()

    return SendRemindersResponse(
        tasks_notified=len(due_tasks),
        fcm_status=fcm_status,
        detail=detail,
    )


@router.post("/send-exam-reminders", response_model=SendRemindersResponse)
def send_exam_reminders(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Send FCM reminders for upcoming exams within the next 7 days."""
    today = date.today()
    horizon = today + timedelta(days=7)
    upcoming = list(
        db.scalars(
            select(ExamSchedule).where(
                ExamSchedule.student_id == student.id,
                ExamSchedule.exam_date >= today,
                ExamSchedule.exam_date <= horizon,
            )
        ).all()
    )
    if not upcoming:
        return SendRemindersResponse(
            tasks_notified=0,
            fcm_status="none_due",
            detail="No exams scheduled within the next 7 days.",
        )

    fcm_status, detail = send_push_to_user(
        db=db,
        user_id=student.id,
        title=f"Upcoming Exam Alert ({len(upcoming)} soon)",
        body="You have an upcoming exam within 7 days. Check your EyeLock StudyGuard timetable.",
        category="exam_reminder",
    )
    return SendRemindersResponse(tasks_notified=len(upcoming), fcm_status=fcm_status, detail=detail)


@router.post("/send-mock-reminders", response_model=SendRemindersResponse)
def send_mock_reminders(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Send privacy-safe FCM reminders encouraging mock-test check-ins for active subjects."""
    today = date.today()
    upcoming_exams = list(
        db.scalars(
            select(ExamSchedule).where(
                ExamSchedule.student_id == student.id,
                ExamSchedule.exam_date >= today,
            )
        ).all()
    )
    subject_ids = {e.subject_id for e in upcoming_exams}
    if not subject_ids:
        return SendRemindersResponse(
            tasks_notified=0,
            fcm_status="none_due",
            detail="No active upcoming exams needing a mock-test check-in.",
        )

    fcm_status, detail = send_push_to_user(
        db=db,
        user_id=student.id,
        title="Mock Test Preparation Reminder",
        body="Take a timed practice mock test and update your EyeLock Exam Planner schedule.",
        category="mock_reminder",
    )
    return SendRemindersResponse(tasks_notified=len(subject_ids), fcm_status=fcm_status, detail=detail)
