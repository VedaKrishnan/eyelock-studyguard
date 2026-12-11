from collections.abc import Mapping
from dataclasses import dataclass
import json
import math
from pathlib import Path
import time
from typing import Any

import joblib
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

FEATURE_SCHEMA_VERSION = "2.0"

ATTENTION_CLASSES = (
    "focused",
    "looking_left",
    "looking_right",
    "looking_down",
    "looking_up",
    "eyes_closed",
    "no_face",
)

ATTENTION_CLASS_DISPLAY = {
    "focused": "Focused",
    "looking_left": "Looking Left",
    "looking_right": "Looking Right",
    "looking_down": "Looking Down",
    "looking_up": "Looking Up",
    "eyes_closed": "Eyes Closed",
    "no_face": "Face Not Detected",
    "multiple_faces": "Multiple Faces Detected",
}

LIGHTING_CONDITIONS = ("bright", "normal", "dim")
CAMERA_POSITIONS = ("center", "low_angle", "high_angle", "side_offset")

# Canonical 20-feature vector shared identically across dataset collector, training, and inference.
FEATURE_NAMES = (
    "ear_left",
    "ear_right",
    "ear_average",
    "yaw",
    "pitch",
    "roll",
    "gaze_x",
    "gaze_y",
    "face_confidence",
    "face_width",
    "face_height",
    "eye_closure_duration",
    "looking_away_duration",
    "ear_rolling_mean",
    "ear_variation",
    "head_movement_variation",
    "gaze_stability",
    "yaw_delta",
    "pitch_delta",
    "gaze_delta",
)

DATASET_CSV_COLUMNS = (
    "sample_id",
    "participant_id",
    "session_id",
    "timestamp",
    "lighting_condition",
    "camera_position",
    *FEATURE_NAMES,
    "label",
)

FEATURE_BOUNDS: dict[str, tuple[float, float]] = {
    "ear_left": (0.0, 1.0),
    "ear_right": (0.0, 1.0),
    "ear_average": (0.0, 1.0),
    "yaw": (-90.0, 90.0),
    "pitch": (-90.0, 90.0),
    "roll": (-90.0, 90.0),
    "gaze_x": (-1.5, 1.5),
    "gaze_y": (-1.5, 1.5),
    "face_confidence": (0.0, 1.0),
    "face_width": (0.0, 1.0),
    "face_height": (0.0, 1.0),
    "eye_closure_duration": (0.0, 86400.0),
    "looking_away_duration": (0.0, 86400.0),
    "ear_rolling_mean": (0.0, 1.0),
    "ear_variation": (0.0, 1.0),
    "head_movement_variation": (0.0, 180.0),
    "gaze_stability": (0.0, 1.0),
    "yaw_delta": (0.0, 180.0),
    "pitch_delta": (0.0, 180.0),
    "gaze_delta": (0.0, 4.0),
}

TRAINED_MODEL_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "attention_rf.joblib"
METRICS_JSON_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "attention_metrics.json"
CONFUSION_MATRIX_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "confusion_matrix.png"


def extract_normalized_feature_dict(
    *,
    ear_left: float,
    ear_right: float,
    yaw: float,
    pitch: float,
    roll: float,
    gaze_x: float,
    gaze_y: float,
    face_confidence: float,
    face_width: float,
    face_height: float,
    eye_closure_duration: float = 0.0,
    looking_away_duration: float = 0.0,
    ear_average: float | None = None,
    ear_rolling_mean: float | None = None,
    ear_variation: float = 0.0,
    head_movement_variation: float = 0.0,
    gaze_stability: float = 1.0,
    yaw_delta: float = 0.0,
    pitch_delta: float = 0.0,
    gaze_delta: float = 0.0,
) -> dict[str, float]:
    """Produce a normalized, canonically ordered v2.0 feature dict shared across collection & inference."""
    el = round(float(np.clip(ear_left, 0.0, 1.0)), 4)
    er = round(float(np.clip(ear_right, 0.0, 1.0)), 4)
    ea = round(float(np.clip(ear_average if ear_average is not None else (el + er) / 2.0, 0.0, 1.0)), 4)
    erm = round(float(np.clip(ear_rolling_mean if ear_rolling_mean is not None else ea, 0.0, 1.0)), 4)
    return {
        "ear_left": el,
        "ear_right": er,
        "ear_average": ea,
        "yaw": round(float(np.clip(yaw, -90.0, 90.0)), 2),
        "pitch": round(float(np.clip(pitch, -90.0, 90.0)), 2),
        "roll": round(float(np.clip(roll, -90.0, 90.0)), 2),
        "gaze_x": round(float(np.clip(gaze_x, -1.5, 1.5)), 4),
        "gaze_y": round(float(np.clip(gaze_y, -1.5, 1.5)), 4),
        "face_confidence": round(float(np.clip(face_confidence, 0.0, 1.0)), 4),
        "face_width": round(float(np.clip(face_width, 0.0, 1.0)), 4),
        "face_height": round(float(np.clip(face_height, 0.0, 1.0)), 4),
        "eye_closure_duration": round(float(max(0.0, eye_closure_duration)), 2),
        "looking_away_duration": round(float(max(0.0, looking_away_duration)), 2),
        "ear_rolling_mean": erm,
        "ear_variation": round(float(np.clip(ear_variation, 0.0, 1.0)), 4),
        "head_movement_variation": round(float(np.clip(head_movement_variation, 0.0, 180.0)), 4),
        "gaze_stability": round(float(np.clip(gaze_stability, 0.0, 1.0)), 4),
        "yaw_delta": round(float(np.clip(yaw_delta, 0.0, 180.0)), 3),
        "pitch_delta": round(float(np.clip(pitch_delta, 0.0, 180.0)), 3),
        "gaze_delta": round(float(np.clip(gaze_delta, 0.0, 4.0)), 4),
    }


def validate_feature_vector(
    feature_map: Mapping[str, Any],
    expected_order: tuple[str, ...] | list[str] = FEATURE_NAMES,
) -> np.ndarray:
    """Validate finite numeric bounds and order, returning a (1, N) float64 feature vector."""
    values: list[float] = []
    for name in expected_order:
        if name not in feature_map:
            raise ValueError(f"Missing required feature '{name}'.")
        raw = feature_map[name]
        if raw is None or isinstance(raw, bool):
            raise ValueError(f"Feature '{name}' must be a finite numeric value.")
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError(f"Feature '{name}' is not finite ({val}).")
        lo, hi = FEATURE_BOUNDS.get(name, (-1e6, 1e6))
        if val < lo or val > hi:
            raise ValueError(f"Feature '{name}'={val} is outside valid bounds [{lo}, {hi}].")
        values.append(val)
    return np.array([values], dtype=np.float64)


@dataclass(frozen=True)
class AttentionThresholds:
    """Configurable visual attention baseline and smoothing/cooldown thresholds."""

    ear_closed_threshold: float = 0.21
    yaw_away_deg: float = 18.0
    pitch_down_deg: float = 16.0
    pitch_up_deg: float = -18.0
    gaze_away_threshold: float = 0.30
    eye_closed_alert_seconds: float = 2.0
    look_away_alert_seconds: float = 3.0
    ema_alpha: float = 0.35
    warning_cooldown_seconds: float = 15.0
    confidence_threshold: float = 0.55
    focused_min_score: float = 80.0
    partial_min_score: float = 50.0


@dataclass(frozen=True)
class AttentionFeatures:
    face_detected: bool
    eyes_detected: bool
    center_offset: float
    face_area_ratio: float
    brightness_norm: float
    audio_excess: float
    ear: float = 0.28
    ear_left: float | None = None
    ear_right: float | None = None
    yaw_deg: float = 0.0
    pitch_deg: float = 0.0
    roll_deg: float = 0.0
    gaze_offset: float = 0.0
    gaze_x: float | None = None
    gaze_y: float | None = None
    face_confidence: float = 1.0
    face_width: float | None = None
    face_height: float | None = None
    look_away_seconds: float = 0.0
    eye_closed_seconds: float = 0.0
    face_count: int = 1
    ear_rolling_mean: float | None = None
    ear_variation: float = 0.0
    head_movement_variation: float = 0.0
    gaze_stability: float = 1.0
    yaw_delta: float = 0.0
    pitch_delta: float = 0.0
    gaze_delta: float = 0.0

    def to_feature_dict(self) -> dict[str, float]:
        """Build the exact canonical v2.0 feature vector shared with training."""
        el = self.ear_left if self.ear_left is not None else self.ear
        er = self.ear_right if self.ear_right is not None else self.ear
        if self.gaze_x is not None:
            gx = self.gaze_x
        elif abs(self.yaw_deg) >= 8.0:
            gx = float(np.clip(self.yaw_deg / 35.0, -1.0, 1.0))
        else:
            gx = 0.0
        if self.gaze_y is not None:
            gy = self.gaze_y
        elif abs(self.pitch_deg) >= 8.0:
            gy = float(np.clip(self.pitch_deg / 30.0, -1.0, 1.0))
        else:
            gy = 0.0

        approx_side = round(math.sqrt(max(0.0, self.face_area_ratio)), 4) if self.face_detected else 0.0
        fw = self.face_width if self.face_width is not None else approx_side
        fh = self.face_height if self.face_height is not None else approx_side

        return extract_normalized_feature_dict(
            ear_left=el,
            ear_right=er,
            ear_average=self.ear,
            yaw=self.yaw_deg,
            pitch=self.pitch_deg,
            roll=self.roll_deg,
            gaze_x=gx,
            gaze_y=gy,
            face_confidence=self.face_confidence if self.face_detected else 0.0,
            face_width=fw if self.face_detected else 0.0,
            face_height=fh if self.face_detected else 0.0,
            eye_closure_duration=self.eye_closed_seconds,
            looking_away_duration=self.look_away_seconds,
            ear_rolling_mean=self.ear_rolling_mean if self.ear_rolling_mean is not None else self.ear,
            ear_variation=self.ear_variation,
            head_movement_variation=self.head_movement_variation,
            gaze_stability=self.gaze_stability,
            yaw_delta=self.yaw_delta,
            pitch_delta=self.pitch_delta,
            gaze_delta=self.gaze_delta,
        )


@dataclass(frozen=True)
class AttentionPrediction:
    attention_score: float
    predicted_class: str
    confidence_score: float | None
    uncertain: bool
    class_probabilities: dict[str, float]
    classifier_mode: str
    model_status: str
    model_name: str | None
    model_version: str | None
    feature_schema_version: str
    inference_latency_ms: float


class AttentionMLScorer:
    """Attention scorer combining rule-based baseline and schema-validated trained classifier.

    Refuses to silently load artifacts with mismatched feature schema versions.
    """

    def __init__(
        self,
        thresholds: AttentionThresholds | None = None,
        model_path: Path | None = TRAINED_MODEL_PATH,
        metrics_path: Path | None = METRICS_JSON_PATH,
        confusion_matrix_path: Path | None = CONFUSION_MATRIX_PATH,
    ) -> None:
        self.thresholds = thresholds or AttentionThresholds()
        self.model_path = model_path
        self.metrics_path = metrics_path
        self.confusion_matrix_path = confusion_matrix_path
        self._bundle: dict[str, Any] | None = None
        self.load_error: str | None = None
        self.reload_trained_model()

    def reload_trained_model(self) -> bool:
        """Load trained classifier bundle only if schema version and feature order match."""
        self._bundle = None
        self.load_error = None
        if not self.model_path or not self.model_path.is_file():
            return False

        try:
            bundle = joblib.load(self.model_path)
            if not isinstance(bundle, dict) or "pipeline" not in bundle:
                self.load_error = "Invalid model bundle format."
                return False
            pipe = bundle["pipeline"]
            if not hasattr(pipe, "predict_proba"):
                self.load_error = "Model pipeline lacks predict_proba support."
                return False
            schema_ver = str(bundle.get("feature_schema_version") or "1.0")
            feat_names = tuple(bundle.get("feature_names") or ())
            if schema_ver != FEATURE_SCHEMA_VERSION or feat_names != FEATURE_NAMES:
                self.load_error = (
                    f"Model feature schema mismatch (artifact={schema_ver}/{len(feat_names)} features, "
                    f"expected={FEATURE_SCHEMA_VERSION}/{len(FEATURE_NAMES)} features). Falling back to rule baseline."
                )
                return False
            self._bundle = bundle
            return True
        except Exception as exc:
            self.load_error = f"Failed to load model artifact: {exc}"
            self._bundle = None
            return False

    @property
    def is_trained_model_loaded(self) -> bool:
        return self._bundle is not None

    @property
    def classifier_mode(self) -> str:
        return "trained_ml" if self._bundle is not None else "rule_baseline"

    @property
    def model_status_label(self) -> str:
        return "Trained Model" if self._bundle is not None else "Rule-Based Baseline"

    @property
    def selected_model_name(self) -> str | None:
        if not self._bundle:
            return None
        return str(self._bundle.get("model_name") or type(self._bundle["pipeline"].steps[-1][1]).__name__)

    @property
    def model_version(self) -> str | None:
        if not self._bundle:
            return None
        return str(self._bundle.get("model_version") or "2.0.0")

    def predict_baseline_class(self, features: AttentionFeatures) -> str:
        """Deterministic rule-based class label across the 7 target classes + multiple_faces."""
        t = self.thresholds
        if not features.face_detected or features.face_count <= 0:
            return "no_face"
        if features.face_count > 1:
            return "multiple_faces"
        if not features.eyes_detected or features.ear < t.ear_closed_threshold:
            return "eyes_closed"
        gx = features.gaze_x if features.gaze_x is not None else 0.0
        gy = features.gaze_y if features.gaze_y is not None else 0.0
        if features.yaw_deg <= -t.yaw_away_deg or gx <= -t.gaze_away_threshold:
            return "looking_left"
        if features.yaw_deg >= t.yaw_away_deg or gx >= t.gaze_away_threshold:
            return "looking_right"
        if features.pitch_deg >= t.pitch_down_deg or gy >= t.gaze_away_threshold:
            return "looking_down"
        if features.pitch_deg <= t.pitch_up_deg or gy <= -t.gaze_away_threshold:
            return "looking_up"
        return "focused"

    def predict_baseline_score(self, features: AttentionFeatures) -> float:
        """Deterministic, explainable rule-based baseline score (0..100)."""
        if not features.face_detected or features.face_count <= 0:
            return 8.0

        t = self.thresholds
        score = 96.0

        if features.face_count > 1:
            score -= 32.0

        if not features.eyes_detected or features.ear < t.ear_closed_threshold:
            if features.eye_closed_seconds >= t.eye_closed_alert_seconds:
                score -= 52.0
            else:
                score -= 24.0

        yaw_excess = max(0.0, abs(features.yaw_deg) - (t.yaw_away_deg * 0.6))
        pitch_down_excess = max(0.0, features.pitch_deg - (t.pitch_down_deg * 0.7))
        pitch_up_excess = max(0.0, abs(min(0.0, features.pitch_deg)) - abs(t.pitch_up_deg * 0.7))
        score -= min(38.0, yaw_excess * 1.4)
        score -= min(30.0, (pitch_down_excess + pitch_up_excess) * 1.3)

        gaze_val = max(
            features.gaze_offset,
            abs(features.gaze_x or 0.0),
            abs(features.gaze_y or 0.0),
            features.center_offset * 0.8,
        )
        if gaze_val > t.gaze_away_threshold:
            score -= min(28.0, (gaze_val - t.gaze_away_threshold) * 55.0)

        if features.gaze_stability < 0.50:
            score -= min(10.0, (0.50 - features.gaze_stability) * 20.0)
        if features.brightness_norm < 0.15:
            score -= 12.0
        if features.audio_excess > 0.5:
            score -= min(18.0, (features.audio_excess - 0.5) * 32.0)

        if features.look_away_seconds >= t.look_away_alert_seconds:
            score -= min(22.0, (features.look_away_seconds - t.look_away_alert_seconds) * 3.5 + 8.0)

        return round(float(np.clip(score, 0.0, 100.0)), 2)

    def predict(self, features: AttentionFeatures) -> AttentionPrediction:
        """Run schema-validated prediction with latency measurement and honest baseline fallback."""
        t0 = time.perf_counter()
        baseline_score = self.predict_baseline_score(features)
        baseline_class = self.predict_baseline_class(features)

        if self._bundle is None:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return AttentionPrediction(
                attention_score=baseline_score,
                predicted_class=baseline_class,
                confidence_score=None,
                uncertain=False,
                class_probabilities={},
                classifier_mode="rule_baseline",
                model_status="Rule-Based Baseline",
                model_name=None,
                model_version=None,
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                inference_latency_ms=latency_ms,
            )

        if features.face_detected and features.face_count > 1:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return AttentionPrediction(
                attention_score=baseline_score,
                predicted_class="multiple_faces",
                confidence_score=1.0,
                uncertain=False,
                class_probabilities={"multiple_faces": 1.0},
                classifier_mode="trained_ml",
                model_status="Trained Model",
                model_name=self.selected_model_name,
                model_version=self.model_version,
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                inference_latency_ms=latency_ms,
            )

        try:
            pipeline = self._bundle["pipeline"]
            feature_dict = features.to_feature_dict()
            vec = validate_feature_vector(feature_dict, FEATURE_NAMES)
            classes = [str(c) for c in pipeline.classes_]
            probs = pipeline.predict_proba(vec)[0]
            prob_map = {cls: round(float(p), 4) for cls, p in zip(classes, probs)}
            best_idx = int(np.argmax(probs))
            best_class = classes[best_idx]
            best_conf = round(float(probs[best_idx]), 4)
            uncertain = best_conf < self.thresholds.confidence_threshold

            p_focused = prob_map.get("focused", 0.0)
            ml_score = round(p_focused * 100.0, 2)
            combined_score = round(0.70 * ml_score + 0.30 * baseline_score, 2)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

            return AttentionPrediction(
                attention_score=combined_score,
                predicted_class=best_class,
                confidence_score=best_conf,
                uncertain=uncertain,
                class_probabilities=prob_map,
                classifier_mode="trained_ml",
                model_status="Trained Model",
                model_name=self.selected_model_name,
                model_version=self.model_version,
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                inference_latency_ms=latency_ms,
            )
        except Exception:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return AttentionPrediction(
                attention_score=baseline_score,
                predicted_class=baseline_class,
                confidence_score=None,
                uncertain=True,
                class_probabilities={},
                classifier_mode="rule_baseline",
                model_status="Rule-Based Baseline",
                model_name=None,
                model_version=None,
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                inference_latency_ms=latency_ms,
            )

    def predict_attention_score(self, features: AttentionFeatures) -> float:
        return self.predict(features).attention_score

    def classify_band(self, score: float) -> str:
        if score >= self.thresholds.focused_min_score:
            return "Focused"
        if score >= self.thresholds.partial_min_score:
            return "Partially attentive"
        return "Distracted"

    def get_model_status(self) -> dict[str, Any]:
        """Return model availability, schema version, compatibility diagnostics, and test metrics."""
        metrics_data: dict[str, Any] | None = None
        if self.metrics_path and self.metrics_path.is_file():
            try:
                loaded = json.loads(self.metrics_path.read_text(encoding="utf-8"))
                # Only expose metrics matching current feature schema when trained model is loaded, or show incompatibility note
                metrics_data = loaded
            except Exception:
                metrics_data = None

        dataset_info = None
        if self._bundle and isinstance(self._bundle.get("dataset_info"), dict):
            dataset_info = self._bundle["dataset_info"]
        elif metrics_data and isinstance(metrics_data.get("dataset_summary"), dict):
            dataset_info = metrics_data["dataset_summary"]

        return {
            "model_available": self.is_trained_model_loaded,
            "classifier_mode": self.classifier_mode,
            "model_status": self.model_status_label,
            "selected_model_name": self.selected_model_name,
            "model_version": self.model_version,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "model_load_error": self.load_error,
            "model_path": str(self.model_path) if self.model_path else "",
            "confidence_threshold": self.thresholds.confidence_threshold,
            "supported_classes": list(ATTENTION_CLASSES),
            "feature_names": list(FEATURE_NAMES),
            "dataset_info": dataset_info,
            "evaluation_metrics": metrics_data if self.is_trained_model_loaded else None,
            "confusion_matrix_available": bool(
                self.is_trained_model_loaded
                and self.confusion_matrix_path
                and self.confusion_matrix_path.is_file()
            ),
        }


class WeaknessPriorityScorer:
    """Scikit-learn priority scoring for subjects and topics using real student metrics."""

    def __init__(self) -> None:
        X_train = np.array(
            [
                [0.85, 0.60, 1.0, 0.90, 0.80],
                [0.65, 0.40, 1.0, 0.70, 0.60],
                [0.50, 0.50, 0.0, 0.80, 0.60],
                [0.30, 0.20, 0.0, 0.40, 0.40],
                [0.10, 0.10, 0.0, 0.20, 0.20],
                [0.05, 0.05, 0.0, 0.10, 0.20],
            ],
            dtype=float,
        )
        y_train = np.array([0.96, 0.80, 0.64, 0.36, 0.18, 0.10], dtype=float)

        self._regressor = Pipeline(
            [
                ("scaler", StandardScaler()),
                ("reg", Ridge(alpha=0.5)),
            ]
        )
        self._regressor.fit(X_train, y_train)

    def score_weakness(
        self,
        avg_quiz_percentage: float | None,
        avg_attention_score: float | None,
        manual_weak: bool,
        days_until_exam: int | None,
        difficulty: int = 3,
    ) -> float:
        quiz_deficit = (
            max(0.0, (100.0 - avg_quiz_percentage) / 100.0)
            if avg_quiz_percentage is not None
            else (0.65 if manual_weak else 0.35)
        )
        low_attention = (
            max(0.0, (100.0 - avg_attention_score) / 100.0)
            if avg_attention_score is not None
            else 0.30
        )
        if days_until_exam is None:
            urgency = 0.25
        elif days_until_exam <= 0:
            urgency = 1.0
        else:
            urgency = max(0.1, min(1.0, 1.0 - (days_until_exam / 30.0)))

        difficulty_norm = float(np.clip((difficulty - 1) / 4.0, 0.0, 1.0))
        vec = np.array(
            [[quiz_deficit, low_attention, 1.0 if manual_weak else 0.0, urgency, difficulty_norm]],
            dtype=float,
        )
        raw = float(self._regressor.predict(vec)[0])
        return round(float(np.clip(raw, 0.05, 1.0)), 4)


attention_scorer = AttentionMLScorer()
weakness_scorer = WeaknessPriorityScorer()
