"""Safe SMTP STARTTLS & exam-completion email verification script for EyeLock StudyGuard.

Usage:
  1. Check Gmail STARTTLS + authentication without sending any email:
       python test_smtp_connectivity.py
  2. Run live exam completion submission + parent email delivery for a student in PostgreSQL:
       python test_smtp_connectivity.py --send-exam-test
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import smtplib
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.academic import Subject
from app.models.notification import EmailDeliveryLog
from app.models.user import StudentProfile, User, UserRole
from app.services.email_service import (
    _effective_smtp_password,
    _scrub_secrets,
    get_smtp_configuration_status,
    mask_email_address,
    send_exam_completion_report_async,
)


def check_smtp_connectivity() -> int:
    get_settings.cache_clear()
    settings = get_settings()
    status = get_smtp_configuration_status()

    print("=== EyeLock StudyGuard SMTP Configuration Check ===")
    print(f"Host configured      : {settings.SMTP_HOST.strip() or '<EMPTY>'}")
    print(f"Port                 : {status['port']}")
    print(f"STARTTLS enabled     : {status['tls_enabled']}")
    print(f"From Name            : {status['from_name']}")
    print(f"Masked Username      : {mask_email_address(settings.SMTP_USERNAME) or '<EMPTY>'}")
    print(f"Masked From Email    : {status.get('masked_from_email') or '<EMPTY>'}")
    print(f"Sender == Username   : {status.get('sender_matches_username')}")
    print(f"Config Complete      : {status['configured']}")
    if status["missing_fields"]:
        print(f"Missing Fields       : {', '.join(status['missing_fields'])}")
        return 2

    if settings.RESEND_API_KEY.strip() and settings.RESEND_FROM_EMAIL.strip():
        print("\nResend API is configured; SMTP connectivity check skipped.")
        return 0

    if not status.get("sender_matches_username", True):
        print("Warning: SMTP_FROM_EMAIL does not match SMTP_USERNAME; Gmail may rewrite or reject sender.")

    print("\nConnecting to SMTP server with STARTTLS...")
    try:
        with smtplib.SMTP(settings.SMTP_HOST.strip(), settings.SMTP_PORT, timeout=20) as server:
            server.ehlo()
            if settings.SMTP_USE_TLS:
                server.starttls()
                server.ehlo()
                print("STARTTLS handshake   : SUCCESS")
            username = settings.SMTP_USERNAME.strip()
            password = _effective_smtp_password(settings)
            if username:
                server.login(username, password)
                print("SMTP authentication  : SUCCESS")
            code, _ = server.noop()
            print(f"SMTP NOOP response   : {code}")
        return 0
    except Exception as exc:
        safe_err = _scrub_secrets(str(exc), settings) or exc.__class__.__name__
        print(f"SMTP connectivity/auth FAILED: {safe_err}")
        return 1


async def run_live_exam_email_test(student_email: str | None) -> int:
    auth_rc = check_smtp_connectivity()
    if auth_rc != 0:
        print("\nAborting live exam email test until SMTP authentication succeeds.")
        return auth_rc

    with SessionLocal() as db:
        stmt = (
            select(User, StudentProfile)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.role == UserRole.STUDENT, StudentProfile.parent_email.is_not(None))
        )
        if student_email:
            stmt = stmt.where(User.email == student_email.strip().lower())
        row = db.execute(stmt.order_by(User.created_at.asc())).first()
        if row is None:
            print("\nNo student with a configured StudentProfile.parent_email was found in PostgreSQL.")
            return 3

        student, profile = row
        subj = db.scalar(select(Subject).where(Subject.student_id == student.id).order_by(Subject.created_at.asc()))
        if subj is None:
            subj = Subject(student_id=student.id, name="Physics")
            db.add(subj)
            db.commit()
            db.refresh(subj)

        submission_id = f"smtp-verify-{int(datetime.now(timezone.utc).timestamp())}"
        print("\n=== Sending Real Exam Completion Report ===")
        print(f"Student              : {student.full_name} ({mask_email_address(student.email)})")
        print(f"Parent Recipient     : {mask_email_address(profile.parent_email)}")
        print(f"Exam Submission ID   : {submission_id}")

        log, summary = await send_exam_completion_report_async(
            db,
            student_id=student.id,
            exam_submission_id=submission_id,
            source_type="exam_attempt",
            subject_id=subj.id,
            exam_name="Gmail SMTP Verification Exam",
            chapter_name="Electrostatics & Magnetism",
            completed_at=datetime.now(timezone.utc),
            total_questions=10,
            correct_answers=8,
            incorrect_answers=1,
            unanswered_questions=1,
            total_marks=10.0,
            marks_obtained=8.0,
            percentage=80.0,
            time_taken_seconds=185,
            performance_summary="SMTP end-to-end verification test from PostgreSQL student profile.",
            improvement_areas=["Review 1 incorrect question on Gauss Law"],
            recommended_topics=["Gauss Law", "Electric Flux"],
        )

        print(f"Notification Status  : {summary['status']} ({summary['delivery_status']})")
        print(f"Notification Message : {summary['message']}")
        if summary.get("failure_reason"):
            print(f"Failure Reason       : {summary['failure_reason']}")

        if log is not None:
            db_log = db.get(EmailDeliveryLog, log.id)
            print(f"DB Log ID            : {db_log.id}")
            print(f"DB Status            : {db_log.status.value}")
            print(f"DB Subject Line      : {db_log.subject_line}")
            print(f"DB PDF Attached      : {db_log.has_pdf_attachment}")
            print(f"DB Sent At           : {db_log.sent_at}")
            return 0 if db_log.status.value == "sent" else 1
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify EyeLock StudyGuard Gmail SMTP & exam emails safely.")
    parser.add_argument(
        "--send-exam-test",
        action="store_true",
        help="Send an Exam Completion Report to the student's saved PostgreSQL parent_email.",
    )
    parser.add_argument(
        "--student-email",
        default=None,
        help="Optional student email to select for --send-exam-test.",
    )
    args = parser.parse_args()
    if args.send_exam_test:
        return asyncio.run(run_live_exam_email_test(args.student_email))
    return check_smtp_connectivity()


if __name__ == "__main__":
    sys.exit(main())
