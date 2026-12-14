import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_parent
from app.models.notification import EmailDeliveryLog, EmailReportType
from app.models.quiz import Quiz
from app.models.session import DistractionEvent, StudySession
from app.models.user import ParentStudentLink, StudentProfile, User
from app.schemas.auth import LinkedAccountOut, LinkStudentByCodeRequest, StudentOtpPendingResponse
from app.schemas.parent import (
    EmailDeliveryDetailOut,
    EmailDeliveryLogOut,
    ParentalControlSettingsOut,
    ParentEmailOtpVerifyRequest,
    ParentalControlSettingsUpdate,
    ParentEmailPreferencesOut,
    ParentEmailPreferencesUpdate,
    ParentStudentOverviewOut,
    ParentStudentReportOut,
    TriggerSummaryRequest,
)
from app.schemas.session import SessionOut
from app.services.analytics_service import get_student_performance
from app.services.auth_service import (
    link_parent_to_student,
    request_parent_account_email_otp_async,
    verify_parent_account_email_otp,
)
from app.services.email_service import (
    build_pdf_for_email_log,
    send_periodic_summary_to_parents,
)
from app.services.fcm_service import get_or_create_notification_preferences

router = APIRouter(prefix="/parent", tags=["parent"])

_EMAIL_FORMAT_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _controls_from_link(link: ParentStudentLink) -> ParentalControlSettingsOut:
    return ParentalControlSettingsOut(
        student_id=link.student_id,
        receive_email_reports=link.receive_email_reports,
        enforce_screen_pinning=link.enforce_screen_pinning,
        max_daily_study_minutes=link.max_daily_study_minutes,
        distraction_alert_threshold=link.distraction_alert_threshold,
        notify_on_distraction_beep=link.notify_on_distraction_beep,
        allowed_study_start_hour=link.allowed_study_start_hour,
        allowed_study_end_hour=link.allowed_study_end_hour,
    )


def _verify_parent_link(db: Session, parent_id: UUID, student_id: UUID) -> ParentStudentLink:
    link = db.scalar(
        select(ParentStudentLink).where(
            ParentStudentLink.parent_id == parent_id,
            ParentStudentLink.student_id == student_id,
        )
    )
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not linked to this student account",
        )
    return link


def _build_student_overview(
    db: Session, link: ParentStudentLink, student: User
) -> ParentStudentOverviewOut:
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    sessions = list(
        db.scalars(select(StudySession).where(StudySession.student_id == student.id)).all()
    )
    quizzes = list(
        db.scalars(
            select(Quiz).where(Quiz.student_id == student.id, Quiz.percentage.is_not(None))
        ).all()
    )
    total_mins = round(sum(s.actual_duration_seconds for s in sessions) / 60.0, 2)
    att_vals = [s.average_attention_score for s in sessions if s.average_attention_score is not None]
    avg_att = round(sum(att_vals) / len(att_vals), 2) if att_vals else None
    quiz_vals = [q.percentage for q in quizzes if q.percentage is not None]
    avg_quiz = round(sum(quiz_vals) / len(quiz_vals), 2) if quiz_vals else None

    return ParentStudentOverviewOut(
        student_id=student.id,
        full_name=student.full_name,
        email=student.email,
        education_level=profile.education_level if profile else "",
        curriculum=profile.curriculum if profile else "",
        course=profile.course if profile else "",
        relationship_label=link.relationship_label,
        receive_email_reports=link.receive_email_reports,
        total_sessions=len(sessions),
        total_study_minutes=total_mins,
        average_attention_score=avg_att,
        average_quiz_percentage=avg_quiz,
    )


def _build_email_prefs_out(db: Session, parent: User) -> ParentEmailPreferencesOut:
    pref = get_or_create_notification_preferences(db, parent.id)
    links = list(
        db.scalars(select(ParentStudentLink).where(ParentStudentLink.parent_id == parent.id)).all()
    )
    any_enabled = any(l.receive_email_reports for l in links)
    return ParentEmailPreferencesOut(
        email=parent.email,
        email_verified=parent.email_verified,
        email_frequency=pref.email_frequency,
        daily_summary_enabled=pref.daily_summary_enabled,
        weekly_summary_enabled=pref.weekly_summary_enabled,
        receive_email_reports_any_link=any_enabled,
    )


@router.get("/students", response_model=list[ParentStudentOverviewOut])
def list_linked_students(
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    links = list(
        db.scalars(select(ParentStudentLink).where(ParentStudentLink.parent_id == parent.id)).all()
    )
    overviews: list[ParentStudentOverviewOut] = []
    for link in links:
        student = db.get(User, link.student_id)
        if student is not None:
            overviews.append(_build_student_overview(db, link, student))
    return overviews


@router.post("/link-student", response_model=LinkedAccountOut, status_code=status.HTTP_201_CREATED)
def link_student(
    payload: LinkStudentByCodeRequest,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    link = link_parent_to_student(
        db=db,
        parent=parent,
        student_link_code=payload.student_link_code,
        relationship_label=payload.relationship_label,
        receive_email_reports=payload.receive_email_reports,
    )
    student = db.get(User, link.student_id)
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return LinkedAccountOut(
        link_id=link.id,
        user_id=student.id,
        full_name=student.full_name,
        email=student.email,
        relationship_label=link.relationship_label,
        receive_email_reports=link.receive_email_reports,
        created_at=link.created_at,
    )


@router.get("/students/{student_id}/report", response_model=ParentStudentReportOut)
def get_linked_student_report(
    student_id: UUID,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    link = _verify_parent_link(db, parent.id, student_id)
    student = db.get(User, student_id)
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

    overview = _build_student_overview(db, link, student)
    sessions = list(
        db.scalars(
            select(StudySession)
            .where(StudySession.student_id == student_id)
            .order_by(StudySession.started_at.desc())
            .limit(10)
        ).all()
    )
    quizzes = list(
        db.scalars(
            select(Quiz)
            .where(Quiz.student_id == student_id)
            .order_by(Quiz.created_at.desc())
            .limit(10)
        ).all()
    )
    analytics_daily = get_student_performance(db, student_id, period="daily")
    analytics_weekly = get_student_performance(db, student_id, period="weekly")
    pref = get_or_create_notification_preferences(db, parent.id)

    session_chapters = {s.id: s.chapter_name for s in sessions}
    distraction_rows = list(
        db.scalars(
            select(DistractionEvent)
            .join(StudySession, StudySession.id == DistractionEvent.session_id)
            .where(StudySession.student_id == student_id)
            .order_by(DistractionEvent.occurred_at.desc())
            .limit(20)
        ).all()
    )
    recent_distractions = [
        {
            "id": str(ev.id),
            "session_id": str(ev.session_id),
            "chapter_name": session_chapters.get(ev.session_id, "Study Session"),
            "reason": ev.reason,
            "warning_level": ev.warning_level,
            "beep_triggered": ev.beep_triggered,
            "attention_score": ev.attention_score,
            "occurred_at": ev.occurred_at.isoformat(),
        }
        for ev in distraction_rows
    ]

    email_logs = list(
        db.scalars(
            select(EmailDeliveryLog)
            .where(
                EmailDeliveryLog.parent_id == parent.id,
                EmailDeliveryLog.student_id == student_id,
            )
            .order_by(EmailDeliveryLog.created_at.desc())
            .limit(20)
        ).all()
    )

    return ParentStudentReportOut(
        overview=overview,
        recent_sessions=[SessionOut.model_validate(s) for s in sessions],
        recent_quizzes=[
            {
                "id": str(q.id),
                "title": q.title,
                "chapter_name": q.chapter_name,
                "score": q.score,
                "max_score": q.max_score,
                "percentage": q.percentage,
                "correct_count": q.correct_count,
                "incorrect_count": q.incorrect_count,
                "completion_seconds": q.completion_seconds,
                "weak_topics": q.weak_topics_json or [],
                "submitted_at": q.submitted_at.isoformat() if q.submitted_at else None,
            }
            for q in quizzes
        ],
        weak_topics=analytics_weekly.weak_topics,
        analytics_daily=analytics_daily,
        analytics_weekly=analytics_weekly,
        subject_performance=analytics_weekly.subject_performance,
        topic_performance=analytics_weekly.topic_performance,
        strong_subjects=analytics_weekly.strong_subjects,
        weak_subjects=analytics_weekly.weak_subjects,
        total_correct_answers=analytics_weekly.total_correct_answers,
        total_incorrect_answers=analytics_weekly.total_incorrect_answers,
        learning_improvement_pct=analytics_weekly.learning_progress_delta_pct,
        parent_email_verified=parent.email_verified,
        email_frequency=pref.email_frequency,
        recent_distractions=recent_distractions,
        parental_controls=_controls_from_link(link),
        email_logs=[EmailDeliveryLogOut.model_validate(log) for log in email_logs],
    )


@router.get("/students/{student_id}/controls", response_model=ParentalControlSettingsOut)
def get_student_parental_controls(
    student_id: UUID,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    """Fetch parental control settings for a linked student."""
    link = _verify_parent_link(db, parent.id, student_id)
    return _controls_from_link(link)


@router.patch("/students/{student_id}/controls", response_model=ParentalControlSettingsOut)
def update_student_parental_controls(
    student_id: UUID,
    payload: ParentalControlSettingsUpdate,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    """Update parental control settings for a linked student."""
    link = _verify_parent_link(db, parent.id, student_id)
    if payload.receive_email_reports is not None:
        link.receive_email_reports = payload.receive_email_reports
    if payload.enforce_screen_pinning is not None:
        link.enforce_screen_pinning = payload.enforce_screen_pinning
    if payload.max_daily_study_minutes is not None:
        link.max_daily_study_minutes = payload.max_daily_study_minutes
    if payload.distraction_alert_threshold is not None:
        link.distraction_alert_threshold = payload.distraction_alert_threshold
    if payload.notify_on_distraction_beep is not None:
        link.notify_on_distraction_beep = payload.notify_on_distraction_beep
    if payload.allowed_study_start_hour is not None:
        link.allowed_study_start_hour = payload.allowed_study_start_hour
    if payload.allowed_study_end_hour is not None:
        link.allowed_study_end_hour = payload.allowed_study_end_hour

    db.commit()
    db.refresh(link)
    return _controls_from_link(link)


@router.post("/students/{student_id}/send-summary", response_model=list[EmailDeliveryLogOut])
def trigger_student_summary_email(
    student_id: UUID,
    payload: TriggerSummaryRequest,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    _verify_parent_link(db, parent.id, student_id)
    if payload.report_type not in (
        EmailReportType.DAILY_SUMMARY,
        EmailReportType.WEEKLY_SUMMARY,
        EmailReportType.MONTHLY_SUMMARY,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="report_type must be daily_summary, weekly_summary, or monthly_summary",
        )
    logs = send_periodic_summary_to_parents(
        db, student_id=student_id, report_type=payload.report_type, force_manual=True
    )
    return [EmailDeliveryLogOut.model_validate(log) for log in logs]


@router.get("/email-logs", response_model=list[EmailDeliveryLogOut])
def list_parent_email_logs(
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    logs = list(
        db.scalars(
            select(EmailDeliveryLog)
            .where(EmailDeliveryLog.parent_id == parent.id)
            .order_by(EmailDeliveryLog.created_at.desc())
            .limit(50)
        ).all()
    )
    return [EmailDeliveryLogOut.model_validate(log) for log in logs]


@router.get("/email-logs/{log_id}", response_model=EmailDeliveryDetailOut)
def preview_parent_email_log(
    log_id: UUID,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    log = db.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.id == log_id, EmailDeliveryLog.parent_id == parent.id
        )
    )
    if log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email report log not found")
    return EmailDeliveryDetailOut.model_validate(log)


@router.get("/email-logs/{log_id}/pdf")
def download_parent_email_pdf(
    log_id: UUID,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    log = db.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.id == log_id, EmailDeliveryLog.parent_id == parent.id
        )
    )
    if log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email report log not found")
    pdf_bytes = build_pdf_for_email_log(db, log)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="EyeLock_Report_{str(log.id)[:8]}.pdf"'
        },
    )


@router.get("/email-preferences", response_model=ParentEmailPreferencesOut)
def get_parent_email_preferences(
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    return _build_email_prefs_out(db, parent)


@router.put("/email-preferences", response_model=ParentEmailPreferencesOut)
def update_parent_email_preferences(
    payload: ParentEmailPreferencesUpdate,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    pref = get_or_create_notification_preferences(db, parent.id)
    if payload.email_frequency is not None:
        pref.email_frequency = payload.email_frequency
        if payload.email_frequency == "unsubscribed":
            pref.daily_summary_enabled = False
            pref.weekly_summary_enabled = False
    if payload.daily_summary_enabled is not None:
        pref.daily_summary_enabled = payload.daily_summary_enabled
    if payload.weekly_summary_enabled is not None:
        pref.weekly_summary_enabled = payload.weekly_summary_enabled
    if payload.receive_email_reports_all_links is not None:
        links = list(
            db.scalars(select(ParentStudentLink).where(ParentStudentLink.parent_id == parent.id)).all()
        )
        for link in links:
            link.receive_email_reports = payload.receive_email_reports_all_links
    db.commit()
    return _build_email_prefs_out(db, parent)


@router.post("/verify-email", response_model=StudentOtpPendingResponse)
async def request_parent_email_verification_otp(
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    """Send a short-lived OTP to the authenticated parent's registered email."""
    if not _EMAIL_FORMAT_RE.match(parent.email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registered parent email format is invalid.",
        )
    return await request_parent_account_email_otp_async(db, parent=parent)


@router.post("/verify-email/confirm", response_model=ParentEmailPreferencesOut)
def confirm_parent_email_verification_otp(
    payload: ParentEmailOtpVerifyRequest,
    parent: User = Depends(require_parent),
    db: Session = Depends(get_db),
):
    """Verify the authenticated parent's registered email using its one-time code."""
    verify_parent_account_email_otp(db, parent=parent, code=payload.code)
    return _build_email_prefs_out(db, parent)
