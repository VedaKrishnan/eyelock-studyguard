from datetime import date, datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
import re
import socketserver
import threading
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.models.notification import NotificationLog
from app.models.session import AttentionSample, DistractionEvent, SessionStatus, StudySession
from app.models.user import DeviceToken, User
from app.services.email_service import STUDENT_OTP_MAX_ATTEMPTS
from app.services.fcm_service import compute_smart_study_reminders


class _ResetSmtpServer:
    def __init__(self) -> None:
        self.received: list[dict] = []
        outer = self

        class _Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                self.wfile.write(b"220 localhost SimpleSMTP\r\n")
                self.wfile.flush()
                while True:
                    line_b = self.rfile.readline()
                    if not line_b:
                        break
                    line = line_b.decode("utf-8", errors="replace").rstrip("\r\n")
                    upper = line.upper()
                    if upper.startswith(("EHLO", "HELO")):
                        self.wfile.write(b"250-localhost\r\n250 OK\r\n")
                    elif upper.startswith(("MAIL FROM:", "RCPT TO:")):
                        self.wfile.write(b"250 OK\r\n")
                    elif upper == "DATA":
                        self.wfile.write(b"354 End data\r\n")
                        self.wfile.flush()
                        data_lines: list[bytes] = []
                        while True:
                            chunk = self.rfile.readline()
                            if not chunk or chunk in (b".\r\n", b".\n"):
                                break
                            data_lines.append(chunk[1:] if chunk.startswith(b"..") else chunk)
                        parsed = BytesParser(policy=policy.default).parsebytes(b"".join(data_lines))
                        outer.received.append({"message": parsed})
                        self.wfile.write(b"250 Queued\r\n")
                    elif upper == "QUIT":
                        self.wfile.write(b"221 Bye\r\n")
                        self.wfile.flush()
                        break
                    else:
                        self.wfile.write(b"250 OK\r\n")
                    self.wfile.flush()

        self._srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self) -> "_ResetSmtpServer":
        self._thread.start()
        return self

    def __exit__(self, *_args) -> None:
        self._srv.shutdown()
        self._srv.server_close()
        self._thread.join(timeout=2)


def test_forgot_password_change_password_logout_all_and_account_delete(client, db_session, monkeypatch, caplog):
    reg = client.post(
        "/api/v1/auth/student/register",
        json={"email": "sec.student@example.com", "password": "Password123!", "full_name": "Security User"},
    )
    assert reg.status_code == 201
    tok1 = reg.json()["access_token"]
    h1 = {"Authorization": f"Bearer {tok1}"}

    # Register an FCM device token to verify cleanup on security actions
    assert client.post("/api/v1/auth/device-token", headers=h1, json={"fcm_token": "tok_device_1234567890", "platform": "android"}).status_code == 200

    # Logout from all devices revokes tok1 & clears device tokens
    out_all = client.post("/api/v1/auth/logout-all", headers=h1)
    assert out_all.status_code == 200
    assert out_all.json()["removed_device_tokens"] == 1
    assert client.get("/api/v1/auth/me", headers=h1).status_code == 401
    assert db_session.scalars(select(DeviceToken)).all() == []

    # Re-login gives active token tok2
    tok2 = client.post(
        "/api/v1/auth/student/login",
        json={"email": "sec.student@example.com", "password": "Password123!"},
    ).json()["access_token"]
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Change password revokes tok2 and returns tok3
    bad_chg = client.post(
        "/api/v1/auth/change-password",
        headers=h2,
        json={"current_password": "WrongPassword!", "new_password": "NewPassword456!"},
    )
    assert bad_chg.status_code == 401
    ok_chg = client.post(
        "/api/v1/auth/change-password",
        headers=h2,
        json={"current_password": "Password123!", "new_password": "NewPassword456!"},
    )
    assert ok_chg.status_code == 200
    tok3 = ok_chg.json()["access_token"]
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 200

    # Forgot password OTP flow
    with _ResetSmtpServer() as smtp_box:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(smtp_box.port))
        monkeypatch.setenv("SMTP_USERNAME", "")
        monkeypatch.setenv("SMTP_PASSWORD", "")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "security@eyelock.test")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        get_settings.cache_clear()

        with caplog.at_level("DEBUG"):
            req = client.post(
                "/api/v1/auth/forgot-password/request-otp",
                json={"email": "sec.student@example.com"},
            )
        assert req.status_code == 200
        assert len(smtp_box.received) == 1
        txt = smtp_box.received[0]["message"].get_body(preferencelist=("plain",)).get_content()
        otp = re.search(r"Verification Code \(OTP\):\s*(\d{6})", txt).group(1)
        assert otp not in caplog.text

        # Cooldown enforced
        assert (
            client.post(
                "/api/v1/auth/forgot-password/request-otp",
                json={"email": "sec.student@example.com"},
            ).status_code
            == 429
        )

        # Wrong code decrements attempts
        wrong = "000000" if otp != "000000" else "999999"
        assert (
            client.post(
                "/api/v1/auth/forgot-password/reset",
                json={"email": "sec.student@example.com", "code": wrong, "new_password": "ResetPass789!"},
            ).status_code
            == 400
        )

        # Reset succeeds & revokes tok3
        res = client.post(
            "/api/v1/auth/forgot-password/reset",
            json={"email": "sec.student@example.com", "code": otp, "new_password": "ResetPass789!"},
        )
        assert res.status_code == 200
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 401

        # OTP cannot be reused
        assert (
            client.post(
                "/api/v1/auth/forgot-password/reset",
                json={"email": "sec.student@example.com", "code": otp, "new_password": "AnotherPass999!"},
            ).status_code
            == 400
        )

        # Attempt limit locks OTP
        u = db_session.scalar(select(User).where(User.email == "sec.student@example.com"))
        u.password_reset_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=120)
        db_session.commit()
        req2 = client.post("/api/v1/auth/forgot-password/request-otp", json={"email": "sec.student@example.com"})
        assert req2.status_code == 200
        txt2 = smtp_box.received[1]["message"].get_body(preferencelist=("plain",)).get_content()
        otp2 = re.search(r"Verification Code \(OTP\):\s*(\d{6})", txt2).group(1)
        wrong2 = "000000" if otp2 != "000000" else "999999"
        for _ in range(STUDENT_OTP_MAX_ATTEMPTS - 1):
            assert client.post(
                "/api/v1/auth/forgot-password/reset",
                json={"email": "sec.student@example.com", "code": wrong2, "new_password": "LockedPass999!"},
            ).status_code == 400
        assert client.post(
            "/api/v1/auth/forgot-password/reset",
            json={"email": "sec.student@example.com", "code": wrong2, "new_password": "LockedPass999!"},
        ).status_code == 429

    # Login with reset password and delete account with DELETE confirmation
    tok4 = client.post(
        "/api/v1/auth/student/login",
        json={"email": "sec.student@example.com", "password": "ResetPass789!"},
    ).json()["access_token"]
    h4 = {"Authorization": f"Bearer {tok4}"}
    assert (
        client.post(
            "/api/v1/auth/account/delete",
            headers=h4,
            json={"password": "ResetPass789!", "confirmation": "WRONG"},
        ).status_code
        == 422
    )
    del_res = client.post(
        "/api/v1/auth/account/delete",
        headers=h4,
        json={"password": "ResetPass789!", "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h4).status_code == 401
    get_settings.cache_clear()


def test_streaks_session_summary_privacy_and_smart_reminders(client, db_session):
    reg = client.post(
        "/api/v1/auth/student/register",
        json={"email": "study.metrics@example.com", "password": "Password123!", "full_name": "Metric Student"},
    ).json()
    tok = reg["access_token"]
    sid = UUID(reg["user"]["id"])
    headers = {"Authorization": f"Bearer {tok}"}

    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Mathematics"}).json()
    subj_id = UUID(subj["id"])
    topic = client.post(
        "/api/v1/student/topics",
        headers=headers,
        json={"subject_id": str(subj_id), "title": "Integration", "chapter_name": "Calculus"},
    ).json()
    topic_id = UUID(topic["id"])

    # Add 3 consecutive days of valid completed sessions + 1 invalid aborted & 1 short (<60s) session
    today = date.today()
    for offset in (2, 1, 0):
        day = today - timedelta(days=offset)
        dt = datetime(day.year, day.month, day.day, 10, 0, tzinfo=timezone.utc)
        db_session.add(
            StudySession(
                student_id=sid,
                subject_id=subj_id,
                topic_id=topic_id,
                chapter_name="Calculus",
                scheduled_date=day,
                planned_duration_minutes=30,
                actual_duration_seconds=900,
                status=SessionStatus.COMPLETED,
                average_attention_score=86.0,
                started_at=dt,
                ended_at=dt + timedelta(minutes=15),
            )
        )
    # Invalid / aborted / <60s sessions must NOT inflate streaks
    db_session.add(
        StudySession(
            student_id=sid,
            subject_id=subj_id,
            chapter_name="Calculus",
            scheduled_date=today - timedelta(days=3),
            planned_duration_minutes=30,
            actual_duration_seconds=900,
            status=SessionStatus.ABORTED,
        )
    )
    db_session.add(
        StudySession(
            student_id=sid,
            subject_id=subj_id,
            chapter_name="Calculus",
            scheduled_date=today - timedelta(days=3),
            planned_duration_minutes=30,
            actual_duration_seconds=25,
            status=SessionStatus.COMPLETED,
        )
    )
    db_session.commit()

    streaks = client.get("/api/v1/analytics/streaks", headers=headers)
    assert streaks.status_code == 200
    st_json = streaks.json()
    assert st_json["current_streak_days"] == 3
    assert st_json["longest_streak_days"] == 3
    assert st_json["total_valid_sessions"] == 3
    unlocked = {a["key"]: a["unlocked"] for a in st_json["achievements"]}
    assert unlocked["first_session"] is True
    assert unlocked["streak_3"] is True
    assert unlocked["streak_7"] is False
    assert unlocked["focus_master"] is True

    # Start a live session, record valid & non-valid samples + distraction event, end idempotently, inspect summary
    started = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subj["id"],
            "topic_id": topic["id"],
            "chapter_name": "Differential Equations",
            "scheduled_date": today.isoformat(),
            "planned_duration_minutes": 25,
        },
    ).json()
    sess_id = UUID(started["id"])
    db_session.add(
        AttentionSample(
            session_id=sess_id,
            attention_score=90.0,
            face_detected=True,
            eyes_detected=True,
            center_offset=0.05,
            state_label="focused",
        )
    )
    db_session.add(
        AttentionSample(
            session_id=sess_id,
            attention_score=0.0,
            face_detected=False,
            eyes_detected=False,
            center_offset=1.0,
            state_label="no_face",
        )
    )
    db_session.add(
        DistractionEvent(
            session_id=sess_id,
            reason="Looking Left",
            warning_level=1,
            beep_triggered=True,
            attention_score=32.0,
        )
    )
    db_session.commit()

    end1 = client.post(
        f"/api/v1/sessions/{sess_id}/end",
        headers=headers,
        json={"actual_duration_seconds": 600, "aborted": False},
    )
    assert end1.status_code == 200
    # Idempotent retry after offline reconnect does not fail or alter status
    end2 = client.post(
        f"/api/v1/sessions/{sess_id}/end",
        headers=headers,
        json={"actual_duration_seconds": 600, "aborted": False},
    )
    assert end2.status_code == 200
    assert end2.json()["status"] == "completed"

    summary = client.get(f"/api/v1/sessions/{sess_id}/summary", headers=headers)
    assert summary.status_code == 200
    sum_json = summary.json()
    assert sum_json["actual_duration_seconds"] == 600
    # Valid observation excludes no_face (0.0), so attention_percentage == 90.0
    assert sum_json["valid_observations_count"] == 1
    assert sum_json["total_observations_count"] == 2
    assert sum_json["attention_percentage"] == 90.0
    assert sum_json["distraction_events_count"] == 1
    assert sum_json["distraction_reason_counts"]["Looking Left"] == 1
    assert "Mathematics" in sum_json["topics_covered"]

    # Smart study reminders: upcoming exam, today pending task, missed past task, daily goal + quiet hours + dedup
    client.post(
        "/api/v1/planner/exams",
        headers=headers,
        json={"subject_id": subj["id"], "title": "Math Midterm", "exam_date": (today + timedelta(days=1)).isoformat()},
    )
    client.post(
        "/api/v1/student/tasks",
        headers=headers,
        json={"title": "Revise ODEs", "scheduled_date": today.isoformat(), "planned_duration_minutes": 30, "is_todo": True},
    )
    client.post(
        "/api/v1/student/tasks",
        headers=headers,
        json={"title": "Yesterday Missed Practice", "scheduled_date": (today - timedelta(days=1)).isoformat(), "planned_duration_minutes": 30, "is_todo": False},
    )

    rem = client.get("/api/v1/student/smart-reminders", headers=headers)
    assert rem.status_code == 200
    cats = {r["category"] for r in rem.json()["reminders"]}
    assert {"exam_reminder", "study_reminder", "goal_reminder", "missed_session"}.issubset(cats)

    # Quiet hours suppresses dispatch
    client.put(
        "/api/v1/auth/notification-preferences",
        headers=headers,
        json={"quiet_hours_enabled": True, "quiet_hours_start": 22, "quiet_hours_end": 7},
    )
    quiet_res = compute_smart_study_reminders(db_session, student_id=sid, dispatch=True, local_hour=23)
    assert quiet_res["quiet_hours_active"] is True
    assert quiet_res["dispatched_count"] == 0

    # Outside quiet hours with mocked FCM delivery -> dispatches once and deduplicates on 2nd run
    client.put(
        "/api/v1/auth/notification-preferences",
        headers=headers,
        json={"quiet_hours_enabled": False},
    )
    client.post("/api/v1/auth/device-token", headers=headers, json={"fcm_token": "fcm_smart_rem_123456", "platform": "android"})
    with (
        patch("app.services.fcm_service._ensure_firebase_app", return_value=True),
        patch("app.services.fcm_service.messaging.send", return_value="msg-ok") as mock_send,
    ):
        first_dispatch = compute_smart_study_reminders(db_session, student_id=sid, dispatch=True, local_hour=14)
        assert first_dispatch["dispatched_count"] == 4
        second_dispatch = compute_smart_study_reminders(db_session, student_id=sid, dispatch=True, local_hour=14)
        assert second_dispatch["dispatched_count"] == 0
        assert mock_send.call_count == 4

    # Privacy dashboard counts & secure purge
    priv = client.get("/api/v1/student/privacy-overview", headers=headers)
    assert priv.status_code == 200
    p_json = priv.json()
    assert p_json["raw_camera_video_stored"] is False
    assert p_json["attention_samples_count"] == 2

    purge = client.post(
        "/api/v1/student/privacy/purge-data",
        headers=headers,
        json={"delete_chat_history": False, "delete_attention_samples": True, "delete_learning_materials": False},
    )
    assert purge.status_code == 200
    assert purge.json()["deleted_attention_samples"] == 2
    assert client.get("/api/v1/student/privacy-overview", headers=headers).json()["attention_samples_count"] == 0
    assert db_session.scalars(select(NotificationLog).where(NotificationLog.user_id == sid)).all()
