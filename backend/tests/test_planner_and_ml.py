import csv
from datetime import date, timedelta
from pathlib import Path

import joblib
import numpy as np

from app.services.planner_ml_service import (
    PLANNER_DATASET_COLUMNS,
    PLANNER_FEATURE_NAMES,
    PlannerMLService,
)
from ml.train_planner_models import train_planner_suite, validate_and_load_planner_csv
from conftest import register_verified_student


def _to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def test_exam_planner_prioritizes_weak_subject_and_reschedules_missed(client):
    token = register_verified_student(
        client,
        {"email": "planner@example.com", "password": "Password123!", "full_name": "Planner User"},
    )["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    weak_subj = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "Organic Chemistry", "is_weak": True, "manual_priority": 5},
    ).json()
    strong_subj = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "English", "is_weak": False, "manual_priority": 1},
    ).json()

    client.post(
        "/api/v1/student/topics",
        headers=headers,
        json={
            "subject_id": weak_subj["id"],
            "title": "Reaction Mechanisms",
            "chapter_name": "Alkanes & Alkenes",
            "estimated_minutes": 60,
            "difficulty": 5,
            "is_weak": True,
        },
    )
    client.post(
        "/api/v1/student/topics",
        headers=headers,
        json={
            "subject_id": strong_subj["id"],
            "title": "Essay Structure",
            "chapter_name": "Composition",
            "estimated_minutes": 30,
            "difficulty": 2,
            "is_weak": False,
        },
    )

    today = date.today()
    exam_res = client.post(
        "/api/v1/planner/exams",
        headers=headers,
        json={
            "subject_id": weak_subj["id"],
            "title": "Chemistry Midterm",
            "exam_date": (today + timedelta(days=5)).isoformat(),
            "target_score": 90,
        },
    )
    assert exam_res.status_code == 201

    plan_res = client.post(
        "/api/v1/planner/generate",
        headers=headers,
        json={"start_date": today.isoformat(), "horizon_days": 5, "daily_budget_minutes": 120},
    )
    assert plan_res.status_code == 200
    body = plan_res.json()
    assert body["generated_count"] == 2
    assert body["prioritized_subjects"][0]["name"] == "Organic Chemistry"

    # Create a missed task in the past and reschedule it
    past_task = client.post(
        "/api/v1/student/tasks",
        headers=headers,
        json={
            "subject_id": weak_subj["id"],
            "title": "Overdue Revision",
            "scheduled_date": (today - timedelta(days=2)).isoformat(),
            "planned_duration_minutes": 40,
        },
    )
    assert past_task.status_code == 201

    resched = client.post("/api/v1/planner/reschedule-missed", headers=headers)
    assert resched.status_code == 200
    assert resched.json()["rescheduled_count"] == 1
    assert resched.json()["tasks"][0]["status"] == "rescheduled"
    assert resched.json()["tasks"][0]["scheduled_date"] >= today.isoformat()

    rem = client.post("/api/v1/planner/send-reminders", headers=headers)
    assert rem.status_code == 200
    assert rem.json()["tasks_notified"] >= 1


def test_ml_planner_predictions_conflict_free_timetable_mock_adaptation_and_tasks(client):
    token = register_verified_student(
        client,
        {"email": "mlplanner@example.com", "password": "Password123!", "full_name": "ML Planner"},
    )["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create two subjects: one with missing previous marks, one with high inputs
    math = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={
            "name": "Mathematics",
            "is_weak": False,
            "manual_priority": 4,
            "total_syllabus_units": 12,
            "completed_syllabus_pct": 40.0,
            "confidence_rating": 2,
            "revision_required_count": 3,
        },
    ).json()
    hist = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={
            "name": "History",
            "is_weak": False,
            "manual_priority": 2,
            "total_syllabus_units": 8,
            "completed_syllabus_pct": 85.0,
            "previous_exam_marks": 88.0,
            "confidence_rating": 5,
            "revision_required_count": 1,
        },
    ).json()

    today = date.today()
    exam_math = client.post(
        "/api/v1/planner/exams",
        headers=headers,
        json={"subject_id": math["id"], "title": "Math Finals", "exam_date": (today + timedelta(days=6)).isoformat()},
    ).json()

    # Generate conflict-free timetable with revision intervals enabled
    gen = client.post(
        "/api/v1/planner/generate",
        headers=headers,
        json={
            "start_date": today.isoformat(),
            "horizon_days": 5,
            "daily_budget_minutes": 180,
            "preferred_start_hour": 16,
            "sleep_start_hour": 22,
            "break_minutes": 10,
            "replace_pending": True,
            "include_revision_slots": True,
        },
    )
    assert gen.status_code == 200, gen.text
    tasks = gen.json()["tasks"]
    assert len(tasks) >= 3
    assert any(t["task_kind"] == "revision" for t in tasks)

    # Verify ZERO time overlaps on the same scheduled_date and breaks preserved
    by_day: dict[str, list[tuple[int, int]]] = {}
    for t in tasks:
        s = _to_min(t["start_time_str"])
        e = _to_min(t["end_time_str"])
        assert e > s
        assert e <= 22 * 60
        by_day.setdefault(t["scheduled_date"], []).append((s, e))
    for day, intervals in by_day.items():
        intervals.sort()
        for idx in range(len(intervals) - 1):
            assert intervals[idx][1] + 10 <= intervals[idx + 1][0], f"Overlap on {day}: {intervals}"

    # 2. Log a low mock test -> triggers adaptive weak classification & revised schedule
    mock_res = client.post(
        "/api/v1/planner/mock-tests",
        headers=headers,
        json={
            "subject_id": math["id"],
            "title": "Math Mock 1",
            "score": 38,
            "max_score": 100,
            "auto_regenerate_timetable": True,
        },
    )
    assert mock_res.status_code == 201, mock_res.text
    m_data = mock_res.json()
    assert m_data["updated_subject"]["proficiency_label"] == "Weak"
    assert m_data["updated_subject"]["predicted_marks"] < 55.0
    assert m_data["regenerated_tasks_count"] >= 2

    # 3. Exam-date change + regenerate
    patch_exam = client.patch(
        f"/api/v1/planner/exams/{exam_math['id']}",
        headers=headers,
        json={"exam_date": (today + timedelta(days=4)).isoformat()},
    )
    assert patch_exam.status_code == 200
    assert patch_exam.json()["exam_date"] == (today + timedelta(days=4)).isoformat()

    # 4. Task actions: completed (revision increments revisions_completed), skipped, rescheduled
    dash = client.get("/api/v1/planner/dashboard", headers=headers).json()
    rev_task = next(t for t in dash["timetable"] if t["task_kind"] == "revision" and t["subject_id"] == math["id"])
    study_task = next(t for t in dash["timetable"] if t["task_kind"] == "study")

    comp = client.patch(f"/api/v1/student/tasks/{rev_task['id']}", headers=headers, json={"status": "completed"})
    assert comp.status_code == 200
    assert comp.json()["status"] == "completed"

    skip = client.patch(f"/api/v1/student/tasks/{study_task['id']}", headers=headers, json={"status": "skipped"})
    assert skip.status_code == 200
    assert skip.json()["status"] == "skipped"

    dash2 = client.get("/api/v1/planner/dashboard", headers=headers).json()
    math_after = next(s for s in dash2["subjects"] if s["subject_id"] == math["id"])
    assert math_after["revisions_completed"] == 1
    assert "Mathematics" in dash2["weak_subjects"]
    assert "History" in dash2["strong_subjects"]

    # 5. Consent required for anonymized performance contribution
    no_consent = client.post(
        "/api/v1/planner/ml/contribute",
        headers=headers,
        json={"consent_given": False, "subject_id": math["id"], "final_exam_marks": 62.0},
    )
    assert no_consent.status_code == 400


def test_planner_ml_training_comparison_and_fallback(tmp_path: Path) -> None:
    csv_path = tmp_path / "planner_fixture.csv"
    rng = np.random.default_rng(77)

    rows: list[dict[str, object]] = []
    idx = 0
    for p_num in range(1, 10):
        pid = f"p_{p_num:02d}"
        for pattern in ("Weak", "Average", "Strong"):
            for _ in range(2):
                idx += 1
                if pattern == "Weak":
                    comp = float(rng.uniform(15, 45))
                    prev_m = float(rng.uniform(25, 48))
                    mock_l = float(rng.uniform(28, 50))
                    diff = 5
                    conf = 2
                    att = float(rng.uniform(45, 65))
                    final_m = float(np.clip(0.55 * mock_l + 0.35 * prev_m + 0.1 * comp, 15, 52))
                elif pattern == "Average":
                    comp = float(rng.uniform(48, 72))
                    prev_m = float(rng.uniform(55, 72))
                    mock_l = float(rng.uniform(56, 73))
                    diff = 3
                    conf = 3
                    att = float(rng.uniform(66, 82))
                    final_m = float(np.clip(0.55 * mock_l + 0.35 * prev_m + 0.1 * comp, 56, 74))
                else:
                    comp = float(rng.uniform(76, 98))
                    prev_m = float(rng.uniform(76, 95))
                    mock_l = float(rng.uniform(78, 97))
                    diff = 2
                    conf = 5
                    att = float(rng.uniform(82, 97))
                    final_m = float(np.clip(0.55 * mock_l + 0.35 * prev_m + 0.1 * comp, 76, 98))

                rows.append(
                    {
                        "record_id": f"rec_{idx}",
                        "participant_id": pid,
                        "recorded_at": "2026-12-10T00:00:00Z",
                        "completed_syllabus_pct": round(comp, 2),
                        "total_syllabus_units": 10,
                        "previous_exam_marks": round(prev_m, 2),
                        "latest_mock_pct": round(mock_l, 2),
                        "avg_mock_pct": round((mock_l + prev_m) / 2, 2),
                        "mock_trend": round(mock_l - prev_m, 2),
                        "difficulty": diff,
                        "confidence_rating": conf,
                        "avg_attention_score": round(att, 2),
                        "final_exam_marks": round(final_m, 2),
                        "proficiency_class": pattern,
                    }
                )

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(PLANNER_DATASET_COLUMNS))
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    X, y_marks, y_prof, groups, summary = validate_and_load_planner_csv(csv_path)
    model_out = tmp_path / "planner_models.joblib"
    metrics_out = tmp_path / "planner_metrics.json"
    metrics = train_planner_suite(
        X, y_marks, y_prof, groups, summary, model_out=model_out, metrics_out=metrics_out
    )

    assert len(metrics["regression_comparison_val"]) == 3
    assert len(metrics["classification_comparison_val"]) == 2
    assert "cluster_labels" in metrics["clustering"]

    svc = PlannerMLService(model_path=model_out, metrics_path=metrics_out)
    assert svc.is_trained is True
    pred = svc.predict_subject(
        completed_syllabus_pct=88.0,
        total_syllabus_units=10,
        previous_exam_marks=84.0,
        latest_mock_pct=89.0,
        avg_mock_pct=86.5,
        mock_trend=5.0,
        difficulty=2,
        confidence_rating=5,
        avg_attention_score=88.0,
        is_weak_flag=False,
        revisions_completed=2,
        revision_required_count=2,
    )
    assert pred.prediction_source == "Trained ML Pipeline"
    assert pred.proficiency_label == "Strong"
    assert pred.predicted_marks >= 70.0

    # Schema mismatch fallback check
    stale = tmp_path / "stale.joblib"
    joblib.dump({"schema_version": "0.1", "feature_names": list(PLANNER_FEATURE_NAMES[:4])}, stale)
    svc_stale = PlannerMLService(model_path=stale, metrics_path=metrics_out)
    assert svc_stale.is_trained is False
    assert svc_stale.load_error is not None
