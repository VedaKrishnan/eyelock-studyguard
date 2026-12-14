from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
import re
import socketserver
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.models.academic import ExamAttempt, MockTestResult
from app.models.notification import EmailDeliveryLog, EmailDeliveryStatus, EmailReportType
from app.models.user import StudentProfile
from app.services import email_service
from conftest import register_verified_student


class _RecordingSmtpServer:
    """Minimal real TCP SMTP capture server for wire-level smtplib verification in pytest."""

    def __init__(self) -> None:
        self.received: list[dict] = []
        outer = self

        class _Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                self.wfile.write(b"220 localhost SimpleSMTP\r\n")
                self.wfile.flush()
                mail_from = ""
                rcpt_to: list[str] = []
                while True:
                    line_b = self.rfile.readline()
                    if not line_b:
                        break
                    line = line_b.decode("utf-8", errors="replace").rstrip("\r\n")
                    upper = line.upper()
                    if upper.startswith("EHLO") or upper.startswith("HELO"):
                        self.wfile.write(b"250-localhost\r\n250 OK\r\n")
                    elif upper.startswith("MAIL FROM:"):
                        mail_from = line.split(":", 1)[1].strip()
                        self.wfile.write(b"250 OK\r\n")
                    elif upper.startswith("RCPT TO:"):
                        rcpt_to.append(line.split(":", 1)[1].strip())
                        self.wfile.write(b"250 OK\r\n")
                    elif upper == "DATA":
                        self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                        self.wfile.flush()
                        data_lines: list[bytes] = []
                        while True:
                            chunk = self.rfile.readline()
                            if not chunk or chunk in (b".\r\n", b".\n"):
                                break
                            if chunk.startswith(b".."):
                                chunk = chunk[1:]
                            data_lines.append(chunk)
                        raw_msg = b"".join(data_lines)
                        parsed = BytesParser(policy=policy.default).parsebytes(raw_msg)
                        outer.received.append(
                            {
                                "mail_from": mail_from,
                                "rcpt_to": rcpt_to,
                                "raw": raw_msg,
                                "message": parsed,
                            }
                        )
                        self.wfile.write(b"250 OK queued\r\n")
                    elif upper == "QUIT":
                        self.wfile.write(b"221 Bye\r\n")
                        self.wfile.flush()
                        break
                    else:
                        self.wfile.write(b"250 OK\r\n")
                    self.wfile.flush()

        class _TCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True

        self._server = _TCPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_RecordingSmtpServer":
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def _register_student(client, email: str, name: str):
    data = register_verified_student(
        client,
        {
            "email": email,
            "password": "Password123!",
            "full_name": name,
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics & Math",
        },
    )
    return data["access_token"], UUID(data["user"]["id"])


def test_exam_completion_valid_delivery_wire_smtp_and_content_parity(client, db_session, monkeypatch):
    tok, sid = _register_student(client, "veda.student@example.com", "Veda Krishnan")
    headers = {"Authorization": f"Bearer {tok}"}

    # Configure StudentProfile.parent_email (initially pending_verification)
    prof_res = client.patch(
        "/api/v1/student/profile",
        headers=headers,
        json={"parent_email": "veda.parent@example.com"},
    )
    assert prof_res.status_code == 200
    assert prof_res.json()["parent_email"] == "veda.parent@example.com"
    assert prof_res.json()["parent_email_verified"] is False
    assert prof_res.json()["parent_email_status"] == "pending_verification"

    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Physics"}).json()
    client.post(
        "/api/v1/student/topics",
        headers=headers,
        json={"subject_id": subj["id"], "title": "Gauss Law", "chapter_name": "Electrostatics"},
    )

    with _RecordingSmtpServer() as smtp_box:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(smtp_box.port))
        monkeypatch.setenv("SMTP_USERNAME", "")
        monkeypatch.setenv("SMTP_PASSWORD", "")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "reports@eyelock.test")
        monkeypatch.setenv("SMTP_FROM_NAME", "EyeLock StudyGuard")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        get_settings.cache_clear()

        # Verify sensitive exam report is NOT sent while parent_email is unverified
        unverified_ex = client.post(
            "/api/v1/planner/exam-attempts/start",
            headers=headers,
            json={"subject_id": subj["id"], "title": "Pre-Verify Check", "chapter_name": "Basics", "num_questions": 2},
        ).json()
        unverified_sub = client.post(
            f"/api/v1/planner/exam-attempts/{unverified_ex['id']}/submit",
            headers=headers,
            json={"answers": [{"question_id": unverified_ex["questions"][0]["id"], "selected_index": 0}], "time_taken_seconds": 15},
        )
        assert unverified_sub.status_code == 200
        assert unverified_sub.json()["parent_email_notification"]["delivery_status"] == "pending_verification"
        assert "pending verification" in unverified_sub.json()["parent_email_notification"]["message"].lower()
        assert len(smtp_box.received) == 0

        # Trigger verification email -> arrives in parent inbox with OTP + secure one-time link
        send_ver = client.post("/api/v1/student/parent-email/send-verification", headers=headers)
        assert send_ver.status_code == 200
        assert send_ver.json()["sent"] is True
        assert send_ver.json()["masked_recipient"] == "ve***@example.com"
        assert len(smtp_box.received) == 1
        ver_msg = smtp_box.received[0]["message"]
        assert ver_msg["Subject"] == "EyeLock StudyGuard \u2013 Verify Parent Email Address"
        ver_text = ver_msg.get_body(preferencelist=("plain",)).get_content()
        otp_match = re.search(r"Verification Code \(OTP\):\s*(\d{6})", ver_text)
        assert otp_match is not None
        otp_code = otp_match.group(1)
        verification_log = db_session.scalar(
            select(EmailDeliveryLog)
            .where(
                EmailDeliveryLog.student_id == sid,
                EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
            )
            .order_by(EmailDeliveryLog.created_at.desc())
        )
        assert verification_log is not None
        assert otp_code not in verification_log.body_html
        assert otp_code not in verification_log.body_text
        profile = db_session.scalar(
            select(StudentProfile).where(StudentProfile.user_id == sid)
        )
        assert profile is not None
        assert profile.parent_email_otp_hash != otp_code
        assert profile.parent_email_otp_attempts == 0
        assert profile.parent_email_otp_expires_at is not None
        expires_at = profile.parent_email_otp_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        assert datetime.now(timezone.utc) < expires_at <= (
            datetime.now(timezone.utc) + timedelta(minutes=5)
        )
        too_soon = client.post(
            "/api/v1/student/parent-email/send-verification",
            headers=headers,
        )
        assert too_soon.status_code == 429
        assert len(smtp_box.received) == 1

        # Wrong OTP rejected cleanly
        bad_otp = client.post(
            "/api/v1/student/parent-email/verify",
            headers=headers,
            json={"code": "000000"},
        )
        assert bad_otp.status_code == 400

        # Valid OTP verifies parent_email cleanly
        ok_otp = client.post(
            "/api/v1/student/parent-email/verify",
            headers=headers,
            json={"code": otp_code},
        )
        assert ok_otp.status_code == 200
        assert ok_otp.json()["parent_email_verified"] is True
        assert ok_otp.json()["parent_email_status"] == "verified"

        # Resending previously gated exam after verification now succeeds
        post_ver_resend = client.post(
            f"/api/v1/planner/exam-attempts/{unverified_ex['id']}/resend-email",
            headers=headers,
        )
        assert post_ver_resend.status_code == 200
        assert post_ver_resend.json()["status"] == "sent"
        assert len(smtp_box.received) == 2
        smtp_box.received.clear()

        # Start exam -> pause exam -> must NOT send any email yet
        start_res = client.post(
            "/api/v1/planner/exam-attempts/start",
            headers=headers,
            json={
                "subject_id": subj["id"],
                "title": "Electrostatics Unit Exam",
                "chapter_name": "Chapter 1 - Gauss Law",
                "num_questions": 4,
            },
        )
        assert start_res.status_code == 201
        attempt = start_res.json()
        assert attempt["status"] == "in_progress"
        assert len(smtp_box.received) == 0

        pause_res = client.post(f"/api/v1/planner/exam-attempts/{attempt['id']}/pause", headers=headers)
        assert pause_res.status_code == 200
        assert pause_res.json()["status"] == "paused"
        assert len(smtp_box.received) == 0

        # Submit with 2 answered + 2 unanswered questions
        answers = [
            {"question_id": attempt["questions"][0]["id"], "selected_index": 0},
            {"question_id": attempt["questions"][1]["id"], "selected_index": 1},
            {"question_id": attempt["questions"][2]["id"], "selected_index": None},
        ]
        submit_res = client.post(
            f"/api/v1/planner/exam-attempts/{attempt['id']}/submit",
            headers=headers,
            json={"answers": answers, "time_taken_seconds": 95},
        )
        assert submit_res.status_code == 200
        res_data = submit_res.json()
        assert res_data["total_questions"] == 4
        assert res_data["unanswered_questions"] == 2
        assert (
            res_data["correct_answers"] + res_data["incorrect_answers"] + res_data["unanswered_questions"]
            == 4
        )
        assert res_data["time_taken_seconds"] == 95

        notif = res_data["parent_email_notification"]
        assert notif["status"] == "sent"
        assert notif["masked_recipient"] == "ve***@example.com"
        assert notif["message"] == "Parent email sent successfully."
        assert notif["can_resend"] is False

        # Verify actual wire-level inbox receipt in _RecordingSmtpServer
        assert len(smtp_box.received) == 1
        delivered = smtp_box.received[0]
        assert delivered["rcpt_to"] == ["<veda.parent@example.com>"] or "veda.parent@example.com" in delivered["rcpt_to"][0]
        msg = delivered["message"]
        assert msg["Subject"] == "EyeLock StudyGuard \u2013 Exam Completion Report"
        assert "EyeLock StudyGuard" in msg["From"]

        text_part = msg.get_body(preferencelist=("plain",))
        html_part = msg.get_body(preferencelist=("html",))
        assert text_part is not None and html_part is not None
        plain_text = text_part.get_content()

        db_attempt = db_session.get(ExamAttempt, UUID(attempt["id"]))
        assert db_attempt is not None
        for expected_fragment in (
            "Veda Krishnan",
            "Electrostatics Unit Exam",
            "Physics — Chapter 1 - Gauss Law",
            "Total Questions: 4",
            f"Correct Answers: {db_attempt.correct_answers}",
            f"Incorrect Answers: {db_attempt.incorrect_answers}",
            "Unanswered Questions: 2",
            f"Marks Obtained: {db_attempt.marks_obtained:.1f}",
            f"Percentage: {db_attempt.percentage:.1f}%",
            "Time Taken: 1m 35s",
            "Performance Summary:",
            "Recommended Revision Topics:",
        ):
            assert expected_fragment in plain_text

        attachments = list(msg.iter_attachments())
        assert any(a.get_filename() == "EyeLock_Study_Report.pdf" for a in attachments)

        # Duplicate submission rejected and produces ZERO extra emails
        dup_res = client.post(
            f"/api/v1/planner/exam-attempts/{attempt['id']}/submit",
            headers=headers,
            json={"answers": answers, "time_taken_seconds": 95},
        )
        assert dup_res.status_code == 409
        assert len(smtp_box.received) == 1

    get_settings.cache_clear()


def test_parent_profile_otp_attempt_expiry_cooldown_and_redacted_log(
    client, db_session, monkeypatch
):
    token, student_id = _register_student(
        client, "otp.profile.student@example.com", "OTP Profile Student"
    )
    headers = {"Authorization": f"Bearer {token}"}
    client.patch(
        "/api/v1/student/profile",
        headers=headers,
        json={"parent_email": "otp.profile.parent@example.com"},
    )
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_USERNAME", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "reports@eyelock.test")
    monkeypatch.setenv("SMTP_USE_TLS", "false")
    monkeypatch.setattr(email_service.secrets, "randbelow", lambda _limit: 12345)
    get_settings.cache_clear()

    def request_code():
        return client.post(
            "/api/v1/student/parent-email/send-verification",
            headers=headers,
        )

    def delivered_code(message):
        body = message.get_body(preferencelist=("plain",)).get_content()
        match = re.search(r"Verification Code \(OTP\):\s*(\d{6})", body)
        assert match is not None
        return match.group(1), body

    with _RecordingSmtpServer() as smtp_box:
        monkeypatch.setenv("SMTP_PORT", str(smtp_box.port))
        get_settings.cache_clear()
        first_response = request_code()
        assert first_response.status_code == 200
        assert first_response.json()["sent"] is True
        first_code, first_body = delivered_code(smtp_box.received[0]["message"])
        assert first_code == "112345"
        assert request_code().status_code == 429

        for _ in range(4):
            wrong = client.post(
                "/api/v1/student/parent-email/verify",
                headers=headers,
                json={"code": "999999"},
            )
            assert wrong.status_code == 400
        locked = client.post(
            "/api/v1/student/parent-email/verify",
            headers=headers,
            json={"code": "999999"},
        )
        assert locked.status_code == 429
        profile = db_session.scalar(
            select(StudentProfile).where(StudentProfile.user_id == student_id)
        )
        assert profile is not None
        assert profile.parent_email_otp_attempts == 5
        assert profile.parent_email_otp_hash is None

        profile.parent_email_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
        db_session.commit()
        assert request_code().json()["sent"] is True
        second_code, _ = delivered_code(smtp_box.received[1]["message"])
        profile.parent_email_otp_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db_session.commit()
        expired = client.post(
            "/api/v1/student/parent-email/verify",
            headers=headers,
            json={"code": second_code},
        )
        assert expired.status_code == 400

        profile.parent_email_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
        db_session.commit()
        assert request_code().json()["sent"] is True
        third_code, _ = delivered_code(smtp_box.received[2]["message"])
        verified = client.post(
            "/api/v1/student/parent-email/verify",
            headers=headers,
            json={"code": third_code},
        )
        assert verified.status_code == 200
        assert verified.json()["parent_email_verified"] is True

    logs = list(
        db_session.scalars(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.student_id == student_id,
                EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
            )
        ).all()
    )
    assert len(logs) == 3
    for log in logs:
        assert "112345" not in log.body_html
        assert "112345" not in log.body_text
        assert "verify-link?token=" not in log.body_html
        assert "verify-link?token=" not in log.body_text
    assert "112345" in first_body


def test_missing_and_invalid_parent_email_and_abandoned_exam(client, db_session):
    tok, sid = _register_student(client, "no_parent@example.com", "No Parent Student")
    headers = {"Authorization": f"Bearer {tok}"}

    # Invalid email rejected at profile validation
    bad = client.patch("/api/v1/student/profile", headers=headers, json={"parent_email": "invalid@@email"})
    assert bad.status_code == 422

    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Chemistry"}).json()

    # Abandoning an exam must not send emails
    ex1 = client.post(
        "/api/v1/planner/exam-attempts/start",
        headers=headers,
        json={"subject_id": subj["id"], "title": "Organic Mock", "chapter_name": "Alkanes", "num_questions": 3},
    ).json()
    abandoned = client.post(f"/api/v1/planner/exam-attempts/{ex1['id']}/abandon", headers=headers)
    assert abandoned.status_code == 200
    assert abandoned.json()["status"] == "abandoned"
    assert (
        len(db_session.scalars(select(EmailDeliveryLog).where(EmailDeliveryLog.student_id == sid)).all()) == 0
    )

    # Completing an exam with missing parent_email still saves PostgreSQL result & shows prompt
    ex2 = client.post(
        "/api/v1/planner/exam-attempts/start",
        headers=headers,
        json={"subject_id": subj["id"], "title": "Bonding Test", "chapter_name": "Ionic Bonds", "num_questions": 3},
    ).json()
    sub2 = client.post(
        f"/api/v1/planner/exam-attempts/{ex2['id']}/submit",
        headers=headers,
        json={"answers": [{"question_id": ex2["questions"][0]["id"], "selected_index": 0}], "time_taken_seconds": 30},
    )
    assert sub2.status_code == 200
    body = sub2.json()
    assert body["unanswered_questions"] == 2
    assert (
        body["parent_email_notification"]["message"]
        == "Please add a parent email in your Student Profile to receive exam reports."
    )
    assert body["parent_email_notification"]["recipient_configured"] is False
    assert body["parent_email_notification"]["status"] == "skipped"
    assert db_session.get(ExamAttempt, UUID(ex2["id"])).status == "completed"


def test_smtp_missing_unavailable_retry_isolation_and_multi_student(client, db_session, monkeypatch):
    tok_a, sid_a = _register_student(client, "stud_a@example.com", "Student A")
    tok_b, sid_b = _register_student(client, "stud_b@example.com", "Student B")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    client.patch("/api/v1/student/profile", headers=h_a, json={"parent_email": "parent_a@example.com"})
    client.patch("/api/v1/student/profile", headers=h_b, json={"parent_email": "parent_b@example.com"})

    prof_a = db_session.scalar(select(StudentProfile).where(StudentProfile.user_id == sid_a))
    prof_b = db_session.scalar(select(StudentProfile).where(StudentProfile.user_id == sid_b))
    prof_a.parent_email_verified = True
    prof_b.parent_email_verified = True
    db_session.commit()

    subj_a = client.post("/api/v1/student/subjects", headers=h_a, json={"name": "Math A"}).json()
    subj_b = client.post("/api/v1/student/subjects", headers=h_b, json={"name": "Biology B"}).json()

    # Case 4: SMTP missing credentials (external host missing username/password)
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_USERNAME", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@eyelock.test")
    get_settings.cache_clear()

    email_status = client.get("/api/v1/student/email-status", headers=h_a).json()
    assert email_status["smtp"]["configured"] is False
    assert "SMTP_USERNAME" in email_status["smtp"]["missing_fields"]
    assert "SMTP_PASSWORD" in email_status["smtp"]["missing_fields"]
    assert "password" not in str(email_status).lower() or "smtp" in str(email_status).lower()
    assert "SMTP_PASSWORD" not in str(email_status["smtp"].get("password", ""))

    # Mock test with missing SMTP saves MockTestResult cleanly & logs skipped_unconfigured
    mock_res = client.post(
        "/api/v1/planner/mock-tests",
        headers=h_a,
        json={
            "subject_id": subj_a["id"],
            "title": "Math Mock 1",
            "chapter_name": "Calculus",
            "score": 40,
            "max_score": 50,
            "total_questions": 25,
            "correct_answers": 20,
            "incorrect_answers": 3,
            "unanswered_questions": 2,
            "time_taken_seconds": 1200,
        },
    )
    assert mock_res.status_code == 201
    mdata = mock_res.json()
    assert db_session.get(MockTestResult, UUID(mdata["mock_test"]["id"])) is not None
    assert mdata["parent_email_notification"]["status"] == "skipped"
    assert mdata["parent_email_notification"]["masked_recipient"] == "pa***@example.com"

    # Case 5 + 7: SMTP unreachable -> exam result preserved, failure message shown, then resend succeeds
    ex_a = client.post(
        "/api/v1/planner/exam-attempts/start",
        headers=h_a,
        json={"subject_id": subj_a["id"], "title": "Calculus Timed Exam", "chapter_name": "Integrals", "num_questions": 2},
    ).json()

    with _RecordingSmtpServer() as smtp_box:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(smtp_box.port))
        monkeypatch.setenv("SMTP_FROM_EMAIL", "reports@eyelock.test")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        get_settings.cache_clear()

        with patch("app.services.email_service.smtplib.SMTP", side_effect=OSError("Connection refused")):
            sub_a = client.post(
                f"/api/v1/planner/exam-attempts/{ex_a['id']}/submit",
                headers=h_a,
                json={"answers": [{"question_id": ex_a["questions"][0]["id"], "selected_index": 0}], "time_taken_seconds": 45},
            )
        assert sub_a.status_code == 200
        sub_json = sub_a.json()
        assert sub_json["parent_email_notification"]["status"] == "failed"
        assert (
            sub_json["parent_email_notification"]["message"]
            == "Your exam result was saved, but the parent email could not be delivered."
        )
        assert sub_json["parent_email_notification"]["can_resend"] is True
        assert len(smtp_box.received) == 0

        # Student B cannot access or resend Student A's exam report
        assert client.get(f"/api/v1/planner/exam-attempts/{ex_a['id']}", headers=h_b).status_code == 404
        assert client.post(f"/api/v1/planner/exam-attempts/{ex_a['id']}/resend-email", headers=h_b).status_code == 404

        # Resend now succeeds with live SMTP and does NOT duplicate exam result
        resend_a = client.post(
            f"/api/v1/planner/exam-attempts/{ex_a['id']}/resend-email",
            headers=h_a,
        )
        assert resend_a.status_code == 200
        assert resend_a.json()["status"] == "sent"
        assert resend_a.json()["masked_recipient"] == "pa***@example.com"
        assert len(smtp_box.received) == 1
        assert "parent_a@example.com" in smtp_box.received[0]["rcpt_to"][0]

        # Calling resend again when already SENT does NOT send duplicate email
        resend_again = client.post(
            f"/api/v1/planner/exam-attempts/{ex_a['id']}/resend-email",
            headers=h_a,
        )
        assert resend_again.status_code == 200
        assert resend_again.json()["status"] == "sent"
        assert len(smtp_box.received) == 1

        # Case 8: Student B submits exam -> goes ONLY to parent_b@example.com
        ex_b = client.post(
            "/api/v1/planner/exam-attempts/start",
            headers=h_b,
            json={"subject_id": subj_b["id"], "title": "Genetics Exam", "chapter_name": "DNA", "num_questions": 2},
        ).json()
        sub_b = client.post(
            f"/api/v1/planner/exam-attempts/{ex_b['id']}/submit",
            headers=h_b,
            json={"answers": [{"question_id": ex_b["questions"][0]["id"], "selected_index": 0}], "time_taken_seconds": 35},
        )
        assert sub_b.status_code == 200
        assert sub_b.json()["parent_email_notification"]["status"] == "sent"
        assert len(smtp_box.received) == 2
        assert "parent_b@example.com" in smtp_box.received[1]["rcpt_to"][0]

    # Verify Student A and Student B each have isolated exam logs in DB
    logs_a = list(
        db_session.scalars(select(EmailDeliveryLog).where(EmailDeliveryLog.student_id == sid_a)).all()
    )
    logs_b = list(
        db_session.scalars(select(EmailDeliveryLog).where(EmailDeliveryLog.student_id == sid_b)).all()
    )
    assert all(l.recipient_email == "parent_a@example.com" for l in logs_a)
    assert all(l.recipient_email == "parent_b@example.com" for l in logs_b)
    assert any(l.report_type == EmailReportType.EXAM_COMPLETION and l.exam_submission_id == ex_a["id"] for l in logs_a)

    # Corrupt DB parent_email edge case -> catches validation cleanly without losing exam result
    prof_b = db_session.scalar(select(StudentProfile).where(StudentProfile.user_id == sid_b))
    prof_b.parent_email = "corrupt-email"
    db_session.commit()
    ex_b2 = client.post(
        "/api/v1/planner/exam-attempts/start",
        headers=h_b,
        json={"subject_id": subj_b["id"], "title": "Cell Bio", "chapter_name": "Mitosis", "num_questions": 2},
    ).json()
    sub_b2 = client.post(
        f"/api/v1/planner/exam-attempts/{ex_b2['id']}/submit",
        headers=h_b,
        json={"answers": [], "time_taken_seconds": 12},
    )
    assert sub_b2.status_code == 200
    assert sub_b2.json()["unanswered_questions"] == 2
    assert sub_b2.json()["parent_email_notification"]["status"] == "failed"
    assert db_session.get(ExamAttempt, UUID(ex_b2["id"])).status == "completed"

    # Changing parent_email resets verified status; test one-time verification link token directly
    changed_a = client.patch(
        "/api/v1/student/profile",
        headers=h_a,
        json={"parent_email": "new_parent_a@example.com"},
    )
    assert changed_a.status_code == 200
    assert changed_a.json()["parent_email_verified"] is False
    assert changed_a.json()["parent_email_status"] == "pending_verification"

    with _RecordingSmtpServer() as link_box:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(link_box.port))
        monkeypatch.setenv("SMTP_FROM_EMAIL", "reports@eyelock.test")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        monkeypatch.setenv("PUBLIC_BACKEND_URL", "http://10.142.221.32:8000")
        get_settings.cache_clear()

        ver_res = client.post(
            "/api/v1/student/parent-email/send-verification",
            headers={**h_a, "Host": "127.0.0.1:8000"},
        )
        assert ver_res.status_code == 200 and ver_res.json()["sent"] is True
        body_txt = link_box.received[0]["message"].get_body(preferencelist=("plain",)).get_content()
        body_html = link_box.received[0]["message"].get_body(preferencelist=("html",)).get_content()
        assert "http://10.142.221.32:8000/api/v1/student/parent-email/verify-link?token=" in body_txt
        assert "http://10.142.221.32:8000/api/v1/student/parent-email/verify-link?token=" in body_html
        assert "127.0.0.1" not in body_txt and "localhost" not in body_txt.lower()
        assert "127.0.0.1" not in body_html and "localhost" not in body_html.lower()

        m_tok = re.search(
            r"http://10\.142\.221\.32:8000/api/v1/student/parent-email/verify-link\?token=([A-Za-z0-9_-]+)",
            body_txt,
        )
        assert m_tok is not None
        link_token = m_tok.group(1)

        click1 = client.get(f"/api/v1/student/parent-email/verify-link?token={link_token}")
        assert click1.status_code == 200
        assert "Parent Email Verified" in click1.text

        # Token is single-use: second click rejected
        click2 = client.get(f"/api/v1/student/parent-email/verify-link?token={link_token}")
        assert click2.status_code == 400

        prof_after = client.get("/api/v1/student/profile", headers=h_a).json()
        assert prof_after["parent_email_verified"] is True
        assert prof_after["parent_email_status"] == "verified"

    get_settings.cache_clear()


def test_verification_link_blocks_loopback_hosts(monkeypatch):
    monkeypatch.setenv("PUBLIC_BACKEND_URL", "")
    get_settings.cache_clear()
    settings = get_settings()

    assert settings.resolve_public_backend_url("http://10.142.221.32:8000/") == "http://10.142.221.32:8000"

    for loopback in ("http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"):
        try:
            settings.resolve_public_backend_url(loopback)
            raise AssertionError(f"Expected ValueError for loopback URL {loopback}")
        except ValueError as exc:
            assert "localhost" in str(exc).lower() or "127.0.0.1" in str(exc)

    monkeypatch.setenv("PUBLIC_BACKEND_URL", "http://127.0.0.1:8000")
    get_settings.cache_clear()
    try:
        get_settings().resolve_public_backend_url("http://10.142.221.32:8000")
        raise AssertionError("Expected ValueError when PUBLIC_BACKEND_URL itself is 127.0.0.1")
    except ValueError as exc:
        assert "127.0.0.1" in str(exc)

    get_settings.cache_clear()


def test_parent_verification_uses_saved_profile_email_not_unrelated_delivery(
    client, db_session
):
    token, student_id = _register_student(
        client, "recipient-check.student@example.com", "Recipient Check"
    )
    headers = {"Authorization": f"Bearer {token}"}
    saved_parent_email = "saved.parent@example.com"

    profile_update = client.patch(
        "/api/v1/student/profile",
        headers=headers,
        json={"parent_email": saved_parent_email},
    )
    assert profile_update.status_code == 200

    db_session.add(
        EmailDeliveryLog(
            student_id=student_id,
            recipient_email="verified_parent@example.com",
            report_type=EmailReportType.QUIZ_RESULT,
            subject_line="Unrelated delivery",
            body_html="",
            body_text="",
            status=EmailDeliveryStatus.FAILED,
            last_error="Unrelated delivery failure",
        )
    )
    db_session.add(
        EmailDeliveryLog(
            student_id=student_id,
            recipient_email="verified_parent@example.com",
            report_type=EmailReportType.PARENT_VERIFICATION,
            subject_line="Old parent verification",
            body_html="",
            body_text="",
            status=EmailDeliveryStatus.FAILED,
            last_error="Failure for an old recipient",
        )
    )
    db_session.commit()

    profile_before_send = client.get(
        "/api/v1/student/profile", headers=headers
    ).json()
    assert profile_before_send["parent_email"] == saved_parent_email
    assert profile_before_send["parent_email_status"] == "pending_verification"
    assert profile_before_send["last_email_error"] is None
    email_status_before_send = client.get(
        "/api/v1/student/email-status", headers=headers
    )
    assert email_status_before_send.status_code == 200
    assert email_status_before_send.json()["parent_email_status"] == "pending_verification"

    settings = Settings(
        _env_file=None,
        PUBLIC_BACKEND_URL="https://api.eyelock.test",
        SMTP_HOST="smtp.gmail.com",
        SMTP_USERNAME="sender@gmail.com",
        SMTP_PASSWORD="test_app_password_1234",
        SMTP_FROM_EMAIL="sender@gmail.com",
        SMTP_PORT=587,
        SMTP_USE_TLS=True,
    )
    with (
        patch("app.api.v1.student.get_settings", return_value=settings),
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.smtplib.SMTP") as smtp,
    ):
        send_response = client.post(
            "/api/v1/student/parent-email/send-verification",
            headers=headers,
        )

    assert send_response.status_code == 200
    assert send_response.json()["sent"] is True
    sent_message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
    assert sent_message["To"] == saved_parent_email

    verification_log = db_session.scalar(
        select(EmailDeliveryLog)
        .where(
            EmailDeliveryLog.student_id == student_id,
            EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
        )
        .order_by(EmailDeliveryLog.created_at.desc())
    )
    assert verification_log is not None
    assert verification_log.recipient_email == saved_parent_email

    profile_after_send = client.get(
        "/api/v1/student/profile", headers=headers
    ).json()
    assert profile_after_send["last_email_status"] == "sent"
    assert profile_after_send["last_email_error"] is None
