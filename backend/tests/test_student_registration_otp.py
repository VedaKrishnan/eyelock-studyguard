from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
import re
import socketserver
import threading

from sqlalchemy import select

from app.core.config import get_settings
from app.models.notification import EmailDeliveryLog, EmailReportType
from app.models.user import User
from app.services.email_service import STUDENT_OTP_MAX_ATTEMPTS


class _CaptureSmtpServer:
    """Local TCP SMTP capture server for verifying registration OTP emails."""

    def __init__(self) -> None:
        self.received: list[dict] = []
        outer = self

        class _Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                self.wfile.write(b"220 localhost SimpleSMTP\r\n")
                self.wfile.flush()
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
                        self.wfile.write(b"250 OK\r\n")
                    elif upper.startswith("RCPT TO:"):
                        rcpt_to.append(line.split(":", 1)[1].strip())
                        self.wfile.write(b"250 OK\r\n")
                    elif upper == "DATA":
                        self.wfile.write(b"354 End data\r\n")
                        self.wfile.flush()
                        data_lines: list[bytes] = []
                        while True:
                            chunk = self.rfile.readline()
                            if not chunk or chunk in (b".\r\n", b".\n"):
                                break
                            if chunk.startswith(b".."):
                                chunk = chunk[1:]
                            data_lines.append(chunk)
                        parsed = BytesParser(policy=policy.default).parsebytes(b"".join(data_lines))
                        outer.received.append({"rcpt_to": rcpt_to, "message": parsed})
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

    def __enter__(self) -> "_CaptureSmtpServer":
        self._thread.start()
        return self

    def __exit__(self, *_args) -> None:
        self._srv.shutdown()
        self._srv.server_close()
        self._thread.join(timeout=2)


def test_student_registration_otp_lifecycle_and_legacy_login(client, db_session, monkeypatch, caplog):
    # Legacy student registered directly via /student/register still logs in normally
    legacy = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": "legacy.student@example.com",
            "password": "Password123!",
            "full_name": "Legacy Student",
        },
    )
    assert legacy.status_code == 201
    legacy_login = client.post(
        "/api/v1/auth/student/login",
        json={"email": "legacy.student@example.com", "password": "Password123!"},
    )
    assert legacy_login.status_code == 200
    assert legacy_login.json()["access_token"]

    with _CaptureSmtpServer() as smtp_box:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(smtp_box.port))
        monkeypatch.setenv("SMTP_USERNAME", "")
        monkeypatch.setenv("SMTP_PASSWORD", "")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "verify@eyelock.test")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        get_settings.cache_clear()

        with caplog.at_level("DEBUG"):
            req = client.post(
                "/api/v1/auth/student/register/request-otp",
                json={
                    "email": "new.student@example.com",
                    "password": "StrongPass123!",
                    "full_name": "New Student",
                    "education_level": "Grade 12",
                    "curriculum": "CBSE",
                    "course": "Science",
                },
            )
        assert req.status_code == 200
        req_json = req.json()
        assert req_json["pending_verification"] is True
        assert req_json["expires_in_seconds"] == 300
        assert req_json["cooldown_seconds"] == 60
        assert len(smtp_box.received) == 1

        msg = smtp_box.received[0]["message"]
        body_txt = msg.get_body(preferencelist=("plain",)).get_content()
        m_otp = re.search(r"Verification Code \(OTP\):\s*(\d{6})", body_txt)
        assert m_otp is not None
        otp1 = m_otp.group(1)
        assert "5 minutes" in body_txt
        assert otp1 not in caplog.text

        pending_user = db_session.scalar(select(User).where(User.email == "new.student@example.com"))
        assert pending_user is not None
        assert pending_user.is_active is False
        assert pending_user.email_verified is False
        assert pending_user.email_otp_hash is not None
        assert otp1 not in pending_user.email_otp_hash

        # Unverified account cannot log in yet
        blocked_login = client.post(
            "/api/v1/auth/student/login",
            json={"email": "new.student@example.com", "password": "StrongPass123!"},
        )
        assert blocked_login.status_code == 403
        assert "otp" in blocked_login.json()["detail"].lower()

        # Cooldown blocks immediate resend
        early_resend = client.post(
            "/api/v1/auth/student/register/resend-otp",
            json={"email": "new.student@example.com"},
        )
        assert early_resend.status_code == 429

        # Wrong OTP attempts decrement and lock after max attempts
        wrong_code = "000000" if otp1 != "000000" else "999999"
        for i in range(STUDENT_OTP_MAX_ATTEMPTS - 1):
            bad_try = client.post(
                "/api/v1/auth/student/register/verify-otp",
                json={"email": "new.student@example.com", "code": wrong_code},
            )
            assert bad_try.status_code == 400
            assert f"{STUDENT_OTP_MAX_ATTEMPTS - 1 - i} attempt" in bad_try.json()["detail"]

        locked_try = client.post(
            "/api/v1/auth/student/register/verify-otp",
            json={"email": "new.student@example.com", "code": wrong_code},
        )
        assert locked_try.status_code == 429

        # After cooldown elapses, resend issues a new OTP and invalidates the old one
        pending_user.email_otp_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=65)
        db_session.commit()

        resend_ok = client.post(
            "/api/v1/auth/student/register/resend-otp",
            json={"email": "new.student@example.com"},
        )
        assert resend_ok.status_code == 200
        assert len(smtp_box.received) == 2

        body_txt2 = smtp_box.received[1]["message"].get_body(preferencelist=("plain",)).get_content()
        m_otp2 = re.search(r"Verification Code \(OTP\):\s*(\d{6})", body_txt2)
        assert m_otp2 is not None
        otp2 = m_otp2.group(1)
        assert otp2 not in caplog.text

        # Old OTP rejected if different from otp2
        if otp1 != otp2:
            old_reject = client.post(
                "/api/v1/auth/student/register/verify-otp",
                json={"email": "new.student@example.com", "code": otp1},
            )
            assert old_reject.status_code == 400

        # Valid OTP activates account and issues JWT
        verified = client.post(
            "/api/v1/auth/student/register/verify-otp",
            json={"email": "new.student@example.com", "code": otp2},
        )
        assert verified.status_code == 200
        ver_json = verified.json()
        assert ver_json["access_token"]
        assert ver_json["user"]["email"] == "new.student@example.com"

        db_session.expire_all()
        activated = db_session.scalar(select(User).where(User.email == "new.student@example.com"))
        assert activated.is_active is True
        assert activated.email_verified is True
        assert activated.email_otp_hash is None

        # Cannot reuse OTP after activation
        reuse = client.post(
            "/api/v1/auth/student/register/verify-otp",
            json={"email": "new.student@example.com", "code": otp2},
        )
        assert reuse.status_code == 409

        # Now normal login succeeds
        ok_login = client.post(
            "/api/v1/auth/student/login",
            json={"email": "new.student@example.com", "password": "StrongPass123!"},
        )
        assert ok_login.status_code == 200

        # Expired OTP test (>5 minutes)
        req_exp = client.post(
            "/api/v1/auth/student/register/request-otp",
            json={
                "email": "expired.student@example.com",
                "password": "StrongPass123!",
                "full_name": "Expired Student",
            },
        )
        assert req_exp.status_code == 200
        body_exp = smtp_box.received[2]["message"].get_body(preferencelist=("plain",)).get_content()
        otp_exp = re.search(r"Verification Code \(OTP\):\s*(\d{6})", body_exp).group(1)

        exp_user = db_session.scalar(select(User).where(User.email == "expired.student@example.com"))
        exp_user.email_otp_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db_session.commit()

        expired_res = client.post(
            "/api/v1/auth/student/register/verify-otp",
            json={"email": "expired.student@example.com", "code": otp_exp},
        )
        assert expired_res.status_code == 400
        assert "expired" in expired_res.json()["detail"].lower()

        logs = db_session.scalars(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.report_type == EmailReportType.STUDENT_VERIFICATION
            )
        ).all()
        assert len(logs) == 3

    get_settings.cache_clear()
