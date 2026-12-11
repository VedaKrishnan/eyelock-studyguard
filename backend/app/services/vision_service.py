import base64
from collections import Counter, deque
from dataclasses import dataclass, field
import math
from pathlib import Path
import time
from typing import Any

import cv2
import numpy as np

from app.services.ml_service import (
    AttentionFeatures,
    FEATURE_SCHEMA_VERSION,
    FEATURE_NAMES,
    attention_scorer,
    extract_normalized_feature_dict,
)

try:
    import mediapipe as mp  # type: ignore[import-not-found]
except Exception:
    mp = None

FACE_LANDMARKER_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "face_landmarker.task"
ATTENTION_DISCLAIMER = (
    "Estimated visual attention based on camera cues only — looking away does not definitively indicate a lack of concentration."
)

# 3D canonical facial model points for solvePnP head pose estimation (nose, chin, left/right eye corners, mouth corners)
_MODEL_POINTS_3D = np.array(
    [
        (0.0, 0.0, 0.0),           # Nose tip
        (0.0, -330.0, -65.0),      # Chin
        (-225.0, 170.0, -135.0),   # Left eye outer corner
        (225.0, 170.0, -135.0),    # Right eye outer corner
        (-150.0, -150.0, -125.0),  # Left mouth corner
        (150.0, -150.0, -125.0),   # Right mouth corner
    ],
    dtype=np.float64,
)

# MediaPipe 478-landmark indices
_MP_POSE_IDS = (1, 152, 33, 263, 61, 291)
_MP_LEFT_EYE = (33, 160, 158, 133, 153, 144)
_MP_RIGHT_EYE = (362, 385, 387, 263, 373, 380)

DISTRACTED_STATES = {
    "no_face",
    "multiple_faces",
    "eyes_closed",
    "looking_left",
    "looking_right",
    "looking_down",
    "looking_up",
    "looking_away",
    "head_turned",
    "distracted",
    "noisy_environment",
}


@dataclass(frozen=True)
class CalibrationProfile:
    calibration_version: int
    baseline_gaze_x: float = 0.0
    baseline_gaze_y: float = 0.0
    left_gaze_x: float = -0.30
    right_gaze_x: float = 0.30
    up_gaze_y: float = -0.30
    down_gaze_y: float = 0.30
    baseline_yaw_deg: float = 0.0
    baseline_pitch_deg: float = 0.0
    yaw_threshold_deg: float = 18.0
    pitch_down_threshold_deg: float = 16.0
    pitch_up_threshold_deg: float = -18.0
    ear_open_baseline: float = 0.28
    ear_closed_threshold: float = 0.21


@dataclass(frozen=True)
class VisionAnalysisResult:
    attention_score: float
    state_label: str
    predicted_class: str
    prediction_confidence: float | None
    uncertain_prediction: bool
    class_probabilities: dict[str, float]
    model_status: str
    model_version: str | None
    face_detected: bool
    eyes_detected: bool
    center_offset: float
    features: dict[str, Any]
    head_pose_status: str = "unknown"
    gaze_direction: str = "unknown"
    face_count: int = 0
    eye_aspect_ratio: float = 0.0
    ear_left: float = 0.0
    ear_right: float = 0.0
    eye_status: str = "unknown"
    head_yaw_deg: float = 0.0
    head_pitch_deg: float = 0.0
    head_roll_deg: float = 0.0
    gaze_x: float = 0.0
    gaze_y: float = 0.0
    face_width: float = 0.0
    face_height: float = 0.0
    face_confidence: float = 0.0
    ear_rolling_mean: float = 0.0
    ear_variation: float = 0.0
    head_movement_variation: float = 0.0
    gaze_stability: float = 1.0
    yaw_delta: float = 0.0
    pitch_delta: float = 0.0
    gaze_delta: float = 0.0
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    inference_latency_ms: float = 0.0
    ml_vector: dict[str, float] = field(default_factory=dict)


@dataclass
class _SessionTrackerState:
    smoothed_score: float | None = None
    last_ts: float = 0.0
    focused_seconds: float = 0.0
    look_away_seconds: float = 0.0
    eye_closed_seconds: float = 0.0
    distracted_seconds: float = 0.0
    last_warning_ts: float = 0.0
    last_beep_ts: float = 0.0
    last_warning_state: str | None = None
    recent_classes: list[str] = field(default_factory=list)
    stable_class: str = "focused"
    ear_window: deque[float] = field(default_factory=lambda: deque(maxlen=8))
    yaw_window: deque[float] = field(default_factory=lambda: deque(maxlen=8))
    pitch_window: deque[float] = field(default_factory=lambda: deque(maxlen=8))
    gaze_x_window: deque[float] = field(default_factory=lambda: deque(maxlen=8))
    gaze_y_window: deque[float] = field(default_factory=lambda: deque(maxlen=8))
    prev_yaw: float | None = None
    prev_pitch: float | None = None
    prev_gaze_x: float | None = None
    prev_gaze_y: float | None = None
    preferred_rotate_code: int | None = None
    active_warning_level: int = 0


def compute_temporal_dynamics(
    tracker: _SessionTrackerState | None,
    *,
    ear: float,
    yaw: float,
    pitch: float,
    gaze_x: float,
    gaze_y: float,
) -> dict[str, float]:
    """Compute rolling temporal features identically to browser MediaPipe collector."""
    if tracker is None:
        return {
            "ear_rolling_mean": round(ear, 4),
            "ear_variation": 0.0,
            "head_movement_variation": 0.0,
            "gaze_stability": 1.0,
            "yaw_delta": 0.0,
            "pitch_delta": 0.0,
            "gaze_delta": 0.0,
        }
    yaw_delta = abs(yaw - tracker.prev_yaw) if tracker.prev_yaw is not None else 0.0
    pitch_delta = abs(pitch - tracker.prev_pitch) if tracker.prev_pitch is not None else 0.0
    gaze_delta = (
        math.hypot(gaze_x - tracker.prev_gaze_x, gaze_y - tracker.prev_gaze_y)
        if tracker.prev_gaze_x is not None and tracker.prev_gaze_y is not None
        else 0.0
    )
    tracker.ear_window.append(ear)
    tracker.yaw_window.append(yaw)
    tracker.pitch_window.append(pitch)
    tracker.gaze_x_window.append(gaze_x)
    tracker.gaze_y_window.append(gaze_y)
    tracker.prev_yaw = yaw
    tracker.prev_pitch = pitch
    tracker.prev_gaze_x = gaze_x
    tracker.prev_gaze_y = gaze_y

    ear_roll = float(np.mean(tracker.ear_window))
    ear_var = float(np.std(tracker.ear_window)) if len(tracker.ear_window) >= 2 else 0.0
    head_var = (
        float(np.std(tracker.yaw_window) + np.std(tracker.pitch_window))
        if len(tracker.yaw_window) >= 2
        else 0.0
    )
    gaze_disp = (
        float(np.std(tracker.gaze_x_window) + np.std(tracker.gaze_y_window))
        if len(tracker.gaze_x_window) >= 2
        else 0.0
    )
    gaze_stab = 1.0 / (1.0 + gaze_disp * 4.0)
    return {
        "ear_rolling_mean": round(ear_roll, 4),
        "ear_variation": round(ear_var, 4),
        "head_movement_variation": round(head_var, 4),
        "gaze_stability": round(gaze_stab, 4),
        "yaw_delta": round(yaw_delta, 3),
        "pitch_delta": round(pitch_delta, 3),
        "gaze_delta": round(gaze_delta, 4),
    }


def _compute_ear_from_points(pts: list[tuple[float, float]]) -> float:
    """Compute standard 6-point Eye Aspect Ratio (EAR)."""
    p1, p2, p3, p4, p5, p6 = [np.array(p, dtype=np.float64) for p in pts]
    v1 = float(np.linalg.norm(p2 - p6))
    v2 = float(np.linalg.norm(p3 - p5))
    h = float(np.linalg.norm(p1 - p4))
    if h < 1e-6:
        return 0.0
    return round((v1 + v2) / (2.0 * h), 4)


def _solve_head_pose(
    image_points_2d: np.ndarray,
    frame_width: int,
    frame_height: int,
) -> tuple[float, float, float]:
    """Estimate head yaw, pitch, roll (degrees) using OpenCV solvePnP."""
    focal_length = float(max(frame_width, frame_height))
    camera_matrix = np.array(
        [
            [focal_length, 0.0, frame_width / 2.0],
            [0.0, focal_length, frame_height / 2.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)
    ok, rot_vec, _trans_vec = cv2.solvePnP(
        _MODEL_POINTS_3D,
        image_points_2d,
        camera_matrix,
        dist_coeffs,
        flags=cv2.SOLVEPNP_ITERATIVE,
    )
    if not ok:
        return 0.0, 0.0, 0.0
    rot_mat, _ = cv2.Rodrigues(rot_vec)
    sy = math.sqrt(rot_mat[0, 0] ** 2 + rot_mat[1, 0] ** 2)
    singular = sy < 1e-6
    if not singular:
        pitch = math.degrees(math.atan2(rot_mat[2, 1], rot_mat[2, 2]))
        yaw = math.degrees(math.atan2(-rot_mat[2, 0], sy))
        roll = math.degrees(math.atan2(rot_mat[1, 0], rot_mat[0, 0]))
    else:
        pitch = math.degrees(math.atan2(-rot_mat[1, 2], rot_mat[1, 1]))
        yaw = math.degrees(math.atan2(-rot_mat[2, 0], sy))
        roll = 0.0
    yaw = float(np.clip(yaw, -70.0, 70.0))
    pitch = float(np.clip(pitch, -70.0, 70.0))
    roll = float(np.clip(roll, -70.0, 70.0))
    return round(yaw, 1), round(pitch, 1), round(roll, 1)


def _nms_boxes(boxes: list[tuple[int, int, int, int]], iou_thresh: float = 0.35) -> list[tuple[int, int, int, int]]:
    """Non-maximum suppression to avoid duplicate Haar cascade boxes on the same face."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)
    kept: list[tuple[int, int, int, int]] = []
    for box in ordered:
        x1, y1, w1, h1 = box
        area1 = w1 * h1
        duplicate = False
        for kx, ky, kw, kh in kept:
            ix1 = max(x1, kx)
            iy1 = max(y1, ky)
            ix2 = min(x1 + w1, kx + kw)
            iy2 = min(y1 + h1, ky + kh)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            union = area1 + kw * kh - inter
            if union > 0 and (inter / union) > iou_thresh:
                duplicate = True
                break
        if not duplicate:
            kept.append(box)
    return kept


class VisionAttentionAnalyzer:
    """Visual attention detector combining MediaPipe Face Landmarker + OpenCV solvePnP/EAR/gaze."""

    def __init__(self) -> None:
        self._face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
        self._face_alt2_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml"
        )
        self._eye_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_eye.xml"
        )
        self._eye_glasses_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml"
        )
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        self._landmarker = None
        self._mediapipe_status = "unavailable"
        self._session_states: dict[str, _SessionTrackerState] = {}

        if mp is not None and FACE_LANDMARKER_PATH.is_file():
            try:
                from mediapipe.tasks import python as mp_python  # type: ignore[import-not-found]
                from mediapipe.tasks.python import vision as mp_vision  # type: ignore[import-not-found]

                options = mp_vision.FaceLandmarkerOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=str(FACE_LANDMARKER_PATH)),
                    num_faces=2,
                    min_face_detection_confidence=0.45,
                    min_face_presence_confidence=0.45,
                    min_tracking_confidence=0.45,
                )
                self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)
                self._mediapipe_status = "mediapipe_face_landmarker"
            except (Exception, OSError):
                self._landmarker = None
                self._mediapipe_status = "opencv_solvepnp_fallback"
        else:
            self._mediapipe_status = "opencv_solvepnp"

    @property
    def vision_backend_name(self) -> str:
        return self._mediapipe_status

    def _detect_faces_gray(self, gray_img: np.ndarray) -> list[tuple[int, int, int, int]]:
        eq = self._clahe.apply(gray_img)
        raw_alt2 = (
            self._face_alt2_cascade.detectMultiScale(
                eq, scaleFactor=1.14, minNeighbors=3, minSize=(36, 36)
            )
            if not self._face_alt2_cascade.empty()
            else ()
        )
        if len(raw_alt2) > 0:
            return _nms_boxes([(int(fx), int(fy), int(fw), int(fh)) for fx, fy, fw, fh in raw_alt2])
        raw_def = self._face_cascade.detectMultiScale(
            eq, scaleFactor=1.15, minNeighbors=3, minSize=(36, 36)
        )
        return _nms_boxes([(int(fx), int(fy), int(fw), int(fh)) for fx, fy, fw, fh in raw_def])

    @staticmethod
    def _audio_excess(audio_level_db: float | None) -> float:
        if audio_level_db is None:
            return 0.0
        if audio_level_db <= -35.0:
            return 0.0
        return min(1.0, max(0.0, (audio_level_db + 35.0) / 30.0))

    @staticmethod
    def _pose_status(yaw_deg: float, pitch_deg: float, roll_deg: float) -> str:
        t = attention_scorer.thresholds
        if yaw_deg <= -t.yaw_away_deg:
            return "turned_left"
        if yaw_deg >= t.yaw_away_deg:
            return "turned_right"
        if pitch_deg >= t.pitch_down_deg:
            return "looking_down"
        if pitch_deg <= t.pitch_up_deg:
            return "looking_up"
        if abs(roll_deg) >= 18.0:
            return "tilted"
        return "centered"

    @staticmethod
    def _warning_for_state(state_label: str, head_pose_status: str, warning_level: int) -> str:
        prefix = f"Warning {warning_level}/3:"
        if warning_level >= 3:
            suffix = "Persistent distraction — please focus on your studies and look at the screen immediately."
        elif warning_level == 2:
            suffix = "Continued distraction — please focus on your studies and look at the screen."
        else:
            suffix = "Please focus on your studies and look at the screen."

        if state_label == "no_face":
            return f"{prefix} Face not detected. {suffix}"
        if state_label == "multiple_faces":
            return f"{prefix} Multiple faces detected. Keep your study area clear."
        if state_label == "eyes_closed":
            return f"{prefix} Eyes closed for an extended period. Please stay awake and focus on your studies."
        if state_label == "looking_down" or head_pose_status == "looking_down":
            return f"{prefix} Looking down from the screen. {suffix}"
        if state_label in {
            "looking_left",
            "looking_right",
            "looking_up",
            "looking_away",
            "head_turned",
            "turned_left",
            "turned_right",
        } or head_pose_status in {
            "turned_left",
            "turned_right",
            "looking_up",
        }:
            return f"{prefix} Looking away from the screen. {suffix}"
        if state_label == "noisy_environment":
            return f"{prefix} High ambient noise detected. Please stay attentive."
        return f"{prefix} {suffix}"

    @staticmethod
    def _estimate_eye_gaze_opencv(
        roi_gray: np.ndarray,
        eyes: list[tuple[int, int, int, int]],
        norm_dx: float,
        norm_dy: float,
    ) -> tuple[str, float, float, float, float, float]:
        """Estimate gaze direction, signed gaze_x/gaze_y offsets, left EAR, right EAR, avg EAR."""
        if not eyes:
            gx = round(float(np.clip(norm_dx, -1.0, 1.0)), 4)
            gy = round(float(np.clip(norm_dy, -1.0, 1.0)), 4)
            if abs(gx) > 0.35:
                return ("left" if gx < 0 else "right"), gx, gy, 0.14, 0.14, 0.14
            if gy > 0.30:
                return "down", gx, gy, 0.16, 0.16, 0.16
            if gy < -0.30:
                return "up", gx, gy, 0.16, 0.16, 0.16
            return "not_visible", gx, gy, 0.16, 0.16, 0.16

        offsets_x: list[float] = []
        offsets_y: list[float] = []
        ear_proxies: list[float] = []
        ordered_eyes = sorted(eyes[:2], key=lambda e: e[0])
        for ex, ey, ew, eh in ordered_eyes:
            eye_patch = roi_gray[ey : ey + eh, ex : ex + ew]
            if eye_patch.size == 0 or ew < 6 or eh < 6:
                continue
            blurred = cv2.GaussianBlur(eye_patch, (3, 3), 0)
            thresh = float(np.percentile(blurred, 18))
            ys, xs = np.where(blurred <= thresh)
            if len(xs) > 0:
                pupil_cx = float(np.mean(xs))
                pupil_cy = float(np.mean(ys))
                offsets_x.append((pupil_cx - ew / 2.0) / max(ew / 2.0, 1.0))
                offsets_y.append((pupil_cy - eh / 2.0) / max(eh / 2.0, 1.0))
            vert_span = (float(np.max(ys)) - float(np.min(ys))) / max(float(ew), 1.0) if len(ys) > 1 else 0.18
            ear_proxies.append(float(np.clip(vert_span * 0.72 + 0.08, 0.10, 0.38)))

        ear_left = round(ear_proxies[0], 4) if len(ear_proxies) >= 1 else 0.25
        ear_right = round(ear_proxies[1], 4) if len(ear_proxies) >= 2 else ear_left
        ear_avg = round((ear_left + ear_right) / 2.0, 4)

        gx = round(float(np.clip((float(np.mean(offsets_x)) if offsets_x else 0.0) + norm_dx * 0.45, -1.0, 1.0)), 4)
        gy = round(float(np.clip((float(np.mean(offsets_y)) if offsets_y else 0.0) + norm_dy * 0.35, -1.0, 1.0)), 4)

        if abs(norm_dx) > 0.40 or abs(gx) > 0.28:
            direction = "left" if (gx < 0 or norm_dx < -0.40) else "right"
        elif gy > 0.28 or norm_dy > 0.32:
            direction = "down"
        elif gy < -0.28 or norm_dy < -0.32:
            direction = "up"
        else:
            direction = "center"

        return direction, gx, gy, ear_left, ear_right, ear_avg

    def _analyze_with_mediapipe(
        self,
        frame_bgr: np.ndarray,
        brightness_norm: float,
        audio_excess: float,
        session_id: str | None = None,
    ) -> VisionAnalysisResult | None:
        if self._landmarker is None or mp is None:
            return None
        try:
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            mp_res = self._landmarker.detect(mp_img)
        except Exception:
            return None

        h, w = frame_bgr.shape[:2]
        face_count = len(mp_res.face_landmarks)
        if face_count == 0:
            return self._build_no_face_result(
                "mediapipe_face_landmarker", brightness_norm, audio_excess, session_id=session_id
            )

        lm = mp_res.face_landmarks[0]
        img_pts = np.array([[lm[i].x * w, lm[i].y * h] for i in _MP_POSE_IDS], dtype=np.float64)
        yaw_deg, pitch_deg, roll_deg = _solve_head_pose(img_pts, w, h)
        pose_status = self._pose_status(yaw_deg, pitch_deg, roll_deg)

        left_ear = _compute_ear_from_points([(lm[i].x * w, lm[i].y * h) for i in _MP_LEFT_EYE])
        right_ear = _compute_ear_from_points([(lm[i].x * w, lm[i].y * h) for i in _MP_RIGHT_EYE])
        ear = round((left_ear + right_ear) / 2.0, 4)
        eyes_detected = ear >= attention_scorer.thresholds.ear_closed_threshold

        xs = [p.x for p in lm]
        ys = [p.y for p in lm]
        face_width = round(float(np.clip(max(xs) - min(xs), 0.0, 1.0)), 4)
        face_height = round(float(np.clip(max(ys) - min(ys), 0.0, 1.0)), 4)
        cx = (min(xs) + max(xs)) / 2.0
        cy = (min(ys) + max(ys)) / 2.0
        norm_dx = (cx - 0.5) * 2.0
        norm_dy = (cy - 0.5) * 2.0
        center_offset = round(float(min(1.0, math.hypot(norm_dx, norm_dy))), 4)
        face_area_ratio = round(float(face_width * face_height), 4)

        gaze_x = round(float(np.clip(yaw_deg / 35.0, -1.0, 1.0)), 4)
        gaze_y = round(float(np.clip(pitch_deg / 30.0, -1.0, 1.0)), 4)
        left_iris = None
        right_iris = None
        if len(lm) >= 478:
            left_iris = {"x": round(lm[468].x, 4), "y": round(lm[468].y, 4)}
            right_iris = {"x": round(lm[473].x, 4), "y": round(lm[473].y, 4)}
            span = max(abs(lm[133].x - lm[33].x), 1e-4)
            iris_ratio_x = ((lm[468].x - min(lm[33].x, lm[133].x)) / span) - 0.5
            gaze_x = round(float(np.clip(iris_ratio_x * 2.0 * 0.65 + gaze_x * 0.35, -1.0, 1.0)), 4)
            eye_mid_y = (lm[159].y + lm[145].y) / 2.0 if len(lm) > 159 else lm[468].y
            iris_ratio_y = (lm[468].y - eye_mid_y) / max(span * 0.45, 1e-4)
            gaze_y = round(float(np.clip(iris_ratio_y * 0.55 + gaze_y * 0.45, -1.0, 1.0)), 4)

        gaze_offset = round(float(min(1.0, math.hypot(gaze_x, gaze_y))), 4)
        if yaw_deg <= -16.0 or gaze_x <= -0.30:
            gaze_dir = "left"
        elif yaw_deg >= 16.0 or gaze_x >= 0.30:
            gaze_dir = "right"
        elif pitch_deg >= 15.0 or gaze_y >= 0.30:
            gaze_dir = "down"
        elif pitch_deg <= -16.0 or gaze_y <= -0.30:
            gaze_dir = "up"
        else:
            gaze_dir = "center"

        return self._finalize_detected_face(
            vision_backend="mediapipe_face_landmarker",
            face_count=face_count,
            eyes_detected=eyes_detected,
            ear_left=left_ear,
            ear_right=right_ear,
            ear=ear,
            yaw_deg=yaw_deg,
            pitch_deg=pitch_deg,
            roll_deg=roll_deg,
            pose_status=pose_status,
            gaze_dir=gaze_dir,
            gaze_x=gaze_x,
            gaze_y=gaze_y,
            gaze_offset=gaze_offset,
            center_offset=center_offset,
            face_confidence=0.92,
            face_width=face_width,
            face_height=face_height,
            face_area_ratio=face_area_ratio,
            brightness_norm=brightness_norm,
            audio_excess=audio_excess,
            left_iris=left_iris,
            right_iris=right_iris,
            session_id=session_id,
        )

    def _get_tracker(self, session_id: str | None) -> _SessionTrackerState | None:
        if not session_id:
            return None
        st = self._session_states.get(session_id)
        if st is None:
            st = _SessionTrackerState(last_ts=time.monotonic())
            self._session_states[session_id] = st
        return st

    def _build_no_face_result(
        self,
        vision_backend: str,
        brightness_norm: float,
        audio_excess: float,
        look_away_seconds: float = 0.0,
        session_id: str | None = None,
    ) -> VisionAnalysisResult:
        dyn = compute_temporal_dynamics(
            self._get_tracker(session_id),
            ear=0.0,
            yaw=0.0,
            pitch=0.0,
            gaze_x=0.0,
            gaze_y=0.0,
        )
        feat_dict = extract_normalized_feature_dict(
            ear_left=0.0,
            ear_right=0.0,
            ear_average=0.0,
            yaw=0.0,
            pitch=0.0,
            roll=0.0,
            gaze_x=0.0,
            gaze_y=0.0,
            face_confidence=0.0,
            face_width=0.0,
            face_height=0.0,
            eye_closure_duration=0.0,
            looking_away_duration=look_away_seconds,
            **dyn,
        )
        pred = attention_scorer.predict(
            AttentionFeatures(
                face_detected=False,
                eyes_detected=False,
                center_offset=1.0,
                face_area_ratio=0.0,
                brightness_norm=brightness_norm,
                audio_excess=audio_excess,
                ear=0.0,
                ear_left=0.0,
                ear_right=0.0,
                gaze_offset=1.0,
                gaze_x=0.0,
                gaze_y=0.0,
                face_confidence=0.0,
                face_width=0.0,
                face_height=0.0,
                look_away_seconds=look_away_seconds,
                face_count=0,
                **dyn,
            )
        )
        return VisionAnalysisResult(
            attention_score=pred.attention_score,
            state_label="no_face",
            predicted_class="no_face" if pred.classifier_mode == "rule_baseline" else pred.predicted_class,
            prediction_confidence=pred.confidence_score,
            uncertain_prediction=pred.uncertain,
            class_probabilities=pred.class_probabilities,
            model_status=pred.model_status,
            model_version=pred.model_version,
            face_detected=False,
            eyes_detected=False,
            center_offset=1.0,
            head_pose_status="absent",
            gaze_direction="not_visible",
            face_count=0,
            eye_aspect_ratio=0.0,
            ear_left=0.0,
            ear_right=0.0,
            eye_status="not_visible",
            gaze_x=0.0,
            gaze_y=0.0,
            face_width=0.0,
            face_height=0.0,
            face_confidence=0.0,
            ear_rolling_mean=dyn["ear_rolling_mean"],
            ear_variation=dyn["ear_variation"],
            head_movement_variation=dyn["head_movement_variation"],
            gaze_stability=dyn["gaze_stability"],
            yaw_delta=dyn["yaw_delta"],
            pitch_delta=dyn["pitch_delta"],
            gaze_delta=dyn["gaze_delta"],
            feature_schema_version=pred.feature_schema_version,
            inference_latency_ms=pred.inference_latency_ms,
            ml_vector=feat_dict,
            features={
                "vision_backend": vision_backend,
                "classifier_mode": pred.classifier_mode,
                "model_status": pred.model_status,
                "model_version": pred.model_version,
                "feature_schema_version": pred.feature_schema_version,
                "inference_latency_ms": pred.inference_latency_ms,
                "brightness_norm": round(brightness_norm, 3),
                "audio_excess": round(audio_excess, 3),
                "face_count": 0,
            },
        )

    def _finalize_detected_face(
        self,
        *,
        vision_backend: str,
        face_count: int,
        eyes_detected: bool,
        ear_left: float,
        ear_right: float,
        ear: float,
        yaw_deg: float,
        pitch_deg: float,
        roll_deg: float,
        pose_status: str,
        gaze_dir: str,
        gaze_x: float,
        gaze_y: float,
        gaze_offset: float,
        center_offset: float,
        face_confidence: float,
        face_width: float,
        face_height: float,
        face_area_ratio: float,
        brightness_norm: float,
        audio_excess: float,
        look_away_seconds: float = 0.0,
        eye_closed_seconds: float = 0.0,
        left_iris: dict[str, float] | None = None,
        right_iris: dict[str, float] | None = None,
        ear_rolling_mean: float | None = None,
        ear_variation: float | None = None,
        head_movement_variation: float | None = None,
        gaze_stability: float | None = None,
        yaw_delta: float | None = None,
        pitch_delta: float | None = None,
        gaze_delta: float | None = None,
        ear_closed_threshold_override: float | None = None,
        yaw_away_threshold_override: float | None = None,
        calibration_version: int | None = None,
        session_id: str | None = None,
    ) -> VisionAnalysisResult:
        dyn = compute_temporal_dynamics(
            self._get_tracker(session_id),
            ear=ear,
            yaw=yaw_deg,
            pitch=pitch_deg,
            gaze_x=gaze_x,
            gaze_y=gaze_y,
        )
        ef_roll = ear_rolling_mean if ear_rolling_mean is not None else dyn["ear_rolling_mean"]
        ef_var = ear_variation if ear_variation is not None else dyn["ear_variation"]
        hm_var = head_movement_variation if head_movement_variation is not None else dyn["head_movement_variation"]
        gz_stab = gaze_stability if gaze_stability is not None else dyn["gaze_stability"]
        y_del = yaw_delta if yaw_delta is not None else dyn["yaw_delta"]
        p_del = pitch_delta if pitch_delta is not None else dyn["pitch_delta"]
        g_del = gaze_delta if gaze_delta is not None else dyn["gaze_delta"]

        feat_obj = AttentionFeatures(
            face_detected=True,
            eyes_detected=eyes_detected,
            center_offset=center_offset,
            face_area_ratio=face_area_ratio,
            brightness_norm=brightness_norm,
            audio_excess=audio_excess,
            ear=ear,
            ear_left=ear_left,
            ear_right=ear_right,
            yaw_deg=yaw_deg,
            pitch_deg=pitch_deg,
            roll_deg=roll_deg,
            gaze_offset=gaze_offset,
            gaze_x=gaze_x,
            gaze_y=gaze_y,
            face_confidence=face_confidence,
            face_width=face_width,
            face_height=face_height,
            look_away_seconds=look_away_seconds,
            eye_closed_seconds=eye_closed_seconds,
            face_count=face_count,
            ear_rolling_mean=ef_roll,
            ear_variation=ef_var,
            head_movement_variation=hm_var,
            gaze_stability=gz_stab,
            yaw_delta=y_del,
            pitch_delta=p_del,
            gaze_delta=g_del,
        )
        pred = attention_scorer.predict(feat_obj)
        feat_dict = feat_obj.to_feature_dict()

        ear_thresh = (
            ear_closed_threshold_override
            if ear_closed_threshold_override is not None
            else attention_scorer.thresholds.ear_closed_threshold
        )
        yaw_thresh = (
            yaw_away_threshold_override
            if yaw_away_threshold_override is not None
            else attention_scorer.thresholds.yaw_away_deg
        )
        eye_status = "open" if (eyes_detected and ear >= ear_thresh) else "closed"

        # Resolve state label cleanly across calibrated gaze, head pose, and multiple faces
        if face_count > 1:
            state_label = "multiple_faces"
        elif pred.classifier_mode == "trained_ml" and not pred.uncertain:
            state_label = pred.predicted_class
        elif eye_status == "closed":
            state_label = "eyes_closed"
        elif abs(yaw_deg) >= max(34.0, yaw_thresh + 14.0):
            state_label = "head_turned"
        elif pose_status == "looking_down" or gaze_dir == "down":
            state_label = "looking_down"
        elif pose_status == "looking_up" or gaze_dir == "up":
            state_label = "looking_up"
        elif pose_status == "turned_left" or gaze_dir == "left":
            state_label = "looking_left"
        elif pose_status == "turned_right" or gaze_dir == "right":
            state_label = "looking_right"
        elif center_offset > 0.48:
            state_label = "looking_left" if gaze_x < 0 else "looking_right"
        elif audio_excess > 0.65:
            state_label = "noisy_environment"
        elif pred.attention_score >= 60.0:
            state_label = "focused"
        else:
            state_label = "distracted"

        return VisionAnalysisResult(
            attention_score=pred.attention_score,
            state_label=state_label,
            predicted_class=pred.predicted_class,
            prediction_confidence=pred.confidence_score,
            uncertain_prediction=pred.uncertain,
            class_probabilities=pred.class_probabilities,
            model_status=pred.model_status,
            model_version=pred.model_version,
            face_detected=True,
            eyes_detected=eyes_detected,
            center_offset=round(center_offset, 4),
            head_pose_status=pose_status,
            gaze_direction=gaze_dir,
            face_count=face_count,
            eye_aspect_ratio=round(ear, 4),
            ear_left=round(ear_left, 4),
            ear_right=round(ear_right, 4),
            eye_status=eye_status,
            head_yaw_deg=round(yaw_deg, 1),
            head_pitch_deg=round(pitch_deg, 1),
            head_roll_deg=round(roll_deg, 1),
            gaze_x=round(gaze_x, 4),
            gaze_y=round(gaze_y, 4),
            face_width=round(face_width, 4),
            face_height=round(face_height, 4),
            face_confidence=round(face_confidence, 4),
            ear_rolling_mean=feat_dict["ear_rolling_mean"],
            ear_variation=feat_dict["ear_variation"],
            head_movement_variation=feat_dict["head_movement_variation"],
            gaze_stability=feat_dict["gaze_stability"],
            yaw_delta=feat_dict["yaw_delta"],
            pitch_delta=feat_dict["pitch_delta"],
            gaze_delta=feat_dict["gaze_delta"],
            feature_schema_version=pred.feature_schema_version,
            inference_latency_ms=pred.inference_latency_ms,
            ml_vector=feat_dict,
            features={
                "vision_backend": vision_backend,
                "classifier_mode": pred.classifier_mode,
                "model_status": pred.model_status,
                "model_version": pred.model_version,
                "model_name": pred.model_name,
                "feature_schema_version": pred.feature_schema_version,
                "inference_latency_ms": pred.inference_latency_ms,
                "predicted_class": pred.predicted_class,
                "prediction_confidence": pred.confidence_score,
                "uncertain_prediction": pred.uncertain,
                "class_probabilities": pred.class_probabilities,
                "brightness_norm": round(brightness_norm, 3),
                "face_area_ratio": round(face_area_ratio, 4),
                "audio_excess": round(audio_excess, 3),
                "face_count": face_count,
                "ear": round(ear, 4),
                "ear_left": round(ear_left, 4),
                "ear_right": round(ear_right, 4),
                "eye_status": eye_status,
                "head_pose": {"yaw_deg": round(yaw_deg, 1), "pitch_deg": round(pitch_deg, 1), "roll_deg": round(roll_deg, 1)},
                "head_pose_status": pose_status,
                "gaze_direction": gaze_dir,
                "gaze_x": round(gaze_x, 4),
                "gaze_y": round(gaze_y, 4),
                "gaze_offset": round(gaze_offset, 4),
                "face_width": round(face_width, 4),
                "face_height": round(face_height, 4),
                "face_confidence": round(face_confidence, 4),
                "ear_rolling_mean": feat_dict["ear_rolling_mean"],
                "ear_variation": feat_dict["ear_variation"],
                "head_movement_variation": feat_dict["head_movement_variation"],
                "gaze_stability": feat_dict["gaze_stability"],
                "yaw_delta": feat_dict["yaw_delta"],
                "pitch_delta": feat_dict["pitch_delta"],
                "gaze_delta": feat_dict["gaze_delta"],
                "calibration_version": calibration_version,
                "left_iris": left_iris,
                "right_iris": right_iris,
            },
        )

    def analyze_local_metrics(
        self,
        *,
        face_count: int,
        ear: float,
        yaw_deg: float,
        pitch_deg: float,
        roll_deg: float,
        gaze_direction: str,
        gaze_offset: float,
        center_offset: float = 0.0,
        ear_left: float | None = None,
        ear_right: float | None = None,
        gaze_x: float | None = None,
        gaze_y: float | None = None,
        face_confidence: float = 0.92,
        face_width: float = 0.35,
        face_height: float = 0.40,
        audio_level_db: float | None = None,
        camera_permission_granted: bool = True,
        look_away_seconds: float = 0.0,
        eye_closed_seconds: float = 0.0,
        left_iris: dict[str, float] | None = None,
        right_iris: dict[str, float] | None = None,
        ear_rolling_mean: float | None = None,
        ear_variation: float | None = None,
        head_movement_variation: float | None = None,
        gaze_stability: float | None = None,
        yaw_delta: float | None = None,
        pitch_delta: float | None = None,
        gaze_delta: float | None = None,
        brightness_norm: float | None = None,
        vision_backend: str | None = None,
        calibration: CalibrationProfile | None = None,
        session_id: str | None = None,
    ) -> VisionAnalysisResult:
        """Score privacy-preserving local MediaPipe metrics with optional per-student calibration."""
        audio_excess = self._audio_excess(audio_level_db)
        backend_name = vision_backend or "browser_mediapipe_local"
        b_norm = float(brightness_norm) if brightness_norm is not None else 0.55

        if not camera_permission_granted:
            return VisionAnalysisResult(
                attention_score=0.0,
                state_label="camera_unavailable",
                predicted_class="no_face",
                prediction_confidence=None,
                uncertain_prediction=False,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=False,
                eyes_detected=False,
                center_offset=1.0,
                head_pose_status="unavailable",
                gaze_direction="not_visible",
                face_count=0,
                eye_aspect_ratio=0.0,
                eye_status="not_visible",
                features={"camera_permission_granted": False, "audio_excess": audio_excess, "vision_backend": backend_name},
            )
        if b_norm < 0.08:
            return VisionAnalysisResult(
                attention_score=35.0,
                state_label="low_light",
                predicted_class="no_face",
                prediction_confidence=0.2,
                uncertain_prediction=True,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=face_count > 0,
                eyes_detected=False,
                center_offset=center_offset,
                head_pose_status="unavailable",
                gaze_direction="not_visible",
                face_count=max(0, face_count),
                eye_aspect_ratio=round(ear, 4),
                eye_status="not_visible",
                face_confidence=round(face_confidence, 4),
                features={"brightness_norm": round(b_norm, 3), "audio_excess": round(audio_excess, 3), "vision_backend": backend_name},
            )
        if face_count <= 0:
            return self._build_no_face_result(
                backend_name, b_norm, audio_excess, look_away_seconds=look_away_seconds, session_id=session_id
            )
        if face_confidence < 0.45:
            return VisionAnalysisResult(
                attention_score=65.0,
                state_label="low_confidence",
                predicted_class="focused",
                prediction_confidence=round(face_confidence, 4),
                uncertain_prediction=True,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=True,
                eyes_detected=False,
                center_offset=round(center_offset, 4),
                head_pose_status="low_confidence",
                gaze_direction="low_confidence",
                face_count=face_count,
                eye_aspect_ratio=round(ear, 4),
                eye_status="low_confidence",
                face_confidence=round(face_confidence, 4),
                features={"brightness_norm": round(b_norm, 3), "audio_excess": round(audio_excess, 3), "vision_backend": backend_name},
            )

        el = ear_left if ear_left is not None else ear
        er = ear_right if ear_right is not None else ear
        avg_ear = round((el + er) / 2.0, 4) if (ear_left is not None or ear_right is not None) else round(ear, 4)
        gx = gaze_x if gaze_x is not None else (
            -gaze_offset if gaze_direction == "left" else (gaze_offset if gaze_direction == "right" else round(float(np.clip(yaw_deg / 35.0, -1.0, 1.0)), 4))
        )
        gy = gaze_y if gaze_y is not None else (
            gaze_offset if gaze_direction == "down" else (-gaze_offset if gaze_direction == "up" else round(float(np.clip(pitch_deg / 30.0, -1.0, 1.0)), 4))
        )

        # Apply personalized baseline centering & calibrated bounds when available
        if calibration is not None:
            rel_yaw = yaw_deg - calibration.baseline_yaw_deg
            rel_pitch = pitch_deg - calibration.baseline_pitch_deg
            rel_gx = gx - calibration.baseline_gaze_x
            rel_gy = gy - calibration.baseline_gaze_y

            left_span = max(0.18, min(0.55, abs(calibration.left_gaze_x - calibration.baseline_gaze_x) * 0.65))
            right_span = max(0.18, min(0.55, abs(calibration.right_gaze_x - calibration.baseline_gaze_x) * 0.65))
            up_span = max(0.18, min(0.55, abs(calibration.up_gaze_y - calibration.baseline_gaze_y) * 0.65))
            down_span = max(0.18, min(0.55, abs(calibration.down_gaze_y - calibration.baseline_gaze_y) * 0.65))

            yaw_thresh = calibration.yaw_threshold_deg
            pitch_down_thresh = calibration.pitch_down_threshold_deg
            pitch_up_thresh = calibration.pitch_up_threshold_deg
            ear_thresh = calibration.ear_closed_threshold

            if rel_yaw <= -yaw_thresh:
                pose_status = "turned_left"
            elif rel_yaw >= yaw_thresh:
                pose_status = "turned_right"
            elif rel_pitch >= pitch_down_thresh:
                pose_status = "looking_down"
            elif rel_pitch <= pitch_up_thresh:
                pose_status = "looking_up"
            elif abs(roll_deg) >= 18.0:
                pose_status = "tilted"
            else:
                pose_status = "centered"

            if rel_yaw <= -(yaw_thresh - 2.0) or rel_gx <= -left_span:
                resolved_gaze_dir = "left"
            elif rel_yaw >= (yaw_thresh - 2.0) or rel_gx >= right_span:
                resolved_gaze_dir = "right"
            elif rel_pitch >= (pitch_down_thresh - 1.0) or rel_gy >= down_span:
                resolved_gaze_dir = "down"
            elif rel_pitch <= (pitch_up_thresh + 2.0) or rel_gy <= -up_span:
                resolved_gaze_dir = "up"
            else:
                resolved_gaze_dir = "center"

            eff_yaw = rel_yaw
            eff_pitch = rel_pitch
            eff_gx = rel_gx
            eff_gy = rel_gy
            eff_gaze_offset = round(float(min(1.0, math.hypot(rel_gx, rel_gy))), 4)
            cal_ver = calibration.calibration_version
        else:
            pose_status = self._pose_status(yaw_deg, pitch_deg, roll_deg)
            resolved_gaze_dir = gaze_direction
            eff_yaw = yaw_deg
            eff_pitch = pitch_deg
            eff_gx = gx
            eff_gy = gy
            eff_gaze_offset = round(gaze_offset, 4)
            yaw_thresh = attention_scorer.thresholds.yaw_away_deg
            ear_thresh = attention_scorer.thresholds.ear_closed_threshold
            cal_ver = None

        eyes_detected = avg_ear >= ear_thresh

        return self._finalize_detected_face(
            vision_backend=backend_name,
            face_count=face_count,
            eyes_detected=eyes_detected,
            ear_left=el,
            ear_right=er,
            ear=avg_ear,
            yaw_deg=round(eff_yaw, 1),
            pitch_deg=round(eff_pitch, 1),
            roll_deg=round(roll_deg, 1),
            pose_status=pose_status,
            gaze_dir=resolved_gaze_dir,
            gaze_x=round(eff_gx, 4),
            gaze_y=round(eff_gy, 4),
            gaze_offset=eff_gaze_offset,
            center_offset=round(center_offset, 4),
            face_confidence=face_confidence,
            face_width=face_width,
            face_height=face_height,
            face_area_ratio=round(face_width * face_height, 4),
            brightness_norm=b_norm,
            audio_excess=audio_excess,
            look_away_seconds=look_away_seconds,
            eye_closed_seconds=eye_closed_seconds,
            left_iris=left_iris,
            right_iris=right_iris,
            ear_rolling_mean=ear_rolling_mean,
            ear_variation=ear_variation,
            head_movement_variation=head_movement_variation,
            gaze_stability=gaze_stability,
            yaw_delta=yaw_delta,
            pitch_delta=pitch_delta,
            gaze_delta=gaze_delta,
            ear_closed_threshold_override=ear_thresh,
            yaw_away_threshold_override=yaw_thresh,
            calibration_version=cal_ver,
            session_id=session_id,
        )

    def analyze_frame(
        self,
        frame_base64: str | None,
        audio_level_db: float | None = None,
        camera_permission_granted: bool = True,
        session_id: str | None = None,
    ) -> VisionAnalysisResult:
        """Analyze a transient in-memory camera frame (never persisted to disk)."""
        audio_excess = self._audio_excess(audio_level_db)

        if not camera_permission_granted or not frame_base64:
            return VisionAnalysisResult(
                attention_score=0.0,
                state_label="camera_unavailable",
                predicted_class="no_face",
                prediction_confidence=None,
                uncertain_prediction=False,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=False,
                eyes_detected=False,
                center_offset=1.0,
                head_pose_status="unavailable",
                gaze_direction="not_visible",
                face_count=0,
                eye_aspect_ratio=0.0,
                eye_status="not_visible",
                features={
                    "camera_permission_granted": camera_permission_granted,
                    "audio_excess": audio_excess,
                },
            )

        vision_t0 = time.perf_counter()
        raw_b64 = frame_base64.split(",", 1)[-1]
        try:
            img_bytes = base64.b64decode(raw_b64, validate=True)
            arr = np.frombuffer(img_bytes, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except Exception:
            frame = None

        if frame is None or frame.size == 0:
            return VisionAnalysisResult(
                attention_score=10.0,
                state_label="invalid_frame",
                predicted_class="no_face",
                prediction_confidence=None,
                uncertain_prediction=True,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=False,
                eyes_detected=False,
                center_offset=1.0,
                head_pose_status="unavailable",
                gaze_direction="not_visible",
                face_count=0,
                eye_aspect_ratio=0.0,
                eye_status="not_visible",
                features={"audio_excess": audio_excess},
            )

        # Downscale oversized camera frames to max 480px so Haar detection stays fast (<40ms).
        orig_h, orig_w = frame.shape[:2]
        max_dim = max(orig_h, orig_w)
        if max_dim > 480:
            scale = 480.0 / float(max_dim)
            frame = cv2.resize(
                frame,
                (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
                interpolation=cv2.INTER_AREA,
            )

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        height, width = gray.shape[:2]
        brightness_norm = float(np.mean(gray) / 255.0)

        if brightness_norm < 0.08:
            return VisionAnalysisResult(
                attention_score=18.0,
                state_label="low_light",
                predicted_class="no_face",
                prediction_confidence=None,
                uncertain_prediction=False,
                class_probabilities={},
                model_status=attention_scorer.model_status_label,
                model_version=attention_scorer.model_version,
                face_detected=False,
                eyes_detected=False,
                center_offset=1.0,
                head_pose_status="unavailable",
                gaze_direction="not_visible",
                face_count=0,
                eye_aspect_ratio=0.0,
                eye_status="not_visible",
                features={
                    "brightness_norm": round(brightness_norm, 3),
                    "audio_excess": round(audio_excess, 3),
                },
            )

        mp_result = self._analyze_with_mediapipe(
            frame, brightness_norm, audio_excess, session_id=session_id
        )
        if mp_result is not None:
            return mp_result

        tracker = self._get_tracker(session_id)
        preferred = tracker.preferred_rotate_code if tracker is not None else None
        if preferred is not None and preferred >= 0:
            gray = cv2.rotate(gray, preferred)
            height, width = gray.shape[:2]

        faces = self._detect_faces_gray(gray)

        if len(faces) > 0:
            if tracker is not None and tracker.preferred_rotate_code is None:
                tracker.preferred_rotate_code = -1
        elif preferred is None:
            # First-frame orientation fallback for Android photos sent with skipProcessing=true
            for rotate_code in (
                cv2.ROTATE_90_COUNTERCLOCKWISE,
                cv2.ROTATE_90_CLOCKWISE,
                cv2.ROTATE_180,
            ):
                rot_gray = cv2.rotate(gray, rotate_code)
                rot_faces = self._detect_faces_gray(rot_gray)
                if len(rot_faces) > 0:
                    gray = rot_gray
                    height, width = gray.shape[:2]
                    faces = rot_faces
                    if tracker is not None:
                        tracker.preferred_rotate_code = rotate_code
                    break

        if len(faces) == 0:
            res = self._build_no_face_result(
                "opencv_solvepnp", brightness_norm, audio_excess, session_id=session_id
            )
            res.features["vision_analysis_ms"] = round((time.perf_counter() - vision_t0) * 1000.0, 2)
            return res

        x, y, w, h = max(faces, key=lambda rect: rect[2] * rect[3])
        face_cx = x + w / 2.0
        face_cy = y + h / 2.0
        norm_dx = (face_cx - width / 2.0) / max(width / 2.0, 1.0)
        norm_dy = (face_cy - height / 2.0) / max(height / 2.0, 1.0)
        center_offset = float(min(1.0, np.hypot(norm_dx, norm_dy)))
        face_width = round(float(w / max(width, 1)), 4)
        face_height = round(float(h / max(height, 1)), 4)
        face_area_ratio = float(face_width * face_height)

        roi_gray = self._clahe.apply(gray[y : y + h, x : x + w])
        upper_face_h = max(14, int(h * 0.65))
        upper_roi_gray = roi_gray[0:upper_face_h, :]
        raw_eyes = self._eye_cascade.detectMultiScale(
            upper_roi_gray, scaleFactor=1.1, minNeighbors=3, minSize=(12, 12)
        )
        eyes = _nms_boxes([(int(ex), int(ey), int(ew), int(eh)) for ex, ey, ew, eh in raw_eyes])
        if len(eyes) < 2 and not self._eye_glasses_cascade.empty():
            raw_gl = self._eye_glasses_cascade.detectMultiScale(
                upper_roi_gray, scaleFactor=1.1, minNeighbors=2, minSize=(12, 12)
            )
            eyes_gl = _nms_boxes([(int(ex), int(ey), int(ew), int(eh)) for ex, ey, ew, eh in raw_gl])
            if len(eyes_gl) > len(eyes):
                eyes = eyes_gl
        eyes_detected = len(eyes) >= 1

        if len(eyes) >= 2:
            e_sorted = sorted(eyes[:2], key=lambda e: e[0])
            le = (x + e_sorted[0][0] + e_sorted[0][2] * 0.25, y + e_sorted[0][1] + e_sorted[0][3] * 0.5)
            re = (x + e_sorted[1][0] + e_sorted[1][2] * 0.75, y + e_sorted[1][1] + e_sorted[1][3] * 0.5)
        else:
            le = (x + w * 0.30, y + h * 0.38)
            re = (x + w * 0.70, y + h * 0.38)

        pts_2d = np.array(
            [
                (face_cx, y + h * 0.55),
                (face_cx, y + h * 0.96),
                le,
                re,
                (x + w * 0.35, y + h * 0.78),
                (x + w * 0.65, y + h * 0.78),
            ],
            dtype=np.float64,
        )
        yaw_deg, pitch_deg, roll_deg = _solve_head_pose(pts_2d, width, height)
        if abs(yaw_deg) < 5.0 and abs(norm_dx) > 0.20:
            yaw_deg = round(norm_dx * 36.0, 1)
        pose_status = self._pose_status(yaw_deg, pitch_deg, roll_deg)
        gaze_dir, gx, gy, ear_left, ear_right, ear = self._estimate_eye_gaze_opencv(
            roi_gray, eyes, norm_dx, norm_dy
        )
        gaze_offset = round(float(min(1.0, math.hypot(gx, gy))), 4)

        res = self._finalize_detected_face(
            vision_backend="opencv_solvepnp",
            face_count=len(faces),
            eyes_detected=eyes_detected,
            ear_left=ear_left,
            ear_right=ear_right,
            ear=ear,
            yaw_deg=yaw_deg,
            pitch_deg=pitch_deg,
            roll_deg=roll_deg,
            pose_status=pose_status,
            gaze_dir=gaze_dir,
            gaze_x=gx,
            gaze_y=gy,
            gaze_offset=gaze_offset,
            center_offset=center_offset,
            face_confidence=0.82,
            face_width=face_width,
            face_height=face_height,
            face_area_ratio=face_area_ratio,
            brightness_norm=brightness_norm,
            audio_excess=audio_excess,
            session_id=session_id,
        )
        res.features["vision_analysis_ms"] = round((time.perf_counter() - vision_t0) * 1000.0, 2)
        return res

    def apply_session_smoothing_and_cooldown(
        self,
        session_id: str,
        analysis: VisionAnalysisResult,
        is_distracted: bool,
        cooldown_seconds: float,
        min_look_away_seconds: float = 0.0,
        min_eye_closed_seconds: float = 0.0,
        min_no_face_seconds: float = 0.0,
    ) -> dict[str, Any]:
        """Update per-session EMA score, sliding-window smoothing, duration gates, and cooldowns."""
        now = time.monotonic()
        st = self._session_states.get(session_id)
        if st is None:
            st = _SessionTrackerState(last_ts=now, stable_class=analysis.state_label)
            self._session_states[session_id] = st
        dt = min(15.0, max(0.5, now - st.last_ts)) if st.last_ts else 3.0
        st.last_ts = now

        # Smooth class labels using recent sliding window while ignoring uncertain predictions
        candidate_label = analysis.state_label
        if analysis.uncertain_prediction and st.recent_classes:
            smoothed_class = st.stable_class
        else:
            st.recent_classes = [*st.recent_classes[-2:], candidate_label]
            counts = Counter(st.recent_classes)
            top_label, top_count = counts.most_common(1)[0]
            if len(st.recent_classes) == 1 or top_count >= 2 or candidate_label == "no_face":
                st.stable_class = top_label
            smoothed_class = st.stable_class

        if candidate_label == "eyes_closed":
            st.eye_closed_seconds = round(st.eye_closed_seconds + dt, 1)
        else:
            st.eye_closed_seconds = 0.0

        if candidate_label in {
            "looking_left",
            "looking_right",
            "looking_down",
            "looking_up",
            "looking_away",
            "head_turned",
            "turned_left",
            "turned_right",
            "distracted",
            "no_face",
        }:
            st.look_away_seconds = round(st.look_away_seconds + dt, 1)
        elif candidate_label not in {"low_confidence", "low_light", "invalid_frame"}:
            st.look_away_seconds = 0.0

        # Do not classify normal brief blinking as distraction, and do not count brief missing-face frames
        effective_distracted = is_distracted
        gate_notice: str | None = None
        if is_distracted:
            if candidate_label == "eyes_closed" and min_eye_closed_seconds > 0 and st.eye_closed_seconds < min_eye_closed_seconds:
                effective_distracted = False
                gate_notice = "Brief eye closure / blink detected — within normal blink window."
            elif candidate_label == "no_face" and min_no_face_seconds > 0 and st.look_away_seconds < min_no_face_seconds:
                effective_distracted = False
                gate_notice = "Face temporarily outside frame — adjusting camera without distraction penalty."
            elif candidate_label in {"looking_left", "looking_right", "looking_down", "looking_up", "looking_away", "head_turned", "distracted"} and min_look_away_seconds > 0 and st.look_away_seconds < min_look_away_seconds:
                effective_distracted = False
                gate_notice = f"Brief glance ({st.look_away_seconds:.1f}s) — below {min_look_away_seconds:.0f}s alert threshold."

        # Do not drop attention score abruptly on a single brief blink or transient low-confidence/invalid frame
        raw_score = float(analysis.attention_score)
        if candidate_label in {"eyes_closed", "low_confidence", "invalid_frame", "low_light"} and not effective_distracted and st.smoothed_score is not None:
            raw_score = max(raw_score, st.smoothed_score) if candidate_label == "eyes_closed" else st.smoothed_score

        alpha = attention_scorer.thresholds.ema_alpha
        if st.smoothed_score is None:
            smoothed = raw_score
        else:
            smoothed = round(alpha * raw_score + (1.0 - alpha) * st.smoothed_score, 2)
        st.smoothed_score = smoothed

        if effective_distracted:
            st.distracted_seconds = round(st.distracted_seconds + dt, 1)
        elif candidate_label == "focused":
            # Student returned attention to screen: track focused time and reset active warning progression cleanly
            st.focused_seconds = round(st.focused_seconds + dt, 1)
            st.last_warning_state = None
            st.active_warning_level = 0

        emit_warning = False
        cooldown_active = False
        if effective_distracted:
            same_state = st.last_warning_state == candidate_label
            elapsed_since_warn = now - st.last_warning_ts if st.last_warning_ts > 0 else 1e9
            if cooldown_seconds > 0 and (same_state or elapsed_since_warn < cooldown_seconds) and elapsed_since_warn < cooldown_seconds:
                cooldown_active = True
            else:
                emit_warning = True
                st.last_warning_ts = now
                st.last_warning_state = candidate_label
                st.active_warning_level = min(3, st.active_warning_level + 1)

        return {
            "smoothed_score": smoothed,
            "smoothed_class": smoothed_class,
            "attention_band": attention_scorer.classify_band(smoothed),
            "focused_seconds": st.focused_seconds,
            "look_away_seconds": st.look_away_seconds,
            "eye_closed_seconds": st.eye_closed_seconds,
            "distracted_seconds": st.distracted_seconds,
            "is_distracted_effective": effective_distracted,
            "gate_notice": gate_notice,
            "emit_warning": emit_warning,
            "active_warning_level": st.active_warning_level,
            "cooldown_active": cooldown_active,
            "last_beep_ts": st.last_beep_ts,
        }

    def mark_beep_emitted(self, session_id: str) -> None:
        st = self._session_states.get(session_id)
        if st is not None:
            st.last_beep_ts = time.monotonic()

    def clear_session_state(self, session_id: str) -> None:
        self._session_states.pop(session_id, None)


vision_analyzer = VisionAttentionAnalyzer()
