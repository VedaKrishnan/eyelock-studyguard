from datetime import date, datetime, timezone


def _create_student_and_session(client, suffix: str):
    st = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": f"focus.student.{suffix}@eyelock.edu",
            "password": "StrongPassword123!",
            "full_name": f"Focus Student {suffix}",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics",
        },
    )
    assert st.status_code == 201, st.text
    st_token = st.json()["access_token"]
    st_headers = {"Authorization": f"Bearer {st_token}"}

    subj = client.post(
        "/api/v1/student/subjects",
        headers=st_headers,
        json={"name": "Physics", "code": "PHY101", "is_weak": False},
    )
    assert subj.status_code == 201, subj.text
    subj_id = subj.json()["id"]

    sess = client.post(
        "/api/v1/sessions/start",
        headers=st_headers,
        json={
            "subject_id": subj_id,
            "chapter_name": "Electromagnetism",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 30,
            "lock_mode_requested": "browser_fullscreen_monitor",
            "lock_mode_actual": "browser_camera_local_ml",
        },
    )
    assert sess.status_code == 201, sess.text
    return st_headers, sess.json()["id"]


def test_focus_violations_dedup_threshold_parent_respect_and_summary(client):
    st_headers, session_id = _create_student_and_session(client, "a1")

    # Link a parent with attention_alerts_enabled toggled later
    prof = client.get("/api/v1/student/profile", headers=st_headers)
    link_code = prof.json()["link_code"]
    par = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "focus.parent.a1@eyelock.edu",
            "password": "StrongPassword123!",
            "full_name": "Focus Parent",
            "student_link_code": link_code,
        },
    )
    assert par.status_code == 201, par.text
    par_headers = {"Authorization": f"Bearer {par.json()['access_token']}"}

    # Record valid attention sample first to ensure violation does not clear or break attention scores
    att = client.post(
        f"/api/v1/sessions/{session_id}/attention",
        headers=st_headers,
        json={
            "local_metrics": {
                "face_count": 1,
                "ear": 0.30,
                "yaw_deg": 2.0,
                "pitch_deg": 1.0,
                "roll_deg": 0.0,
                "gaze_direction": "center",
                "gaze_offset": 0.02,
                "center_offset": 0.03,
                "look_away_seconds": 0.0,
                "eye_closed_seconds": 0.0,
            },
            "camera_permission_granted": True,
        },
    )
    assert att.status_code == 200, att.text

    t0 = datetime.now(timezone.utc)

    # 1. Window blur followed immediately by tab_switch (within 1s) should consolidate into 1 tab_switch violation
    v_blur = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "window_blur",
            "detail": "Lost focus",
            "client_event_id": "evt_blur_1",
            "warning_threshold": 3,
            "occurred_at": t0.isoformat(),
            "current_attention_score": 92.0,
        },
    )
    assert v_blur.status_code == 200, v_blur.text
    assert v_blur.json()["focus_violation_count"] == 1

    v_tab = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "tab_switch",
            "detail": "Switched tab",
            "client_event_id": "evt_tab_1",
            "warning_threshold": 3,
            "occurred_at": t0.isoformat(),
            "current_attention_score": 92.0,
        },
    )
    assert v_tab.status_code == 200
    assert v_tab.json()["deduplicated"] is True
    assert v_tab.json()["focus_violation_count"] == 1

    # Duplicate client_event_id must be ignored cleanly
    v_dup = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "tab_switch",
            "client_event_id": "evt_tab_1",
            "warning_threshold": 3,
        },
    )
    assert v_dup.status_code == 200
    assert v_dup.json()["recorded"] is False
    assert v_dup.json()["deduplicated"] is True
    assert v_dup.json()["focus_violation_count"] == 1

    # 2. Fullscreen exit after 4 seconds
    from datetime import timedelta

    v_fs = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "fullscreen_exit",
            "detail": "Pressed Escape",
            "client_event_id": "evt_fs_2",
            "warning_threshold": 3,
            "occurred_at": (t0 + timedelta(seconds=4)).isoformat(),
        },
    )
    assert v_fs.status_code == 200
    assert v_fs.json()["focus_violation_count"] == 2
    assert v_fs.json()["threshold_reached"] is False

    # 3. Camera interrupted after 8 seconds -> reaches threshold (3), sends neutral warning (never 'cheating')
    v_cam = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "camera_interrupted",
            "detail": "Track ended",
            "client_event_id": "evt_cam_3",
            "warning_threshold": 3,
            "occurred_at": (t0 + timedelta(seconds=8)).isoformat(),
        },
    )
    assert v_cam.status_code == 200, v_cam.text
    v_cam_json = v_cam.json()
    assert v_cam_json["focus_violation_count"] == 3
    assert v_cam_json["threshold_reached"] is True
    assert "cheat" not in v_cam_json["warning_message"].lower()

    # Disable parent attention alerts preference and confirm no parent crash/violation on repeated event
    pref_res = client.put(
        "/api/v1/auth/notification-preferences",
        headers=par_headers,
        json={"attention_alerts_enabled": False},
    )
    assert pref_res.status_code == 200

    v_min = client.post(
        f"/api/v1/sessions/{session_id}/focus-violation",
        headers=st_headers,
        json={
            "event_category": "browser_minimized",
            "detail": "Window minimized",
            "client_event_id": "evt_min_4",
            "warning_threshold": 2,
            "occurred_at": (t0 + timedelta(seconds=14)).isoformat(),
        },
    )
    assert v_min.status_code == 200
    assert v_min.json()["focus_violation_count"] == 4
    assert v_min.json()["parent_notified"] is False

    # End session preserving duration & attention score
    end_res = client.post(
        f"/api/v1/sessions/{session_id}/end",
        headers=st_headers,
        json={"actual_duration_seconds": 300, "aborted": False, "lock_mode_released": True},
    )
    assert end_res.status_code == 200
    assert end_res.json()["actual_duration_seconds"] == 300
    assert end_res.json()["average_attention_score"] is not None

    # Verify session summary separates focus_violations_count and categories
    summary = client.get(f"/api/v1/sessions/{session_id}/summary", headers=st_headers)
    assert summary.status_code == 200, summary.text
    sum_json = summary.json()
    assert sum_json["actual_duration_seconds"] == 300
    assert sum_json["attention_percentage"] is not None
    assert sum_json["focus_violations_count"] == 4
    assert sum_json["focus_violation_counts"] == {
        "tab_switch": 1,
        "fullscreen_exit": 1,
        "camera_interrupted": 1,
        "browser_minimized": 1,
    }
    assert all("cheat" not in s.lower() for s in sum_json["suggestions"])
