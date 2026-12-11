from datetime import date, timedelta
from unittest.mock import MagicMock, patch
from uuid import UUID

from sqlalchemy import select

from app.models.notification import NotificationLog
from app.models.user import DeviceToken
from app.services import fcm_service


def _register_student(client, email="fb_student@example.com"):
    res = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "Firebase Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Science",
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], UUID(data["user"]["id"])


def test_firebase_status_and_unconfigured_verify(client):
    status_res = client.get("/api/v1/auth/firebase/status")
    assert status_res.status_code == 200
    body = status_res.json()
    assert "firebase_admin_configured" in body
    assert body["fcm_supported"] is True

    with patch.object(fcm_service, "_ensure_firebase_app", return_value=False):
        verify_res = client.post(
            "/api/v1/auth/firebase/verify",
            json={"id_token": "dummy-firebase-token-123456"},
        )
    assert verify_res.status_code == 503


def test_firebase_verify_links_existing_verified_user_and_rejects_invalid(client):
    _register_student(client, email="verified_fb@example.com")

    with (
        patch.object(fcm_service, "_ensure_firebase_app", return_value=True),
        patch.object(
            fcm_service.fb_auth,
            "verify_id_token",
            return_value={
                "uid": "fb-uid-123",
                "email": "verified_fb@example.com",
                "email_verified": True,
            },
        ),
    ):
        ok_res = client.post(
            "/api/v1/auth/firebase/verify",
            json={"id_token": "valid-firebase-id-token"},
        )
    assert ok_res.status_code == 200
    ok_body = ok_res.json()
    assert ok_body["verified"] is True
    assert ok_body["firebase_uid"] == "fb-uid-123"
    assert ok_body["linked_user"]["email"] == "verified_fb@example.com"
    assert ok_body["access_token"]

    with (
        patch.object(fcm_service, "_ensure_firebase_app", return_value=True),
        patch.object(fcm_service.fb_auth, "verify_id_token", side_effect=ValueError("expired")),
    ):
        bad_res = client.post(
            "/api/v1/auth/firebase/verify",
            json={"id_token": "expired-firebase-id-token"},
        )
    assert bad_res.status_code == 401


def test_device_token_register_refresh_isolation_and_logout_cleanup(client, db_session):
    token_a, user_a = _register_student(client, email="tok_a@example.com")
    token_b, user_b = _register_student(client, email="tok_b@example.com")

    reg_a = client.post(
        "/api/v1/auth/device-token",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"fcm_token": "fcm-device-token-alpha-12345", "platform": "android"},
    )
    assert reg_a.status_code == 200
    assert reg_a.json()["status"] == "registered"

    # Re-registering the same token by user B reassigns ownership rather than duplicating
    reg_b = client.post(
        "/api/v1/auth/device-token",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"fcm_token": "fcm-device-token-alpha-12345", "platform": "android"},
    )
    assert reg_b.status_code == 200

    rows = list(db_session.scalars(select(DeviceToken)).all())
    assert len(rows) == 1
    assert rows[0].user_id == user_b

    # User A cannot delete user B's device token
    del_a = client.delete(
        "/api/v1/auth/device-token?fcm_token=fcm-device-token-alpha-12345",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert del_a.status_code == 200
    assert del_a.json()["removed_count"] == 0

    # User B can delete their token on logout
    del_b = client.delete(
        "/api/v1/auth/device-token?fcm_token=fcm-device-token-alpha-12345",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert del_b.status_code == 200
    assert del_b.json()["removed_count"] == 1
    assert list(db_session.scalars(select(DeviceToken)).all()) == []


def test_notification_preferences_targeting_and_category_suppression(client, db_session):
    token, user_id = _register_student(client, email="prefs_student@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Register user's Android FCM token
    assert (
        client.post(
            "/api/v1/auth/device-token",
            headers=headers,
            json={"fcm_token": "fcm-prefs-device-token-987654", "platform": "android"},
        ).status_code
        == 200
    )

    # Default preferences fetched cleanly
    pref_res = client.get("/api/v1/auth/notification-preferences", headers=headers)
    assert pref_res.status_code == 200
    assert pref_res.json()["push_enabled"] is True
    assert pref_res.json()["firestore_sync_consent"] is False

    # Disable exam reminders only
    upd_res = client.put(
        "/api/v1/auth/notification-preferences",
        headers=headers,
        json={"exam_reminders_enabled": False},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["exam_reminders_enabled"] is False

    with (
        patch.object(fcm_service, "_ensure_firebase_app", return_value=True),
        patch.object(fcm_service.messaging, "send") as mock_send,
    ):
        suppressed_status, _ = fcm_service.send_push_to_user(
            db=db_session,
            user_id=user_id,
            title="Exam Reminder",
            body="Upcoming exam alert.",
            category="exam_reminder",
        )
        assert suppressed_status == "skipped_disabled_by_user"
        mock_send.assert_not_called()

        # Other categories still deliver to this user's token with privacy-safe payload
        for cat in ("study_reminder", "mock_reminder", "parent_report", "attention_alert"):
            sent_status, _ = fcm_service.send_push_to_user(
                db=db_session,
                user_id=user_id,
                title=f"EyeLock {cat}",
                body="Privacy-safe notification update.",
                category=cat,
            )
            assert sent_status == "sent"
        assert mock_send.call_count == 4

    logs = list(db_session.scalars(select(NotificationLog).where(NotificationLog.user_id == user_id)).all())
    assert len(logs) == 5


def test_firestore_sync_requires_explicit_user_consent(client):
    token, _ = _register_student(client, email="consent_student@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Without consent, device status is not synced to Firestore
    denied = client.post(
        "/api/v1/auth/device-status",
        headers=headers,
        json={"platform": "android", "online": True},
    )
    assert denied.status_code == 200
    assert denied.json()["synced"] is False
    assert denied.json()["status"] == "firestore_sync_disabled_by_user"

    # Opt in to Firestore live state sync
    assert (
        client.put(
            "/api/v1/auth/notification-preferences",
            headers=headers,
            json={"firestore_sync_consent": True},
        ).status_code
        == 200
    )

    mock_doc = MagicMock()
    mock_fs = MagicMock()
    mock_fs.collection.return_value.document.return_value = mock_doc

    with (
        patch.object(fcm_service, "_ensure_firebase_app", return_value=True),
        patch.object(fcm_service.firestore, "client", return_value=mock_fs),
    ):
        allowed = client.post(
            "/api/v1/auth/device-status",
            headers=headers,
            json={"platform": "android", "online": True},
        )
    assert allowed.status_code == 200
    assert allowed.json()["synced"] is True
    mock_doc.set.assert_called_once()


def test_planner_exam_and_mock_reminders_trigger_fcm(client):
    token, _ = _register_student(client, email="planner_fcm@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Add a subject & upcoming exam within 7 days
    subj = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "Mathematics", "is_weak": True, "manual_priority": 4},
    )
    assert subj.status_code in (200, 201)
    subject_id = subj.json()["id"]

    exam_date = (date.today() + timedelta(days=3)).isoformat()
    exam = client.post(
        "/api/v1/planner/exams",
        headers=headers,
        json={
            "subject_id": subject_id,
            "title": "Calculus Midterm",
            "exam_date": exam_date,
            "target_score": 85,
        },
    )
    assert exam.status_code in (200, 201)

    with patch("app.api.v1.planner.send_push_to_user", return_value=("sent", "Delivered")) as mock_push:
        exam_rem = client.post("/api/v1/planner/send-exam-reminders", headers=headers)
        mock_rem = client.post("/api/v1/planner/send-mock-reminders", headers=headers)

    assert exam_rem.status_code == 200
    assert exam_rem.json()["tasks_notified"] == 1
    assert mock_rem.status_code == 200
    assert mock_rem.json()["tasks_notified"] == 1
    assert mock_push.call_count == 2
