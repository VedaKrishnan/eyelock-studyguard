from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import firebase_admin
from firebase_admin import auth as fb_auth
from firebase_admin import credentials, firestore, messaging
from firebase_admin import exceptions as firebase_exceptions
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.academic import ExamSchedule, StudyTask, TaskStatus
from app.models.notification import NotificationLog, NotificationPreference
from app.models.session import SessionStatus, StudySession
from app.models.user import DeviceToken, StudentProfile

_firebase_initialized = False

_CATEGORY_PREF_MAP = {
    "study_reminder": "study_reminders_enabled",
    "reminder": "study_reminders_enabled",
    "exam_reminder": "exam_reminders_enabled",
    "mock_reminder": "mock_reminders_enabled",
    "goal_reminder": "goal_reminders_enabled",
    "missed_session": "missed_session_reminders_enabled",
    "parent_report": "parent_report_alerts_enabled",
    "attention_alert": "attention_alerts_enabled",
}


def is_within_quiet_hours(pref: NotificationPreference, local_hour: int | None = None) -> bool:
    """Return True if user quiet hours are enabled and active at local_hour (0-23)."""
    if not getattr(pref, "quiet_hours_enabled", False):
        return False
    hr = datetime.now().hour if local_hour is None else int(local_hour) % 24
    start = int(getattr(pref, "quiet_hours_start", 22)) % 24
    end = int(getattr(pref, "quiet_hours_end", 7)) % 24
    if start == end:
        return True
    if start < end:
        return start <= hr < end
    return hr >= start or hr < end


def is_firebase_configured() -> bool:
    settings = get_settings()
    cred_path = settings.FIREBASE_CREDENTIALS_PATH.strip()
    return bool(cred_path and Path(cred_path).is_file())


def _ensure_firebase_app() -> bool:
    global _firebase_initialized
    if _firebase_initialized and firebase_admin._apps:
        return True
    settings = get_settings()
    cred_path = settings.FIREBASE_CREDENTIALS_PATH.strip()
    if not cred_path or not Path(cred_path).is_file():
        return False
    try:
        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
        _firebase_initialized = True
        return True
    except Exception:
        return False


def verify_firebase_id_token(id_token: str) -> dict[str, Any]:
    """Verify a Firebase ID token using Firebase Admin SDK without exposing credentials."""
    if not _ensure_firebase_app():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase Admin credentials are not configured on backend.",
        )
    try:
        decoded = fb_auth.verify_id_token(id_token, check_revoked=True)
        return dict(decoded)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked Firebase ID token.",
        ) from exc


def create_or_activate_firebase_student(*, student_id: UUID, email: str, password: str) -> str:
    """Create or verify a Firebase identity after the backend has validated its email OTP."""
    if not _ensure_firebase_app():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase Admin credentials are not configured on backend.",
        )

    try:
        firebase_user = fb_auth.get_user_by_email(email)
    except fb_auth.UserNotFoundError:
        try:
            firebase_user = fb_auth.create_user(
                uid=str(student_id),
                email=email,
                password=password,
                email_verified=True,
            )
            return firebase_user.uid
        except fb_auth.EmailAlreadyExistsError:
            try:
                firebase_user = fb_auth.get_user_by_email(email)
            except firebase_exceptions.FirebaseError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Firebase account could not be activated.",
                ) from exc
        except firebase_exceptions.FirebaseError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Firebase account could not be created.",
            ) from exc
    except firebase_exceptions.FirebaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase account could not be checked.",
        ) from exc

    if firebase_user.disabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This Firebase account is disabled.",
        )
    try:
        activated_user = fb_auth.update_user(
            firebase_user.uid,
            password=password,
            email_verified=True,
        )
    except firebase_exceptions.FirebaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase account could not be activated.",
        ) from exc
    return activated_user.uid


def get_or_create_notification_preferences(db: Session, user_id: UUID) -> NotificationPreference:
    pref = db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == user_id)
    )
    if pref is None:
        pref = NotificationPreference(user_id=user_id)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return pref


def _sync_realtime_notification_to_firestore(
    *,
    user_id: UUID,
    category: str,
    delivery_status: str,
) -> bool:
    """Write non-sensitive notification status only to Firestore when consented & initialized."""
    if not _ensure_firebase_app():
        return False
    try:
        fs_client = firestore.client()
        fs_client.collection("notification_state").document(str(user_id)).set(
            {
                "last_category": category,
                "last_status": delivery_status,
                "unread_increment": 1,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            merge=True,
        )
        return True
    except Exception:
        return False


def sync_device_realtime_status(
    db: Session,
    *,
    user_id: UUID,
    platform: str,
    online: bool,
) -> tuple[bool, str]:
    """Update live device online state in Firestore ONLY if user consented & Firebase is active."""
    pref = get_or_create_notification_preferences(db, user_id)
    if not pref.firestore_sync_consent:
        return False, "firestore_sync_disabled_by_user"
    if not _ensure_firebase_app():
        return False, "firebase_unconfigured"
    try:
        fs_client = firestore.client()
        doc_id = f"{user_id}_{platform.strip().lower()[:20]}"
        fs_client.collection("device_status").document(doc_id).set(
            {
                "user_id": str(user_id),
                "platform": platform.strip().lower()[:20],
                "online": bool(online),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            merge=True,
        )
        return True, "synced"
    except Exception as exc:
        return False, f"firestore_error: {exc}"


def send_push_to_user(
    db: Session,
    user_id: UUID,
    title: str,
    body: str,
    category: str = "reminder",
    *,
    dedup_key: str | None = None,
    local_hour: int | None = None,
) -> tuple[str, str]:
    """Send a privacy-safe FCM push notification strictly targeted to user_id's registered devices."""
    if dedup_key:
        existing_sent = db.scalar(
            select(NotificationLog).where(
                NotificationLog.user_id == user_id,
                NotificationLog.dedup_key == dedup_key,
                NotificationLog.status == "sent",
            )
        )
        if existing_sent is not None:
            return "skipped_duplicate", "Duplicate notification prevented"

    pref = get_or_create_notification_preferences(db, user_id)
    cat_attr = _CATEGORY_PREF_MAP.get(category, "study_reminders_enabled")
    if not pref.push_enabled or not bool(getattr(pref, cat_attr, True)):
        log = NotificationLog(
            user_id=user_id,
            title=title[:200],
            body=body,
            category=category,
            status="skipped_disabled_by_user",
            dedup_key=dedup_key,
            error_detail="Notification suppressed by user preference.",
        )
        db.add(log)
        db.commit()
        return "skipped_disabled_by_user", "Notifications disabled by user preference"

    if category != "attention_alert" and is_within_quiet_hours(pref, local_hour=local_hour):
        log = NotificationLog(
            user_id=user_id,
            title=title[:200],
            body=body,
            category=category,
            status="skipped_quiet_hours",
            dedup_key=dedup_key,
            error_detail="Notification suppressed during configured quiet hours.",
        )
        db.add(log)
        db.commit()
        return "skipped_quiet_hours", "Suppressed during quiet hours"

    device_rows = list(
        db.scalars(select(DeviceToken).where(DeviceToken.user_id == user_id)).all()
    )
    if not device_rows:
        log = NotificationLog(
            user_id=user_id,
            title=title[:200],
            body=body,
            category=category,
            status="no_device_token",
            dedup_key=dedup_key,
            error_detail="No FCM device token registered for this account yet.",
        )
        db.add(log)
        db.commit()
        return "no_device_token", "No device tokens registered"

    if not _ensure_firebase_app():
        log = NotificationLog(
            user_id=user_id,
            title=title[:200],
            body=body,
            category=category,
            status="skipped_unconfigured",
            dedup_key=dedup_key,
            error_detail="FIREBASE_CREDENTIALS_PATH is not configured on backend.",
        )
        db.add(log)
        db.commit()
        return "skipped_unconfigured", "Firebase credentials not configured"

    sent_count = 0
    errors: list[str] = []
    for dev in device_rows:
        msg = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data={"category": category},
            token=dev.fcm_token,
        )
        try:
            messaging.send(msg)
            sent_count += 1
        except Exception as exc:
            err_str = str(exc)
            errors.append(err_str)
            # Clean up permanently invalid/unregistered device tokens
            lowered = err_str.lower()
            if "unregistered" in lowered or "not found" in lowered or "invalid argument" in lowered:
                db.delete(dev)

    delivery_status = "sent" if sent_count > 0 else "failed"
    detail = "; ".join(errors) if errors else f"Delivered to {sent_count} device(s)"
    log = NotificationLog(
        user_id=user_id,
        title=title[:200],
        body=body,
        category=category,
        status=delivery_status,
        dedup_key=dedup_key,
        error_detail=detail if errors else None,
    )
    db.add(log)
    db.commit()

    if pref.firestore_sync_consent and delivery_status == "sent":
        _sync_realtime_notification_to_firestore(
            user_id=user_id, category=category, delivery_status=delivery_status
        )

    return delivery_status, detail


def compute_smart_study_reminders(
    db: Session,
    *,
    student_id: UUID,
    dispatch: bool = False,
    today: date | None = None,
    local_hour: int | None = None,
) -> dict[str, Any]:
    """Build real DB-derived study reminders (exams, pending tasks, daily goals, missed sessions)."""
    ref = today or date.today()
    pref = get_or_create_notification_preferences(db, student_id)
    quiet_active = is_within_quiet_hours(pref, local_hour=local_hour)

    upcoming_exams = list(
        db.scalars(
            select(ExamSchedule)
            .where(
                ExamSchedule.student_id == student_id,
                ExamSchedule.exam_date >= ref,
                ExamSchedule.exam_date <= ref + timedelta(days=3),
            )
            .order_by(ExamSchedule.exam_date.asc())
        ).all()
    )
    pending_today_tasks = list(
        db.scalars(
            select(StudyTask)
            .where(
                StudyTask.student_id == student_id,
                StudyTask.scheduled_date == ref,
                StudyTask.status == TaskStatus.PENDING,
            )
            .order_by(StudyTask.priority_score.desc())
        ).all()
    )
    missed_tasks = list(
        db.scalars(
            select(StudyTask)
            .where(
                StudyTask.student_id == student_id,
                StudyTask.scheduled_date < ref,
                StudyTask.status == TaskStatus.PENDING,
            )
            .order_by(StudyTask.scheduled_date.desc())
        ).all()
    )

    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    daily_goal_minutes = max(15, int(profile.daily_study_goal_minutes) if profile else 120)
    completed_today = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student_id,
                StudySession.status == SessionStatus.COMPLETED,
                StudySession.scheduled_date == ref,
            )
        ).all()
    )
    studied_today_minutes = round(
        sum(s.actual_duration_seconds for s in completed_today) / 60.0, 1
    )

    candidates: list[dict[str, Any]] = []

    for ex in upcoming_exams[:2]:
        days_left = (ex.exam_date - ref).days
        when_label = "today" if days_left == 0 else ("tomorrow" if days_left == 1 else f"in {days_left} days")
        candidates.append(
            {
                "id": f"exam:{ex.id}:{ref.isoformat()}",
                "category": "exam_reminder",
                "title": f"Upcoming Exam: {ex.title}",
                "body": f"{ex.title} is scheduled {when_label} ({ex.exam_date.isoformat()}). Review weak topics.",
                "dedup_key": f"smart_exam:{student_id}:{ex.id}:{ref.isoformat()}"[:180],
                "enabled": bool(pref.push_enabled and pref.exam_reminders_enabled),
            }
        )

    if pending_today_tasks:
        first_task = pending_today_tasks[0]
        candidates.append(
            {
                "id": f"tasks:{ref.isoformat()}",
                "category": "study_reminder",
                "title": f"{len(pending_today_tasks)} Pending Study Task(s) Today",
                "body": f"Next up: {first_task.title} ({first_task.planned_duration_minutes} min).",
                "dedup_key": f"smart_tasks:{student_id}:{ref.isoformat()}"[:180],
                "enabled": bool(pref.push_enabled and pref.study_reminders_enabled),
            }
        )

    if studied_today_minutes < daily_goal_minutes:
        remaining = max(1, int(round(daily_goal_minutes - studied_today_minutes)))
        candidates.append(
            {
                "id": f"goal:{ref.isoformat()}",
                "category": "goal_reminder",
                "title": "Daily Study Goal Reminder",
                "body": f"Studied {studied_today_minutes}/{daily_goal_minutes} min today. {remaining} min left to reach your daily goal.",
                "dedup_key": f"smart_goal:{student_id}:{ref.isoformat()}"[:180],
                "enabled": bool(pref.push_enabled and pref.goal_reminders_enabled),
            }
        )

    if missed_tasks:
        candidates.append(
            {
                "id": f"missed:{ref.isoformat()}",
                "category": "missed_session",
                "title": f"{len(missed_tasks)} Missed Scheduled Session(s)",
                "body": f"Reschedule '{missed_tasks[0].title}' in Exam Planner to stay on track.",
                "dedup_key": f"smart_missed:{student_id}:{ref.isoformat()}"[:180],
                "enabled": bool(pref.push_enabled and pref.missed_session_reminders_enabled),
            }
        )

    sent_count = 0
    for item in candidates:
        existing_sent = db.scalar(
            select(NotificationLog).where(
                NotificationLog.user_id == student_id,
                NotificationLog.dedup_key == item["dedup_key"],
                NotificationLog.status == "sent",
            )
        )
        item["already_dispatched_today"] = existing_sent is not None
        if dispatch and item["enabled"] and not quiet_active and existing_sent is None:
            st, detail = send_push_to_user(
                db,
                student_id,
                title=item["title"],
                body=item["body"],
                category=item["category"],
                dedup_key=item["dedup_key"],
                local_hour=local_hour,
            )
            item["dispatch_status"] = st
            item["dispatch_detail"] = detail
            if st == "sent":
                sent_count += 1
        else:
            item["dispatch_status"] = (
                "quiet_hours"
                if quiet_active
                else ("already_sent" if existing_sent is not None else ("ready" if item["enabled"] else "disabled"))
            )

    return {
        "date": ref.isoformat(),
        "quiet_hours_active": quiet_active,
        "quiet_hours_enabled": bool(pref.quiet_hours_enabled),
        "quiet_hours_start": int(pref.quiet_hours_start),
        "quiet_hours_end": int(pref.quiet_hours_end),
        "studied_today_minutes": studied_today_minutes,
        "daily_goal_minutes": daily_goal_minutes,
        "dispatched_count": sent_count,
        "reminders": candidates,
    }
