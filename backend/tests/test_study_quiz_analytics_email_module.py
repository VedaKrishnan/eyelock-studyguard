from datetime import date
import re
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.models.notification import EmailDeliveryLog, EmailDeliveryStatus, EmailReportType
from app.services import email_service
from app.services.email_service import dispatch_due_periodic_summaries
from app.services.ollama_service import OllamaUnavailableError
from conftest import register_verified_student


def test_quiz_fallback_bank_evaluation_enriched_analytics_and_pdf_email_report(client, db_session, monkeypatch):
    # Register student + linked parent + unrelated stranger parent
    s_res = register_verified_student(
        client,
        {
            "email": "analytics_student@example.com",
            "password": "Password123!",
            "full_name": "Rohan Learner",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "STEM",
        },
    )
    s_token = s_res["access_token"]
    s_id = s_res["user"]["id"]
    s_headers = {"Authorization": f"Bearer {s_token}"}

    link_code = client.get("/api/v1/student/profile", headers=s_headers).json()["link_code"]
    p_res = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "verified_parent@example.com",
            "password": "Password123!",
            "full_name": "Rohan Parent",
            "student_link_code": link_code,
        },
    )
    assert p_res.status_code == 201
    p_headers = {"Authorization": f"Bearer {p_res.json()['access_token']}"}

    stranger_res = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "stranger_parent2@example.com",
            "password": "Password123!",
            "full_name": "Stranger",
        },
    )
    stranger_headers = {"Authorization": f"Bearer {stranger_res.json()['access_token']}"}

    assert dispatch_due_periodic_summaries(db_session, reference_date=date.today()) == 0

    # Verify parent email address through the delivered one-time code.
    monkeypatch.setenv("SMTP_HOST", "smtp.mock.local")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@eyelock.test")
    get_settings.cache_clear()
    delivered_parent_email = []
    real_smtp_send = email_service._attempt_smtp_send

    def fake_send(log, pdf_bytes=None, *, log_errors=True):
        delivered_parent_email.append(log.body_text)
        return True, None

    monkeypatch.setattr(email_service, "_attempt_smtp_send", fake_send)
    otp_res = client.post("/api/v1/parent/verify-email", headers=p_headers)
    assert otp_res.status_code == 200
    assert otp_res.json()["pending_verification"] is True
    otp_match = re.search(
        r"Verification Code \(OTP\):\s*(\d{6})",
        delivered_parent_email[0],
    )
    assert otp_match is not None
    verify_res = client.post(
        "/api/v1/parent/verify-email/confirm",
        headers=p_headers,
        json={"code": otp_match.group(1)},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["email_verified"] is True

    # Create subject & topic
    subj = client.post(
        "/api/v1/student/subjects",
        headers=s_headers,
        json={"name": "Calculus & Physics"},
    ).json()
    topic = client.post(
        "/api/v1/student/topics",
        headers=s_headers,
        json={
            "subject_id": subj["id"],
            "title": "Limits & Derivatives",
            "chapter_name": "Differential Calculus",
        },
    ).json()

    # Start & complete study session
    sess = client.post(
        "/api/v1/sessions/start",
        headers=s_headers,
        json={
            "subject_id": subj["id"],
            "topic_id": topic["id"],
            "chapter_name": "Differential Calculus",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 30,
        },
    )
    assert sess.status_code == 201
    session_id = sess.json()["id"]

    end_res = client.post(
        f"/api/v1/sessions/{session_id}/end",
        headers=s_headers,
        json={"actual_duration_seconds": 1800, "aborted": False, "lock_mode_released": True},
    )
    assert end_res.status_code == 200

    # Generate quiz when Ollama is offline -> must fall back seamlessly to question bank
    with patch(
        "app.api.v1.quizzes.generate_topic_quiz",
        side_effect=OllamaUnavailableError("Ollama offline"),
    ):
        quiz_res = client.post(f"/api/v1/sessions/{session_id}/quiz/generate", headers=s_headers)
    assert quiz_res.status_code == 200
    quiz = quiz_res.json()
    assert quiz["generator_model"] == "fallback_question_bank"
    assert len(quiz["questions"]) == 10
    assert all(len(question["options"]) == 4 for question in quiz["questions"])
    assert {question["difficulty"] for question in quiz["questions"]} == {
        "easy",
        "medium",
        "difficult",
    }

    # Submit quiz with explicit completion_seconds
    answers_payload = [
        {"question_id": q["id"], "selected_index": 0 if i < 2 else 1}
        for i, q in enumerate(quiz["questions"])
    ]
    sub_res = client.post(
        f"/api/v1/quizzes/{quiz['id']}/submit",
        headers=s_headers,
        json={"answers": answers_payload, "completion_seconds": 42},
    )
    assert sub_res.status_code == 200
    graded = sub_res.json()
    assert graded["completion_seconds"] == 42
    assert graded["correct_count"] + graded["incorrect_count"] == 10
    assert all(q["explanation"] for q in graded["questions"])

    # Quiz history & get-by-session work cleanly
    hist = client.get("/api/v1/quizzes", headers=s_headers)
    assert hist.status_code == 200
    assert len(hist.json()) == 1

    # Enriched Student Performance Analytics reflect real data
    perf = client.get("/api/v1/analytics/performance?period=daily", headers=s_headers)
    assert perf.status_code == 200
    pdata = perf.json()
    assert pdata["total_study_hours"] == 0.5
    assert pdata["daily_study_minutes"] == 30.0
    assert pdata["total_correct_answers"] == graded["correct_count"]
    assert pdata["total_incorrect_answers"] == graded["incorrect_count"]
    assert len(pdata["subject_performance"]) == 1
    assert pdata["subject_performance"][0]["subject_name"] == "Calculus & Physics"

    # Parent Email Logs include embedded chart HTML & downloadable PDF report
    logs_res = client.get("/api/v1/parent/email-logs", headers=p_headers)
    assert logs_res.status_code == 200
    logs = [
        log
        for log in logs_res.json()
        if log["report_type"] != "parent_verification"
    ]
    assert len(logs) == 2
    assert logs[0]["has_pdf_attachment"] is True

    log_id = logs[0]["id"]
    preview_res = client.get(f"/api/v1/parent/email-logs/{log_id}", headers=p_headers)
    assert preview_res.status_code == 200
    assert "data:image/png;base64," in preview_res.json()["body_html"]

    pdf_res = client.get(f"/api/v1/parent/email-logs/{log_id}/pdf", headers=p_headers)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content[:4] == b"%PDF"

    # Cross-parent isolation: stranger cannot preview or download another parent's email log
    assert client.get(f"/api/v1/parent/email-logs/{log_id}", headers=stranger_headers).status_code == 404
    assert client.get(f"/api/v1/parent/email-logs/{log_id}/pdf", headers=stranger_headers).status_code == 404

    # Scheduled daily/weekly summary deduplication check
    first_count = dispatch_due_periodic_summaries(db_session, reference_date=date.today())
    second_count = dispatch_due_periodic_summaries(db_session, reference_date=date.today())
    assert first_count >= 1
    assert second_count == 0
    summary_logs = list(
        db_session.scalars(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.parent_id == UUID(p_res.json()["user"]["id"]),
                EmailDeliveryLog.report_type.in_(
                    (EmailReportType.DAILY_SUMMARY, EmailReportType.WEEKLY_SUMMARY)
                ),
            )
        ).all()
    )
    assert summary_logs
    for summary_log in summary_logs:
        assert summary_log.has_pdf_attachment is True
        assert "Rohan Learner" in summary_log.body_text
        assert "Total Study Time:" in summary_log.body_text
        assert "Average Attention & Distractions:" in summary_log.body_text
        assert "data:image/png;base64," in summary_log.body_html

    # Parent frequency / unsubscribe preference stops further scheduled emails
    unsub = client.put(
        "/api/v1/parent/email-preferences",
        headers=p_headers,
        json={"email_frequency": "unsubscribed"},
    )
    assert unsub.status_code == 200
    assert unsub.json()["email_frequency"] == "unsubscribed"

    # SMTP delivery with inline CID image + PDF attachment mocked cleanly
    monkeypatch.setenv("SMTP_HOST", "smtp.mock.local")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@eyelock.test")
    get_settings.cache_clear()
    monkeypatch.setattr(email_service, "_attempt_smtp_send", real_smtp_send)

    from app.services.email_service import dispatch_email_log

    db_log = db_session.get(EmailDeliveryLog, UUID(log_id))
    assert db_log is not None
    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        sent_log = dispatch_email_log(db_session, db_log)
    assert sent_log.status == EmailDeliveryStatus.SENT
    mock_smtp.return_value.__enter__.return_value.send_message.assert_called_once()
    sent_msg = mock_smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
    attachments = list(sent_msg.iter_attachments())
    assert any(a.get_filename() == "EyeLock_Study_Report.pdf" for a in attachments)
    get_settings.cache_clear()
