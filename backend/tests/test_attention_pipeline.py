"""Comprehensive tests for EyeLock v2.0 attention features, schema compatibility,
multi-participant dataset API, 4-model grouped training, calibration, and baseline comparison."""

from __future__ import annotations

import base64
import csv as pycsv
from datetime import date, datetime, timezone
import math
from pathlib import Path

import cv2
import joblib
import numpy as np
import pytest

from app.api.v1 import sessions as sessions_api
from app.services.ml_service import (
    ATTENTION_CLASSES,
    AttentionFeatures,
    AttentionMLScorer,
    DATASET_CSV_COLUMNS,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    validate_feature_vector,
)
from app.services.vision_service import ATTENTION_DISCLAIMER, vision_analyzer
from ml.train_attention_model import train_compare_and_evaluate, validate_and_load_csv


def _setup_student_session(client) -> tuple[dict[str, str], str]:
    reg = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": "attention.tester@example.com",
            "password": "StrongPassword123!",
            "full_name": "Attention Tester",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    sub = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "Machine Learning", "code": "ML101"},
    )
    assert sub.status_code == 201, sub.text
    subject_id = sub.json()["id"]

    start = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subject_id,
            "chapter_name": "Computer Vision Unit",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 25,
            "lock_mode_requested": "screen_pinning",
            "lock_mode_actual": "browser_tab_only",
        },
    )
    assert start.status_code == 201, start.text
    return headers, start.json()["id"]


def test_attention_config_and_model_status_endpoints(client) -> None:
    cfg = client.get("/api/v1/sessions/attention-config")
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["feature_schema_version"] == FEATURE_SCHEMA_VERSION
    assert body["supported_classes"] == list(ATTENTION_CLASSES)
    assert body["bands"]["focused"] == "80-100"

    status_resp = client.get("/api/v1/sessions/attention-model/status")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["feature_schema_version"] == FEATURE_SCHEMA_VERSION
    assert st["feature_names"] == list(FEATURE_NAMES)
    assert len(st["feature_names"]) == 20
    if not st["model_available"]:
        assert st["model_status"] == "Rule-Based Baseline"
        cm_resp = client.get("/api/v1/sessions/attention-model/confusion-matrix")
        assert cm_resp.status_code == 404


def test_all_seven_classes_temporal_features_and_latency(client) -> None:
    headers, session_id = _setup_student_session(client)
    try:
        focused = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 15,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.30,
                    "ear_left": 0.30,
                    "ear_right": 0.30,
                    "yaw_deg": 2.0,
                    "pitch_deg": 1.0,
                    "roll_deg": 0.5,
                    "gaze_direction": "center",
                    "gaze_offset": 0.05,
                    "gaze_x": 0.02,
                    "gaze_y": 0.01,
                    "center_offset": 0.04,
                },
            },
        ).json()
        assert focused["state_label"] == "focused"
        assert focused["feature_schema_version"] == FEATURE_SCHEMA_VERSION
        assert focused["inference_latency_ms"] >= 0.0
        assert focused["ear_rolling_mean"] == 0.3
        assert focused["disclaimer"] == ATTENTION_DISCLAIMER

        # Test all other classes (left, right, down, up, eyes_closed, no_face, multiple_faces, denied)
        left = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.27,
                    "yaw_deg": -26.0,
                    "pitch_deg": 2.0,
                    "roll_deg": 1.0,
                    "gaze_direction": "left",
                    "gaze_offset": 0.42,
                    "gaze_x": -0.45,
                    "gaze_y": 0.0,
                    "look_away_seconds": 3.5,
                },
            },
        ).json()
        assert left["state_label"] == "looking_left"

        right = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.27,
                    "yaw_deg": 25.0,
                    "pitch_deg": 1.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "right",
                    "gaze_offset": 0.40,
                    "gaze_x": 0.44,
                    "gaze_y": 0.0,
                    "look_away_seconds": 3.5,
                },
            },
        ).json()
        assert right["state_label"] == "looking_right"

        down = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.24,
                    "yaw_deg": 2.0,
                    "pitch_deg": 23.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "down",
                    "gaze_offset": 0.36,
                    "gaze_x": 0.0,
                    "gaze_y": 0.42,
                    "look_away_seconds": 2.5,
                },
            },
        ).json()
        assert down["state_label"] == "looking_down"

        up = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.28,
                    "yaw_deg": 0.0,
                    "pitch_deg": -24.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "up",
                    "gaze_offset": 0.38,
                    "gaze_x": 0.0,
                    "gaze_y": -0.42,
                    "look_away_seconds": 2.5,
                },
            },
        ).json()
        assert up["state_label"] == "looking_up"

        eyes_closed = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 1,
                    "ear": 0.14,
                    "yaw_deg": 0.0,
                    "pitch_deg": 3.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "center",
                    "gaze_offset": 0.08,
                    "eye_closed_seconds": 2.6,
                },
            },
        ).json()
        assert eyes_closed["state_label"] == "eyes_closed"

        no_face = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 0,
                    "ear": 0.0,
                    "yaw_deg": 0.0,
                    "pitch_deg": 0.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "not_visible",
                    "gaze_offset": 1.0,
                    "center_offset": 1.0,
                    "look_away_seconds": 3.0,
                },
            },
        ).json()
        assert no_face["state_label"] == "no_face"

        multi = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={
                "camera_permission_granted": True,
                "cooldown_seconds": 0,
                "local_metrics": {
                    "face_count": 2,
                    "ear": 0.28,
                    "yaw_deg": 0.0,
                    "pitch_deg": 0.0,
                    "roll_deg": 0.0,
                    "gaze_direction": "center",
                    "gaze_offset": 0.08,
                },
            },
        ).json()
        assert multi["state_label"] == "multiple_faces"

        denied = client.post(
            f"/api/v1/sessions/{session_id}/attention",
            headers=headers,
            json={"camera_permission_granted": False, "cooldown_seconds": 0},
        ).json()
        assert denied["state_label"] == "camera_unavailable"

        rep = client.get(f"/api/v1/sessions/{session_id}/attention-report", headers=headers)
        assert rep.status_code == 200
        assert rep.json()["total_samples"] == 9
    finally:
        vision_analyzer.clear_session_state(session_id)


def test_schema_version_mismatch_rejection_and_validation(tmp_path: Path) -> None:
    valid_map = AttentionFeatures(
        face_detected=True,
        eyes_detected=True,
        center_offset=0.05,
        face_area_ratio=0.14,
        brightness_norm=0.55,
        audio_excess=0.0,
    ).to_feature_dict()
    arr = validate_feature_vector(valid_map, FEATURE_NAMES)
    assert arr.shape == (1, 20)

    bad_nan = dict(valid_map)
    bad_nan["ear_rolling_mean"] = math.nan
    with pytest.raises(ValueError, match="not finite"):
        validate_feature_vector(bad_nan, FEATURE_NAMES)

    # Simulate stale v1 artifact with incompatible feature schema
    stale_path = tmp_path / "stale_v1.joblib"
    from sklearn.dummy import DummyClassifier
    from sklearn.pipeline import Pipeline

    dummy_pipe = Pipeline([("clf", DummyClassifier())])
    dummy_pipe.fit([[0.0] * 13, [1.0] * 13], ["focused", "no_face"])
    joblib.dump(
        {
            "pipeline": dummy_pipe,
            "feature_schema_version": "1.0",
            "feature_names": list(FEATURE_NAMES[:13]),
        },
        stale_path,
    )
    scorer = AttentionMLScorer(
        model_path=stale_path,
        metrics_path=tmp_path / "none.json",
        confusion_matrix_path=tmp_path / "none.png",
    )
    assert scorer.is_trained_model_loaded is False
    assert scorer.load_error is not None and "mismatch" in scorer.load_error.lower()
    assert scorer.classifier_mode == "rule_baseline"


def test_dataset_consent_multipat_conditions_and_frozen_frame_dedup(
    client, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(sessions_api, "_dataset_raw_dir", lambda: tmp_path)
    headers, _ = _setup_student_session(client)

    sample_a = {
        "sample_id": "smp-0001",
        "session_id": "rec_sess_1",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "lighting_condition": "bright",
        "camera_position": "high_angle",
        "ear_left": 0.29,
        "ear_right": 0.30,
        "ear_average": 0.295,
        "yaw": 1.2,
        "pitch": 0.5,
        "roll": 0.1,
        "gaze_x": 0.02,
        "gaze_y": 0.01,
        "face_confidence": 0.92,
        "face_width": 0.34,
        "face_height": 0.41,
        "eye_closure_duration": 0.0,
        "looking_away_duration": 0.0,
        "ear_rolling_mean": 0.295,
        "ear_variation": 0.01,
        "head_movement_variation": 0.4,
        "gaze_stability": 0.92,
        "yaw_delta": 0.2,
        "pitch_delta": 0.1,
        "gaze_delta": 0.01,
        "label": "focused",
    }

    # Missing consent must be rejected with HTTP 400
    no_consent = client.post(
        "/api/v1/sessions/attention-dataset/samples",
        headers=headers,
        json={"consent_given": False, "samples": [sample_a]},
    )
    assert no_consent.status_code == 400

    # Frozen identical frame at different timestamp inside same session should be skipped as duplicate
    frozen_dup = dict(
        sample_a, sample_id="smp-0002", timestamp="2026-12-10T00:05:01.000Z"
    )
    bad_label = dict(sample_a, sample_id="smp-0003", label="unknown_lbl")
    res_p1 = client.post(
        "/api/v1/sessions/attention-dataset/samples",
        headers=headers,
        json={
            "consent_given": True,
            "participant_code": "volunteer-alpha",
            "samples": [sample_a, frozen_dup, bad_label],
        },
    )
    assert res_p1.status_code == 201, res_p1.text
    b1 = res_p1.json()
    assert b1["saved_now"] == 1
    assert b1["skipped_duplicates"] == 1
    assert b1["skipped_invalid"] == 1
    assert b1["lighting_counts"]["bright"] == 1
    assert b1["camera_position_counts"]["high_angle"] == 1

    # Second participant code gets separate anonymized hash
    sample_b = dict(
        sample_a,
        sample_id="smp-0004",
        session_id="rec_sess_2",
        lighting_condition="dim",
        camera_position="low_angle",
    )
    res_p2 = client.post(
        "/api/v1/sessions/attention-dataset/samples",
        headers=headers,
        json={"consent_given": True, "participant_code": "volunteer-beta", "samples": [sample_b]},
    )
    assert res_p2.status_code == 201, res_p2.text
    b2 = res_p2.json()
    assert b2["participants_count"] == 2
    assert b2["sessions_count"] == 2
    assert b2["lighting_counts"]["dim"] == 1


def test_four_model_grouped_training_calibration_and_baseline_comparison(tmp_path: Path) -> None:
    csv_path = tmp_path / "v2_grouped_fixture.csv"
    rng = np.random.default_rng(21)

    templates = {
        "focused": (0.30, 0.30, 0.30, 1.0, 1.0, 0.0, 0.02, 0.01, 0.93, 0.34, 0.42, 0.0, 0.0, 0.30, 0.01, 0.5, 0.92, 0.3, 0.2, 0.02),
        "looking_left": (0.27, 0.27, 0.27, -26.0, 2.0, 1.0, -0.48, 0.03, 0.90, 0.32, 0.40, 0.0, 3.0, 0.27, 0.02, 2.1, 0.65, 1.8, 0.4, 0.12),
        "looking_right": (0.27, 0.27, 0.27, 26.0, 2.0, 1.0, 0.48, 0.03, 0.90, 0.32, 0.40, 0.0, 3.0, 0.27, 0.02, 2.1, 0.65, 1.8, 0.4, 0.12),
        "looking_down": (0.23, 0.23, 0.23, 1.0, 24.0, 0.0, 0.02, 0.44, 0.89, 0.32, 0.38, 0.0, 2.5, 0.23, 0.02, 1.9, 0.70, 0.4, 2.2, 0.11),
        "looking_up": (0.29, 0.29, 0.29, 1.0, -24.0, 0.0, 0.01, -0.42, 0.89, 0.33, 0.40, 0.0, 2.2, 0.29, 0.02, 1.7, 0.72, 0.4, 2.0, 0.10),
        "eyes_closed": (0.12, 0.13, 0.125, 0.0, 2.0, 0.0, 0.0, 0.05, 0.94, 0.35, 0.42, 2.6, 0.0, 0.13, 0.01, 0.3, 0.94, 0.2, 0.2, 0.01),
        "no_face": (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 3.5, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0),
    }

    rows: list[dict[str, object]] = []
    idx = 0
    lights = ["bright", "normal", "dim"]
    cams = ["center", "low_angle", "high_angle"]
    for p_num in range(1, 8):
        pid = f"p_{p_num:02d}"
        sid = f"sess_{p_num:02d}"
        light = lights[p_num % len(lights)]
        cam = cams[p_num % len(cams)]
        for lbl, base in templates.items():
            for _ in range(3):
                idx += 1
                feats = {}
                for i, fname in enumerate(FEATURE_NAMES):
                    if lbl == "no_face":
                        val = base[i]
                    elif fname in ("yaw", "pitch", "roll", "head_movement_variation", "yaw_delta", "pitch_delta"):
                        lo_b = -90.0 if fname in ("yaw", "pitch", "roll") else 0.0
                        val = float(np.clip(base[i] + rng.normal(0.0, 1.2), lo_b, 90.0))
                    elif fname in ("eye_closure_duration", "looking_away_duration"):
                        val = float(max(0.0, base[i] + rng.normal(0.0, 0.1)))
                    elif fname in ("gaze_x", "gaze_y"):
                        val = float(np.clip(base[i] + rng.normal(0.0, 0.02), -1.0, 1.0))
                    else:
                        val = float(np.clip(base[i] + rng.normal(0.0, 0.015), 0.0, 1.0))
                    feats[fname] = round(val, 4)
                rows.append(
                    {
                        "sample_id": f"s_{idx}",
                        "participant_id": pid,
                        "session_id": sid,
                        "timestamp": f"2026-12-10T00:{idx // 60:02d}:{idx % 60:02d}.{idx:03d}Z",
                        "lighting_condition": light,
                        "camera_position": cam,
                        **feats,
                        "label": lbl,
                    }
                )

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = pycsv.DictWriter(handle, fieldnames=list(DATASET_CSV_COLUMNS))
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    processed_csv = tmp_path / "validated.csv"
    X, y, participants, sessions, lighting_arr, camera_arr, summary = validate_and_load_csv(
        csv_path, processed_out=processed_csv
    )
    assert summary["feature_schema_version"] == FEATURE_SCHEMA_VERSION

    model_out = tmp_path / "attention_rf.joblib"
    metrics_out = tmp_path / "attention_metrics.json"
    cm_out = tmp_path / "confusion_matrix.png"

    metrics = train_compare_and_evaluate(
        X,
        y,
        participants,
        sessions,
        summary,
        lighting=lighting_arr,
        camera_positions=camera_arr,
        model_out=model_out,
        metrics_out=metrics_out,
        cm_image_out=cm_out,
        random_state=42,
    )

    assert [c["model_name"] for c in metrics["model_comparison_validation"]] == [
        "RandomForestClassifier",
        "ExtraTreesClassifier",
        "CalibratedSVC",
        "GradientBoostingClassifier",
    ]
    assert "calibration" in metrics["test"]
    assert "multiclass_brier_score" in metrics["test"]["calibration"]
    assert "expected_calibration_error" in metrics["test"]["calibration"]
    assert len(metrics["test"]["by_participant"]) >= 1
    assert len(metrics["test"]["by_lighting_condition"]) >= 1
    assert len(metrics["test"]["by_camera_position"]) >= 1
    assert "rule_based_baseline_test" in metrics["baseline_and_previous_comparison"]

    loaded = AttentionMLScorer(
        model_path=model_out, metrics_path=metrics_out, confusion_matrix_path=cm_out
    )
    assert loaded.is_trained_model_loaded is True
    pred = loaded.predict(
        AttentionFeatures(
            face_detected=True,
            eyes_detected=True,
            center_offset=0.04,
            face_area_ratio=0.14,
            brightness_norm=0.55,
            audio_excess=0.0,
            ear=0.30,
            ear_left=0.30,
            ear_right=0.30,
            yaw_deg=1.0,
            pitch_deg=1.0,
            face_width=0.34,
            face_height=0.42,
        )
    )
    assert pred.predicted_class == "focused"
    assert pred.inference_latency_ms >= 0.0
    assert pred.feature_schema_version == FEATURE_SCHEMA_VERSION
