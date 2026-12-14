import base64
from datetime import date
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np
from conftest import register_verified_student


def _make_blank_jpeg_b64(brightness: int = 120) -> str:
    img = np.full((120, 120, 3), brightness, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


def test_whitespace_name_validation_rejected(client):
    res = client.post(
        "/api/v1/auth/student/register/firebase",
        json={
            "id_token": "firebase-id-token-validation-case",
            "email": "ws_user@example.com",
            "password": "Password123!",
            "full_name": "   ",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics",
        },
    )
    assert res.status_code == 422


def test_attention_report_missed_content_recovery_and_rag_chat(client):
    # 1. Register two students to verify data isolation too
    s1 = register_verified_student(
        client,
        {
            "email": "rag_student@example.com",
            "password": "Password123!",
            "full_name": "Asha Nair",
            "education_level": "Undergraduate",
            "curriculum": "BSc Physics",
            "course": "Electromagnetism",
        },
    )
    h1 = {"Authorization": f"Bearer {s1['access_token']}"}

    s2 = register_verified_student(
        client,
        {
            "email": "other_rag@example.com",
            "password": "Password123!",
            "full_name": "Other Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Chemistry",
        },
    )
    h2 = {"Authorization": f"Bearer {s2['access_token']}"}

    # 2. Subject & Study Session
    subj = client.post("/api/v1/student/subjects", headers=h1, json={"name": "Physics"}).json()
    sess = client.post(
        "/api/v1/sessions/start",
        headers=h1,
        json={
            "subject_id": subj["id"],
            "chapter_name": "Maxwell Equations",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 30,
        },
    ).json()

    # 3. Record distraction sample -> returns head_pose_status & gaze_direction
    att_res = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=h1,
        json={
            "frame_base64": _make_blank_jpeg_b64(),
            "audio_level_db": -50.0,
            "camera_permission_granted": True,
        },
    )
    assert att_res.status_code == 200
    att_body = att_res.json()
    assert "head_pose_status" in att_body
    assert "gaze_direction" in att_body
    assert att_body["warning_level"] == 1

    # Attention report endpoint works for student
    rep_res = client.get(f"/api/v1/sessions/{sess['id']}/attention-report", headers=h1)
    assert rep_res.status_code == 200
    rep = rep_res.json()
    assert rep["total_samples"] == 1
    assert len(rep["distraction_events"]) == 1

    # 4. Recovery without captured content must honestly report source_available=False
    empty_rec = client.post(f"/api/v1/sessions/{sess['id']}/recover", headers=h1)
    assert empty_rec.status_code == 200
    assert empty_rec.json()["source_available"] is False
    assert empty_rec.json()["missed_segments_count"] == 0

    # 5. Capture session segments: segment 0 overlaps distraction (0..120s), segment 1 does not (180..300s)
    seg_res = client.post(
        f"/api/v1/sessions/{sess['id']}/segments",
        headers=h1,
        json={
            "segments": [
                {
                    "title": "Gauss Law Derivation",
                    "content_text": "Electric flux through a closed surface equals enclosed charge divided by epsilon zero.",
                    "start_offset_seconds": 0,
                    "end_offset_seconds": 120,
                },
                {
                    "title": "Displacement Current",
                    "content_text": "Changing electric flux induces a magnetic field just like conduction current.",
                    "start_offset_seconds": 180,
                    "end_offset_seconds": 300,
                },
            ]
        },
    )
    assert seg_res.status_code == 201
    segs = seg_res.json()
    assert segs[0]["is_missed"] is True
    assert segs[1]["is_missed"] is False

    # Recover with mocked Ollama call
    with patch(
        "app.services.recovery_rag_service.call_ollama_chat",
        new=AsyncMock(return_value=("Catch-up: Review Gauss Law closed-surface flux.", "llama3.2")),
    ):
        rec_res = client.post(f"/api/v1/sessions/{sess['id']}/recover", headers=h1)
        assert rec_res.status_code == 200
        rec = rec_res.json()
        assert rec["source_available"] is True
        assert rec["missed_segments_count"] == 1
        assert "Gauss Law" in rec["recovery_summary"]

    # 6. Upload RAG study material and verify cross-student isolation + RAG chat sources_used
    mat = client.post(
        "/api/v1/learning/materials",
        headers=h1,
        json={
            "title": "Faraday & Lenz Notes",
            "subject_id": subj["id"],
            "source_type": "study_material",
            "content_text": "Faraday's law states that induced EMF equals negative rate of change of magnetic flux.",
        },
    )
    assert mat.status_code == 201
    mat_id = mat.json()["id"]

    # Student 2 cannot delete Student 1's material or recover Student 1's session
    assert client.delete(f"/api/v1/learning/materials/{mat_id}", headers=h2).status_code == 404
    assert client.post(f"/api/v1/sessions/{sess['id']}/recover", headers=h2).status_code == 404

    with patch(
        "app.services.ollama_service.call_ollama_chat",
        new=AsyncMock(return_value=("According to Faraday's law, induced EMF opposes flux change.", "llama3.2")),
    ):
        chat_res = client.post(
            "/api/v1/chat/ask",
            headers=h1,
            json={
                "message": "Explain Faraday induced EMF from my notes",
                "subject_id": subj["id"],
                "mode": "explain",
            },
        )
        assert chat_res.status_code == 200
        chat_body = chat_res.json()
        assert len(chat_body["sources_used"]) >= 1
        assert any("Faraday" in s for s in chat_body["sources_used"])

        # Verify sources_used persists on chat history reload
        hist = client.get("/api/v1/chat/messages", headers=h1)
        assert hist.status_code == 200
        assistant_msgs = [m for m in hist.json()["messages"] if m["role"] == "assistant"]
        assert len(assistant_msgs) == 1
        assert any("Faraday" in s for s in assistant_msgs[0]["sources_used"])


def test_parental_controls_and_daily_report_isolation(client):
    s = register_verified_student(
        client,
        {
            "email": "ctl_student@example.com",
            "password": "Password123!",
            "full_name": "Rohan Kumar",
            "education_level": "Grade 11",
            "curriculum": "CBSE",
            "course": "Math",
        },
    )
    s_headers = {"Authorization": f"Bearer {s['access_token']}"}
    s_id = s["user"]["id"]
    link_code = client.get("/api/v1/student/profile", headers=s_headers).json()["link_code"]

    p1 = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "ctl_parent@example.com",
            "password": "Password123!",
            "full_name": "Parent One",
            "student_link_code": link_code,
        },
    ).json()
    p1_headers = {"Authorization": f"Bearer {p1['access_token']}"}

    p2 = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "unlinked_parent@example.com",
            "password": "Password123!",
            "full_name": "Parent Two",
        },
    ).json()
    p2_headers = {"Authorization": f"Bearer {p2['access_token']}"}

    # Unlinked parent is forbidden from updating controls
    assert (
        client.patch(
            f"/api/v1/parent/students/{s_id}/controls",
            headers=p2_headers,
            json={"max_daily_study_minutes": 90},
        ).status_code
        == 403
    )

    # Linked parent updates parental controls
    upd = client.patch(
        f"/api/v1/parent/students/{s_id}/controls",
        headers=p1_headers,
        json={
            "enforce_screen_pinning": True,
            "max_daily_study_minutes": 150,
            "distraction_alert_threshold": 2,
            "notify_on_distraction_beep": True,
            "allowed_study_start_hour": 7,
            "allowed_study_end_hour": 21,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["max_daily_study_minutes"] == 150
    assert upd.json()["distraction_alert_threshold"] == 2

    # Student endpoint reflects effective parental controls
    stu_ctl = client.get("/api/v1/student/parental-controls", headers=s_headers)
    assert stu_ctl.status_code == 200
    assert stu_ctl.json()["distraction_alert_threshold"] == 2

    # Parent report includes analytics_daily, recent_distractions, and parental_controls
    rep = client.get(f"/api/v1/parent/students/{s_id}/report", headers=p1_headers)
    assert rep.status_code == 200
    body = rep.json()
    assert body["analytics_daily"]["period"] == "daily"
    assert body["parental_controls"]["max_daily_study_minutes"] == 150
    assert isinstance(body["recent_distractions"], list)
