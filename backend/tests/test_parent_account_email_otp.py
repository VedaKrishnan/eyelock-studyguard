import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import get_settings
from app.models.notification import EmailDeliveryLog, EmailReportType
from app.models.user import User
from app.services import email_service


def _register_parent(client, email="parent.otp@example.com"):
    response = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "OTP Parent",
        },
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def test_parent_account_email_otp_delivery_attempts_expiry_and_verification(
    client, db_session, monkeypatch
):
    token = _register_parent(client)
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setenv("SMTP_HOST", "smtp.mock.local")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "security@eyelock.test")
    monkeypatch.setattr(email_service.secrets, "randbelow", lambda _limit: 12345)
    get_settings.cache_clear()

    delivered = []

    def fake_send(log, _pdf_bytes=None, *, log_errors=True):
        delivered.append((log.recipient_email, log.body_text))
        return True, None

    monkeypatch.setattr(email_service, "_attempt_smtp_send", fake_send)

    def request_code():
        return client.post("/api/v1/parent/verify-email", headers=headers)

    def extract_code(index):
        recipient, body = delivered[index]
        assert recipient == "parent.otp@example.com"
        match = re.search(r"Verification Code \(OTP\):\s*(\d{6})", body)
        assert match is not None
        return match.group(1)

    first = request_code()
    assert first.status_code == 200
    assert first.json()["pending_verification"] is True
    assert first.json()["masked_email"] == "pa***@example.com"
    first_code = extract_code(0)
    parent = db_session.scalar(
        select(User).where(User.email == "parent.otp@example.com")
    )
    assert parent is not None
    assert parent.email_verified is False
    assert parent.email_otp_hash != first_code
    assert parent.email_otp_expires_at is not None
    assert parent.email_otp_attempts == 0

    for _ in range(4):
        wrong = client.post(
            "/api/v1/parent/verify-email/confirm",
            headers=headers,
            json={"code": "999999"},
        )
        assert wrong.status_code == 400
    locked = client.post(
        "/api/v1/parent/verify-email/confirm",
        headers=headers,
        json={"code": "999999"},
    )
    assert locked.status_code == 429
    db_session.refresh(parent)
    assert parent.email_verified is False
    assert parent.email_otp_attempts == 5
    assert parent.email_otp_hash is None

    assert request_code().status_code == 429
    parent.email_otp_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
    db_session.commit()
    second = request_code()
    assert second.status_code == 200
    second_code = extract_code(1)
    parent.email_otp_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    expired = client.post(
        "/api/v1/parent/verify-email/confirm",
        headers=headers,
        json={"code": second_code},
    )
    assert expired.status_code == 400
    assert "expired" in expired.json()["detail"].lower()

    parent.email_otp_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
    db_session.commit()
    third = request_code()
    assert third.status_code == 200
    verified = client.post(
        "/api/v1/parent/verify-email/confirm",
        headers=headers,
        json={"code": extract_code(2)},
    )
    assert verified.status_code == 200
    assert verified.json()["email_verified"] is True
    db_session.refresh(parent)
    assert parent.email_verified is True
    assert parent.email_otp_hash is None
    assert parent.email_otp_expires_at is None

    logs = list(
        db_session.scalars(
            select(EmailDeliveryLog).where(
                EmailDeliveryLog.parent_id == parent.id,
                EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
            )
        ).all()
    )
    assert len(logs) == 3
    for log in logs:
        assert "112345" not in log.body_html
        assert "112345" not in log.body_text
        assert log.status.value == "sent"


def test_parent_email_delivery_failure_is_returned_without_marking_verified(
    client, db_session, monkeypatch
):
    token = _register_parent(client, email="parent.delivery.failure@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setenv("SMTP_HOST", "smtp.mock.local")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "security@eyelock.test")
    get_settings.cache_clear()

    def failed_send(_log, _pdf_bytes=None, *, log_errors=True):
        return False, "SMTP authentication rejected the sender."

    monkeypatch.setattr(email_service, "_attempt_smtp_send", failed_send)
    response = client.post("/api/v1/parent/verify-email", headers=headers)
    assert response.status_code == 503
    assert "SMTP authentication rejected" in response.json()["detail"]

    parent = db_session.scalar(
        select(User).where(User.email == "parent.delivery.failure@example.com")
    )
    assert parent is not None
    assert parent.email_verified is False
    assert parent.email_otp_hash is None
    assert parent.email_otp_expires_at is None

    log = db_session.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.parent_id == parent.id,
            EmailDeliveryLog.report_type == EmailReportType.PARENT_VERIFICATION,
        )
    )
    assert log is not None
    assert log.status.value == "failed"
    assert "SMTP authentication rejected" in (log.last_error or "")
    assert "Verification Code" not in log.body_html
    assert "Verification Code" not in log.body_text

