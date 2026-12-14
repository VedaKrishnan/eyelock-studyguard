from sqlalchemy import select

from app.api.v1 import auth as auth_api
from app.core.security import create_access_token
from app.models.user import StudentProfile, User
from app.services import auth_service


def test_firebase_registration_creates_pending_student_without_registration_email(
    client, db_session, monkeypatch
):
    claims = {
        "uid": "firebase-student-uid",
        "email": "new.student@example.com",
        "email_verified": False,
    }
    monkeypatch.setattr(auth_api, "verify_firebase_id_token", lambda _token: claims)

    def fail_if_registration_email_sent(*_args, **_kwargs):
        raise AssertionError("Student registration must not send Resend OTP email")

    monkeypatch.setattr(auth_service, "send_student_registration_otp_async", fail_if_registration_email_sent)
    response = client.post(
        "/api/v1/auth/student/register/firebase",
        json={
            "id_token": "firebase-id-token-for-new-student",
            "email": "new.student@example.com",
            "password": "Password123!",
            "full_name": "New Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Science",
        },
    )

    assert response.status_code == 201
    assert response.json()["pending_verification"] is True
    user = db_session.scalar(select(User).where(User.email == "new.student@example.com"))
    assert user is not None
    assert user.is_active is False
    assert user.email_verified is False
    assert user.email_otp_hash is None
    profile = db_session.scalar(select(StudentProfile).where(StudentProfile.user_id == user.id))
    assert profile is not None
    assert profile.education_level == "Grade 12"
    assert profile.curriculum == "CBSE"
    assert profile.course == "Science"

    protected = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {create_access_token(user.id, 'student')}"},
    )
    assert protected.status_code == 401


def test_verified_firebase_token_activates_only_matching_student(client, db_session, monkeypatch):
    claims = {
        "uid": "firebase-student-uid",
        "email": "verified.student@example.com",
        "email_verified": False,
    }
    monkeypatch.setattr(auth_api, "verify_firebase_id_token", lambda _token: claims)
    registration = client.post(
        "/api/v1/auth/student/register/firebase",
        json={
            "id_token": "firebase-id-token-for-verified-student",
            "email": "verified.student@example.com",
            "password": "Password123!",
            "full_name": "Verified Student",
            "education_level": "Undergraduate",
            "curriculum": "IB",
            "course": "Biology",
        },
    )
    assert registration.status_code == 201

    claims["email_verified"] = True
    verified = client.post(
        "/api/v1/auth/firebase/verify",
        json={"id_token": "firebase-id-token-for-verified-student"},
    )
    assert verified.status_code == 200
    assert verified.json()["access_token"]
    assert verified.json()["linked_user"]["email"] == "verified.student@example.com"

    profile = db_session.scalar(
        select(StudentProfile).where(
            StudentProfile.user_id
            == db_session.scalar(
                select(User.id).where(User.email == "verified.student@example.com")
            )
        )
    )
    assert profile is not None
    assert profile.education_level == "Undergraduate"
    assert profile.curriculum == "IB"
    assert profile.course == "Biology"
    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {verified.json()['access_token']}"},
    )
    assert me.status_code == 200


def test_firebase_registration_rejects_mismatched_email(client, monkeypatch):
    monkeypatch.setattr(
        auth_api,
        "verify_firebase_id_token",
        lambda _token: {
            "uid": "firebase-another-user",
            "email": "someone.else@example.com",
            "email_verified": False,
        },
    )
    mismatch = client.post(
        "/api/v1/auth/student/register/firebase",
        json={
            "id_token": "firebase-id-token-for-another-user",
            "email": "requested.email@example.com",
            "password": "Password123!",
            "full_name": "Mismatched Email",
        },
    )
    assert mismatch.status_code == 403
