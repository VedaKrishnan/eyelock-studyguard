from datetime import date, timedelta
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import select

from app.models.notification import EmailDeliveryLog, EmailReportType
from app.services.email_service import (
    dispatch_due_periodic_summaries,
    send_periodic_summary_to_parents,
)


def _reg_student(client, email: str, name: str):
    res = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": name,
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Science",
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], UUID(data["user"]["id"])


def test_student_profile_parent_email_persistence_validation_and_isolation(client):
    tok1, _ = _reg_student(client, "stud_pe_1@example.com", "Student One")
    tok2, _ = _reg_student(client, "stud_pe_2@example.com", "Student Two")
    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Invalid parent email rejected
    bad = client.patch("/api/v1/student/profile", headers=h1, json={"parent_email": "not-an-email"})
    assert bad.status_code == 422

    # Save valid parent email for student 1
    saved = client.patch(
        "/api/v1/student/profile",
        headers=h1,
        json={"parent_email": "Guardian.One@Example.com"},
    )
    assert saved.status_code == 200
    assert saved.json()["parent_email"] == "guardian.one@example.com"

    # Reopen profile -> remains saved
    reopened = client.get("/api/v1/student/profile", headers=h1)
    assert reopened.status_code == 200
    assert reopened.json()["parent_email"] == "guardian.one@example.com"

    # Another student has their own isolated profile and cannot affect student 1's parent_email
    client.patch("/api/v1/student/profile", headers=h2, json={"parent_email": "other.parent@example.com"})
    recheck1 = client.get("/api/v1/student/profile", headers=h1)
    assert recheck1.json()["parent_email"] == "guardian.one@example.com"


def test_automatic_reports_route_to_profile_parent_email_daily_weekly_monthly_no_duplicates(client, db_session):
    tok, sid = _reg_student(client, "auto_report_stud@example.com", "Auto Student")
    headers = {"Authorization": f"Bearer {tok}"}

    client.patch(
        "/api/v1/student/profile",
        headers=headers,
        json={"parent_email": "direct.parent@example.com"},
    )
    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Physics"}).json()

    sess = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subj["id"],
            "chapter_name": "Electromagnetism",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 30,
        },
    ).json()

    # Record focused sample then end session -> triggers session report directly to profile parent_email
    client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "cooldown_seconds": 15,
            "min_look_away_seconds": 6,
            "min_eye_closed_seconds": 6,
            "min_no_face_seconds": 10,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.30,
                "yaw_deg": 1.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.05,
            },
        },
    )
    end_res = client.post(
        f"/api/v1/sessions/{sess['id']}/end",
        headers=headers,
        json={"actual_duration_seconds": 1500, "aborted": False, "lock_mode_released": True},
    )
    assert end_res.status_code == 200

    logs = list(
        db_session.scalars(
            select(EmailDeliveryLog).where(EmailDeliveryLog.student_id == sid)
        ).all()
    )
    assert len(logs) == 1
    assert logs[0].recipient_email == "direct.parent@example.com"
    assert logs[0].has_pdf_attachment is True
    assert "Focused vs Distracted Time" in logs[0].body_html

    # Daily, Weekly, and Monthly summaries generate cleanly & deduplicate on repeat calls
    sunday_month_end = date(2026, 11, 30)  # Monday (weekday 0) + next day is Dec 1 -> triggers daily+weekly+monthly
    first_dispatch = dispatch_due_periodic_summaries(db_session, reference_date=sunday_month_end)
    second_dispatch = dispatch_due_periodic_summaries(db_session, reference_date=sunday_month_end)
    assert first_dispatch == 3  # 1 daily + 1 weekly + 1 monthly
    assert second_dispatch == 0  # Deduplication blocks repeat sends

    # Verify weekly & monthly explicit calls attach PDF
    w_logs = send_periodic_summary_to_parents(db_session, sid, EmailReportType.WEEKLY_SUMMARY, force_manual=True)
    m_logs = send_periodic_summary_to_parents(db_session, sid, EmailReportType.MONTHLY_SUMMARY, force_manual=True)
    assert w_logs[0].has_pdf_attachment is True
    assert m_logs[0].has_pdf_attachment is True


def test_blink_and_brief_no_face_not_flagged_and_cooldown_resumes_on_focus(client):
    tok, _ = _reg_student(client, "vision_gate_stud@example.com", "Vision Gate Student")
    headers = {"Authorization": f"Bearer {tok}"}
    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Biology"}).json()

    sess = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subj["id"],
            "chapter_name": "Cell Biology",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 20,
        },
    ).json()

    # 1. Normal brief blink (eyes closed once, below 6s threshold) -> NOT a distraction warning
    blink_res = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "cooldown_seconds": 15,
            "min_look_away_seconds": 6,
            "min_eye_closed_seconds": 6,
            "min_no_face_seconds": 10,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.14,
                "yaw_deg": 0.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.02,
            },
        },
    ).json()
    assert blink_res["warning_level"] == 0
    assert blink_res["distraction_count"] == 0

    # 2. Brief missing face once (below 10s threshold) -> NOT confirmed distraction
    no_face_res = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "cooldown_seconds": 15,
            "min_look_away_seconds": 6,
            "min_eye_closed_seconds": 6,
            "min_no_face_seconds": 10,
            "local_metrics": {
                "face_count": 0,
                "ear": 0.0,
                "yaw_deg": 0.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "not_visible",
                "gaze_offset": 1.0,
            },
        },
    ).json()
    assert no_face_res["warning_level"] == 0
    assert no_face_res["distraction_count"] == 0

    # 3. Sustained head turn away exceeding 6s threshold -> Warning 1, then cooldown on second immediate sample
    payload_away = {
        "camera_permission_granted": True,
        "cooldown_seconds": 20,
        "min_look_away_seconds": 1,  # Exceeded by default step dt (~3s)
        "min_eye_closed_seconds": 6,
        "min_no_face_seconds": 10,
        "local_metrics": {
            "face_count": 1,
            "ear": 0.28,
            "yaw_deg": 38.0,
            "pitch_deg": 2.0,
            "roll_deg": 0.0,
            "gaze_direction": "right",
            "gaze_offset": 0.75,
        },
    }
    w1 = client.post(f"/api/v1/sessions/{sess['id']}/attention", headers=headers, json=payload_away).json()
    assert w1["warning_level"] == 1
    assert w1["distraction_count"] == 1

    # Immediate repeat during 20s cooldown -> cooldown_active=True, warning_level=0
    w_cool = client.post(f"/api/v1/sessions/{sess['id']}/attention", headers=headers, json=payload_away).json()
    assert w_cool["cooldown_active"] is True
    assert w_cool["warning_level"] == 0
    assert w_cool["distraction_count"] == 1

    # 4. Return to screen (focused) -> warning clears cleanly & monitoring resumes
    focused_res = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "cooldown_seconds": 20,
            "min_look_away_seconds": 6,
            "min_eye_closed_seconds": 6,
            "min_no_face_seconds": 10,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.31,
                "yaw_deg": 1.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.03,
            },
        },
    ).json()
    assert focused_res["state_label"] == "focused"
    assert focused_res["warning_message"] is None
    assert focused_res["warning_level"] == 0

    # 5. Transient invalid frame must NOT trigger false distraction alert
    inv_res = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "frame_base64": "not-valid-base64",
            "camera_permission_granted": True,
            "cooldown_seconds": 0,
            "min_look_away_seconds": 6,
            "beep_on_warning": True,
        },
    ).json()
    assert inv_res["state_label"] == "invalid_frame"
    assert inv_res["warning_level"] == 0
    assert inv_res["beep_triggered"] is False

    # 6. Distinct new distraction with beep_on_warning=True resets progression to Level 1 and triggers Level 1, 2, 3 beeps
    payload_away_beep = {
        "camera_permission_granted": True,
        "cooldown_seconds": 0,
        "min_look_away_seconds": 1,
        "beep_on_warning": True,
        "local_metrics": {
            "face_count": 1,
            "ear": 0.28,
            "yaw_deg": 38.0,
            "pitch_deg": 2.0,
            "roll_deg": 0.0,
            "gaze_direction": "right",
            "gaze_offset": 0.75,
        },
    }
    from app.services.vision_service import vision_analyzer

    st = vision_analyzer._session_states.get(str(sess["id"]))
    if st is not None:
        st.last_ts -= 2.0

    for exp_level in (1, 2, 3):
        d = client.post(
            f"/api/v1/sessions/{sess['id']}/attention",
            headers=headers,
            json=payload_away_beep,
        ).json()
        assert d["warning_level"] == exp_level
        assert d["beep_triggered"] is True
        st = vision_analyzer._session_states.get(str(sess["id"]))
        if st is not None:
            st.last_beep_ts -= 3.0
            st.last_ts -= 3.0


def test_gaze_calibration_low_confidence_and_audio_preferences(client, db_session):
    from app.models.session import DistractionEvent

    tok, _ = _reg_student(client, "calib_student@example.com", "Calibration Student")
    headers = {"Authorization": f"Bearer {tok}"}

    # Uncalibrated initial check + audio preferences round-trip
    cal0 = client.get("/api/v1/student/calibration", headers=headers).json()
    assert cal0["calibrated"] is False
    assert cal0["calibration_version"] is None

    prof = client.patch(
        "/api/v1/student/profile",
        headers=headers,
        json={"alert_sound_enabled": False, "alert_volume": 0.6},
    )
    assert prof.status_code == 200
    assert prof.json()["alert_sound_enabled"] is False
    assert prof.json()["alert_volume"] == 0.6

    # Incomplete calibration (missing right/up/down) must fail validation
    bad_cal = client.post(
        "/api/v1/student/calibration",
        headers=headers,
        json={
            "observations": [
                {"target": "center", "gaze_x": 0.08, "gaze_y": 0.02, "yaw_deg": 1.0, "pitch_deg": 0.0, "ear": 0.29, "face_confidence": 0.9}
                for _ in range(10)
            ]
        },
    )
    assert bad_cal.status_code == 400

    # Complete 5-position calibration (with individual center offset baseline gaze_x=0.14)
    obs = []
    targets = {
        "center": (0.14, 0.03, 2.0, 1.0),
        "left": (-0.36, 0.03, -22.0, 1.0),
        "right": (0.58, 0.03, 24.0, 1.0),
        "up": (0.14, -0.35, 2.0, -20.0),
        "down": (0.14, 0.42, 2.0, 20.0),
    }
    for t_name, (gx, gy, yaw, pitch) in targets.items():
        for _ in range(3):
            obs.append(
                {
                    "target": t_name,
                    "gaze_x": gx,
                    "gaze_y": gy,
                    "yaw_deg": yaw,
                    "pitch_deg": pitch,
                    "ear": 0.29,
                    "face_confidence": 0.92,
                }
            )
    cal1 = client.post(
        "/api/v1/student/calibration",
        headers=headers,
        json={"observations": obs, "lighting_note": "bright"},
    )
    assert cal1.status_code == 200
    c_body = cal1.json()
    assert c_body["calibrated"] is True
    assert c_body["calibration_version"] == 1
    assert c_body["baseline_gaze_x"] == 0.14

    subj = client.post("/api/v1/student/subjects", headers=headers, json={"name": "Physics"}).json()
    sess = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subj["id"],
            "chapter_name": "Optics",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 20,
        },
    ).json()

    # Low-confidence frame does NOT trigger distraction warning
    low_c = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "min_look_away_seconds": 1,
            "beep_on_warning": True,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.28,
                "yaw_deg": 20.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "right",
                "gaze_offset": 0.5,
                "face_confidence": 0.30,
                "brightness_norm": 0.45,
                "vision_backend": "android_mediapipe_face_landmarker",
            },
        },
    ).json()
    assert low_c["state_label"] == "low_confidence"
    assert low_c["warning_level"] == 0
    assert low_c["beep_triggered"] is False

    # Sample at student's calibrated baseline gaze_x=0.14 stays focused and exposes calibration_version=1
    focused_cal = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.29,
                "yaw_deg": 2.0,
                "pitch_deg": 1.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.14,
                "gaze_x": 0.14,
                "gaze_y": 0.03,
                "face_confidence": 0.90,
                "brightness_norm": 0.50,
                "vision_backend": "android_mediapipe_face_landmarker",
            },
        },
    ).json()
    assert focused_cal["state_label"] == "focused"
    assert focused_cal["calibrated"] is True
    assert focused_cal["calibration_version"] == 1
    assert focused_cal["focused_seconds"] > 0

    # Sustained distraction sets DistractionEvent.started_at, then returning to focus sets ended_at
    from app.services.vision_service import vision_analyzer

    st = vision_analyzer._session_states.get(str(sess["id"]))
    if st is not None:
        st.last_ts -= 7.0
    warn = client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "min_look_away_seconds": 6,
            "beep_on_warning": True,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.28,
                "yaw_deg": -28.0,
                "pitch_deg": 0.0,
                "roll_deg": 0.0,
                "gaze_direction": "left",
                "gaze_offset": 0.45,
                "gaze_x": -0.38,
                "gaze_y": 0.03,
                "face_confidence": 0.90,
                "brightness_norm": 0.50,
                "vision_backend": "android_mediapipe_face_landmarker",
            },
        },
    ).json()
    assert warn["warning_level"] == 1
    assert warn["beep_triggered"] is True

    client.post(
        f"/api/v1/sessions/{sess['id']}/attention",
        headers=headers,
        json={
            "camera_permission_granted": True,
            "local_metrics": {
                "face_count": 1,
                "ear": 0.29,
                "yaw_deg": 2.0,
                "pitch_deg": 1.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.04,
                "gaze_x": 0.14,
                "gaze_y": 0.03,
                "face_confidence": 0.90,
                "brightness_norm": 0.50,
                "vision_backend": "android_mediapipe_face_landmarker",
            },
        },
    )
    from uuid import UUID

    evt = db_session.query(DistractionEvent).filter(DistractionEvent.session_id == UUID(sess["id"])).first()
    assert evt is not None
    assert evt.started_at is not None
    assert evt.ended_at is not None
    assert evt.calibration_version == 1


