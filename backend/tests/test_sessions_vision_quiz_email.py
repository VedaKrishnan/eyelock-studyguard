import base64
from datetime import date
import json
import re
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np

from app.core.config import get_settings
from app.models.notification import EmailDeliveryLog, EmailDeliveryStatus, EmailReportType
from app.services import email_service
from app.services.email_service import dispatch_email_log
from conftest import register_verified_student


def _make_jpeg_b64(brightness: int = 120) -> str:
    img = np.full((120, 120, 3), brightness, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


def test_session_warnings_beep_quiz_analytics_and_parent_email(
    client, db_session, monkeypatch
):
    # Setup student + linked parent
    s_res = register_verified_student(
        client,
        {
            "email": "study@example.com",
            "password": "Password123!",
            "full_name": "Maya Study",
            "education_level": "Undergraduate",
            "curriculum": "BSc CS",
            "course": "Algorithms",
        },
    )
    s_token = s_res["access_token"]
    s_id = s_res["user"]["id"]
    s_headers = {"Authorization": f"Bearer {s_token}"}

    link_code = client.get("/api/v1/student/profile", headers=s_headers).json()["link_code"]
    p_res = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "parent_watch@example.com",
            "password": "Password123!",
            "full_name": "Maya Parent",
            "student_link_code": link_code,
        },
    ).json()
    p_headers = {"Authorization": f"Bearer {p_res['access_token']}"}

    monkeypatch.setenv("SMTP_HOST", "smtp.mock.local")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "security@eyelock.test")
    get_settings.cache_clear()
    delivered = []

    def fake_send(log, pdf_bytes=None, *, log_errors=True):
        delivered.append(log.body_text)
        return True, None

    monkeypatch.setattr(email_service, "_attempt_smtp_send", fake_send)
    otp = client.post("/api/v1/parent/verify-email", headers=p_headers)
    assert otp.status_code == 200
    code = re.search(r"Verification Code \(OTP\):\s*(\d{6})", delivered[0])
    assert code is not None
    verified = client.post(
        "/api/v1/parent/verify-email/confirm",
        headers=p_headers,
        json={"code": code.group(1)},
    )
    assert verified.status_code == 200
    assert verified.json()["email_verified"] is True

    subj = client.post(
        "/api/v1/student/subjects",
        headers=s_headers,
        json={"name": "Algorithms"},
    ).json()
    topic = client.post(
        "/api/v1/student/topics",
        headers=s_headers,
        json={
            "subject_id": subj["id"],
            "title": "Dynamic Programming",
            "chapter_name": "Memoization & Tabulation",
        },
    ).json()

    # Empty analytics must return zero/null, never fake numbers
    empty_perf = client.get("/api/v1/analytics/performance?period=daily", headers=s_headers)
    assert empty_perf.status_code == 200
    assert empty_perf.json()["total_study_minutes"] == 0.0
    assert empty_perf.json()["overall_attention_score"] is None

    # Start session
    sess = client.post(
        "/api/v1/sessions/start",
        headers=s_headers,
        json={
            "subject_id": subj["id"],
            "topic_id": topic["id"],
            "chapter_name": "Memoization & Tabulation",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 25,
            "lock_mode_requested": "screen_pinning",
            "lock_mode_actual": "pinned",
        },
    )
    assert sess.status_code == 201
    session_id = sess.json()["id"]

    # Send 3 distraction samples (blank frame -> no_face -> progressive warnings 1, 2, 3 + beep)
    blank_b64 = _make_jpeg_b64(140)
    for expected_warning in (1, 2, 3):
        att = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=s_headers,
            json={
                "frame_base64": blank_b64,
                "audio_level_db": -25.0,
                "camera_permission_granted": True,
            },
        )
        assert att.status_code == 200
        data = att.json()
        assert data["warning_level"] == expected_warning
        assert data["beep_triggered"] is (expected_warning >= 3)

    # End session -> stops monitoring & logs session report email
    ended = client.post(
        f"/api/v1/sessions/{session_id}/end",
        headers=s_headers,
        json={"actual_duration_seconds": 900, "aborted": False, "lock_mode_released": True},
    )
    assert ended.status_code == 200
    assert ended.json()["status"] == "completed"
    assert ended.json()["beep_count"] == 1
    assert ended.json()["warning_count"] == 3

    # Generate topic quiz with mocked Ollama Llama JSON response
    mock_questions = []
    for index in range(10):
        is_memoization = index < 5
        mock_questions.append(
            {
                "question_text": (
                    f"Which dynamic programming approach is described in example {index + 1}?"
                ),
                "topic_label": "Memoization" if is_memoization else "Tabulation",
                "options": [
                    "Store solved subproblem results for reuse",
                    "Build a solution table from smaller subproblems",
                    "Discard intermediate results after every step",
                    "Replace recurrence relations with random choices",
                ],
                "correct_index": 0 if is_memoization else 1,
                "difficulty": (
                    "easy" if index < 3 else "medium" if index < 7 else "difficult"
                ),
                "explanation": (
                    "Memoization caches solved subproblems."
                    if is_memoization
                    else "Tabulation fills a table from smaller subproblems."
                ),
            }
        )
    mock_quiz_json = json.dumps({"questions": mock_questions})
    with patch(
        "app.services.ollama_service.call_ollama_chat",
        new=AsyncMock(return_value=(mock_quiz_json, "llama3.2")),
    ):
        quiz_res = client.post(f"/api/v1/sessions/{session_id}/quiz/generate", headers=s_headers)
    assert quiz_res.status_code == 200
    quiz = quiz_res.json()
    assert len(quiz["questions"]) == 10

    # Submit 5 right and 5 wrong -> 50%, Tabulation flagged as weak topic
    submit_res = client.post(
        f"/api/v1/quizzes/{quiz['id']}/submit",
        headers=s_headers,
        json={
            "answers": [
                {
                    "question_id": question["id"],
                    "selected_index": 0,
                }
                for question in quiz["questions"]
            ]
        },
    )
    assert submit_res.status_code == 200
    result = submit_res.json()
    assert result["score"] == 5.0
    assert result["percentage"] == 50.0
    assert len(result["weak_topics"]) == 1
    assert result["weak_topics"][0]["topic_label"] == "Tabulation"

    # Real analytics now reflect 15 minutes studied and 50% quiz average
    perf = client.get("/api/v1/analytics/performance?period=daily", headers=s_headers)
    assert perf.status_code == 200
    assert perf.json()["total_study_minutes"] == 15.0
    assert perf.json()["overall_quiz_percentage"] == 50.0

    # Parent sees session, quiz, and email delivery logs
    parent_rep = client.get(f"/api/v1/parent/students/{s_id}/report", headers=p_headers)
    assert parent_rep.status_code == 200
    assert len(parent_rep.json()["email_logs"]) == 2


def test_email_retry_and_failure_transition(db_session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.invalid.local")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@eyelock.test")
    monkeypatch.setenv("EMAIL_MAX_RETRIES", "2")
    get_settings.cache_clear()

    from app.models.user import User, UserRole

    parent = User(email="p@test.com", password_hash="x", full_name="P", role=UserRole.PARENT)
    student = User(email="s@test.com", password_hash="x", full_name="S", role=UserRole.STUDENT)
    db_session.add_all([parent, student])
    db_session.commit()

    log = EmailDeliveryLog(
        parent_id=parent.id,
        student_id=student.id,
        recipient_email="p@test.com",
        report_type=EmailReportType.DAILY_SUMMARY,
        subject_line="Test",
        body_html="<p>Test</p>",
        body_text="Test",
        max_retries=2,
    )
    db_session.add(log)
    db_session.commit()

    with patch("app.services.email_service.smtplib.SMTP", side_effect=OSError("SMTP down")):
        first_try = dispatch_email_log(db_session, log)
        assert first_try.status == EmailDeliveryStatus.RETRYING
        assert first_try.retry_count == 1
        assert first_try.next_retry_at is not None

        second_try = dispatch_email_log(db_session, first_try)
        assert second_try.status == EmailDeliveryStatus.FAILED
        assert second_try.retry_count == 2
        assert second_try.next_retry_at is None

    get_settings.cache_clear()
