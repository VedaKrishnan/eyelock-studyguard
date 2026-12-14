from datetime import date, datetime, timezone
import html
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import ExamSchedule, StudyTask, Subject, TaskStatus, Topic
from app.models.chat import ChatMessage
from app.models.learning import LearningMaterial
from app.models.notification import EmailDeliveryLog, EmailDeliveryStatus, EmailReportType
from app.models.quiz import Quiz
from app.models.session import (
    AttentionSample,
    DistractionEvent,
    StudentGazeCalibration,
    StudySession,
)
from app.models.user import ParentStudentLink, StudentProfile, User
from app.schemas.auth import LinkedAccountOut, UserOut
from app.schemas.parent import ParentalControlSettingsOut
from app.schemas.student import (
    HomeDashboardOut,
    ParentEmailNotificationOut,
    ParentEmailVerificationOut,
    ParentEmailVerifyConfirmRequest,
    PrivacyOverviewOut,
    PrivacyPurgeRequest,
    PrivacyPurgeResultOut,
    SmtpConfigurationStatusOut,
    StudentCalibrationOut,
    StudentCalibrationRequest,
    StudentEmailDeliveryOut,
    StudentEmailStatusOut,
    StudentProfileOut,
    StudentProfileUpdate,
    StudyTaskCreate,
    StudyTaskOut,
    StudyTaskUpdate,
    SubjectCreate,
    SubjectOut,
    SubjectUpdate,
    TopicCreate,
    TopicOut,
    TopicUpdate,
)
from app.services.fcm_service import compute_smart_study_reminders
from app.services.email_service import (
    PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
    PARENT_EMAIL_OTP_TTL_SECONDS,
    ParentEmailOtpAttemptLimitError,
    ParentEmailOtpCooldownError,
    compute_parent_email_status_label,
    get_smtp_configuration_status,
    mask_email_address,
    send_parent_email_verification_async,
    validate_recipient_email,
    verify_parent_email_with_code,
    verify_parent_email_with_link_token,
)

router = APIRouter(prefix="/student", tags=["student"])


def _get_or_create_profile(db: Session, student: User) -> StudentProfile:
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    if profile is None:
        profile = StudentProfile(user_id=student.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def _linked_parents_for_student(db: Session, student_id: UUID) -> list[LinkedAccountOut]:
    links = list(
        db.scalars(
            select(ParentStudentLink).where(ParentStudentLink.student_id == student_id)
        ).all()
    )
    results: list[LinkedAccountOut] = []
    for link in links:
        parent = db.get(User, link.parent_id)
        if parent is None:
            continue
        results.append(
            LinkedAccountOut(
                link_id=link.id,
                user_id=parent.id,
                full_name=parent.full_name,
                email=parent.email,
                relationship_label=link.relationship_label,
                receive_email_reports=link.receive_email_reports,
                created_at=link.created_at,
            )
        )
    return results


def _latest_parent_email_verification_log(
    db: Session,
    student_id: UUID,
    parent_email: str | None,
) -> EmailDeliveryLog | None:
    normalized_parent_email = (parent_email or "").strip().lower()
    if not normalized_parent_email:
        return None
    return db.scalar(
        select(EmailDeliveryLog)
        .where(
            EmailDeliveryLog.student_id == student_id,
            EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
            func.lower(EmailDeliveryLog.recipient_email) == normalized_parent_email,
        )
        .order_by(EmailDeliveryLog.created_at.desc())
    )


def _build_student_profile_out(
    db: Session, student: User, profile: StudentProfile
) -> StudentProfileOut:
    latest_verification_log = _latest_parent_email_verification_log(
        db, student.id, profile.parent_email
    )
    badge = compute_parent_email_status_label(profile, latest_verification_log)
    return StudentProfileOut(
        user=UserOut.model_validate(student),
        education_level=profile.education_level,
        curriculum=profile.curriculum,
        course=profile.course,
        bio=profile.bio,
        link_code=profile.link_code,
        parent_email=profile.parent_email,
        parent_email_verified=bool(profile.parent_email_verified),
        parent_email_verified_at=profile.parent_email_verified_at,
        parent_email_status=badge,
        parent_email_last_sent_at=profile.parent_email_last_sent_at,
        last_email_status=(
            latest_verification_log.status.value
            if latest_verification_log is not None
            else None
        ),
        last_email_sent_at=(
            (latest_verification_log.sent_at or latest_verification_log.created_at)
            if latest_verification_log is not None
            else None
        ),
        last_email_error=(
            latest_verification_log.last_error
            if latest_verification_log is not None
            else None
        ),
        last_email_log_id=(
            latest_verification_log.id
            if latest_verification_log is not None
            else None
        ),
        last_email_can_resend=(
            latest_verification_log is not None
            and latest_verification_log.status != EmailDeliveryStatus.SENT
        ),
        daily_study_goal_minutes=profile.daily_study_goal_minutes,
        alert_sound_enabled=profile.alert_sound_enabled,
        alert_volume=profile.alert_volume,
        linked_parents=_linked_parents_for_student(db, student.id),
    )


@router.get("/profile", response_model=StudentProfileOut)
def get_profile(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    profile = _get_or_create_profile(db, student)
    return _build_student_profile_out(db, student, profile)


@router.get("/parental-controls", response_model=ParentalControlSettingsOut)
def get_effective_parental_controls(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return effective parental controls configured by linked parent accounts (or defaults)."""
    links = list(
        db.scalars(
            select(ParentStudentLink).where(ParentStudentLink.student_id == student.id)
        ).all()
    )
    if not links:
        return ParentalControlSettingsOut(
            student_id=student.id,
            receive_email_reports=False,
            enforce_screen_pinning=True,
            max_daily_study_minutes=180,
            distraction_alert_threshold=3,
            notify_on_distraction_beep=True,
            allowed_study_start_hour=6,
            allowed_study_end_hour=22,
        )
    return ParentalControlSettingsOut(
        student_id=student.id,
        receive_email_reports=any(l.receive_email_reports for l in links),
        enforce_screen_pinning=any(l.enforce_screen_pinning for l in links),
        max_daily_study_minutes=min(l.max_daily_study_minutes for l in links),
        distraction_alert_threshold=min(l.distraction_alert_threshold for l in links),
        notify_on_distraction_beep=any(l.notify_on_distraction_beep for l in links),
        allowed_study_start_hour=max(l.allowed_study_start_hour for l in links),
        allowed_study_end_hour=min(l.allowed_study_end_hour for l in links),
    )


@router.patch("/profile", response_model=StudentProfileOut)
def update_profile(
    payload: StudentProfileUpdate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    profile = _get_or_create_profile(db, student)
    if payload.full_name is not None:
        student.full_name = payload.full_name.strip()
    if payload.education_level is not None:
        profile.education_level = payload.education_level.strip()
    if payload.curriculum is not None:
        profile.curriculum = payload.curriculum.strip()
    if payload.course is not None:
        profile.course = payload.course.strip()
    if payload.bio is not None:
        profile.bio = payload.bio.strip()
    if payload.daily_study_goal_minutes is not None:
        profile.daily_study_goal_minutes = payload.daily_study_goal_minutes
    if "parent_email" in payload.model_fields_set:
        new_email = str(payload.parent_email).lower() if payload.parent_email else None
        if new_email != profile.parent_email:
            profile.parent_email = new_email
            profile.parent_email_verified = False
            profile.parent_email_verified_at = None
            profile.parent_email_otp_hash = None
            profile.parent_email_token_hash = None
            profile.parent_email_otp_expires_at = None
            profile.parent_email_otp_attempts = 0
    if payload.alert_sound_enabled is not None:
        profile.alert_sound_enabled = payload.alert_sound_enabled
    if payload.alert_volume is not None:
        profile.alert_volume = round(float(payload.alert_volume), 2)

    db.commit()
    db.refresh(student)
    db.refresh(profile)
    return _build_student_profile_out(db, student, profile)


@router.post("/parent-email/send-verification", response_model=ParentEmailVerificationOut)
async def send_parent_email_verification(
    request: Request,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Generate and send a one-time OTP + verification link to the authenticated student's parent email."""
    profile = _get_or_create_profile(db, student)
    if not profile.parent_email or not profile.parent_email.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter and save a valid parent email address first.",
        )
    if profile.parent_email_verified:
        return ParentEmailVerificationOut(
            sent=False,
            already_verified=True,
            parent_email_verified=True,
            parent_email_status="verified",
            masked_recipient=mask_email_address(profile.parent_email),
            delivery_status="verified",
            message="Parent email is already verified.",
            expires_in_seconds=PARENT_EMAIL_OTP_TTL_SECONDS,
            cooldown_seconds=PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
        )

    try:
        settings = get_settings()
        log, summary = await send_parent_email_verification_async(
            db,
            student=student,
            profile=profile,
            verify_base_url=settings.PUBLIC_BACKEND_URL or str(request.base_url),
        )
    except ParentEmailOtpCooldownError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    badge = compute_parent_email_status_label(profile, log)
    return ParentEmailVerificationOut(
        sent=log.status == EmailDeliveryStatus.SENT,
        already_verified=False,
        parent_email_verified=False,
        parent_email_status=badge,
        masked_recipient=summary.get("masked_recipient"),
        delivery_status=summary.get("delivery_status", log.status.value),
        message=summary.get("message", "Verification status updated."),
        failure_reason=summary.get("failure_reason"),
        sent_at=summary.get("sent_at"),
        expires_in_seconds=PARENT_EMAIL_OTP_TTL_SECONDS,
        cooldown_seconds=PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
    )


@router.post("/parent-email/verify", response_model=StudentProfileOut)
def confirm_parent_email_otp(
    payload: ParentEmailVerifyConfirmRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Verify the authenticated student's saved parent_email using a one-time 6-digit code."""
    profile = _get_or_create_profile(db, student)
    try:
        updated = verify_parent_email_with_code(
            db, student=student, profile=profile, code=payload.code
        )
    except ParentEmailOtpAttemptLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_student_profile_out(db, student, updated)


@router.get("/parent-email/verify-link", response_class=HTMLResponse)
def confirm_parent_email_link(
    token: str = Query(min_length=8),
    db: Session = Depends(get_db),
):
    """Public one-time verification endpoint clicked from parent's inbox email."""
    try:
        verify_parent_email_with_link_token(db, token=token)
        return HTMLResponse(
            content=(
                "<html><body style='font-family:Arial,sans-serif;background:#070b19;color:#f8fafc;"
                "display:flex;align-items:center;justify-content:center;min-height:100vh;'>"
                "<div style='max-width:460px;padding:28px;border-radius:14px;background:#0f172a;"
                "border:1px solid #22d3ee;text-align:center;'>"
                "<h2 style='color:#22d3ee;margin-top:0;'>Parent Email Verified</h2>"
                "<p style='color:#cbd5e1;'>Thank you! Your email address is now verified in "
                "EyeLock StudyGuard and will automatically receive exam completion reports.</p>"
                "</div></body></html>"
            ),
            status_code=200,
        )
    except ValueError as exc:
        return HTMLResponse(
            content=(
                "<html><body style='font-family:Arial,sans-serif;background:#070b19;color:#f8fafc;"
                "display:flex;align-items:center;justify-content:center;min-height:100vh;'>"
                "<div style='max-width:460px;padding:28px;border-radius:14px;background:#0f172a;"
                "border:1px solid #f43f5e;text-align:center;'>"
                "<h2 style='color:#fb7185;margin-top:0;'>Verification Link Invalid</h2>"
                f"<p style='color:#cbd5e1;'>{html.escape(str(exc))}</p>"
                "</div></body></html>"
            ),
            status_code=400,
        )


@router.get("/calibration", response_model=StudentCalibrationOut)
def get_gaze_calibration(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    cal = db.scalar(
        select(StudentGazeCalibration).where(StudentGazeCalibration.student_id == student.id)
    )
    if cal is None:
        return StudentCalibrationOut(calibrated=False)
    return StudentCalibrationOut(
        calibrated=True,
        calibration_version=cal.calibration_version,
        baseline_gaze_x=cal.baseline_gaze_x,
        baseline_gaze_y=cal.baseline_gaze_y,
        left_gaze_x=cal.left_gaze_x,
        right_gaze_x=cal.right_gaze_x,
        up_gaze_y=cal.up_gaze_y,
        down_gaze_y=cal.down_gaze_y,
        baseline_yaw_deg=cal.baseline_yaw_deg,
        baseline_pitch_deg=cal.baseline_pitch_deg,
        yaw_threshold_deg=cal.yaw_threshold_deg,
        pitch_down_threshold_deg=cal.pitch_down_threshold_deg,
        pitch_up_threshold_deg=cal.pitch_up_threshold_deg,
        ear_open_baseline=cal.ear_open_baseline,
        ear_closed_threshold=cal.ear_closed_threshold,
        lighting_note=cal.lighting_note,
        sample_counts=cal.sample_counts_json or {},
        updated_at=cal.updated_at,
    )


@router.get("/email-status", response_model=StudentEmailStatusOut)
def get_student_email_status(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return non-sensitive SMTP readiness, parent email status, and student's own delivery logs."""
    profile = _get_or_create_profile(db, student)
    smtp_info = get_smtp_configuration_status()
    raw_pe = (profile.parent_email or "").strip()
    pe_configured = bool(raw_pe)
    pe_valid = False
    masked_pe = mask_email_address(raw_pe) if pe_configured else None
    if pe_configured:
        try:
            validate_recipient_email(raw_pe)
            pe_valid = True
        except ValueError:
            pe_valid = False

    logs = list(
        db.scalars(
            select(EmailDeliveryLog)
            .where(EmailDeliveryLog.student_id == student.id)
            .order_by(EmailDeliveryLog.created_at.desc())
            .limit(20)
        ).all()
    )
    badge = compute_parent_email_status_label(
        profile,
        _latest_parent_email_verification_log(db, student.id, profile.parent_email),
    )
    return StudentEmailStatusOut(
        smtp=SmtpConfigurationStatusOut(**smtp_info),
        parent_email_configured=pe_configured,
        parent_email_valid=pe_valid,
        parent_email_verified=bool(profile.parent_email_verified),
        parent_email_verified_at=profile.parent_email_verified_at,
        parent_email_status=badge,
        masked_parent_email=masked_pe,
        recent_deliveries=[
            StudentEmailDeliveryOut(
                id=log.id,
                report_type=log.report_type.value,
                source_type=log.source_type,
                exam_submission_id=log.exam_submission_id,
                subject_line=log.subject_line,
                masked_recipient=mask_email_address(log.recipient_email),
                status=log.status.value,
                retry_count=log.retry_count,
                max_retries=log.max_retries,
                failure_reason=log.last_error,
                can_resend=log.status != EmailDeliveryStatus.SENT,
                sent_at=log.sent_at,
                created_at=log.created_at,
            )
            for log in logs
        ],
    )


@router.post("/calibration", response_model=StudentCalibrationOut)
def save_gaze_calibration(
    payload: StudentCalibrationRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    buckets: dict[str, list] = {k: [] for k in ("center", "left", "right", "up", "down")}
    for obs in payload.observations:
        if obs.face_confidence < 0.45:
            continue
        if obs.target in buckets:
            buckets[obs.target].append(obs)

    missing = [k for k, items in buckets.items() if len(items) < 2]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At least 2 valid observations (confidence >= 0.45) required for each position; missing: {', '.join(missing)}",
        )

    def _mean(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4)

    base_gx = _mean([o.gaze_x for o in buckets["center"]])
    base_gy = _mean([o.gaze_y for o in buckets["center"]])
    base_yaw = _mean([o.yaw_deg for o in buckets["center"]])
    base_pitch = _mean([o.pitch_deg for o in buckets["center"]])
    ear_open = max(0.20, min(0.38, _mean([o.ear for o in buckets["center"]])))
    ear_closed = round(max(0.15, min(0.23, ear_open * 0.72)), 4)

    left_gx = _mean([o.gaze_x for o in buckets["left"]])
    right_gx = _mean([o.gaze_x for o in buckets["right"]])
    up_gy = _mean([o.gaze_y for o in buckets["up"]])
    down_gy = _mean([o.gaze_y for o in buckets["down"]])

    left_yaw_span = abs(_mean([o.yaw_deg for o in buckets["left"]]) - base_yaw)
    right_yaw_span = abs(_mean([o.yaw_deg for o in buckets["right"]]) - base_yaw)
    measured_yaw = max(left_yaw_span, right_yaw_span)
    yaw_thresh = round(max(13.0, min(24.0, measured_yaw * 0.72 if measured_yaw >= 10.0 else 18.0)), 1)

    down_pitch_span = abs(_mean([o.pitch_deg for o in buckets["down"]]) - base_pitch)
    up_pitch_span = abs(_mean([o.pitch_deg for o in buckets["up"]]) - base_pitch)
    pitch_down_thresh = round(max(12.0, min(22.0, down_pitch_span * 0.72 if down_pitch_span >= 8.0 else 16.0)), 1)
    pitch_up_thresh = -round(max(12.0, min(22.0, up_pitch_span * 0.72 if up_pitch_span >= 8.0 else 18.0)), 1)

    counts = {k: len(v) for k, v in buckets.items()}
    now = datetime.now(timezone.utc)
    cal = db.scalar(
        select(StudentGazeCalibration).where(StudentGazeCalibration.student_id == student.id)
    )
    if cal is None:
        cal = StudentGazeCalibration(
            student_id=student.id,
            calibration_version=1,
            created_at=now,
        )
        db.add(cal)
    else:
        cal.calibration_version += 1

    cal.baseline_gaze_x = base_gx
    cal.baseline_gaze_y = base_gy
    cal.left_gaze_x = left_gx
    cal.right_gaze_x = right_gx
    cal.up_gaze_y = up_gy
    cal.down_gaze_y = down_gy
    cal.baseline_yaw_deg = base_yaw
    cal.baseline_pitch_deg = base_pitch
    cal.yaw_threshold_deg = yaw_thresh
    cal.pitch_down_threshold_deg = pitch_down_thresh
    cal.pitch_up_threshold_deg = pitch_up_thresh
    cal.ear_open_baseline = ear_open
    cal.ear_closed_threshold = ear_closed
    cal.lighting_note = payload.lighting_note.strip() or "normal"
    cal.sample_counts_json = counts
    cal.updated_at = now

    db.commit()
    db.refresh(cal)
    return StudentCalibrationOut(
        calibrated=True,
        calibration_version=cal.calibration_version,
        baseline_gaze_x=cal.baseline_gaze_x,
        baseline_gaze_y=cal.baseline_gaze_y,
        left_gaze_x=cal.left_gaze_x,
        right_gaze_x=cal.right_gaze_x,
        up_gaze_y=cal.up_gaze_y,
        down_gaze_y=cal.down_gaze_y,
        baseline_yaw_deg=cal.baseline_yaw_deg,
        baseline_pitch_deg=cal.baseline_pitch_deg,
        yaw_threshold_deg=cal.yaw_threshold_deg,
        pitch_down_threshold_deg=cal.pitch_down_threshold_deg,
        pitch_up_threshold_deg=cal.pitch_up_threshold_deg,
        ear_open_baseline=cal.ear_open_baseline,
        ear_closed_threshold=cal.ear_closed_threshold,
        lighting_note=cal.lighting_note,
        sample_counts=cal.sample_counts_json or {},
        updated_at=cal.updated_at,
    )


@router.get("/email-status", response_model=StudentEmailStatusOut)
def get_student_email_status(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return non-sensitive SMTP readiness, parent email status, and student's own delivery logs."""
    profile = _get_or_create_profile(db, student)
    smtp_info = get_smtp_configuration_status()
    raw_pe = (profile.parent_email or "").strip()
    pe_configured = bool(raw_pe)
    pe_valid = False
    masked_pe = mask_email_address(raw_pe) if pe_configured else None
    if pe_configured:
        try:
            validate_recipient_email(raw_pe)
            pe_valid = True
        except ValueError:
            pe_valid = False

    logs = list(
        db.scalars(
            select(EmailDeliveryLog)
            .where(EmailDeliveryLog.student_id == student.id)
            .order_by(EmailDeliveryLog.created_at.desc())
            .limit(20)
        ).all()
    )
    badge = compute_parent_email_status_label(
        profile,
        _latest_parent_email_verification_log(db, student.id, profile.parent_email),
    )
    return StudentEmailStatusOut(
        smtp=SmtpConfigurationStatusOut(**smtp_info),
        parent_email_configured=pe_configured,
        parent_email_valid=pe_valid,
        parent_email_verified=bool(profile.parent_email_verified),
        parent_email_verified_at=profile.parent_email_verified_at,
        parent_email_status=badge,
        masked_parent_email=masked_pe,
        recent_deliveries=[
            StudentEmailDeliveryOut(
                id=log.id,
                report_type=log.report_type.value,
                source_type=log.source_type,
                exam_submission_id=log.exam_submission_id,
                subject_line=log.subject_line,
                masked_recipient=mask_email_address(log.recipient_email),
                status=log.status.value,
                retry_count=log.retry_count,
                max_retries=log.max_retries,
                failure_reason=log.last_error,
                can_resend=log.status != EmailDeliveryStatus.SENT,
                sent_at=log.sent_at,
                created_at=log.created_at,
            )
            for log in logs
        ],
    )


@router.get("/parental-controls", response_model=ParentalControlSettingsOut)
def get_effective_parental_controls(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return effective parental controls configured by linked parent accounts (or defaults)."""
    links = list(
        db.scalars(
            select(ParentStudentLink).where(ParentStudentLink.student_id == student.id)
        ).all()
    )
    if not links:
        return ParentalControlSettingsOut(
            student_id=student.id,
            receive_email_reports=False,
            enforce_screen_pinning=True,
            max_daily_study_minutes=180,
            distraction_alert_threshold=3,
            notify_on_distraction_beep=True,
            allowed_study_start_hour=6,
            allowed_study_end_hour=22,
        )
    return ParentalControlSettingsOut(
        student_id=student.id,
        receive_email_reports=any(l.receive_email_reports for l in links),
        enforce_screen_pinning=any(l.enforce_screen_pinning for l in links),
        max_daily_study_minutes=min(l.max_daily_study_minutes for l in links),
        distraction_alert_threshold=min(l.distraction_alert_threshold for l in links),
        notify_on_distraction_beep=any(l.notify_on_distraction_beep for l in links),
        allowed_study_start_hour=max(l.allowed_study_start_hour for l in links),
        allowed_study_end_hour=min(l.allowed_study_end_hour for l in links),
    )


@router.get("/home", response_model=HomeDashboardOut)
def get_home_dashboard(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    today = date.today()
    all_tasks = list(
        db.scalars(
            select(StudyTask)
            .where(StudyTask.student_id == student.id)
            .order_by(StudyTask.scheduled_date.asc(), StudyTask.priority_score.desc())
        ).all()
    )
    daily_todos = [t for t in all_tasks if t.scheduled_date == today and t.is_todo]
    upcoming_tasks = [
        t
        for t in all_tasks
        if t.scheduled_date >= today and t.status != TaskStatus.COMPLETED
    ][:10]

    subjects = list(
        db.scalars(
            select(Subject).where(Subject.student_id == student.id).order_by(Subject.name.asc())
        ).all()
    )
    exams_count = len(
        list(
            db.scalars(
                select(ExamSchedule).where(
                    ExamSchedule.student_id == student.id, ExamSchedule.exam_date >= today
                )
            ).all()
        )
    )
    today_sessions = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student.id, StudySession.scheduled_date == today
            )
        ).all()
    )
    today_mins = round(sum(s.actual_duration_seconds for s in today_sessions) / 60)
    completed_today = sum(1 for t in daily_todos if t.status == TaskStatus.COMPLETED)

    return HomeDashboardOut(
        today=today,
        daily_todos=[StudyTaskOut.model_validate(t) for t in daily_todos],
        upcoming_tasks=[StudyTaskOut.model_validate(t) for t in upcoming_tasks],
        subjects=[SubjectOut.model_validate(s) for s in subjects],
        upcoming_exams_count=exams_count,
        completed_today_count=completed_today,
        total_today_minutes_studied=today_mins,
    )


@router.get("/subjects", response_model=list[SubjectOut])
def list_subjects(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Subject).where(Subject.student_id == student.id).order_by(Subject.name.asc())
    ).all()
    return [SubjectOut.model_validate(r) for r in rows]


@router.post("/subjects", response_model=SubjectOut, status_code=status.HTTP_201_CREATED)
def create_subject(
    payload: SubjectCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = Subject(
        student_id=student.id,
        name=payload.name.strip(),
        code=payload.code.strip(),
        color_hex=payload.color_hex.strip(),
        is_weak=payload.is_weak,
        manual_priority=payload.manual_priority,
        total_syllabus_units=payload.total_syllabus_units,
        completed_syllabus_pct=payload.completed_syllabus_pct,
        previous_exam_marks=payload.previous_exam_marks,
        confidence_rating=payload.confidence_rating,
        revision_required_count=payload.revision_required_count,
        revisions_completed=payload.revisions_completed,
    )
    db.add(subject)
    db.commit()
    db.refresh(subject)
    return SubjectOut.model_validate(subject)


@router.patch("/subjects/{subject_id}", response_model=SubjectOut)
def update_subject(
    subject_id: UUID,
    payload: SubjectUpdate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = db.scalar(
        select(Subject).where(Subject.id == subject_id, Subject.student_id == student.id)
    )
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    if payload.name is not None:
        subject.name = payload.name.strip()
    if payload.code is not None:
        subject.code = payload.code.strip()
    if payload.color_hex is not None:
        subject.color_hex = payload.color_hex.strip()
    if payload.is_weak is not None:
        subject.is_weak = payload.is_weak
    if payload.manual_priority is not None:
        subject.manual_priority = payload.manual_priority
    if payload.total_syllabus_units is not None:
        subject.total_syllabus_units = payload.total_syllabus_units
    if payload.completed_syllabus_pct is not None:
        subject.completed_syllabus_pct = payload.completed_syllabus_pct
    if payload.previous_exam_marks is not None:
        subject.previous_exam_marks = payload.previous_exam_marks
    if payload.confidence_rating is not None:
        subject.confidence_rating = payload.confidence_rating
    if payload.revision_required_count is not None:
        subject.revision_required_count = payload.revision_required_count
    if payload.revisions_completed is not None:
        subject.revisions_completed = payload.revisions_completed

    db.commit()
    db.refresh(subject)
    return SubjectOut.model_validate(subject)


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject(
    subject_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = db.scalar(
        select(Subject).where(Subject.id == subject_id, Subject.student_id == student.id)
    )
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    db.delete(subject)
    db.commit()


@router.get("/topics", response_model=list[TopicOut])
def list_topics(
    subject_id: UUID | None = None,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    stmt = select(Topic).where(Topic.student_id == student.id)
    if subject_id is not None:
        stmt = stmt.where(Topic.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(Topic.created_at.asc())).all()
    return [TopicOut.model_validate(r) for r in rows]


@router.post("/topics", response_model=TopicOut, status_code=status.HTTP_201_CREATED)
def create_topic(
    payload: TopicCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = db.scalar(
        select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
    )
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    topic = Topic(
        subject_id=subject.id,
        student_id=student.id,
        title=payload.title.strip(),
        chapter_name=payload.chapter_name.strip(),
        estimated_minutes=payload.estimated_minutes,
        difficulty=payload.difficulty,
        is_weak=payload.is_weak,
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return TopicOut.model_validate(topic)


@router.patch("/topics/{topic_id}", response_model=TopicOut)
def update_topic(
    topic_id: UUID,
    payload: TopicUpdate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    topic = db.scalar(select(Topic).where(Topic.id == topic_id, Topic.student_id == student.id))
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    if payload.title is not None:
        topic.title = payload.title.strip()
    if payload.chapter_name is not None:
        topic.chapter_name = payload.chapter_name.strip()
    if payload.estimated_minutes is not None:
        topic.estimated_minutes = payload.estimated_minutes
    if payload.difficulty is not None:
        topic.difficulty = payload.difficulty
    if payload.is_weak is not None:
        topic.is_weak = payload.is_weak
    if payload.is_completed is not None:
        topic.is_completed = payload.is_completed

    db.commit()
    db.refresh(topic)
    return TopicOut.model_validate(topic)


@router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_topic(
    topic_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    topic = db.scalar(select(Topic).where(Topic.id == topic_id, Topic.student_id == student.id))
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    db.delete(topic)
    db.commit()


@router.get("/tasks", response_model=list[StudyTaskOut])
def list_tasks(
    scheduled_date: date | None = None,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    stmt = select(StudyTask).where(StudyTask.student_id == student.id)
    if scheduled_date is not None:
        stmt = stmt.where(StudyTask.scheduled_date == scheduled_date)
    rows = db.scalars(
        stmt.order_by(StudyTask.scheduled_date.asc(), StudyTask.priority_score.desc())
    ).all()
    return [StudyTaskOut.model_validate(r) for r in rows]


@router.post("/tasks", response_model=StudyTaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: StudyTaskCreate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    if payload.subject_id is not None:
        subj = db.scalar(
            select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
        )
        if subj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    task = StudyTask(
        student_id=student.id,
        subject_id=payload.subject_id,
        topic_id=payload.topic_id,
        exam_id=payload.exam_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        scheduled_date=payload.scheduled_date,
        planned_duration_minutes=payload.planned_duration_minutes,
        is_todo=payload.is_todo,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return StudyTaskOut.model_validate(task)


@router.patch("/tasks/{task_id}", response_model=StudyTaskOut)
def update_task(
    task_id: UUID,
    payload: StudyTaskUpdate,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    task = db.scalar(select(StudyTask).where(StudyTask.id == task_id, StudyTask.student_id == student.id))
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if payload.title is not None:
        task.title = payload.title.strip()
    if payload.description is not None:
        task.description = payload.description.strip()
    if payload.scheduled_date is not None:
        task.scheduled_date = payload.scheduled_date
    if payload.planned_duration_minutes is not None:
        task.planned_duration_minutes = payload.planned_duration_minutes
    if payload.is_todo is not None:
        task.is_todo = payload.is_todo
    if payload.status is not None:
        was_completed = task.status == TaskStatus.COMPLETED
        task.status = payload.status
        task.completed_at = (
            datetime.now(timezone.utc) if payload.status == TaskStatus.COMPLETED else None
        )
        if payload.status == TaskStatus.COMPLETED and not was_completed:
            if task.task_kind == "revision" and task.subject_id is not None:
                subj = db.get(Subject, task.subject_id)
                if subj is not None:
                    subj.revisions_completed += 1

    db.commit()
    db.refresh(task)
    return StudyTaskOut.model_validate(task)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    task = db.scalar(select(StudyTask).where(StudyTask.id == task_id, StudyTask.student_id == student.id))
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    db.delete(task)
    db.commit()


@router.get("/smart-reminders")
def get_smart_reminders(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return deduplicated upcoming exam, task, daily goal, and missed-session reminders."""
    return compute_smart_study_reminders(db, student_id=student.id, dispatch=False)


@router.post("/smart-reminders/dispatch")
def dispatch_smart_reminders(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Dispatch due smart study reminders respecting user preferences, quiet hours, and dedup keys."""
    return compute_smart_study_reminders(db, student_id=student.id, dispatch=True)


@router.get("/privacy-overview", response_model=PrivacyOverviewOut)
def get_privacy_overview(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Show exact counts of stored student data and explain camera/microphone usage."""
    session_ids = list(
        db.scalars(select(StudySession.id).where(StudySession.student_id == student.id)).all()
    )
    sessions_count = len(session_ids)
    samples_count = (
        int(
            db.scalar(
                select(func.count(AttentionSample.id)).where(
                    AttentionSample.session_id.in_(session_ids)
                )
            )
            or 0
        )
        if session_ids
        else 0
    )
    distractions_count = (
        int(
            db.scalar(
                select(func.count(DistractionEvent.id)).where(
                    DistractionEvent.session_id.in_(session_ids)
                )
            )
            or 0
        )
        if session_ids
        else 0
    )
    quizzes_count = int(
        db.scalar(select(func.count(Quiz.id)).where(Quiz.student_id == student.id)) or 0
    )
    chat_count = int(
        db.scalar(select(func.count(ChatMessage.id)).where(ChatMessage.student_id == student.id)) or 0
    )
    materials_count = int(
        db.scalar(
            select(func.count(LearningMaterial.id)).where(LearningMaterial.student_id == student.id)
        )
        or 0
    )
    email_logs_count = int(
        db.scalar(
            select(func.count(EmailDeliveryLog.id)).where(EmailDeliveryLog.student_id == student.id)
        )
        or 0
    )

    return PrivacyOverviewOut(
        raw_camera_video_stored=False,
        raw_microphone_audio_stored=False,
        study_sessions_count=sessions_count,
        attention_samples_count=samples_count,
        distraction_events_count=distractions_count,
        quizzes_count=quizzes_count,
        chat_messages_count=chat_count,
        learning_materials_count=materials_count,
        email_logs_count=email_logs_count,
        camera_usage_note=(
            "Camera permission is requested only when starting a study session. "
            "Frames are processed transiently for eye openness, head pose, and gaze estimation—raw video or photos are never stored."
        ),
        microphone_usage_note=(
            "Microphone permission is requested only during active study sessions when enabled. "
            "Raw audio recordings are not saved on the server."
        ),
        stored_data_notes=[
            "Study session durations, subjects, and attention summary percentages",
            "Derived numeric attention samples (EAR, yaw/pitch/roll, state labels)",
            "Exam schedules, study tasks, quiz results, and optional RAG notes",
            "Email delivery audit logs for verified parent notifications",
        ],
    )


@router.post("/privacy/purge-data", response_model=PrivacyPurgeResultOut)
def purge_optional_student_data(
    payload: PrivacyPurgeRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Allow the student to delete selected personal study data logs cleanly."""
    deleted_chats = 0
    deleted_samples = 0
    deleted_materials = 0

    if payload.delete_chat_history:
        res = db.execute(delete(ChatMessage).where(ChatMessage.student_id == student.id))
        deleted_chats = int(res.rowcount or 0)

    if payload.delete_attention_samples:
        session_ids = list(
            db.scalars(select(StudySession.id).where(StudySession.student_id == student.id)).all()
        )
        if session_ids:
            res = db.execute(
                delete(AttentionSample).where(AttentionSample.session_id.in_(session_ids))
            )
            deleted_samples = int(res.rowcount or 0)

    if payload.delete_learning_materials:
        res = db.execute(
            delete(LearningMaterial).where(LearningMaterial.student_id == student.id)
        )
        deleted_materials = int(res.rowcount or 0)

    db.commit()
    return PrivacyPurgeResultOut(
        deleted_chat_messages=deleted_chats,
        deleted_attention_samples=deleted_samples,
        deleted_learning_materials=deleted_materials,
        message=(
            f"Deleted {deleted_chats} AI chat message(s), "
            f"{deleted_samples} attention sample(s), and "
            f"{deleted_materials} saved study note(s)."
        ),
    )
