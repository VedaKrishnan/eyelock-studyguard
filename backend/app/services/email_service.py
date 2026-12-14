import asyncio
import base64
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
import hashlib
import hmac
import html
import logging
import re
import secrets
import smtplib
from typing import Any
from uuid import UUID

import httpx
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.academic import (
    ExamAttempt,
    MockTestResult,
    StudyTask,
    Subject,
    TaskStatus,
    Topic,
)
from app.models.notification import (
    EmailDeliveryLog,
    EmailDeliveryStatus,
    EmailReportType,
    NotificationPreference,
)
from app.models.quiz import Quiz
from app.models.session import AttentionSample, StudySession
from app.models.user import ParentStudentLink, StudentProfile, User, UserRole
from app.services.analytics_service import get_student_performance
from app.services.report_chart_service import generate_progress_chart_png, generate_report_pdf_bytes

_EMAIL_FORMAT_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_DATA_URI_IMG_RE = re.compile(r'src="data:image/png;base64,([A-Za-z0-9+/=]+)"')

logger = logging.getLogger(__name__)


def mask_email_address(email: str | None) -> str | None:
    """Mask recipient address for UI display (e.g., ve***@gmail.com)."""
    if not email or "@" not in email:
        return None
    local, domain = email.strip().split("@", 1)
    if not local or not domain:
        return None
    prefix = local[:2] if len(local) >= 3 else local[:1]
    return f"{prefix}***@{domain}"


def validate_recipient_email(email: str | None) -> str:
    """Validate and normalize a recipient email address strictly before dispatch."""
    cleaned = (email or "").strip().lower()
    if not cleaned or not _EMAIL_FORMAT_RE.match(cleaned):
        raise ValueError("Invalid recipient email address format.")
    try:
        info = validate_email(
            cleaned,
            check_deliverability=False,
            test_environment=cleaned.endswith(".test"),
        )
        return info.normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid recipient email address: {exc}") from exc


def _validate_sender_email(email: str | None) -> str:
    """Validate an email sender while permitting internal .local/.test development defaults."""
    cleaned = (email or "").strip().lower()
    if not cleaned or not _EMAIL_FORMAT_RE.match(cleaned):
        raise ValueError("Invalid sender email format.")
    if cleaned.endswith(".local"):
        return cleaned
    try:
        info = validate_email(
            cleaned,
            check_deliverability=False,
            test_environment=cleaned.endswith(".test"),
        )
        return info.normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid sender email format: {exc}") from exc


def _effective_smtp_password(settings: Settings) -> str:
    raw = settings.SMTP_PASSWORD.strip()
    if settings.SMTP_HOST.strip().lower().endswith("gmail.com"):
        no_spaces = raw.replace(" ", "")
        if len(no_spaces) == 16 and no_spaces.isalnum():
            return no_spaces
    return raw


def _scrub_secrets(message: str | None, settings: Settings) -> str:
    text = (message or "").strip()
    if not text:
        return ""
    for secret in (
        settings.SMTP_PASSWORD,
        _effective_smtp_password(settings),
        settings.SMTP_USERNAME,
        settings.RESEND_API_KEY,
    ):
        if secret and len(secret) >= 3 and secret in text:
            text = text.replace(secret, "[REDACTED]")
    return text


def get_smtp_configuration_status() -> dict[str, Any]:
    """Return non-sensitive email readiness status without exposing credentials."""
    settings = get_settings()
    missing = list(settings.smtp_missing_fields)
    from_valid = True
    try:
        normalized_from = _validate_sender_email(settings.SMTP_FROM_EMAIL)
    except ValueError:
        normalized_from = ""
        from_valid = False
        if "SMTP_FROM_EMAIL" not in missing:
            missing.append("SMTP_FROM_EMAIL")

    username_clean = settings.SMTP_USERNAME.strip().lower()
    sender_matches = bool(username_clean) and normalized_from == username_clean
    configured = len(missing) == 0 and from_valid
    return {
        "configured": configured,
        "email_delivery_configured": settings.email_delivery_configured,
        "resend_fallback_configured": settings.resend_fallback_configured,
        "missing_fields": missing,
        "port": settings.SMTP_PORT,
        "tls_enabled": bool(settings.SMTP_USE_TLS or settings.SMTP_PORT == 587),
        "from_name": settings.SMTP_FROM_NAME,
        "sender_matches_username": sender_matches,
        "masked_from_email": mask_email_address(normalized_from or settings.SMTP_FROM_EMAIL),
    }


def build_email_status_summary(
    *,
    log: EmailDeliveryLog | None,
    recipient_email: str | None,
    exam_submission_id: str | None = None,
) -> dict[str, Any]:
    """Build UI-safe parent email delivery status payload without exposing SMTP secrets."""
    settings = get_settings()
    masked = mask_email_address(recipient_email)
    recipient_configured = bool(recipient_email and masked)

    if not recipient_configured:
        return {
            "status": "skipped",
            "delivery_status": EmailDeliveryStatus.SKIPPED.value,
            "masked_recipient": None,
            "recipient_configured": False,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": log.id if log is not None else None,
            "exam_submission_id": exam_submission_id,
            "can_resend": False,
            "message": "Please add a parent email in your Student Profile to receive exam reports.",
            "failure_reason": "Parent email is not configured in Student Profile.",
            "sent_at": None,
        }

    if log is None:
        return {
            "status": "pending",
            "delivery_status": EmailDeliveryStatus.PENDING.value,
            "masked_recipient": masked,
            "recipient_configured": True,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": None,
            "exam_submission_id": exam_submission_id,
            "can_resend": True,
            "message": "Exam result saved. Parent email notification is pending.",
            "failure_reason": None,
            "sent_at": None,
        }

    raw_status = log.status
    sanitized_error = _scrub_secrets(log.last_error, settings) or None
    if raw_status == EmailDeliveryStatus.SENT:
        return {
            "status": "sent",
            "delivery_status": raw_status.value,
            "masked_recipient": masked,
            "recipient_configured": True,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": log.id,
            "exam_submission_id": exam_submission_id or log.exam_submission_id,
            "can_resend": False,
            "message": "Parent email sent successfully.",
            "failure_reason": None,
            "sent_at": log.sent_at,
        }

    if raw_status in (EmailDeliveryStatus.SKIPPED, EmailDeliveryStatus.SKIPPED_UNCONFIGURED):
        return {
            "status": "skipped",
            "delivery_status": raw_status.value,
            "masked_recipient": masked,
            "recipient_configured": True,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": log.id,
            "exam_submission_id": exam_submission_id or log.exam_submission_id,
            "can_resend": True,
            "message": (
                sanitized_error
                or "Your exam result was saved, but email provider configuration is incomplete."
            ),
            "failure_reason": sanitized_error,
            "sent_at": None,
        }

    if raw_status in (EmailDeliveryStatus.FAILED, EmailDeliveryStatus.RETRYING):
        return {
            "status": "failed",
            "delivery_status": raw_status.value,
            "masked_recipient": masked,
            "recipient_configured": True,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": log.id,
            "exam_submission_id": exam_submission_id or log.exam_submission_id,
            "can_resend": True,
            "message": "Your exam result was saved, but the parent email could not be delivered.",
            "failure_reason": sanitized_error,
            "sent_at": None,
        }

    return {
        "status": "pending",
        "delivery_status": raw_status.value,
        "masked_recipient": masked,
        "recipient_configured": True,
        "smtp_configured": settings.smtp_configured,
        "email_log_id": log.id,
        "exam_submission_id": exam_submission_id or log.exam_submission_id,
        "can_resend": True,
        "message": "Parent email delivery is queued.",
        "failure_reason": sanitized_error,
        "sent_at": None,
    }


def _build_email_shell(
    title: str,
    subtitle: str,
    rows_html: str,
    comparison_text: str = "",
    improvement_areas: list[str] | None = None,
    chart_png_bytes: bytes | None = None,
    notes: str = "",
    rows_text: str = "",
) -> tuple[str, str]:
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    safe_comp = html.escape(comparison_text)
    safe_notes = html.escape(notes)

    areas_html = ""
    areas_text = ""
    if improvement_areas:
        items_li = "".join(f"<li style='margin:4px 0;'>{html.escape(a)}</li>" for a in improvement_areas)
        areas_html = (
            "<div style='margin-top:14px; padding:12px; border-radius:8px; background:#fef3c7; color:#78350f;'>"
            "<strong>Areas Needing Improvement</strong>"
            f"<ul style='margin:6px 0 0; padding-left:18px;'>{items_li}</ul></div>"
        )
        areas_text = "\nAreas needing improvement:\n" + "\n".join(f"- {a}" for a in improvement_areas)

    chart_html = ""
    if chart_png_bytes:
        b64 = base64.b64encode(chart_png_bytes).decode("ascii")
        chart_html = (
            "<div style='margin-top:16px;'>"
            "<p style='font-size:12px; font-weight:bold; color:#1e3a8a; margin:0 0 6px;'>Learning Progress Graph</p>"
            f"<img src=\"data:image/png;base64,{b64}\" alt=\"EyeLock Progress Graph\" style=\"width:100%; border-radius:8px; border:1px solid #cbd5e1;\" />"
            "</div>"
        )

    comp_html = (
        f"<div style='margin-top:12px; padding:10px 12px; border-left:4px solid #0284c7; background:#f0f9ff; color:#0c4a6e; font-size:13px;'>"
        f"<strong>Comparison vs Previous Sessions:</strong> {safe_comp}</div>"
        if safe_comp
        else ""
    )

    body_html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; background:#0b1224; color:#0f172a; padding:24px;">
        <div style="max-width:640px; margin:0 auto; background:#ffffff; border-radius:14px; overflow:hidden; border:1px solid #cbd5e1;">
          <div style="background:linear-gradient(90deg,#070b19,#1d4ed8); color:#ffffff; padding:18px 24px;">
            <div style="font-size:12px; letter-spacing:1px; color:#67e8f9; text-transform:uppercase;">EyeLock StudyGuard</div>
            <h2 style="margin:4px 0 4px; font-size:20px;">{safe_title}</h2>
            <p style="margin:0; color:#cbd5e1; font-size:13px;">{safe_sub}</p>
          </div>
          <div style="padding:20px 24px;">
            <table style="width:100%; border-collapse:collapse; font-size:13px;">{rows_html}</table>
            {comp_html}
            {chart_html}
            {areas_html}
            {f'<p style="margin-top:14px; color:#334155; font-size:13px;">{safe_notes}</p>' if safe_notes else ''}
            <hr style="border:none; border-top:1px solid #e2e8f0; margin:18px 0 12px;" />
            <p style="font-size:11px; color:#64748b; margin:0;">
              Automated report delivered for linked parent account. Manage daily/weekly frequency or unsubscribe anytime under Parent Dashboard &rarr; Email Reports.
            </p>
          </div>
        </div>
      </body>
    </html>
    """
    body_text = (
        f"EyeLock StudyGuard - {title}\n"
        f"{subtitle}\n\n"
        + (f"{rows_text}\n" if rows_text else "")
        + (f"Comparison vs Previous: {comparison_text}\n" if comparison_text else "")
        + areas_text
        + (f"\n{notes}\n" if notes else "")
        + "\nAutomated notification from EyeLock StudyGuard."
    )
    return body_html, body_text


def _render_chart_and_pdf_for_student(
    db: Session,
    *,
    student_id: UUID,
    title: str,
    subtitle: str,
    metrics: list[tuple[str, str]],
    comparison_notes: str,
    improvement_areas: list[str],
    period: str = "weekly",
) -> tuple[bytes, bytes]:
    analytics = get_student_performance(db, student_id, period=period)
    chart_png = generate_progress_chart_png(
        title=title,
        subtitle=subtitle,
        bucket_labels=[b.label for b in analytics.buckets],
        study_minutes=[b.study_minutes for b in analytics.buckets],
        attention_scores=[b.average_attention_score for b in analytics.buckets],
        quiz_scores=[b.average_quiz_percentage for b in analytics.buckets],
        correct_count=analytics.total_correct_answers,
        incorrect_count=analytics.total_incorrect_answers,
        subject_names=[s.subject_name for s in analytics.subject_performance[:5]],
        subject_scores=[
            s.average_quiz_percentage
            if s.average_quiz_percentage is not None
            else (s.average_attention_score or 0.0)
            for s in analytics.subject_performance[:5]
        ],
    )
    pdf_bytes = generate_report_pdf_bytes(
        report_title=title,
        subtitle=subtitle,
        metrics=metrics,
        comparison_notes=comparison_notes,
        improvement_areas=improvement_areas,
        chart_png_bytes=chart_png,
    )
    return chart_png, pdf_bytes


def build_pdf_for_email_log(db: Session, log: EmailDeliveryLog) -> bytes:
    """Generate a PDF report from real PostgreSQL metrics matching an EmailDeliveryLog."""
    period = "daily" if log.report_type == EmailReportType.DAILY_SUMMARY else "weekly"
    analytics = get_student_performance(db, log.student_id, period=period)
    student = db.get(User, log.student_id)
    student_name = student.full_name if student else "Student"
    metrics = [
        ("Student Name", student_name),
        ("Report Type", log.report_type.value.replace("_", " ").title()),
        ("Study Time (Period)", f"{analytics.total_study_hours:.2f} hrs ({analytics.total_study_minutes:.1f} min)"),
        (
            "Average Attention",
            f"{analytics.overall_attention_score:.1f}%" if analytics.overall_attention_score is not None else "No data",
        ),
        (
            "Quiz Average / Accuracy",
            f"{analytics.overall_quiz_percentage:.1f}% ({analytics.total_correct_answers}/{analytics.total_correct_answers + analytics.total_incorrect_answers})"
            if analytics.overall_quiz_percentage is not None
            else "No data",
        ),
        ("Distractions / Warnings", f"{analytics.total_distractions} / {analytics.total_warnings}"),
        ("Weak Subjects", ", ".join(analytics.weak_subjects) or "None flagged"),
        ("Strong Subjects", ", ".join(analytics.strong_subjects) or "In progress"),
    ]
    improvement = [
        f"Review weak topic: {wt.get('title', 'Topic')}"
        for wt in analytics.weak_topics[:3]
    ] or ["Maintain consistent daily study sessions and post-session quizzes."]
    comp = (
        f"Recent vs earlier change: {analytics.learning_progress_delta_pct:+.1f}%."
        if analytics.learning_progress_delta_pct is not None
        else "Baseline period recorded; complete additional sessions for trend delta."
    )
    _, pdf_bytes = _render_chart_and_pdf_for_student(
        db,
        student_id=log.student_id,
        title=log.subject_line,
        subtitle=f"Generated for {log.recipient_email} on {log.created_at.date().isoformat()}",
        metrics=metrics,
        comparison_notes=comp,
        improvement_areas=improvement,
        period=period,
    )
    return pdf_bytes


def _attempt_smtp_send(
    log: EmailDeliveryLog,
    pdf_bytes: bytes | None = None,
    *,
    log_errors: bool = True,
) -> tuple[bool, str | None]:
    """Deliver over SMTP first; use Resend only when explicitly configured and permitted."""
    settings = get_settings()
    try:
        to_email = validate_recipient_email(log.recipient_email)
    except ValueError as exc:
        return False, str(exc)

    if settings.smtp_configured:
        sent, smtp_error = _attempt_smtp_provider_send(
            log,
            to_email,
            pdf_bytes,
            log_errors=log_errors,
        )
        if sent:
            return True, None
        smtp_error = smtp_error or "SMTP delivery failed."
    else:
        missing = ", ".join(settings.smtp_missing_fields) or "SMTP_FROM_EMAIL"
        smtp_error = f"SMTP configuration is incomplete (missing: {missing})."

    if not settings.RESEND_FALLBACK_ENABLED:
        return False, smtp_error
    if not settings.resend_fallback_configured:
        return False, (
            f"{smtp_error} Resend fallback is enabled but is missing its API key, sender, "
            "or recipient allowlist."
        )
    if (
        "*" not in settings.resend_fallback_recipients
        and to_email not in settings.resend_fallback_recipients
    ):
        return False, f"{smtp_error} Resend fallback is not permitted for this recipient."

    resend_sent, resend_error = _attempt_resend_send(
        log,
        to_email,
        pdf_bytes,
        log_errors=log_errors,
    )
    if resend_sent:
        return True, None
    return False, f"{smtp_error} {resend_error or 'Resend fallback delivery failed.'}"


def _attempt_resend_send(
    log: EmailDeliveryLog,
    to_email: str,
    pdf_bytes: bytes | None,
    *,
    log_errors: bool,
) -> tuple[bool, str | None]:
    settings = get_settings()
    try:
        from_email = _validate_sender_email(settings.RESEND_FROM_EMAIL)
    except ValueError:
        return False, "Resend fallback sender configuration is invalid."

    attachments: list[dict[str, str]] = []
    html_for_resend = log.body_html
    match = _DATA_URI_IMG_RE.search(log.body_html)
    if match:
        try:
            inline_png = base64.b64decode(match.group(1), validate=True)
        except ValueError:
            return False, "Inline progress chart image is not valid Base64."
        html_for_resend = _DATA_URI_IMG_RE.sub(
            'src="cid:studyguard_chart"', log.body_html, count=1
        )
        attachments.append(
            {
                "filename": "progress_chart.png",
                "content": base64.b64encode(inline_png).decode("ascii"),
                "content_id": "studyguard_chart",
            }
        )
    if pdf_bytes:
        attachments.append(
            {
                "filename": "EyeLock_Study_Report.pdf",
                "content": base64.b64encode(pdf_bytes).decode("ascii"),
            }
        )

    payload: dict[str, Any] = {
        "from": from_email,
        "to": [to_email],
        "subject": log.subject_line,
        "html": html_for_resend,
        "text": log.body_text,
    }
    if attachments:
        payload["attachments"] = attachments

    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.RESEND_API_KEY.strip()}"},
            json=payload,
            timeout=settings.RESEND_TIMEOUT_SECONDS,
        )
        if response.is_success:
            return True, None

        error_detail = ""
        try:
            response_data = response.json()
            if isinstance(response_data, dict):
                error_detail = str(
                    response_data.get("message") or response_data.get("error") or ""
                ).strip()
        except ValueError:
            pass
        error = f"Resend API returned HTTP {response.status_code}"
        if error_detail:
            error = f"{error}: {_scrub_secrets(error_detail, settings)}"
        if log_errors:
            logger.warning(
                "Resend fallback failed for %s: %s",
                mask_email_address(to_email),
                error,
            )
        return False, error
    except httpx.HTTPError as exc:
        err_msg = _scrub_secrets(str(exc), settings) or exc.__class__.__name__
        if log_errors:
            logger.warning(
                "Resend fallback failed for %s: %s",
                mask_email_address(to_email),
                err_msg,
            )
        return False, f"Resend fallback delivery error: {err_msg}"


def _attempt_smtp_provider_send(
    log: EmailDeliveryLog,
    to_email: str,
    pdf_bytes: bytes | None,
    *,
    log_errors: bool,
) -> tuple[bool, str | None]:
    settings = get_settings()
    try:
        from_email = _validate_sender_email(settings.SMTP_FROM_EMAIL)
    except ValueError:
        return False, "SMTP sender configuration is invalid."

    msg = EmailMessage()
    msg["Subject"] = log.subject_line
    msg["From"] = formataddr((settings.SMTP_FROM_NAME, from_email))
    msg["To"] = to_email
    msg.set_content(log.body_text)

    html_for_smtp = log.body_html
    inline_png: bytes | None = None
    match = _DATA_URI_IMG_RE.search(log.body_html)
    if match:
        try:
            inline_png = base64.b64decode(match.group(1), validate=True)
        except ValueError:
            return False, "Inline progress chart image is not valid Base64."
        html_for_smtp = _DATA_URI_IMG_RE.sub(
            'src="cid:studyguard_chart"', log.body_html, count=1
        )

    msg.add_alternative(html_for_smtp, subtype="html")
    if inline_png:
        html_part = msg.get_payload()[1]
        html_part.add_related(
            inline_png,
            maintype="image",
            subtype="png",
            cid="<studyguard_chart>",
            filename="progress_chart.png",
        )

    if pdf_bytes:
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename="EyeLock_Study_Report.pdf",
        )

    try:
        username = settings.SMTP_USERNAME.strip()
        password = _effective_smtp_password(settings)
        smtp_host = settings.SMTP_HOST.strip()
        starttls_enabled = settings.SMTP_USE_TLS or settings.SMTP_PORT == 587
        if settings.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(
                smtp_host,
                settings.SMTP_PORT,
                timeout=settings.SMTP_TIMEOUT_SECONDS,
            ) as server:
                server.ehlo()
                if username:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(
                smtp_host,
                settings.SMTP_PORT,
                timeout=settings.SMTP_TIMEOUT_SECONDS,
            ) as server:
                server.ehlo()
                if starttls_enabled:
                    server.starttls()
                    server.ehlo()
                if username:
                    server.login(username, password)
                server.send_message(msg)
        return True, None
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        err_msg = _scrub_secrets(str(exc), settings) or "Email delivery error"
        if log_errors:
            logger.warning(
                "SMTP dispatch failed for %s: %s",
                mask_email_address(to_email),
                err_msg,
            )
        return False, err_msg


def _record_dispatch_outcome(
    db: Session,
    log: EmailDeliveryLog,
    *,
    ok: bool,
    error: str | None,
    now: datetime,
    settings: Settings,
) -> EmailDeliveryLog:
    if ok:
        log.status = EmailDeliveryStatus.SENT
        log.sent_at = now
        log.last_error = None
        log.next_retry_at = None
    else:
        log.retry_count += 1
        log.last_error = _scrub_secrets(error, settings) or "Email delivery failed"
        if log.retry_count >= log.max_retries:
            log.status = EmailDeliveryStatus.FAILED
            log.next_retry_at = None
        else:
            delay = settings.EMAIL_RETRY_BASE_SECONDS * (2 ** (log.retry_count - 1))
            log.status = EmailDeliveryStatus.RETRYING
            log.next_retry_at = now + timedelta(seconds=delay)

    db.commit()
    db.refresh(log)
    return log


def dispatch_email_log(
    db: Session,
    log: EmailDeliveryLog,
    pdf_bytes: bytes | None = None,
) -> EmailDeliveryLog:
    """Try sending an EmailDeliveryLog (with optional PDF attachment) and update status/retry metadata."""
    settings = get_settings()
    now = datetime.now(timezone.utc)

    if not settings.email_delivery_configured:
        missing = ", ".join(settings.smtp_missing_fields) or "SMTP configuration"
        log.status = EmailDeliveryStatus.SKIPPED_UNCONFIGURED
        log.last_error = f"Email delivery configuration is incomplete (missing: {missing})."
        db.commit()
        db.refresh(log)
        return log

    effective_pdf = pdf_bytes
    if effective_pdf is None and log.has_pdf_attachment:
        try:
            effective_pdf = build_pdf_for_email_log(db, log)
        except Exception:
            effective_pdf = None

    ok, error = _attempt_smtp_send(log, pdf_bytes=effective_pdf)
    return _record_dispatch_outcome(db, log, ok=ok, error=error, now=now, settings=settings)


async def dispatch_email_log_async(
    db: Session,
    log: EmailDeliveryLog,
    pdf_bytes: bytes | None = None,
    *,
    inline_retry_on_transient: bool = False,
) -> EmailDeliveryLog:
    """Dispatch email without blocking the event loop; scheduled retries handle failures."""
    settings = get_settings()
    now = datetime.now(timezone.utc)

    if not settings.email_delivery_configured:
        missing = ", ".join(settings.smtp_missing_fields) or "SMTP configuration"
        log.status = EmailDeliveryStatus.SKIPPED_UNCONFIGURED
        log.last_error = f"Email delivery configuration is incomplete (missing: {missing})."
        db.commit()
        db.refresh(log)
        return log

    effective_pdf = pdf_bytes
    if effective_pdf is None and log.has_pdf_attachment:
        try:
            effective_pdf = await asyncio.to_thread(build_pdf_for_email_log, db, log)
        except Exception:
            effective_pdf = None

    ok, error = await asyncio.to_thread(_attempt_smtp_send, log, effective_pdf)
    if not ok and inline_retry_on_transient and (log.retry_count + 1) < log.max_retries:
        log.retry_count += 1
        log.last_error = _scrub_secrets(error, settings) or "Transient delivery error"
        log.status = EmailDeliveryStatus.RETRYING
        db.commit()
        await asyncio.sleep(0.25)
        ok, error = await asyncio.to_thread(_attempt_smtp_send, log, effective_pdf)

    return _record_dispatch_outcome(db, log, ok=ok, error=error, now=datetime.now(timezone.utc), settings=settings)


def _parent_allows_report(db: Session, parent_id: UUID, report_type: EmailReportType, force_manual: bool) -> bool:
    if force_manual:
        return True
    pref = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == parent_id))
    if pref is None:
        return True
    if pref.email_frequency == "unsubscribed":
        return False
    if report_type in (EmailReportType.SESSION_REPORT, EmailReportType.QUIZ_RESULT):
        return pref.email_frequency == "immediate_and_daily"
    if report_type == EmailReportType.DAILY_SUMMARY:
        return pref.daily_summary_enabled and pref.email_frequency in ("immediate_and_daily", "daily")
    if report_type == EmailReportType.WEEKLY_SUMMARY:
        return pref.weekly_summary_enabled
    return True


def _compute_focus_breakdown(db: Session, session_ids: list[UUID], total_mins: float) -> tuple[float, float]:
    """Derive focused vs distracted study minutes from real AttentionSample records."""
    if not session_ids or total_mins <= 0:
        return 0.0, 0.0
    scores = list(
        db.scalars(
            select(AttentionSample.attention_score).where(AttentionSample.session_id.in_(session_ids))
        ).all()
    )
    if not scores:
        return round(total_mins, 1), 0.0
    focused_count = sum(1 for sc in scores if sc >= 60.0)
    focused_ratio = focused_count / len(scores)
    focused_mins = round(total_mins * focused_ratio, 1)
    distracted_mins = round(max(0.0, total_mins - focused_mins), 1)
    return focused_mins, distracted_mins


def queue_and_send_parent_report(
    db: Session,
    student_id: UUID,
    report_type: EmailReportType,
    subject_line: str,
    body_html: str,
    body_text: str,
    *,
    dedup_key_prefix: str | None = None,
    exam_submission_id: str | None = None,
    source_type: str | None = None,
    pdf_bytes: bytes | None = None,
    force_manual: bool = False,
) -> list[EmailDeliveryLog]:
    """Create and dispatch email logs for linked parents AND StudentProfile.parent_email without duplicates."""
    settings = get_settings()
    links = list(
        db.scalars(
            select(ParentStudentLink).where(
                ParentStudentLink.student_id == student_id,
                ParentStudentLink.receive_email_reports.is_(True),
            )
        ).all()
    )
    logs: list[EmailDeliveryLog] = []
    processed_emails: set[str] = set()

    def _enqueue_for_recipient(parent_user: User | None, recipient_email: str, dedup_suffix: str) -> None:
        normalized_email = recipient_email.strip().lower()
        if not normalized_email or not _EMAIL_FORMAT_RE.match(normalized_email):
            return
        if parent_user is not None and (
            not parent_user.is_active or not parent_user.email_verified
        ):
            return
        if normalized_email in processed_emails:
            return
        if parent_user is not None and not _parent_allows_report(db, parent_user.id, report_type, force_manual=force_manual):
            processed_emails.add(normalized_email)
            return

        full_dedup = f"{dedup_key_prefix}:{dedup_suffix}" if dedup_key_prefix else None
        if full_dedup and not force_manual:
            existing = db.scalar(
                select(EmailDeliveryLog).where(
                    EmailDeliveryLog.dedup_key == full_dedup,
                    EmailDeliveryLog.status != EmailDeliveryStatus.FAILED,
                )
            )
            if existing is not None:
                processed_emails.add(normalized_email)
                return

        processed_emails.add(normalized_email)
        log = EmailDeliveryLog(
            parent_id=parent_user.id if parent_user is not None else None,
            student_id=student_id,
            recipient_email=normalized_email,
            report_type=report_type,
            subject_line=subject_line[:255],
            body_html=body_html,
            body_text=body_text,
            status=EmailDeliveryStatus.PENDING,
            max_retries=settings.EMAIL_MAX_RETRIES,
            dedup_key=full_dedup[:180] if full_dedup else None,
            exam_submission_id=exam_submission_id,
            source_type=source_type,
            has_pdf_attachment=pdf_bytes is not None,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        logs.append(dispatch_email_log(db, log, pdf_bytes=pdf_bytes))

        if parent_user is not None:
            try:
                from app.services.fcm_service import send_push_to_user

                send_push_to_user(
                    db=db,
                    user_id=parent_user.id,
                    title="EyeLock Study Report Ready",
                    body="A new parent study report is available in your EyeLock StudyGuard dashboard.",
                    category="parent_report",
                )
            except Exception:
                pass

    for link in links:
        parent = db.get(User, link.parent_id)
        if parent is None or not parent.is_active:
            continue
        _enqueue_for_recipient(parent, parent.email, str(parent.id))

    # Also route reports to StudentProfile.parent_email if configured (and not already queued via link)
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    if profile is not None and profile.parent_email:
        prof_email = profile.parent_email.strip().lower()
        if prof_email not in processed_emails and _EMAIL_FORMAT_RE.match(prof_email):
            matched_parent = db.scalar(
                select(User).where(
                    User.email == prof_email,
                    User.role == UserRole.PARENT,
                    User.is_active.is_(True),
                    User.email_verified.is_(True),
                )
            )
            dedup_tag = str(matched_parent.id) if matched_parent is not None else f"email_{prof_email}"
            if profile.parent_email_verified:
                matching_link = (
                    db.scalar(
                        select(ParentStudentLink).where(
                            ParentStudentLink.parent_id == matched_parent.id,
                            ParentStudentLink.student_id == student_id,
                        )
                    )
                    if matched_parent is not None
                    else None
                )
                if (
                    matching_link is not None
                    and not matching_link.receive_email_reports
                    and not force_manual
                ):
                    return logs
                _enqueue_for_recipient(matched_parent, prof_email, dedup_tag)

    return logs


def send_session_report_to_parents(db: Session, session: StudySession) -> list[EmailDeliveryLog]:
    """Format and send a completed study session report with progress comparison & chart to linked parents."""
    student = db.get(User, session.student_id)
    subject = db.get(Subject, session.subject_id)
    student_name = student.full_name if student else "Student"
    subject_name = subject.name if subject else "Subject"
    minutes = round(session.actual_duration_seconds / 60.0, 1)
    att = f"{session.average_attention_score:.1f}%" if session.average_attention_score is not None else "N/A"

    # Compare with previous completed sessions
    prev_sessions = list(
        db.scalars(
            select(StudySession)
            .where(
                StudySession.student_id == session.student_id,
                StudySession.id != session.id,
                StudySession.average_attention_score.is_not(None),
            )
            .order_by(StudySession.started_at.desc())
            .limit(5)
        ).all()
    )
    if prev_sessions and session.average_attention_score is not None:
        prev_avg_att = sum(s.average_attention_score or 0 for s in prev_sessions) / len(prev_sessions)
        delta_att = round(session.average_attention_score - prev_avg_att, 1)
        comp_text = (
            f"Attention this session ({session.average_attention_score:.1f}%) is "
            f"{delta_att:+.1f}% vs prior {len(prev_sessions)}-session average ({prev_avg_att:.1f}%)."
        )
    else:
        comp_text = "First recorded session baseline for future session comparisons."

    improvements: list[str] = []
    if session.distraction_count > 0:
        improvements.append(f"Reduce off-screen distractions ({session.distraction_count} distraction event(s) logged).")
    if session.average_attention_score is not None and session.average_attention_score < 70.0:
        improvements.append("Target 75%+ sustained screen attention using shorter focused intervals.")
    if not improvements:
        improvements.append("Strong session focus maintained; complete the post-session topic quiz for full mastery check.")

    focused_mins, distracted_mins = _compute_focus_breakdown(db, [session.id], minutes)

    metrics = [
        ("Student Name", student_name),
        ("Date of Study", str(session.scheduled_date)),
        ("Subject / Topic", f"{subject_name} — {session.chapter_name}"),
        ("Study Duration", f"{minutes} min (planned {session.planned_duration_minutes} min)"),
        ("Focused vs Distracted Time", f"{focused_mins} min focused / {distracted_mins} min distracted"),
        ("Attention Score", att),
        ("Distractions / Warnings / Beeps", f"{session.distraction_count} / {session.warning_count} / {session.beep_count}"),
    ]
    chart_png, pdf_bytes = _render_chart_and_pdf_for_student(
        db,
        student_id=session.student_id,
        title=f"Study Session Report: {subject_name}",
        subtitle=f"{student_name} • {session.scheduled_date}",
        metrics=metrics,
        comparison_notes=comp_text,
        improvement_areas=improvements,
        period="daily",
    )

    rows = "".join(
        f"<tr><td style='padding:6px 0; color:#475569; width:44%;'><b>{html.escape(k)}</b></td>"
        f"<td style='padding:6px 0; color:#0f172a;'>{html.escape(v)}</td></tr>"
        for k, v in metrics
    )
    body_html, body_text = _build_email_shell(
        title=f"Study Session Report: {subject_name}",
        subtitle=f"{student_name} completed a monitored study session on {session.scheduled_date}.",
        rows_html=rows,
        comparison_text=comp_text,
        improvement_areas=improvements,
        chart_png_bytes=chart_png,
    )
    return queue_and_send_parent_report(
        db=db,
        student_id=session.student_id,
        report_type=EmailReportType.SESSION_REPORT,
        subject_line=f"[EyeLock] Session Report: {student_name} - {subject_name}",
        body_html=body_html,
        body_text=body_text,
        dedup_key_prefix=f"session:{session.id}",
        pdf_bytes=pdf_bytes,
    )


def _format_duration_human(seconds: int | None) -> str:
    sec = max(0, int(seconds or 0))
    mins, rem = divmod(sec, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}h {mins}m {rem}s"
    if mins > 0:
        return f"{mins}m {rem}s"
    return f"{rem}s"


def _format_metrics_rows(metrics: list[tuple[str, str]]) -> tuple[str, str]:
    rows_html = "".join(
        f"<tr><td style='padding:6px 0; color:#475569; width:44%;'><b>{html.escape(k)}</b></td>"
        f"<td style='padding:6px 0; color:#0f172a;'>{html.escape(v)}</td></tr>"
        for k, v in metrics
    )
    rows_text = "\n".join(f"{k}: {v}" for k, v in metrics)
    return rows_html, rows_text


def _build_quiz_report_payload(db: Session, quiz: Quiz) -> tuple[str, str, str, bytes]:
    student = db.get(User, quiz.student_id)
    subject = db.get(Subject, quiz.subject_id)
    session = db.get(StudySession, quiz.session_id)
    student_name = student.full_name if student else "Student"
    subject_name = subject.name if subject else "Subject"

    correct = quiz.correct_count if quiz.correct_count is not None else int(round(quiz.score or 0))
    unanswered = quiz.unanswered_count or 0
    incorrect = (
        quiz.incorrect_count
        if quiz.incorrect_count is not None
        else max(0, quiz.total_questions - correct - unanswered)
    )
    pct_val = quiz.percentage or 0.0
    pct = f"{pct_val:.1f}%"
    weak_list = [w.get("topic_label", "") for w in (quiz.weak_topics_json or [])]
    weak_str = ", ".join(weak_list) if weak_list else "None identified"
    study_mins = round((session.actual_duration_seconds if session else 0) / 60.0, 1)
    att_str = (
        f"{session.average_attention_score:.1f}%"
        if session and session.average_attention_score is not None
        else "N/A"
    )

    prev_quizzes = list(
        db.scalars(
            select(Quiz)
            .where(
                Quiz.student_id == quiz.student_id,
                Quiz.id != quiz.id,
                Quiz.percentage.is_not(None),
            )
            .order_by(Quiz.submitted_at.desc())
            .limit(5)
        ).all()
    )
    if prev_quizzes:
        prev_avg = sum(q.percentage or 0 for q in prev_quizzes) / len(prev_quizzes)
        delta_q = round(pct_val - prev_avg, 1)
        comp_text = f"Quiz accuracy ({pct}) is {delta_q:+.1f}% vs prior {len(prev_quizzes)}-quiz average ({prev_avg:.1f}%)."
    else:
        comp_text = "First graded quiz baseline saved for tracking topic mastery progression."

    improvements = [f"Reinforce topic '{wt}'" for wt in weak_list] or [
        "All tested quiz topics met mastery target (70%+)."
    ]
    if session and session.distraction_count > 2:
        improvements.append(f"Minimize study distractions ({session.distraction_count} logged during this session).")

    metrics = [
        ("Student Name", student_name),
        ("Date of Study", str(session.scheduled_date if session else date.today())),
        ("Subject / Topics Covered", f"{subject_name} — {quiz.chapter_name}"),
        ("Study Duration / Attention", f"{study_mins} min | Attention: {att_str}"),
        ("Quiz Score", f"{quiz.score or 0}/{quiz.max_score} ({pct})"),
        ("Total Questions", str(quiz.total_questions)),
        ("Correct / Incorrect / Unanswered", f"{correct} correct / {incorrect} incorrect / {unanswered} unanswered"),
        ("Accuracy & Completion Time", f"{pct} | {quiz.completion_seconds or 0}s"),
        ("Weak Topics", weak_str),
    ]
    chart_png, pdf_bytes = _render_chart_and_pdf_for_student(
        db,
        student_id=quiz.student_id,
        title=f"Quiz & Study Report: {subject_name}",
        subtitle=f"{student_name} • {quiz.chapter_name}",
        metrics=metrics,
        comparison_notes=comp_text,
        improvement_areas=improvements,
        period="daily",
    )
    rows_html, rows_text = _format_metrics_rows(metrics)
    body_html, body_text = _build_email_shell(
        title=f"Quiz Result: {quiz.chapter_name}",
        subtitle=f"Post-session quiz evaluation for {student_name}.",
        rows_html=rows_html,
        rows_text=rows_text,
        comparison_text=comp_text,
        improvement_areas=improvements,
        chart_png_bytes=chart_png,
    )
    subject_line = f"[EyeLock] Quiz Result: {student_name} scored {pct}"
    return subject_line, body_html, body_text, pdf_bytes


def send_quiz_report_to_parents(db: Session, quiz: Quiz) -> list[EmailDeliveryLog]:
    """Format and send post-session quiz metrics, comparison, graph, and PDF to linked parents."""
    subject_line, body_html, body_text, pdf_bytes = _build_quiz_report_payload(db, quiz)
    return queue_and_send_parent_report(
        db=db,
        student_id=quiz.student_id,
        report_type=EmailReportType.QUIZ_RESULT,
        subject_line=subject_line,
        body_html=body_html,
        body_text=body_text,
        dedup_key_prefix=f"quiz:{quiz.id}",
        exam_submission_id=str(quiz.id),
        source_type="quiz",
        pdf_bytes=pdf_bytes,
    )


async def send_quiz_report_to_parents_async(
    db: Session, quiz: Quiz
) -> tuple[list[EmailDeliveryLog], dict[str, Any]]:
    """Async post-session quiz email dispatch returning UI-ready ParentEmailNotificationOut."""
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == quiz.student_id))
    subject_line, body_html, body_text, pdf_bytes = await asyncio.to_thread(
        _build_quiz_report_payload, db, quiz
    )
    settings = get_settings()
    logs: list[EmailDeliveryLog] = []
    processed_emails: set[str] = set()

    links = list(
        db.scalars(
            select(ParentStudentLink).where(
                ParentStudentLink.student_id == quiz.student_id,
                ParentStudentLink.receive_email_reports.is_(True),
            )
        ).all()
    )

    candidates: list[tuple[User | None, str, str]] = []
    if profile is not None and profile.parent_email and profile.parent_email_verified:
        try:
            clean_pe = validate_recipient_email(profile.parent_email)
            matched_parent = db.scalar(
                select(User).where(
                    User.email == clean_pe, User.role == UserRole.PARENT, User.is_active.is_(True)
                )
            )
            tag = str(matched_parent.id) if matched_parent else f"email_{clean_pe}"
            candidates.append((matched_parent, clean_pe, tag))
        except ValueError:
            pass

    for link in links:
        parent = db.get(User, link.parent_id)
        if parent is not None and parent.is_active:
            candidates.append((parent, parent.email.strip().lower(), str(parent.id)))

    for parent_user, recipient_email, dedup_suffix in candidates:
        if recipient_email in processed_emails:
            continue
        if parent_user is not None and not _parent_allows_report(
            db, parent_user.id, EmailReportType.QUIZ_RESULT, force_manual=False
        ):
            processed_emails.add(recipient_email)
            continue

        processed_emails.add(recipient_email)
        full_dedup = f"quiz:{quiz.id}:{dedup_suffix}"[:180]
        existing = db.scalar(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.dedup_key == full_dedup,
                EmailDeliveryLog.status == EmailDeliveryStatus.SENT,
            )
        )
        if existing is not None:
            logs.append(existing)
            continue

        log = EmailDeliveryLog(
            parent_id=parent_user.id if parent_user is not None else None,
            student_id=quiz.student_id,
            recipient_email=recipient_email,
            report_type=EmailReportType.QUIZ_RESULT,
            subject_line=subject_line[:255],
            body_html=body_html,
            body_text=body_text,
            status=EmailDeliveryStatus.PENDING,
            max_retries=settings.EMAIL_MAX_RETRIES,
            dedup_key=full_dedup,
            exam_submission_id=str(quiz.id),
            source_type="quiz",
            has_pdf_attachment=True,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        logs.append(await dispatch_email_log_async(db, log, pdf_bytes=pdf_bytes))

    primary_recipient = profile.parent_email if (profile and profile.parent_email) else (
        logs[0].recipient_email if logs else None
    )
    primary_log = next(
        (l for l in logs if profile and profile.parent_email and l.recipient_email == profile.parent_email.lower()),
        logs[0] if logs else None,
    )
    if (
        profile is not None
        and profile.parent_email
        and not profile.parent_email_verified
        and primary_log is None
    ):
        summary = {
            "status": "skipped",
            "delivery_status": "pending_verification",
            "masked_recipient": mask_email_address(profile.parent_email),
            "recipient_configured": True,
            "smtp_configured": settings.smtp_configured,
            "email_log_id": None,
            "exam_submission_id": str(quiz.id),
            "can_resend": True,
            "message": (
                "Parent email is pending verification. Verify the parent email in Student Profile "
                "before sensitive quiz/exam reports can be sent."
            ),
            "failure_reason": "Parent email is unverified.",
            "sent_at": None,
        }
    else:
        summary = build_email_status_summary(
            log=primary_log,
            recipient_email=primary_recipient,
            exam_submission_id=str(quiz.id),
        )
    return logs, summary


def _build_exam_completion_payload(
    db: Session,
    *,
    student: User,
    subject_obj: Subject | None,
    exam_name: str,
    chapter_name: str,
    completed_at: datetime,
    total_questions: int,
    correct_answers: int,
    incorrect_answers: int,
    unanswered_questions: int,
    total_marks: float,
    marks_obtained: float,
    percentage: float,
    time_taken_seconds: int,
    performance_summary: str,
    improvement_areas: list[str],
    recommended_topics: list[str],
) -> tuple[str, str, str, bytes]:
    subject_name = subject_obj.name if subject_obj is not None else "General Study"
    subject_and_chapter = f"{subject_name} — {chapter_name}" if chapter_name.strip() else subject_name
    completed_str = completed_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    rec_topics_str = ", ".join(recommended_topics) if recommended_topics else "Maintain regular spaced revision"
    time_str = _format_duration_human(time_taken_seconds)

    metrics = [
        ("Student Name", student.full_name),
        ("Exam Name", exam_name),
        ("Subject and Chapter", subject_and_chapter),
        ("Completion Date & Time", completed_str),
        ("Total Questions", str(total_questions)),
        ("Correct Answers", str(correct_answers)),
        ("Incorrect Answers", str(incorrect_answers)),
        ("Unanswered Questions", str(unanswered_questions)),
        ("Total Marks", f"{total_marks:.1f}"),
        ("Marks Obtained", f"{marks_obtained:.1f}"),
        ("Percentage", f"{percentage:.1f}%"),
        ("Time Taken", time_str),
        ("Performance Summary", performance_summary),
        ("Recommended Revision Topics", rec_topics_str),
    ]

    chart_png, pdf_bytes = _render_chart_and_pdf_for_student(
        db,
        student_id=student.id,
        title=f"Exam Completion Report: {exam_name}",
        subtitle=f"{student.full_name} • {subject_and_chapter} ({percentage:.1f}%)",
        metrics=metrics,
        comparison_notes=performance_summary,
        improvement_areas=improvement_areas,
        period="weekly",
    )
    rows_html, rows_text = _format_metrics_rows(metrics)
    body_html, body_text = _build_email_shell(
        title="Exam Completion Report",
        subtitle=f"{student.full_name} completed '{exam_name}' ({subject_and_chapter}).",
        rows_html=rows_html,
        rows_text=rows_text,
        comparison_text=performance_summary,
        improvement_areas=improvement_areas,
        chart_png_bytes=chart_png,
        notes=f"Recommended Revision Topics: {rec_topics_str}",
    )
    subject_line = "EyeLock StudyGuard \u2013 Exam Completion Report"
    return subject_line, body_html, body_text, pdf_bytes


async def send_exam_completion_report_async(
    db: Session,
    *,
    student_id: UUID,
    exam_submission_id: str,
    source_type: str,
    subject_id: UUID,
    exam_name: str,
    chapter_name: str,
    completed_at: datetime,
    total_questions: int,
    correct_answers: int,
    incorrect_answers: int,
    unanswered_questions: int,
    total_marks: float,
    marks_obtained: float,
    percentage: float,
    time_taken_seconds: int,
    performance_summary: str,
    improvement_areas: list[str],
    recommended_topics: list[str],
    force_resend: bool = False,
) -> tuple[EmailDeliveryLog | None, dict[str, Any]]:
    """Validate StudentProfile.parent_email, build the Exam Completion Report, deduplicate, and send async."""
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    raw_parent_email = profile.parent_email if profile is not None else None

    if not raw_parent_email or not raw_parent_email.strip():
        return None, build_email_status_summary(
            log=None,
            recipient_email=None,
            exam_submission_id=exam_submission_id,
        )

    try:
        normalized_email = validate_recipient_email(raw_parent_email)
    except ValueError as exc:
        return None, {
            "status": "failed",
            "delivery_status": EmailDeliveryStatus.FAILED.value,
            "masked_recipient": mask_email_address(raw_parent_email),
            "recipient_configured": True,
            "smtp_configured": get_settings().smtp_configured,
            "email_log_id": None,
            "exam_submission_id": exam_submission_id,
            "can_resend": False,
            "message": "Your exam result was saved, but the parent email in your Profile is invalid.",
            "failure_reason": str(exc),
            "sent_at": None,
        }

    if profile is not None and not profile.parent_email_verified:
        return None, {
            "status": "skipped",
            "delivery_status": "pending_verification",
            "masked_recipient": mask_email_address(normalized_email),
            "recipient_configured": True,
            "smtp_configured": get_settings().smtp_configured,
            "email_log_id": None,
            "exam_submission_id": exam_submission_id,
            "can_resend": True,
            "message": (
                "Parent email is pending verification. Verify the parent email in Student Profile "
                "before sensitive exam reports can be sent."
            ),
            "failure_reason": "Parent email is unverified.",
            "sent_at": None,
        }

    dedup_key = f"{source_type}:{exam_submission_id}:{normalized_email}"[:180]
    existing_sent = db.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.dedup_key == dedup_key,
            EmailDeliveryLog.status == EmailDeliveryStatus.SENT,
        )
    )
    if existing_sent is not None:
        return existing_sent, build_email_status_summary(
            log=existing_sent,
            recipient_email=normalized_email,
            exam_submission_id=exam_submission_id,
        )

    if not force_resend:
        existing_any = db.scalar(
            select(EmailDeliveryLog)
            .where(
                EmailDeliveryLog.dedup_key == dedup_key,
                EmailDeliveryLog.status.in_([EmailDeliveryStatus.PENDING, EmailDeliveryStatus.RETRYING]),
            )
            .order_by(EmailDeliveryLog.created_at.desc())
        )
        if existing_any is not None:
            return existing_any, build_email_status_summary(
                log=existing_any,
                recipient_email=normalized_email,
                exam_submission_id=exam_submission_id,
            )

    student = db.get(User, student_id)
    if student is None:
        return None, build_email_status_summary(
            log=None, recipient_email=None, exam_submission_id=exam_submission_id
        )
    subject_obj = db.get(Subject, subject_id)
    subject_line, body_html, body_text, pdf_bytes = await asyncio.to_thread(
        _build_exam_completion_payload,
        db,
        student=student,
        subject_obj=subject_obj,
        exam_name=exam_name,
        chapter_name=chapter_name,
        completed_at=completed_at,
        total_questions=total_questions,
        correct_answers=correct_answers,
        incorrect_answers=incorrect_answers,
        unanswered_questions=unanswered_questions,
        total_marks=total_marks,
        marks_obtained=marks_obtained,
        percentage=percentage,
        time_taken_seconds=time_taken_seconds,
        performance_summary=performance_summary,
        improvement_areas=improvement_areas,
        recommended_topics=recommended_topics,
    )

    matched_parent = db.scalar(
        select(User).where(
            User.email == normalized_email,
            User.role == UserRole.PARENT,
            User.is_active.is_(True),
        )
    )
    settings = get_settings()
    log = EmailDeliveryLog(
        parent_id=matched_parent.id if matched_parent is not None else None,
        student_id=student_id,
        recipient_email=normalized_email,
        report_type=EmailReportType.EXAM_COMPLETION,
        subject_line=subject_line[:255],
        body_html=body_html,
        body_text=body_text,
        status=EmailDeliveryStatus.PENDING,
        max_retries=settings.EMAIL_MAX_RETRIES,
        dedup_key=dedup_key,
        exam_submission_id=exam_submission_id,
        source_type=source_type,
        has_pdf_attachment=True,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    dispatched = await dispatch_email_log_async(db, log, pdf_bytes=pdf_bytes)
    return dispatched, build_email_status_summary(
        log=dispatched,
        recipient_email=normalized_email,
        exam_submission_id=exam_submission_id,
    )


async def resend_failed_submission_email_async(
    db: Session,
    *,
    student_id: UUID,
    exam_submission_id: str,
) -> tuple[EmailDeliveryLog, dict[str, Any]]:
    """Safely resend a previously failed/skipped exam or quiz email log for the owning student."""
    already_sent = db.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.student_id == student_id,
            EmailDeliveryLog.exam_submission_id == exam_submission_id,
            EmailDeliveryLog.status == EmailDeliveryStatus.SENT,
        )
    )
    if already_sent is not None:
        return already_sent, build_email_status_summary(
            log=already_sent,
            recipient_email=already_sent.recipient_email,
            exam_submission_id=exam_submission_id,
        )

    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    latest_log = db.scalar(
        select(EmailDeliveryLog)
        .where(
            EmailDeliveryLog.student_id == student_id,
            EmailDeliveryLog.exam_submission_id == exam_submission_id,
        )
        .order_by(EmailDeliveryLog.created_at.desc())
    )
    if latest_log is None:
        raise LookupError("No email delivery record found for this exam submission.")

    if profile is not None and profile.parent_email and profile.parent_email.strip():
        clean_recipient = validate_recipient_email(profile.parent_email)
        latest_log.recipient_email = clean_recipient
        db.commit()

    if (
        latest_log.report_type == EmailReportType.EXAM_COMPLETION
        and profile is not None
        and not profile.parent_email_verified
    ):
        return latest_log, {
            "status": "skipped",
            "delivery_status": "pending_verification",
            "masked_recipient": mask_email_address(latest_log.recipient_email),
            "recipient_configured": True,
            "smtp_configured": get_settings().smtp_configured,
            "email_log_id": latest_log.id,
            "exam_submission_id": exam_submission_id,
            "can_resend": True,
            "message": (
                "Parent email is pending verification. Verify the parent email in Student Profile "
                "before sensitive exam reports can be sent."
            ),
            "failure_reason": "Parent email is unverified.",
            "sent_at": None,
        }

    latest_log.status = EmailDeliveryStatus.PENDING
    latest_log.retry_count = 0
    latest_log.next_retry_at = None
    db.commit()
    db.refresh(latest_log)

    dispatched = await dispatch_email_log_async(db, latest_log)
    return dispatched, build_email_status_summary(
        log=dispatched,
        recipient_email=dispatched.recipient_email,
        exam_submission_id=exam_submission_id,
    )


def send_periodic_summary_to_parents(
    db: Session,
    student_id: UUID,
    report_type: EmailReportType,
    reference_date: date | None = None,
    force_manual: bool = True,
) -> list[EmailDeliveryLog]:
    """Compile and send a real daily, weekly, or monthly summary report with charts & PDF."""
    ref = reference_date or date.today()
    days_map = {
        EmailReportType.DAILY_SUMMARY: 1,
        EmailReportType.WEEKLY_SUMMARY: 7,
        EmailReportType.MONTHLY_SUMMARY: 30,
    }
    window_days = days_map.get(report_type, 1)
    start = ref - timedelta(days=window_days - 1)

    student = db.get(User, student_id)
    student_name = student.full_name if student else "Student"

    sessions = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student_id,
                StudySession.scheduled_date >= start,
                StudySession.scheduled_date <= ref,
            )
        ).all()
    )
    quizzes = list(
        db.scalars(
            select(Quiz).where(
                Quiz.student_id == student_id,
                Quiz.submitted_at.is_not(None),
                Quiz.created_at >= datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc),
            )
        ).all()
    )
    completed_tasks = list(
        db.scalars(
            select(StudyTask).where(
                StudyTask.student_id == student_id,
                StudyTask.status == TaskStatus.COMPLETED,
                StudyTask.scheduled_date >= start,
                StudyTask.scheduled_date <= ref,
            )
        ).all()
    )
    subjects_map = {
        s.id: s.name
        for s in db.scalars(select(Subject).where(Subject.student_id == student_id)).all()
    }
    covered_subjects = sorted({subjects_map.get(s.subject_id, "Study") for s in sessions})

    total_mins = round(sum(s.actual_duration_seconds for s in sessions) / 60.0, 1)
    total_hrs = round(total_mins / 60.0, 2)
    focused_mins, distracted_mins = _compute_focus_breakdown(db, [s.id for s in sessions], total_mins)
    total_distractions = sum(s.distraction_count for s in sessions)
    att_vals = [s.average_attention_score for s in sessions if s.average_attention_score is not None]
    avg_att = f"{(sum(att_vals) / len(att_vals)):.1f}%" if att_vals else "No data"
    quiz_vals = [q.percentage for q in quizzes if q.percentage is not None]
    avg_quiz = f"{(sum(quiz_vals) / len(quiz_vals)):.1f}%" if quiz_vals else "No data"
    tot_corr = sum(q.correct_count if q.correct_count is not None else int(round(q.score or 0)) for q in quizzes)
    tot_inc = sum(
        q.incorrect_count
        if q.incorrect_count is not None
        else max(0, q.total_questions - int(round(q.score or 0)))
        for q in quizzes
    )

    analytics_period = (
        "daily"
        if report_type == EmailReportType.DAILY_SUMMARY
        else ("monthly" if report_type == EmailReportType.MONTHLY_SUMMARY else "weekly")
    )
    analytics = get_student_performance(db, student_id, period=analytics_period, today=ref)
    comp_text = (
        f"Attention/Quiz trend delta across {analytics_period} window: {analytics.learning_progress_delta_pct:+.1f}%."
        if analytics.learning_progress_delta_pct is not None
        else f"Baseline {analytics_period} summary recorded; more sessions needed for improvement comparison."
    )
    improvements = [f"Weak subject: {ws}" for ws in analytics.weak_subjects] + [
        f"Weak topic: {wt.get('title', 'Topic')}" for wt in analytics.weak_topics[:3]
    ]
    if not improvements:
        improvements = ["Consistent progress maintained across covered topics."]

    label = report_type.value.replace("_", " ").title()
    metrics = [
        ("Student Name", student_name),
        ("Period", f"{start} to {ref}"),
        ("Completed Subjects", ", ".join(covered_subjects) or "No sessions recorded"),
        ("Total Study Time", f"{total_hrs} hrs ({total_mins} min across {len(sessions)} session(s))"),
        ("Focused vs Distracted Time", f"{focused_mins} min focused / {distracted_mins} min distracted"),
        ("Average Attention & Distractions", f"{avg_att} | {total_distractions} distraction(s)"),
        ("Average Quiz Score", f"{avg_quiz} ({len(quizzes)} quiz(zes))"),
        ("Correct / Incorrect Answers", f"{tot_corr} / {tot_inc}"),
        ("Completed Tasks", str(len(completed_tasks))),
    ]
    chart_png, pdf_bytes = _render_chart_and_pdf_for_student(
        db,
        student_id=student_id,
        title=f"{label}: {student_name}",
        subtitle=f"{start} to {ref}",
        metrics=metrics,
        comparison_notes=comp_text,
        improvement_areas=improvements,
        period=analytics_period,
    )
    rows = "".join(
        f"<tr><td style='padding:6px 0; color:#475569; width:44%;'><b>{html.escape(k)}</b></td>"
        f"<td style='padding:6px 0; color:#0f172a;'>{html.escape(v)}</td></tr>"
        for k, v in metrics
    )
    rows_text = "\n".join(f"{key}: {value}" for key, value in metrics)
    body_html, body_text = _build_email_shell(
        title=f"{label}: {student_name}",
        subtitle="Real study metrics recorded in EyeLock StudyGuard.",
        rows_html=rows,
        rows_text=rows_text,
        comparison_text=comp_text,
        improvement_areas=improvements,
        chart_png_bytes=chart_png,
    )
    if report_type == EmailReportType.WEEKLY_SUMMARY:
        iso_year, iso_week, _ = ref.isocalendar()
        dedup_key = f"weekly_summary:{student_id}:{iso_year}-W{iso_week:02d}"
    elif report_type == EmailReportType.MONTHLY_SUMMARY:
        dedup_key = f"monthly_summary:{student_id}:{ref.strftime('%Y-%m')}"
    else:
        dedup_key = f"{report_type.value}:{student_id}:{ref.isoformat()}"
    return queue_and_send_parent_report(
        db=db,
        student_id=student_id,
        report_type=report_type,
        subject_line=f"[EyeLock] {label} for {student_name}",
        body_html=body_html,
        body_text=body_text,
        dedup_key_prefix=dedup_key,
        pdf_bytes=pdf_bytes,
        force_manual=force_manual,
    )


def dispatch_due_periodic_summaries(db: Session, reference_date: date | None = None) -> int:
    """Safely dispatch deduplicated daily, weekly (end of week), and monthly (end of month) summaries."""
    ref = reference_date or date.today()
    linked_ids = set(
        db.scalars(
            select(ParentStudentLink.student_id)
            .join(User, User.id == ParentStudentLink.parent_id)
            .where(ParentStudentLink.receive_email_reports.is_(True))
            .where(User.is_active.is_(True), User.email_verified.is_(True))
            .distinct()
        ).all()
    )
    profile_ids = set(
        db.scalars(
            select(StudentProfile.user_id).where(
                StudentProfile.parent_email.is_not(None),
                StudentProfile.parent_email_verified.is_(True),
            )
        ).all()
    )
    student_ids = list(linked_ids | profile_ids)
    sent_count = 0
    is_end_of_week = ref.weekday() in (0, 6)
    is_end_of_month = (ref + timedelta(days=1)).day == 1 or ref.day == 1

    for sid in student_ids:
        daily_logs = send_periodic_summary_to_parents(
            db,
            student_id=sid,
            report_type=EmailReportType.DAILY_SUMMARY,
            reference_date=ref,
            force_manual=False,
        )
        sent_count += len(daily_logs)
        if is_end_of_week:
            weekly_logs = send_periodic_summary_to_parents(
                db,
                student_id=sid,
                report_type=EmailReportType.WEEKLY_SUMMARY,
                reference_date=ref,
                force_manual=False,
            )
            sent_count += len(weekly_logs)
        if is_end_of_month:
            monthly_logs = send_periodic_summary_to_parents(
                db,
                student_id=sid,
                report_type=EmailReportType.MONTHLY_SUMMARY,
                reference_date=ref,
                force_manual=False,
            )
            sent_count += len(monthly_logs)
    return sent_count


def process_pending_email_retries(db: Session) -> int:
    """Retry any emails currently in RETRYING state whose next_retry_at has arrived."""
    now = datetime.now(timezone.utc)
    due_logs = list(
        db.scalars(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.status == EmailDeliveryStatus.RETRYING,
                EmailDeliveryLog.next_retry_at <= now,
            )
        ).all()
    )
    for log in due_logs:
        dispatch_email_log(db, log)
    return len(due_logs)


def _hash_verification_secret(secret_value: str, context: str = "") -> str:
    settings = get_settings()
    msg = f"{context}:{secret_value}".encode("utf-8")
    return hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def compute_parent_email_status_label(
    profile: StudentProfile,
    latest_log: EmailDeliveryLog | None = None,
) -> str:
    """Return UI status label: not_set | verified | delivery_failed | pending_verification."""
    if not profile.parent_email or not profile.parent_email.strip():
        return "not_set"
    if profile.parent_email_verified:
        if latest_log is not None and latest_log.status in (
            EmailDeliveryStatus.FAILED,
            EmailDeliveryStatus.RETRYING,
            EmailDeliveryStatus.SKIPPED_UNCONFIGURED,
            EmailDeliveryStatus.SKIPPED,
        ):
            return "delivery_failed"
        return "verified"
    if latest_log is not None and latest_log.status in (
        EmailDeliveryStatus.FAILED,
        EmailDeliveryStatus.RETRYING,
        EmailDeliveryStatus.SKIPPED_UNCONFIGURED,
        EmailDeliveryStatus.SKIPPED,
    ):
        return "delivery_failed"
    return "pending_verification"


async def send_parent_email_verification_async(
    db: Session,
    *,
    student: User,
    profile: StudentProfile,
    verify_base_url: str,
) -> tuple[EmailDeliveryLog, dict[str, Any]]:
    """Generate one-time OTP + secure link and send verification email to saved parent_email."""
    locked_profile = db.scalar(
        select(StudentProfile)
        .where(StudentProfile.id == profile.id)
        .with_for_update()
    )
    if locked_profile is not None:
        profile = locked_profile
    if not profile.parent_email or not profile.parent_email.strip():
        raise ValueError("Please enter and save a parent email address first.")

    normalized_email = validate_recipient_email(profile.parent_email)
    settings = get_settings()
    clean_base = settings.resolve_public_backend_url(verify_base_url)

    now = datetime.now(timezone.utc)
    last_sent = profile.parent_email_last_sent_at
    if last_sent is not None:
        if last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        remaining = PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS - (
            now - last_sent
        ).total_seconds()
        if remaining > 0:
            wait_seconds = max(1, int(remaining + 0.999))
            raise ParentEmailOtpCooldownError(
                f"Please wait {wait_seconds} seconds before requesting another verification code."
            )

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    raw_token = secrets.token_urlsafe(24)
    expires_at = now + timedelta(seconds=PARENT_EMAIL_OTP_TTL_SECONDS)

    context = f"{student.id}:{normalized_email}"
    profile.parent_email_verified = False
    profile.parent_email_verified_at = None
    profile.parent_email_otp_hash = _hash_verification_secret(otp_code, context=context)
    profile.parent_email_token_hash = _hash_verification_secret(raw_token, context="link")
    profile.parent_email_otp_expires_at = expires_at
    profile.parent_email_otp_attempts = 0
    profile.parent_email_last_sent_at = now
    db.commit()
    db.refresh(profile)

    verify_link = f"{clean_base}/api/v1/student/parent-email/verify-link?token={raw_token}"

    metrics = [
        ("Student Name", student.full_name),
        ("Parent Email", mask_email_address(normalized_email) or normalized_email),
        ("Verification Code (OTP)", otp_code),
        ("Code Expires In", "5 minutes"),
    ]
    rows_html, rows_text = _format_metrics_rows(metrics)
    rows_html += (
        "<tr><td style='padding:10px 0;' colspan='2'>"
        f"<a href='{html.escape(verify_link)}' "
        "style='display:inline-block; background:#1d4ed8; color:#ffffff; text-decoration:none; "
        "padding:10px 18px; border-radius:8px; font-weight:bold;'>Verify Parent Email Now</a>"
        "</td></tr>"
    )
    rows_text += f"\nVerification Link: {verify_link}\n"

    body_html, body_text = _build_email_shell(
        title="Verify Parent Email Address",
        subtitle=(
            f"{student.full_name} added this email address in EyeLock StudyGuard "
            "to receive automatic exam completion reports."
        ),
        rows_html=rows_html,
        rows_text=rows_text,
        notes=(
            "The verification code and link expire in 5 minutes. "
            "If you did not expect this verification request, you can safely ignore this email. "
            "No exam scores are shared until verification is completed."
        ),
    )

    matched_parent = db.scalar(
        select(User).where(
            User.email == normalized_email,
            User.role == UserRole.PARENT,
            User.is_active.is_(True),
        )
    )
    log = EmailDeliveryLog(
        parent_id=matched_parent.id if matched_parent is not None else None,
        student_id=student.id,
        recipient_email=normalized_email,
        report_type=EmailReportType.PARENT_VERIFICATION,
        subject_line="EyeLock StudyGuard \u2013 Verify Parent Email Address",
        body_html="Parent verification email body redacted.",
        body_text="Parent verification email body redacted.",
        status=EmailDeliveryStatus.PENDING,
        max_retries=0,
        dedup_key=f"verify:{student.id}:{int(now.timestamp())}"[:180],
        source_type="parent_verification",
        has_pdf_attachment=False,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    if not settings.email_delivery_configured:
        log.status = EmailDeliveryStatus.SKIPPED_UNCONFIGURED
        missing = ", ".join(settings.smtp_missing_fields) or "SMTP configuration"
        log.last_error = f"Email delivery configuration is incomplete (missing: {missing})."
        profile.parent_email_otp_hash = None
        profile.parent_email_token_hash = None
        profile.parent_email_otp_expires_at = None
        profile.parent_email_otp_attempts = 0
        db.commit()
        db.refresh(log)
        dispatched = log
    else:
        outgoing_email = EmailDeliveryLog(
            parent_id=matched_parent.id if matched_parent is not None else None,
            student_id=student.id,
            recipient_email=normalized_email,
            report_type=EmailReportType.PARENT_VERIFICATION,
            subject_line=log.subject_line,
            body_html=body_html,
            body_text=body_text,
            status=EmailDeliveryStatus.PENDING,
            max_retries=0,
            has_pdf_attachment=False,
        )
        sent, error = await asyncio.to_thread(
            _attempt_smtp_send,
            outgoing_email,
            None,
            log_errors=False,
        )
        if sent:
            log.status = EmailDeliveryStatus.SENT
            log.sent_at = datetime.now(timezone.utc)
            log.last_error = None
        else:
            log.status = EmailDeliveryStatus.FAILED
            safe_error = _scrub_secrets(error, settings)
            for secret in (otp_code, raw_token):
                if secret:
                    safe_error = safe_error.replace(secret, "[REDACTED]")
            log.last_error = safe_error or "Email delivery failed."
            profile.parent_email_otp_hash = None
            profile.parent_email_token_hash = None
            profile.parent_email_otp_expires_at = None
            profile.parent_email_otp_attempts = 0
        db.commit()
        db.refresh(log)
        dispatched = log

    summary = build_email_status_summary(log=dispatched, recipient_email=normalized_email)
    if dispatched.status == EmailDeliveryStatus.SENT:
        summary["message"] = (
            f"Verification email sent to {mask_email_address(normalized_email)}. "
            "Enter the 6-digit code or click the verification link within 5 minutes."
        )
    return dispatched, summary


def verify_parent_email_with_code(
    db: Session,
    *,
    student: User,
    profile: StudentProfile,
    code: str,
) -> StudentProfile:
    """Validate 6-digit one-time verification code and mark parent_email verified."""
    if not profile.parent_email or not profile.parent_email.strip():
        raise ValueError("No parent email is saved on this profile.")
    if profile.parent_email_otp_attempts >= PARENT_EMAIL_OTP_MAX_ATTEMPTS:
        profile.parent_email_otp_hash = None
        profile.parent_email_token_hash = None
        profile.parent_email_otp_expires_at = None
        db.commit()
        raise ParentEmailOtpAttemptLimitError(
            "Maximum incorrect verification attempts reached. Request a new code."
        )
    if not profile.parent_email_otp_hash or not profile.parent_email_otp_expires_at:
        raise ValueError("No active verification request found. Please send a verification email first.")

    now = datetime.now(timezone.utc)
    expires = profile.parent_email_otp_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if now >= expires:
        profile.parent_email_otp_hash = None
        profile.parent_email_token_hash = None
        profile.parent_email_otp_expires_at = None
        db.commit()
        raise ValueError("Verification code has expired. Please resend a new verification email.")

    normalized_email = validate_recipient_email(profile.parent_email)
    expected_hash = _hash_verification_secret(code.strip(), context=f"{student.id}:{normalized_email}")
    if not hmac.compare_digest(expected_hash, profile.parent_email_otp_hash):
        profile.parent_email_otp_attempts += 1
        remaining = PARENT_EMAIL_OTP_MAX_ATTEMPTS - profile.parent_email_otp_attempts
        if remaining <= 0:
            profile.parent_email_otp_hash = None
            profile.parent_email_token_hash = None
            profile.parent_email_otp_expires_at = None
            db.commit()
            raise ParentEmailOtpAttemptLimitError(
                "Maximum incorrect verification attempts reached. Request a new code."
            )
        db.commit()
        raise ValueError(f"Invalid verification code. {remaining} attempt(s) remaining.")

    profile.parent_email_verified = True
    profile.parent_email_verified_at = now
    profile.parent_email_otp_hash = None
    profile.parent_email_token_hash = None
    profile.parent_email_otp_expires_at = None
    profile.parent_email_otp_attempts = 0
    db.commit()
    db.refresh(profile)
    return profile


STUDENT_OTP_TTL_SECONDS = 300
STUDENT_OTP_RESEND_COOLDOWN_SECONDS = 60
STUDENT_OTP_MAX_ATTEMPTS = 5
STUDENT_OTP_MAX_RESENDS = 5
STUDENT_OTP_RESEND_WINDOW_SECONDS = 3600
PARENT_EMAIL_OTP_TTL_SECONDS = 300
PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS = 60
PARENT_EMAIL_OTP_MAX_ATTEMPTS = 5


class ParentEmailOtpCooldownError(ValueError):
    """Raised when a parent-email OTP is requested before its resend cooldown ends."""


class ParentEmailOtpAttemptLimitError(ValueError):
    """Raised when a parent-email OTP has exhausted its incorrect-attempt allowance."""


async def _send_user_security_otp_async(
    db: Session,
    *,
    user: User,
    purpose: str,
    report_type: EmailReportType,
    subject_line: str,
    title: str,
    subtitle: str,
    notes: str,
    source_type: str,
) -> EmailDeliveryLog:
    """Generate an OTP, store only its HMAC, and keep the email body out of persistent logs."""
    normalized_email = validate_recipient_email(user.email)
    otp_code = f"{secrets.randbelow(900000) + 100000}"
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=STUDENT_OTP_TTL_SECONDS)

    context = f"{purpose}:{user.id}:{normalized_email}"
    otp_hash = _hash_verification_secret(otp_code, context=context)
    if purpose == "password-reset":
        user.password_reset_otp_hash = otp_hash
        user.password_reset_otp_expires_at = expires_at
        user.password_reset_otp_attempts = 0
        user.password_reset_last_sent_at = now
    else:
        user.email_otp_hash = otp_hash
        user.email_otp_expires_at = expires_at
        user.email_otp_attempts = 0
        user.email_otp_last_sent_at = now
    db.commit()
    db.refresh(user)

    metrics = [
        ("Account Holder", user.full_name),
        ("Account Email", mask_email_address(normalized_email) or normalized_email),
        ("Verification Code (OTP)", otp_code),
        ("Code Expires In", "5 minutes"),
    ]
    rows_html, rows_text = _format_metrics_rows(metrics)
    body_html, body_text = _build_email_shell(
        title=title,
        subtitle=subtitle,
        rows_html=rows_html,
        rows_text=rows_text,
        notes=notes,
    )

    log = EmailDeliveryLog(
        parent_id=user.id if user.role == UserRole.PARENT else None,
        student_id=user.id,
        recipient_email=normalized_email,
        report_type=report_type,
        subject_line=subject_line,
        body_html="Security-code email body redacted.",
        body_text="Security-code email body redacted.",
        status=EmailDeliveryStatus.PENDING,
        max_retries=0,
        dedup_key=f"{purpose}:{user.id}:{int(now.timestamp())}"[:180],
        source_type=source_type,
        has_pdf_attachment=False,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    settings = get_settings()
    if not settings.email_delivery_configured:
        log.status = EmailDeliveryStatus.SKIPPED_UNCONFIGURED
        missing = ", ".join(settings.smtp_missing_fields) or "SMTP configuration"
        log.last_error = f"Email delivery configuration is incomplete (missing: {missing})."
        db.commit()
        db.refresh(log)
        return log

    outgoing_email = EmailDeliveryLog(
        parent_id=log.parent_id,
        student_id=user.id,
        recipient_email=normalized_email,
        report_type=report_type,
        subject_line=subject_line,
        body_html=body_html,
        body_text=body_text,
        status=EmailDeliveryStatus.PENDING,
        max_retries=0,
        has_pdf_attachment=False,
    )
    sent, error = await asyncio.to_thread(
        _attempt_smtp_send,
        outgoing_email,
        None,
        log_errors=False,
    )
    log.status = EmailDeliveryStatus.SENT if sent else EmailDeliveryStatus.FAILED
    log.sent_at = datetime.now(timezone.utc) if sent else None
    safe_error = _scrub_secrets(error, settings)
    if otp_code and otp_code in safe_error:
        safe_error = safe_error.replace(otp_code, "[REDACTED]")
    log.last_error = None if sent else (safe_error or "Email delivery failed.")
    db.commit()
    db.refresh(log)
    return log


async def send_student_registration_otp_async(
    db: Session,
    *,
    student: User,
    is_resend: bool = False,
) -> EmailDeliveryLog:
    """Generate a 6-digit registration OTP (5-minute TTL) and email it without logging plaintext OTP."""
    return await _send_user_security_otp_async(
        db,
        user=student,
        purpose="student-register",
        report_type=EmailReportType.STUDENT_VERIFICATION,
        subject_line="EyeLock StudyGuard \u2013 Student Registration Verification Code",
        title="Verify Your Student Account",
        subtitle="Use this 6-digit one-time code to activate your EyeLock StudyGuard student account.",
        notes=(
            "This code expires in 5 minutes and can only be used once. "
            "If you did not request an EyeLock StudyGuard account, you can ignore this email."
        ),
        source_type=(
            "student_registration_resend" if is_resend else "student_registration"
        ),
    )


async def send_password_reset_otp_async(
    db: Session,
    *,
    user: User,
) -> EmailDeliveryLog:
    """Generate a 6-digit password reset OTP (5-minute TTL) and email it without logging plaintext OTP."""
    return await _send_user_security_otp_async(
        db,
        user=user,
        purpose="password-reset",
        report_type=EmailReportType.PASSWORD_RESET,
        subject_line="EyeLock StudyGuard \u2013 Password Reset Verification Code",
        title="Reset Your Account Password",
        subtitle="Use this 6-digit one-time code to reset your EyeLock StudyGuard password.",
        notes=(
            "This code expires in 5 minutes and revokes all active login sessions once used. "
            "If you did not request a password reset, you can safely ignore this email."
        ),
        source_type="password_reset_otp",
    )


async def send_parent_account_email_verification_otp_async(
    db: Session,
    *,
    parent: User,
) -> EmailDeliveryLog:
    """Send an OTP to a parent's registered account email without persisting its body."""
    return await _send_user_security_otp_async(
        db,
        user=parent,
        purpose="parent-email-verification",
        report_type=EmailReportType.PARENT_VERIFICATION,
        subject_line="EyeLock StudyGuard – Verify Your Parent Email",
        title="Verify Your Parent Email",
        subtitle="Use this 6-digit one-time code to verify your EyeLock StudyGuard parent account.",
        notes=(
            "This code expires in 5 minutes and can only be used once. "
            "If you did not request verification, you can ignore this email."
        ),
        source_type="parent_account_verification",
    )


def hash_user_security_otp(*, purpose: str, user_id: UUID, email: str, code: str) -> str:
    """Compute keyed HMAC hash for user security OTP comparison."""
    normalized_email = validate_recipient_email(email)
    return _hash_verification_secret(code.strip(), context=f"{purpose}:{user_id}:{normalized_email}")


def hash_student_registration_otp(*, student_id: UUID, email: str, code: str) -> str:
    """Compute keyed HMAC hash for student registration OTP comparison."""
    return hash_user_security_otp(
        purpose="student-register",
        user_id=student_id,
        email=email,
        code=code,
    )


def verify_parent_email_with_link_token(db: Session, *, token: str) -> StudentProfile:
    """Validate one-time verification link token clicked by parent and mark parent_email verified."""
    cleaned = token.strip()
    if not cleaned:
        raise ValueError("Verification token is missing.")
    token_hash = _hash_verification_secret(cleaned, context="link")
    profile = db.scalar(
        select(StudentProfile).where(StudentProfile.parent_email_token_hash == token_hash)
    )
    if profile is None:
        raise ValueError("Invalid or already-used verification link.")

    now = datetime.now(timezone.utc)
    if profile.parent_email_otp_expires_at is not None:
        expires = profile.parent_email_otp_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if now > expires:
            raise ValueError("Verification link has expired. Ask the student to resend verification.")

    profile.parent_email_verified = True
    profile.parent_email_verified_at = now
    profile.parent_email_otp_hash = None
    profile.parent_email_token_hash = None
    profile.parent_email_otp_expires_at = None
    profile.parent_email_otp_attempts = 0
    db.commit()
    db.refresh(profile)
    return profile
