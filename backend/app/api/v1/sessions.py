import csv
from datetime import date, datetime, timezone
import hashlib
import logging
from pathlib import Path
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_student
from app.models.academic import Subject, Topic
from app.models.session import (
    AttentionSample,
    DistractionEvent,
    SessionStatus,
    StudentGazeCalibration,
    StudySession,
)
from app.models.user import ParentStudentLink, StudentProfile, User
from app.schemas.session import (
    AttentionConfigOut,
    AttentionFrameRequest,
    AttentionModelStatusOut,
    AttentionSampleOut,
    DatasetBatchSaveRequest,
    DatasetSummaryOut,
    DistractionEventOut,
    FocusViolationOut,
    FocusViolationRequest,
    SessionAttentionReportOut,
    SessionDetailOut,
    SessionEndRequest,
    SessionOut,
    SessionStartRequest,
    SessionSummaryOut,
)
from app.services.email_service import send_session_report_to_parents
from app.services.ml_service import (
    ATTENTION_CLASSES,
    CONFUSION_MATRIX_PATH,
    DATASET_CSV_COLUMNS,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    attention_scorer,
    extract_normalized_feature_dict,
    validate_feature_vector,
)
from app.services.vision_service import (
    ATTENTION_DISCLAIMER,
    CalibrationProfile,
    DISTRACTED_STATES,
    vision_analyzer,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])
logger = logging.getLogger(__name__)

ATTENTION_DISTRACTION_THRESHOLD = 45.0


def _dataset_raw_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "ml" / "datasets" / "raw"


def _anonymized_participant_id(user_id: UUID, participant_code: str | None = None) -> str:
    seed = f"{user_id}:{participant_code.strip().lower()}" if participant_code and participant_code.strip() else str(user_id)
    return "p_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]


def _inspect_raw_dataset(raw_dir: Path, participant_id: str) -> dict:
    class_counts: dict[str, int] = {lbl: 0 for lbl in ATTENTION_CLASSES}
    participant_counts: dict[str, int] = {}
    session_counts: dict[str, int] = {}
    lighting_counts: dict[str, int] = {}
    camera_position_counts: dict[str, int] = {}
    total = 0

    if raw_dir.is_dir():
        for csv_file in sorted(raw_dir.glob("*.csv")):
            try:
                with csv_file.open("r", encoding="utf-8", newline="") as handle:
                    reader = csv.DictReader(handle)
                    for row in reader:
                        lbl = str(row.get("label") or "").strip().lower()
                        if lbl not in class_counts:
                            continue
                        total += 1
                        class_counts[lbl] += 1
                        sid = str(row.get("session_id") or "").strip()
                        pid = str(row.get("participant_id") or "").strip()
                        light = str(row.get("lighting_condition") or "normal").strip().lower()
                        cam = str(row.get("camera_position") or "center").strip().lower()
                        if sid:
                            session_counts[sid] = session_counts.get(sid, 0) + 1
                        if pid:
                            participant_counts[pid] = participant_counts.get(pid, 0) + 1
                        lighting_counts[light] = lighting_counts.get(light, 0) + 1
                        camera_position_counts[cam] = camera_position_counts.get(cam, 0) + 1
            except Exception:
                continue

    non_zero = [c for c in class_counts.values() if c > 0]
    imbalance_ratio = round(max(non_zero) / min(non_zero), 2) if len(non_zero) >= 2 else None
    imbalance_warning = (
        f"Class imbalance ratio {imbalance_ratio}:1 across populated classes."
        if imbalance_ratio and imbalance_ratio >= 2.0
        else None
    )

    return {
        "participant_id": participant_id,
        "total_samples": total,
        "sessions_count": len(session_counts),
        "participants_count": len(participant_counts),
        "class_counts": class_counts,
        "participant_counts": participant_counts,
        "session_counts": session_counts,
        "lighting_counts": lighting_counts,
        "camera_position_counts": camera_position_counts,
        "imbalance_ratio": imbalance_ratio,
        "imbalance_warning": imbalance_warning,
        "target_samples_per_class": 1000,
        "raw_file_path": str(raw_dir / "collected_samples.csv"),
    }


@router.get("/attention-config", response_model=AttentionConfigOut)
def get_attention_config():
    """Return active attention thresholds, model mode, supported classes, and disclaimer."""
    t = attention_scorer.thresholds
    return AttentionConfigOut(
        classifier_mode=attention_scorer.classifier_mode,
        model_status=attention_scorer.model_status_label,
        selected_model_name=attention_scorer.selected_model_name,
        model_version=attention_scorer.model_version,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        confidence_threshold=t.confidence_threshold,
        vision_backend=vision_analyzer.vision_backend_name,
        ear_closed_threshold=t.ear_closed_threshold,
        yaw_away_deg=t.yaw_away_deg,
        pitch_down_deg=t.pitch_down_deg,
        gaze_away_threshold=t.gaze_away_threshold,
        eye_closed_alert_seconds=t.eye_closed_alert_seconds,
        look_away_alert_seconds=t.look_away_alert_seconds,
        warning_cooldown_seconds=t.warning_cooldown_seconds,
        ema_alpha=t.ema_alpha,
        supported_classes=list(ATTENTION_CLASSES),
        bands={
            "focused": "80-100",
            "partially_attentive": "50-79",
            "distracted": "0-49",
        },
        disclaimer=ATTENTION_DISCLAIMER,
    )


@router.get("/attention-model/status", response_model=AttentionModelStatusOut)
def get_attention_model_status():
    """Return current ML model status, version, dataset counts, and untouched test evaluation metrics."""
    status_data = attention_scorer.get_model_status()
    status_data["disclaimer"] = ATTENTION_DISCLAIMER
    return AttentionModelStatusOut(**status_data)


@router.get("/attention-model/confusion-matrix")
def get_attention_model_confusion_matrix():
    """Return saved test-set confusion matrix image when trained model evaluation exists."""
    cm_path = attention_scorer.confusion_matrix_path or CONFUSION_MATRIX_PATH
    if not cm_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Confusion matrix image not available until a real labeled model has been trained.",
        )
    return FileResponse(cm_path, media_type="image/png", filename="confusion_matrix.png")


@router.get("/attention-dataset/summary", response_model=DatasetSummaryOut)
def get_attention_dataset_summary(student: User = Depends(require_student)):
    """Return anonymized dataset collection summary and class distribution."""
    raw_dir = _dataset_raw_dir()
    pid = _anonymized_participant_id(student.id)
    return DatasetSummaryOut(**_inspect_raw_dataset(raw_dir, pid))


@router.post("/attention-dataset/samples", response_model=DatasetSummaryOut, status_code=status.HTTP_201_CREATED)
def save_attention_dataset_samples(
    payload: DatasetBatchSaveRequest,
    student: User = Depends(require_student),
):
    """Validate consent & labeled v2 feature samples without storing personal names."""
    if not payload.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit participant consent is required before storing dataset samples.",
        )

    raw_dir = _dataset_raw_dir()
    raw_dir.mkdir(parents=True, exist_ok=True)
    target_csv = raw_dir / "collected_samples.csv"
    pid = _anonymized_participant_id(student.id, payload.participant_code)

    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    prev_sig_by_session: dict[tuple[str, str], tuple[float, float, float, float, float]] = {}
    file_exists = target_csv.is_file()
    if file_exists:
        with target_csv.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("sample_id"):
                    seen_ids.add(str(row["sample_id"]))
                if row.get("session_id") and row.get("timestamp") and row.get("label"):
                    seen_keys.add(
                        (str(row["session_id"]), str(row["timestamp"]), str(row["label"]).strip().lower())
                    )

    accepted_rows: list[dict[str, object]] = []
    skipped_dups = 0
    skipped_invalid = 0

    for item in payload.samples:
        lbl = item.label.strip().lower()
        if lbl not in ATTENTION_CLASSES:
            skipped_invalid += 1
            continue
        if lbl != "no_face" and item.face_confidence <= 0.0:
            skipped_invalid += 1
            continue
        if item.sample_id in seen_ids:
            skipped_dups += 1
            continue
        dedup = (item.session_id, item.timestamp, lbl)
        if dedup in seen_keys:
            skipped_dups += 1
            continue

        try:
            feats = extract_normalized_feature_dict(
                ear_left=item.ear_left,
                ear_right=item.ear_right,
                ear_average=item.ear_average,
                yaw=item.yaw,
                pitch=item.pitch,
                roll=item.roll,
                gaze_x=item.gaze_x,
                gaze_y=item.gaze_y,
                face_confidence=item.face_confidence,
                face_width=item.face_width,
                face_height=item.face_height,
                eye_closure_duration=item.eye_closure_duration,
                looking_away_duration=item.looking_away_duration,
                ear_rolling_mean=item.ear_rolling_mean,
                ear_variation=item.ear_variation,
                head_movement_variation=item.head_movement_variation,
                gaze_stability=item.gaze_stability,
                yaw_delta=item.yaw_delta,
                pitch_delta=item.pitch_delta,
                gaze_delta=item.gaze_delta,
            )
            validate_feature_vector(feats, FEATURE_NAMES)
        except ValueError:
            skipped_invalid += 1
            continue

        # Reject repeated identical frozen-camera frames for face-present classes
        if lbl != "no_face":
            sig = (
                round(feats["ear_average"], 4),
                round(feats["yaw"], 2),
                round(feats["pitch"], 2),
                round(feats["gaze_x"], 4),
                round(feats["gaze_y"], 4),
            )
            if prev_sig_by_session.get((item.session_id, lbl)) == sig:
                skipped_dups += 1
                continue
            prev_sig_by_session[(item.session_id, lbl)] = sig

        seen_ids.add(item.sample_id)
        seen_keys.add(dedup)
        row_dict: dict[str, object] = {
            "sample_id": item.sample_id,
            "participant_id": pid,
            "session_id": item.session_id.strip(),
            "timestamp": item.timestamp.strip(),
            "lighting_condition": item.lighting_condition,
            "camera_position": item.camera_position,
            **feats,
            "label": lbl,
        }
        accepted_rows.append(row_dict)

    if accepted_rows:
        write_header = not file_exists or target_csv.stat().st_size == 0
        with target_csv.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(DATASET_CSV_COLUMNS))
            if write_header:
                writer.writeheader()
            for r in accepted_rows:
                writer.writerow(r)

    summary = _inspect_raw_dataset(raw_dir, pid)
    summary["saved_now"] = len(accepted_rows)
    summary["skipped_duplicates"] = skipped_dups
    summary["skipped_invalid"] = skipped_invalid
    return DatasetSummaryOut(**summary)


@router.get("", response_model=list[SessionOut])
def list_sessions(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(StudySession)
        .where(StudySession.student_id == student.id)
        .order_by(StudySession.started_at.desc())
    ).all()
    return [SessionOut.model_validate(r) for r in rows]


@router.post("/start", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def start_session(
    payload: SessionStartRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    subject = db.scalar(
        select(Subject).where(Subject.id == payload.subject_id, Subject.student_id == student.id)
    )
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    if payload.topic_id is not None:
        topic = db.scalar(
            select(Topic).where(Topic.id == payload.topic_id, Topic.student_id == student.id)
        )
        if topic is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")

    session = StudySession(
        student_id=student.id,
        subject_id=subject.id,
        topic_id=payload.topic_id,
        chapter_name=payload.chapter_name.strip(),
        scheduled_date=payload.scheduled_date,
        planned_duration_minutes=payload.planned_duration_minutes,
        lock_mode_requested=payload.lock_mode_requested,
        lock_mode_actual=payload.lock_mode_actual,
        status=SessionStatus.ACTIVE,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return SessionOut.model_validate(session)


@router.post("/{session_id}/attention", response_model=AttentionSampleOut)
def record_attention_sample(
    session_id: UUID,
    payload: AttentionFrameRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    endpoint_t0 = time.perf_counter()
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    if session.status != SessionStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Study session is no longer active"
        )

    cal_row = db.scalar(
        select(StudentGazeCalibration).where(StudentGazeCalibration.student_id == student.id)
    )
    cal_profile = (
        CalibrationProfile(
            calibration_version=cal_row.calibration_version,
            baseline_gaze_x=cal_row.baseline_gaze_x,
            baseline_gaze_y=cal_row.baseline_gaze_y,
            left_gaze_x=cal_row.left_gaze_x,
            right_gaze_x=cal_row.right_gaze_x,
            up_gaze_y=cal_row.up_gaze_y,
            down_gaze_y=cal_row.down_gaze_y,
            baseline_yaw_deg=cal_row.baseline_yaw_deg,
            baseline_pitch_deg=cal_row.baseline_pitch_deg,
            yaw_threshold_deg=cal_row.yaw_threshold_deg,
            pitch_down_threshold_deg=cal_row.pitch_down_threshold_deg,
            pitch_up_threshold_deg=cal_row.pitch_up_threshold_deg,
            ear_open_baseline=cal_row.ear_open_baseline,
            ear_closed_threshold=cal_row.ear_closed_threshold,
        )
        if cal_row is not None
        else None
    )

    if payload.local_metrics is not None:
        lm = payload.local_metrics
        analysis = vision_analyzer.analyze_local_metrics(
            face_count=lm.face_count,
            ear=lm.ear,
            ear_left=lm.ear_left,
            ear_right=lm.ear_right,
            yaw_deg=lm.yaw_deg,
            pitch_deg=lm.pitch_deg,
            roll_deg=lm.roll_deg,
            gaze_direction=lm.gaze_direction,
            gaze_offset=lm.gaze_offset,
            gaze_x=lm.gaze_x,
            gaze_y=lm.gaze_y,
            center_offset=lm.center_offset,
            face_confidence=lm.face_confidence,
            face_width=lm.face_width,
            face_height=lm.face_height,
            audio_level_db=payload.audio_level_db,
            camera_permission_granted=payload.camera_permission_granted,
            look_away_seconds=lm.look_away_seconds,
            eye_closed_seconds=lm.eye_closed_seconds,
            left_iris=lm.left_iris,
            right_iris=lm.right_iris,
            ear_rolling_mean=lm.ear_rolling_mean,
            ear_variation=lm.ear_variation,
            head_movement_variation=lm.head_movement_variation,
            gaze_stability=lm.gaze_stability,
            yaw_delta=lm.yaw_delta,
            pitch_delta=lm.pitch_delta,
            gaze_delta=lm.gaze_delta,
            brightness_norm=lm.brightness_norm,
            vision_backend=lm.vision_backend,
            calibration=cal_profile,
            session_id=str(session.id),
        )
    else:
        analysis = vision_analyzer.analyze_frame(
            frame_base64=payload.frame_base64,
            audio_level_db=payload.audio_level_db,
            camera_permission_granted=payload.camera_permission_granted,
            session_id=str(session.id),
        )

    raw_distracted = (
        analysis.attention_score < ATTENTION_DISTRACTION_THRESHOLD
        or analysis.state_label in DISTRACTED_STATES
    )
    # Never trigger false distraction alerts on temporary frame/camera/lighting/unknown/low-confidence states
    non_alert_states = {
        "invalid_frame",
        "camera_unavailable",
        "camera_blocked",
        "camera_error",
        "low_light",
        "low_confidence",
        "unknown",
    }
    is_distracted = (
        raw_distracted
        and analysis.state_label not in non_alert_states
        and not (
            analysis.uncertain_prediction and analysis.state_label not in {"no_face", "multiple_faces"}
        )
    )

    tracker = vision_analyzer.apply_session_smoothing_and_cooldown(
        session_id=str(session.id),
        analysis=analysis,
        is_distracted=is_distracted,
        cooldown_seconds=payload.cooldown_seconds,
        min_look_away_seconds=payload.min_look_away_seconds,
        min_eye_closed_seconds=payload.min_eye_closed_seconds,
        min_no_face_seconds=payload.min_no_face_seconds,
    )

    merged_features = dict(analysis.features)
    merged_features.update(
        {
            "smoothed_score": tracker["smoothed_score"],
            "smoothed_class": tracker["smoothed_class"],
            "attention_band": tracker["attention_band"],
            "focused_seconds": tracker["focused_seconds"],
            "distracted_seconds": tracker["distracted_seconds"],
            "look_away_seconds": tracker["look_away_seconds"],
            "eye_closed_seconds": tracker["eye_closed_seconds"],
            "calibration_version": cal_row.calibration_version if cal_row else None,
        }
    )

    sample = AttentionSample(
        session_id=session.id,
        attention_score=analysis.attention_score,
        state_label=analysis.state_label,
        face_detected=analysis.face_detected,
        eyes_detected=analysis.eyes_detected,
        center_offset=analysis.center_offset,
        audio_level_db=payload.audio_level_db,
        gaze_state=analysis.gaze_direction,
        head_pose_state=analysis.head_pose_status,
        detection_confidence=analysis.prediction_confidence if analysis.prediction_confidence is not None else analysis.face_confidence,
        calibration_version=cal_row.calibration_version if cal_row else None,
        model_version=analysis.model_version,
        features_json=merged_features,
    )
    db.add(sample)

    warning_level = 0
    beep_triggered = False
    warning_message: str | None = None

    effective_distracted = bool(tracker.get("is_distracted_effective", is_distracted))

    if analysis.state_label == "focused":
        open_event = db.scalar(
            select(DistractionEvent)
            .where(DistractionEvent.session_id == session.id, DistractionEvent.ended_at.is_(None))
            .order_by(DistractionEvent.occurred_at.desc())
        )
        if open_event is not None:
            open_event.ended_at = datetime.now(timezone.utc)

    if effective_distracted and tracker["emit_warning"]:
        links = list(
            db.scalars(
                select(ParentStudentLink).where(ParentStudentLink.student_id == student.id)
            ).all()
        )
        beep_threshold = (
            min(link.distraction_alert_threshold for link in links) if links else 3
        )
        beep_allowed = (
            any(link.notify_on_distraction_beep for link in links) if links else True
        )
        # Do not count brief missing face unless sustained >= min_no_face_seconds
        if analysis.state_label != "no_face" or payload.min_no_face_seconds == 0.0 or tracker["look_away_seconds"] >= payload.min_no_face_seconds:
            session.distraction_count += 1
        session.warning_count += 1
        warning_level = int(tracker.get("active_warning_level") or min(3, session.warning_count))

        since_beep = (time.monotonic() - tracker["last_beep_ts"]) if tracker["last_beep_ts"] > 0 else 1e9
        if payload.beep_on_warning:
            beep_triggered = beep_allowed and (since_beep >= 2.0)
        else:
            beep_ready = (session.warning_count == beep_threshold) or (since_beep >= 15.0)
            beep_triggered = beep_allowed and (session.warning_count >= beep_threshold) and beep_ready
        if beep_triggered:
            session.beep_count += 1
            vision_analyzer.mark_beep_emitted(str(session.id))

        warning_message = vision_analyzer._warning_for_state(
            analysis.state_label, analysis.head_pose_status, warning_level
        )

        reason = payload.client_reason or f"Attention state: {analysis.state_label}"
        now_evt = datetime.now(timezone.utc)
        db.add(
            DistractionEvent(
                session_id=session.id,
                reason=reason[:200],
                warning_level=warning_level,
                beep_triggered=beep_triggered,
                attention_score=analysis.attention_score,
                started_at=now_evt,
                calibration_version=cal_row.calibration_version if cal_row else None,
                model_version=analysis.model_version,
            )
        )
    elif effective_distracted and tracker["cooldown_active"]:
        warning_message = f"Cooldown active ({analysis.state_label}) — no duplicate alert emitted."
    elif tracker.get("gate_notice"):
        warning_message = str(tracker["gate_notice"])

    db.flush()
    avg_score = db.scalar(
        select(func.avg(AttentionSample.attention_score)).where(
            AttentionSample.session_id == session.id
        )
    )
    if avg_score is not None:
        session.average_attention_score = round(float(avg_score), 2)

    db.commit()
    db.refresh(sample)
    db.refresh(session)
    analysis_ms = round((time.perf_counter() - endpoint_t0) * 1000.0, 2)
    logger.info(
        "[Attention] session=%s state=%s face_count=%s vision_ms=%s total_ms=%s",
        session.id,
        analysis.state_label,
        analysis.face_count,
        analysis.features.get("vision_analysis_ms"),
        analysis_ms,
    )

    # Dispatch privacy-safe attention alert on level-3 escalation (if enabled in user prefs)
    if warning_level >= 3 and beep_triggered:
        try:
            from app.services.fcm_service import send_push_to_user

            send_push_to_user(
                db=db,
                user_id=student.id,
                title="EyeLock Focus Reminder",
                body="Sustained distraction detected during your active study session.",
                category="attention_alert",
            )
            parent_links = list(
                db.scalars(
                    select(ParentStudentLink).where(ParentStudentLink.student_id == student.id)
                ).all()
            )
            for plink in parent_links:
                send_push_to_user(
                    db=db,
                    user_id=plink.parent_id,
                    title="Student Attention Alert",
                    body="A repeated distraction alert occurred during an active study session.",
                    category="attention_alert",
                )
        except Exception:
            pass

    return AttentionSampleOut(
        id=sample.id,
        session_id=session.id,
        recorded_at=sample.recorded_at,
        attention_score=sample.attention_score,
        smoothed_score=tracker["smoothed_score"],
        attention_band=tracker["attention_band"],
        state_label=sample.state_label,
        predicted_class=analysis.predicted_class,
        prediction_confidence=analysis.prediction_confidence,
        uncertain_prediction=analysis.uncertain_prediction,
        class_probabilities=analysis.class_probabilities,
        model_status=analysis.model_status,
        model_version=analysis.model_version,
        feature_schema_version=analysis.feature_schema_version,
        inference_latency_ms=analysis.inference_latency_ms,
        ear_rolling_mean=analysis.ear_rolling_mean,
        ear_variation=analysis.ear_variation,
        head_movement_variation=analysis.head_movement_variation,
        gaze_stability=analysis.gaze_stability,
        face_detected=sample.face_detected,
        face_count=analysis.face_count,
        eyes_detected=sample.eyes_detected,
        eye_aspect_ratio=analysis.eye_aspect_ratio,
        ear_left=analysis.ear_left,
        ear_right=analysis.ear_right,
        eye_status=analysis.eye_status,
        center_offset=sample.center_offset,
        audio_level_db=sample.audio_level_db,
        head_pose_status=analysis.head_pose_status,
        head_yaw_deg=analysis.head_yaw_deg,
        head_pitch_deg=analysis.head_pitch_deg,
        head_roll_deg=analysis.head_roll_deg,
        gaze_x=analysis.gaze_x,
        gaze_y=analysis.gaze_y,
        face_width=analysis.face_width,
        face_height=analysis.face_height,
        face_confidence=analysis.face_confidence,
        gaze_direction=analysis.gaze_direction,
        look_away_seconds=tracker["look_away_seconds"],
        eye_closed_seconds=tracker["eye_closed_seconds"],
        cooldown_active=tracker["cooldown_active"],
        classifier_mode=attention_scorer.classifier_mode,
        disclaimer=ATTENTION_DISCLAIMER,
        warning_level=warning_level,
        beep_triggered=beep_triggered,
        warning_message=warning_message,
        distraction_count=session.distraction_count,
        warning_count=session.warning_count,
        beep_count=session.beep_count,
        calibration_version=cal_row.calibration_version if cal_row else None,
        calibrated=cal_row is not None,
        focused_seconds=tracker.get("focused_seconds", 0.0),
        distracted_seconds=tracker.get("distracted_seconds", 0.0),
        analysis_ms=analysis_ms,
    )


_FOCUS_LOCK_PREFIX = "focus_lock:"
_FOCUS_CATEGORY_LABELS = {
    "tab_switch": "Switched away from the study browser tab",
    "window_blur": "Browser window lost focus to another application",
    "fullscreen_exit": "Exited full-screen study mode",
    "browser_minimized": "Browser window was minimized",
    "camera_interrupted": "Camera stream was interrupted or permission was lost",
}


def _extract_focus_category(reason: str | None) -> str | None:
    text = str(reason or "").strip()
    if not text.startswith(_FOCUS_LOCK_PREFIX):
        return None
    rest = text[len(_FOCUS_LOCK_PREFIX) :]
    cat = rest.split(":", 1)[0].strip()
    return cat or "focus_event"


@router.post("/{session_id}/focus-violation", response_model=FocusViolationOut)
def record_focus_violation(
    session_id: UUID,
    payload: FocusViolationRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Record a categorized web focus-lock interruption cleanly with server-side burst deduplication."""
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")
    if session.status != SessionStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot record focus interruption on an already completed session",
        )

    evt_time = payload.occurred_at or datetime.now(timezone.utc)
    if evt_time.tzinfo is None:
        evt_time = evt_time.replace(tzinfo=timezone.utc)

    existing_events = list(
        db.scalars(
            select(DistractionEvent)
            .where(DistractionEvent.session_id == session.id)
            .order_by(DistractionEvent.occurred_at.asc())
        ).all()
    )
    focus_events = [e for e in existing_events if str(e.reason or "").startswith(_FOCUS_LOCK_PREFIX)]

    links = list(
        db.scalars(
            select(ParentStudentLink).where(ParentStudentLink.student_id == student.id)
        ).all()
    )
    effective_threshold = payload.warning_threshold
    if links:
        effective_threshold = max(
            1,
            min(payload.warning_threshold, *(int(l.distraction_alert_threshold) for l in links)),
        )

    clean_detail = payload.detail.strip()
    reason_str = (
        f"{_FOCUS_LOCK_PREFIX}{payload.event_category}:{clean_detail}"
        if clean_detail
        else f"{_FOCUS_LOCK_PREFIX}{payload.event_category}"
    )[:200]
    model_tag = f"fl:{payload.client_event_id.strip()[:56]}" if payload.client_event_id else "focus_lock"

    # Reject exact duplicate offline/retry client event IDs
    if payload.client_event_id and any(ev.model_version == model_tag for ev in focus_events):
        return FocusViolationOut(
            recorded=False,
            deduplicated=True,
            session_id=session.id,
            event_category=payload.event_category,
            reason=reason_str,
            occurred_at=evt_time,
            focus_violation_count=len(focus_events),
            session_warning_count=session.warning_count,
            threshold_reached=len(focus_events) >= effective_threshold,
            warning_threshold=effective_threshold,
            parent_notified=False,
            warning_message=f"Duplicate event ignored ({_FOCUS_CATEGORY_LABELS.get(payload.event_category, payload.event_category)}).",
        )

    # Burst deduplication: browsers often emit blur immediately before visibilitychange/minimize
    if focus_events:
        last_ev = focus_events[-1]
        last_ts = last_ev.occurred_at
        if last_ts.tzinfo is None:
            last_ts = last_ts.replace(tzinfo=timezone.utc)
        delta_s = abs((evt_time - last_ts).total_seconds())
        last_cat = _extract_focus_category(last_ev.reason)

        if delta_s <= 2.0 and last_cat == payload.event_category:
            return FocusViolationOut(
                recorded=False,
                deduplicated=True,
                session_id=session.id,
                event_category=payload.event_category,
                reason=last_ev.reason,
                occurred_at=last_ts,
                focus_violation_count=len(focus_events),
                session_warning_count=session.warning_count,
                threshold_reached=len(focus_events) >= effective_threshold,
                warning_threshold=effective_threshold,
                parent_notified=False,
                warning_message=f"Repeated browser event consolidated ({_FOCUS_CATEGORY_LABELS.get(payload.event_category, payload.event_category)}).",
            )

        if (
            delta_s <= 1.5
            and last_cat == "window_blur"
            and payload.event_category in {"tab_switch", "browser_minimized"}
        ):
            last_ev.reason = reason_str
            last_ev.model_version = model_tag
            db.commit()
            label = _FOCUS_CATEGORY_LABELS.get(payload.event_category, payload.event_category)
            return FocusViolationOut(
                recorded=True,
                deduplicated=True,
                session_id=session.id,
                event_category=payload.event_category,
                reason=reason_str,
                occurred_at=last_ts,
                focus_violation_count=len(focus_events),
                session_warning_count=session.warning_count,
                threshold_reached=len(focus_events) >= effective_threshold,
                warning_threshold=effective_threshold,
                parent_notified=False,
                warning_message=f"Focus notice: {label}. Return to full-screen study mode.",
            )

    new_focus_count = len(focus_events) + 1
    threshold_reached = new_focus_count >= effective_threshold
    warning_level = min(3, 1 + (1 if threshold_reached else 0) + (1 if new_focus_count >= effective_threshold * 2 else 0))

    session.warning_count += 1
    if threshold_reached and any(l.notify_on_distraction_beep for l in links) if links else threshold_reached:
        session.beep_count += 1

    score_val = (
        float(payload.current_attention_score)
        if payload.current_attention_score is not None
        else float(session.average_attention_score if session.average_attention_score is not None else 100.0)
    )
    db.add(
        DistractionEvent(
            session_id=session.id,
            occurred_at=evt_time,
            started_at=evt_time,
            reason=reason_str,
            warning_level=warning_level,
            beep_triggered=threshold_reached,
            attention_score=score_val,
            model_version=model_tag,
        )
    )
    db.commit()
    db.refresh(session)

    parent_notified = False
    if threshold_reached and (new_focus_count == effective_threshold or new_focus_count % effective_threshold == 0):
        try:
            from app.services.fcm_service import send_push_to_user

            dedup = f"focus_lock:{session.id}:{new_focus_count}"
            send_push_to_user(
                db=db,
                user_id=student.id,
                title="EyeLock Study Focus Reminder",
                body=f"{new_focus_count} focus interruptions noticed during '{session.chapter_name}'.",
                category="attention_alert",
                dedup_key=f"{dedup}:student",
            )
            for plink in links:
                if not plink.receive_email_reports and not plink.notify_on_distraction_beep:
                    continue
                send_status, _ = send_push_to_user(
                    db=db,
                    user_id=plink.parent_id,
                    title="Student Focus Interruption Update",
                    body=f"{new_focus_count} focus interruptions were logged during a web study session ({_FOCUS_CATEGORY_LABELS.get(payload.event_category, payload.event_category)}).",
                    category="attention_alert",
                    dedup_key=f"{dedup}:parent:{plink.parent_id}",
                )
                if send_status == "sent":
                    parent_notified = True
        except Exception:
            pass

    human_label = _FOCUS_CATEGORY_LABELS.get(payload.event_category, payload.event_category)
    warn_msg = (
        f"Repeated focus interruptions ({new_focus_count}/{effective_threshold}): {human_label}. Please return to full-screen study mode."
        if threshold_reached
        else f"Focus notice ({new_focus_count}/{effective_threshold}): {human_label}."
    )
    return FocusViolationOut(
        recorded=True,
        deduplicated=False,
        session_id=session.id,
        event_category=payload.event_category,
        reason=reason_str,
        occurred_at=evt_time,
        focus_violation_count=new_focus_count,
        session_warning_count=session.warning_count,
        threshold_reached=threshold_reached,
        warning_threshold=effective_threshold,
        parent_notified=parent_notified,
        warning_message=warn_msg,
    )


@router.post("/{session_id}/end", response_model=SessionOut)
def end_session(
    session_id: UUID,
    payload: SessionEndRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    if session.status == SessionStatus.ACTIVE:
        now = datetime.now(timezone.utc)
        started_at = (
            session.started_at
            if session.started_at.tzinfo is not None
            else session.started_at.replace(tzinfo=timezone.utc)
        )
        elapsed = max(0, int((now - started_at).total_seconds()))
        session.actual_duration_seconds = (
            payload.actual_duration_seconds
            if payload.actual_duration_seconds is not None
            else elapsed
        )
        session.ended_at = now
        session.status = SessionStatus.ABORTED if payload.aborted else SessionStatus.COMPLETED

        avg_score = db.scalar(
            select(func.avg(AttentionSample.attention_score)).where(
                AttentionSample.session_id == session.id
            )
        )
        if avg_score is not None:
            session.average_attention_score = round(float(avg_score), 2)

        db.commit()
        db.refresh(session)
        vision_analyzer.clear_session_state(str(session.id))

        send_session_report_to_parents(db, session)

    return SessionOut.model_validate(session)


@router.get("/{session_id}", response_model=SessionDetailOut)
def get_session_detail(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    events = list(
        db.scalars(
            select(DistractionEvent)
            .where(DistractionEvent.session_id == session.id)
            .order_by(DistractionEvent.occurred_at.asc())
        ).all()
    )
    return SessionDetailOut(
        session=SessionOut.model_validate(session),
        distraction_events=[DistractionEventOut.model_validate(e) for e in events],
    )


@router.get("/{session_id}/attention-report", response_model=SessionAttentionReportOut)
def get_session_attention_report(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return session-wise camera attention metrics, head-pose/gaze counts, and distraction log."""
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    samples = list(
        db.scalars(
            select(AttentionSample)
            .where(AttentionSample.session_id == session.id)
            .order_by(AttentionSample.recorded_at.asc())
        ).all()
    )
    events = list(
        db.scalars(
            select(DistractionEvent)
            .where(DistractionEvent.session_id == session.id)
            .order_by(DistractionEvent.occurred_at.asc())
        ).all()
    )

    scores = [s.attention_score for s in samples]
    focused_count = sum(1 for s in samples if s.state_label == "focused")
    distracted_count = len(samples) - focused_count

    gaze_breakdown: dict[str, int] = {}
    head_pose_breakdown: dict[str, int] = {}
    sample_outs: list[AttentionSampleOut] = []
    for s in samples:
        feats = s.features_json or {}
        gaze = str(feats.get("gaze_direction") or "unknown")
        pose = str(feats.get("head_pose_status") or "unknown")
        gaze_breakdown[gaze] = gaze_breakdown.get(gaze, 0) + 1
        head_pose_breakdown[pose] = head_pose_breakdown.get(pose, 0) + 1
        sample_outs.append(
            AttentionSampleOut(
                id=s.id,
                session_id=s.session_id,
                recorded_at=s.recorded_at,
                attention_score=s.attention_score,
                smoothed_score=feats.get("smoothed_score"),
                attention_band=attention_scorer.classify_band(
                    float(feats.get("smoothed_score") or s.attention_score)
                ),
                state_label=s.state_label,
                predicted_class=str(feats.get("predicted_class") or s.state_label),
                prediction_confidence=feats.get("prediction_confidence"),
                uncertain_prediction=bool(feats.get("uncertain_prediction", False)),
                class_probabilities=dict(feats.get("class_probabilities") or {}),
                model_status=str(feats.get("model_status") or attention_scorer.model_status_label),
                model_version=feats.get("model_version"),
                feature_schema_version=str(feats.get("feature_schema_version") or FEATURE_SCHEMA_VERSION),
                inference_latency_ms=float(feats.get("inference_latency_ms", 0.0)),
                ear_rolling_mean=float(feats.get("ear_rolling_mean", feats.get("ear") or 0.0)),
                ear_variation=float(feats.get("ear_variation", 0.0)),
                head_movement_variation=float(feats.get("head_movement_variation", 0.0)),
                gaze_stability=float(feats.get("gaze_stability", 1.0)),
                face_detected=s.face_detected,
                face_count=int(feats.get("face_count", 1 if s.face_detected else 0)),
                eyes_detected=s.eyes_detected,
                eye_aspect_ratio=feats.get("ear"),
                ear_left=float(feats.get("ear_left", feats.get("ear") or 0.0)),
                ear_right=float(feats.get("ear_right", feats.get("ear") or 0.0)),
                eye_status=str(feats.get("eye_status") or ("open" if s.eyes_detected else "closed")),
                center_offset=s.center_offset,
                audio_level_db=s.audio_level_db,
                head_pose_status=pose,
                head_yaw_deg=float((feats.get("head_pose") or {}).get("yaw_deg", 0.0)),
                head_pitch_deg=float((feats.get("head_pose") or {}).get("pitch_deg", 0.0)),
                head_roll_deg=float((feats.get("head_pose") or {}).get("roll_deg", 0.0)),
                gaze_x=float(feats.get("gaze_x", 0.0)),
                gaze_y=float(feats.get("gaze_y", 0.0)),
                face_width=float(feats.get("face_width", 0.0)),
                face_height=float(feats.get("face_height", 0.0)),
                face_confidence=float(feats.get("face_confidence", 0.0)),
                gaze_direction=gaze,
                look_away_seconds=float(feats.get("look_away_seconds", 0.0)),
                eye_closed_seconds=float(feats.get("eye_closed_seconds", 0.0)),
                classifier_mode=str(feats.get("classifier_mode") or attention_scorer.classifier_mode),
                disclaimer=ATTENTION_DISCLAIMER,
            )
        )

    return SessionAttentionReportOut(
        session=SessionOut.model_validate(session),
        total_samples=len(samples),
        focused_samples=focused_count,
        distracted_samples=distracted_count,
        min_attention_score=min(scores) if scores else None,
        max_attention_score=max(scores) if scores else None,
        gaze_breakdown=gaze_breakdown,
        head_pose_breakdown=head_pose_breakdown,
        samples=sample_outs,
        distraction_events=[DistractionEventOut.model_validate(e) for e in events],
    )


_NON_VALID_OBS_STATES = {
    "no_face",
    "camera_error",
    "camera_unavailable",
    "camera_blocked",
    "low_confidence",
}


@router.get("/{session_id}/summary", response_model=SessionSummaryOut)
def get_session_summary(
    session_id: UUID,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return real DB-backed study session summary: duration, valid attention %, events, goal, and suggestions."""
    session = db.scalar(
        select(StudySession).where(StudySession.id == session_id, StudySession.student_id == student.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study session not found")

    subj = db.get(Subject, session.subject_id)
    topic = db.get(Topic, session.topic_id) if session.topic_id else None
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student.id))
    daily_goal_minutes = max(15, int(profile.daily_study_goal_minutes) if profile else 120)

    samples = list(
        db.scalars(
            select(AttentionSample).where(AttentionSample.session_id == session.id)
        ).all()
    )
    valid_samples = [
        s for s in samples if s.face_detected and s.state_label not in _NON_VALID_OBS_STATES
    ]
    attention_pct = (
        round(sum(s.attention_score for s in valid_samples) / len(valid_samples), 1)
        if valid_samples
        else None
    )

    events = list(
        db.scalars(
            select(DistractionEvent)
            .where(DistractionEvent.session_id == session.id)
            .order_by(DistractionEvent.occurred_at.asc())
        ).all()
    )
    reason_counts: dict[str, int] = {}
    focus_violation_counts: dict[str, int] = {}
    focus_violations_count = 0
    for ev in events:
        key = (ev.reason or "distraction").strip()
        focus_cat = _extract_focus_category(key)
        if focus_cat:
            focus_violations_count += 1
            focus_violation_counts[focus_cat] = focus_violation_counts.get(focus_cat, 0) + 1
        else:
            reason_counts[key] = reason_counts.get(key, 0) + 1

    ref_day = session.ended_at.astimezone().date() if session.ended_at else date.today()
    day_sessions = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student.id,
                StudySession.status == SessionStatus.COMPLETED,
                StudySession.scheduled_date == ref_day,
            )
        ).all()
    )
    today_study_minutes = round(
        sum(s.actual_duration_seconds for s in day_sessions) / 60.0,
        1,
    )
    daily_goal_progress_pct = round(
        min(100.0, (today_study_minutes / daily_goal_minutes) * 100.0),
        1,
    )

    topics_covered = [t for t in [subj.name if subj else None, session.chapter_name, topic.title if topic else None] if t]

    suggestions: list[str] = []
    if attention_pct is None:
        suggestions.append(
            "No valid face-detected attention observations were recorded. Check lighting and camera angle before your next session."
        )
    elif attention_pct < 65.0:
        suggestions.append(
            f"Valid attention averaged {attention_pct}%. Try shorter 20-minute focus intervals and reduce nearby distractions."
        )
    else:
        suggestions.append(
            f"Strong focus maintained ({attention_pct}% valid attention). Continue spaced revision on {session.chapter_name}."
        )

    if reason_counts:
        top_reason, top_count = max(reason_counts.items(), key=lambda kv: kv[1])
        suggestions.append(
            f"Most frequent attention event was '{top_reason}' ({top_count}x). Keep your screen at eye level."
        )
    if focus_violations_count > 0:
        suggestions.append(
            f"{focus_violations_count} browser focus interruption(s) were recorded during this session. Keeping full-screen mode active helps reduce context switches."
        )
    if today_study_minutes < daily_goal_minutes:
        remaining_min = max(1, int(round(daily_goal_minutes - today_study_minutes)))
        suggestions.append(
            f"{remaining_min} more minutes today will reach your {daily_goal_minutes}-minute daily goal."
        )
    else:
        suggestions.append(
            f"Daily goal achieved ({today_study_minutes}/{daily_goal_minutes} min). Take a brief break and complete the topic quiz."
        )

    return SessionSummaryOut(
        session=SessionOut.model_validate(session),
        subject_name=subj.name if subj else "Study",
        topic_title=topic.title if topic else None,
        topics_covered=topics_covered,
        actual_duration_seconds=session.actual_duration_seconds,
        attention_percentage=attention_pct,
        valid_observations_count=len(valid_samples),
        total_observations_count=len(samples),
        distraction_events_count=len(events),
        distraction_reason_counts=reason_counts,
        focus_violations_count=focus_violations_count,
        focus_violation_counts=focus_violation_counts,
        distraction_events=[DistractionEventOut.model_validate(e) for e in events],
        today_study_minutes=today_study_minutes,
        daily_goal_minutes=daily_goal_minutes,
        daily_goal_progress_pct=daily_goal_progress_pct,
        suggestions=suggestions,
    )
