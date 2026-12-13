import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.api.v1 import auth as auth_api
from app.core.config import get_settings
from app.models.notification import EmailDeliveryLog, EmailReportType
from app.models.user import User
from app.services import auth_service, email_service
from app.services.email_service import (
    STUDENT_OTP_MAX_ATTEMPTS,
    STUDENT_OTP_MAX_RESENDS,
    hash_student_registration_otp,
)


def _configure_otp_delivery(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("SMTP_USERNAME", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "security@eyelock.test")
    monkeypatch.setenv("SMTP_USE_TLS", "false")
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "")
    get_settings.cache_clear()

    sent_codes: list[str] = []

    def fake_send(log, _pdf_bytes=None, *, log_errors=True):
        match = re.search(r"Verification Code \(OTP\):\s*(\d{6})", log.body_text)
        assert match is not None
        sent_codes.append(match.group(1))
        return True, None

    monkeypatch.setattr(email_service, "_attempt_smtp_send", fake_send)
    monkeypatch.setattr(email_service.secrets, "randbelow", lambda _limit: 23456)
    return sent_codes


def _registration_payload(email="otp.student@example.com"):
    return {
        "email": email,
        "password": "Password123!",
        "full_name": "OTP Student",
        "education_level": "Grade 12",
        "curriculum": "CBSE",
        "course": "Science",
    }


def _request_registration(client, email="otp.student@example.com"):
    return client.post(
        "/api/v1/auth/student/register/request-otp",
        json=_registration_payload(email),
    )


def _verify(client, email, code, password="Password123!"):
    return client.post(
        "/api/v1/auth/student/register/verify-otp",
        json={"email": email, "code": code, "password": password},
    )


def test_registration_otp_is_hash_only_and_firebase_activates_after_success(
    client, db_session, monkeypatch, caplog
):
    codes = _configure_otp_delivery(monkeypatch)
    firebase_calls = []
    monkeypatch.setattr(
        auth_service,
        "create_or_activate_firebase_student",
        lambda **kwargs: firebase_calls.append(kwargs) or "firebase-uid",
    )

    registration = _request_registration(client)
    assert registration.status_code == 200
    assert registration.json()["pending_verification"] is True
    assert codes == ["123456"]
    assert firebase_calls == []

    user = db_session.scalar(select(User).where(User.email == "otp.student@example.com"))
    assert user is not None
    assert user.is_active is False
    assert user.email_verified is False
    assert user.email_otp_hash == hash_student_registration_otp(
        student_id=user.id,
        email=user.email,
        code=codes[0],
    )
    assert user.email_otp_expires_at is not None
    assert user.email_otp_attempts == 0

    delivery = db_session.scalar(
        select(EmailDeliveryLog).where(EmailDeliveryLog.student_id == user.id)
    )
    assert delivery is not None
    assert codes[0] not in delivery.body_html
    assert codes[0] not in delivery.body_text
    assert codes[0] not in caplog.text

    login = client.post(
        "/api/v1/auth/student/login",
        json={"email": "otp.student@example.com", "password": "Password123!"},
    )
    assert login.status_code == 403

    claims = {
        "uid": "preexisting-firebase-user",
        "email": "otp.student@example.com",
        "email_verified": True,
    }
    monkeypatch.setattr(auth_api, "verify_firebase_id_token", lambda _token: claims)
    firebase_registration = client.post(
        "/api/v1/auth/student/register/firebase",
        json={
            **_registration_payload(),
            "id_token": "valid-firebase-id-token",
        },
    )
    assert firebase_registration.status_code == 409
    firebase_link_login = client.post(
        "/api/v1/auth/firebase/verify",
        json={"id_token": "valid-firebase-id-token"},
    )
    assert firebase_link_login.status_code == 403
    assert firebase_calls == []

    wrong = _verify(client, "otp.student@example.com", "654321")
    assert wrong.status_code == 400
    assert firebase_calls == []

    verified = _verify(client, "otp.student@example.com", codes[0])
    assert verified.status_code == 200
    assert verified.json()["access_token"]
    assert firebase_calls == [
        {
            "student_id": user.id,
            "email": "otp.student@example.com",
            "password": "Password123!",
        }
    ]

    db_session.refresh(user)
    assert user.is_active is True
    assert user.email_verified is True
    assert user.email_otp_hash is None
    assert user.email_otp_expires_at is None
    assert user.email_otp_last_sent_at is None

    assert _verify(client, "otp.student@example.com", codes[0]).status_code == 409
    assert _request_registration(client).status_code == 409
    assert len(firebase_calls) == 1


def test_registration_otp_delivery_error_is_clear_without_logging_the_code(
    client, db_session, monkeypatch, caplog
):
    _configure_otp_delivery(monkeypatch)

    def failed_send(log, _pdf_bytes=None, *, log_errors=True):
        match = re.search(r"Verification Code \(OTP\):\s*(\d{6})", log.body_text)
        assert match is not None
        return False, f"Provider rejected OTP {match.group(1)}"

    monkeypatch.setattr(email_service, "_attempt_smtp_send", failed_send)
    response = _request_registration(client)
    assert response.status_code == 503
    assert "Provider rejected OTP" in response.json()["detail"]
    assert "123456" not in response.json()["detail"]
    assert "123456" not in caplog.text

    delivery = db_session.scalar(
        select(EmailDeliveryLog)
        .join(User, EmailDeliveryLog.student_id == User.id)
        .where(User.email == "otp.student@example.com")
    )
    assert delivery is not None
    assert delivery.last_error is not None
    assert "123456" not in delivery.last_error
    assert "123456" not in delivery.body_html
    assert "123456" not in delivery.body_text


def test_registration_otp_expires_without_firebase_activation(client, db_session, monkeypatch):
    codes = _configure_otp_delivery(monkeypatch)
    firebase_calls = []
    monkeypatch.setattr(
        auth_service,
        "create_or_activate_firebase_student",
        lambda **kwargs: firebase_calls.append(kwargs),
    )

    assert _request_registration(client).status_code == 200
    user = db_session.scalar(select(User).where(User.email == "otp.student@example.com"))
    user.email_otp_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()

    response = _verify(client, "otp.student@example.com", codes[0])
    assert response.status_code == 400
    db_session.refresh(user)
    assert user.email_otp_hash is None
    assert user.is_active is False
    assert firebase_calls == []


def test_registration_otp_locks_after_five_incorrect_attempts(client, db_session, monkeypatch):
    codes = _configure_otp_delivery(monkeypatch)
    firebase_calls = []
    monkeypatch.setattr(
        auth_service,
        "create_or_activate_firebase_student",
        lambda **kwargs: firebase_calls.append(kwargs),
    )
    assert _request_registration(client).status_code == 200

    for _ in range(STUDENT_OTP_MAX_ATTEMPTS - 1):
        assert _verify(client, "otp.student@example.com", "654321").status_code == 400
    assert _verify(client, "otp.student@example.com", "654321").status_code == 429

    user = db_session.scalar(select(User).where(User.email == "otp.student@example.com"))
    assert user.email_otp_hash is None
    assert user.email_otp_attempts == STUDENT_OTP_MAX_ATTEMPTS
    assert firebase_calls == []


def test_registration_otp_enforces_cooldown_and_resend_window_limit(
    client, db_session, monkeypatch
):
    _configure_otp_delivery(monkeypatch)
    assert _request_registration(client).status_code == 200

    resend_url = "/api/v1/auth/student/register/resend-otp"
    payload = {"email": "otp.student@example.com"}
    assert client.post(resend_url, json=payload).status_code == 429

    user = db_session.scalar(select(User).where(User.email == "otp.student@example.com"))
    for _ in range(STUDENT_OTP_MAX_RESENDS):
        user.email_otp_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
        db_session.commit()
        assert client.post(resend_url, json=payload).status_code == 200

    user.email_otp_last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
    db_session.commit()
    limited = client.post(resend_url, json=payload)
    assert limited.status_code == 429
    assert db_session.scalar(
        select(func.count(EmailDeliveryLog.id)).where(
            EmailDeliveryLog.student_id == user.id,
            EmailDeliveryLog.report_type == EmailReportType.STUDENT_VERIFICATION,
            EmailDeliveryLog.source_type == "student_registration_resend",
        )
    ) == STUDENT_OTP_MAX_RESENDS
