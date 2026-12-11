from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

import joblib
import numpy as np

PLANNER_SCHEMA_VERSION = "1.0"

PLANNER_FEATURE_NAMES = (
    "completed_syllabus_pct",
    "total_syllabus_units",
    "previous_exam_marks",
    "latest_mock_pct",
    "avg_mock_pct",
    "mock_trend",
    "difficulty",
    "confidence_rating",
    "avg_attention_score",
)

PLANNER_DATASET_COLUMNS = (
    "record_id",
    "participant_id",
    "recorded_at",
    *PLANNER_FEATURE_NAMES,
    "final_exam_marks",
    "proficiency_class",
)

PROFICIENCY_CLASSES = ("Weak", "Average", "Strong")

PLANNER_MODEL_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "planner_models.joblib"
PLANNER_METRICS_PATH = Path(__file__).resolve().parents[2] / "ml" / "models" / "planner_metrics.json"
PLANNER_RAW_DATASET_PATH = (
    Path(__file__).resolve().parents[2] / "ml" / "datasets" / "planner" / "collected_performance.csv"
)


@dataclass(frozen=True)
class SubjectPredictionResult:
    predicted_marks: float
    proficiency_label: str
    cluster_pattern: str
    readiness_score: float
    prediction_source: str  # "Trained ML Pipeline" | "Rule-Based Transparent Fallback"
    confidence_note: str


class PlannerMLService:
    """Manages Random Forest Regressor, Random Forest Classifier, and K-Means for Exam Planner.

    Uses transparent rule-based fallback until trained on a real historical student dataset.
    """

    def __init__(
        self,
        model_path: Path | None = PLANNER_MODEL_PATH,
        metrics_path: Path | None = PLANNER_METRICS_PATH,
    ) -> None:
        self.model_path = model_path
        self.metrics_path = metrics_path
        self._bundle: dict[str, Any] | None = None
        self.load_error: str | None = None
        self.reload()

    def reload(self) -> bool:
        self._bundle = None
        self.load_error = None
        if not self.model_path or not self.model_path.is_file():
            return False
        try:
            bundle = joblib.load(self.model_path)
            if not isinstance(bundle, dict):
                self.load_error = "Invalid planner model bundle format."
                return False
            if str(bundle.get("schema_version") or "") != PLANNER_SCHEMA_VERSION:
                self.load_error = "Planner ML schema version mismatch; falling back to rule baseline."
                return False
            if tuple(bundle.get("feature_names") or ()) != PLANNER_FEATURE_NAMES:
                self.load_error = "Planner ML feature mismatch; falling back to rule baseline."
                return False
            for key in ("regressor", "classifier", "kmeans"):
                if key not in bundle:
                    self.load_error = f"Planner bundle missing '{key}'."
                    return False
            self._bundle = bundle
            return True
        except Exception as exc:
            self.load_error = f"Could not load planner models: {exc}"
            self._bundle = None
            return False

    @property
    def is_trained(self) -> bool:
        return self._bundle is not None

    @staticmethod
    def _build_feature_row(
        *,
        completed_syllabus_pct: float,
        total_syllabus_units: int,
        previous_exam_marks: float | None,
        latest_mock_pct: float | None,
        avg_mock_pct: float | None,
        mock_trend: float,
        difficulty: int,
        confidence_rating: int,
        avg_attention_score: float | None,
    ) -> np.ndarray:
        prev_m = float(previous_exam_marks) if previous_exam_marks is not None else (
            float(avg_mock_pct) if avg_mock_pct is not None else 55.0
        )
        lat_m = float(latest_mock_pct) if latest_mock_pct is not None else prev_m
        avg_m = float(avg_mock_pct) if avg_mock_pct is not None else prev_m
        att = float(avg_attention_score) if avg_attention_score is not None else 68.0
        return np.array(
            [
                [
                    float(np.clip(completed_syllabus_pct, 0.0, 100.0)),
                    float(max(1, total_syllabus_units)),
                    float(np.clip(prev_m, 0.0, 100.0)),
                    float(np.clip(lat_m, 0.0, 100.0)),
                    float(np.clip(avg_m, 0.0, 100.0)),
                    float(np.clip(mock_trend, -100.0, 100.0)),
                    float(np.clip(difficulty, 1, 5)),
                    float(np.clip(confidence_rating, 1, 5)),
                    float(np.clip(att, 0.0, 100.0)),
                ]
            ],
            dtype=np.float64,
        )

    @staticmethod
    def _rule_based_estimate(
        *,
        completed_syllabus_pct: float,
        previous_exam_marks: float | None,
        latest_mock_pct: float | None,
        avg_mock_pct: float | None,
        mock_trend: float,
        difficulty: int,
        confidence_rating: int,
        avg_attention_score: float | None,
        is_weak_flag: bool,
        revisions_completed: int,
        revision_required_count: int,
    ) -> SubjectPredictionResult:
        # Transparent weighted average over actually provided evidence (zero fabricated scores)
        weights_vals: list[tuple[float, float]] = []
        if latest_mock_pct is not None:
            weights_vals.append((0.36, float(latest_mock_pct)))
        if avg_mock_pct is not None:
            weights_vals.append((0.22, float(avg_mock_pct)))
        if previous_exam_marks is not None:
            weights_vals.append((0.20, float(previous_exam_marks)))
        weights_vals.append((0.14, float(completed_syllabus_pct)))
        if avg_attention_score is not None:
            weights_vals.append((0.08, float(avg_attention_score)))

        total_w = sum(w for w, _ in weights_vals)
        base_score = sum(w * v for w, v in weights_vals) / max(total_w, 1e-6)

        # Modest adjustments from student confidence, mock trend, and difficulty
        conf_adj = (confidence_rating - 3) * 2.5
        diff_adj = (3 - difficulty) * 1.5
        trend_adj = float(np.clip(mock_trend * 0.15, -6.0, 6.0))
        predicted = round(float(np.clip(base_score + conf_adj + diff_adj + trend_adj, 5.0, 99.0)), 1)

        if is_weak_flag and predicted >= 68.0:
            # Respect student's explicit weak tag lightly in classification edge
            proficiency = "Average"
        elif predicted < 55.0 or is_weak_flag:
            proficiency = "Weak"
        elif predicted < 75.0:
            proficiency = "Average"
        else:
            proficiency = "Strong"

        rev_ratio = (
            min(1.0, revisions_completed / max(1, revision_required_count))
            if revision_required_count > 0
            else 1.0
        )
        readiness = round(
            float(
                np.clip(
                    0.45 * predicted + 0.35 * completed_syllabus_pct + 20.0 * rev_ratio,
                    0.0,
                    100.0,
                )
            ),
            1,
        )

        if proficiency == "Weak":
            pattern = "Needs Intensive Support (Rule Baseline)"
        elif proficiency == "Average":
            pattern = "Steady Progress (Rule Baseline)"
        else:
            pattern = "Exam Ready (Rule Baseline)"

        return SubjectPredictionResult(
            predicted_marks=predicted,
            proficiency_label=proficiency,
            cluster_pattern=pattern,
            readiness_score=readiness,
            prediction_source="Rule-Based Transparent Fallback",
            confidence_note="Estimated using weighted mock/previous marks, syllabus %, and difficulty (no trained historical dataset yet).",
        )

    def predict_subject(
        self,
        *,
        completed_syllabus_pct: float,
        total_syllabus_units: int,
        previous_exam_marks: float | None,
        latest_mock_pct: float | None,
        avg_mock_pct: float | None,
        mock_trend: float,
        difficulty: int,
        confidence_rating: int,
        avg_attention_score: float | None,
        is_weak_flag: bool,
        revisions_completed: int,
        revision_required_count: int,
    ) -> SubjectPredictionResult:
        if self._bundle is None:
            return self._rule_based_estimate(
                completed_syllabus_pct=completed_syllabus_pct,
                previous_exam_marks=previous_exam_marks,
                latest_mock_pct=latest_mock_pct,
                avg_mock_pct=avg_mock_pct,
                mock_trend=mock_trend,
                difficulty=difficulty,
                confidence_rating=confidence_rating,
                avg_attention_score=avg_attention_score,
                is_weak_flag=is_weak_flag,
                revisions_completed=revisions_completed,
                revision_required_count=revision_required_count,
            )

        try:
            X = self._build_feature_row(
                completed_syllabus_pct=completed_syllabus_pct,
                total_syllabus_units=total_syllabus_units,
                previous_exam_marks=previous_exam_marks,
                latest_mock_pct=latest_mock_pct,
                avg_mock_pct=avg_mock_pct,
                mock_trend=mock_trend,
                difficulty=difficulty,
                confidence_rating=confidence_rating,
                avg_attention_score=avg_attention_score,
            )
            pred_marks = float(np.clip(self._bundle["regressor"].predict(X)[0], 0.0, 100.0))
            proficiency = str(self._bundle["classifier"].predict(X)[0])
            cluster_idx = int(self._bundle["kmeans"].predict(X)[0])
            cluster_labels: dict[int, str] = self._bundle.get("cluster_labels") or {}
            pattern = cluster_labels.get(cluster_idx, f"Cluster {cluster_idx}")

            rev_ratio = (
                min(1.0, revisions_completed / max(1, revision_required_count))
                if revision_required_count > 0
                else 1.0
            )
            readiness = round(
                float(np.clip(0.45 * pred_marks + 0.35 * completed_syllabus_pct + 20.0 * rev_ratio, 0.0, 100.0)),
                1,
            )
            return SubjectPredictionResult(
                predicted_marks=round(pred_marks, 1),
                proficiency_label=proficiency,
                cluster_pattern=pattern,
                readiness_score=readiness,
                prediction_source="Trained ML Pipeline",
                confidence_note=f"Generated by {self._bundle.get('regressor_name', 'RandomForestRegressor')} & {self._bundle.get('classifier_name', 'RandomForestClassifier')} (v{self._bundle.get('model_version', '1.0')}).",
            )
        except Exception:
            return self._rule_based_estimate(
                completed_syllabus_pct=completed_syllabus_pct,
                previous_exam_marks=previous_exam_marks,
                latest_mock_pct=latest_mock_pct,
                avg_mock_pct=avg_mock_pct,
                mock_trend=mock_trend,
                difficulty=difficulty,
                confidence_rating=confidence_rating,
                avg_attention_score=avg_attention_score,
                is_weak_flag=is_weak_flag,
                revisions_completed=revisions_completed,
                revision_required_count=revision_required_count,
            )

    def get_status(self) -> dict[str, Any]:
        metrics_data: dict[str, Any] | None = None
        if self.metrics_path and self.metrics_path.is_file():
            try:
                metrics_data = json.loads(self.metrics_path.read_text(encoding="utf-8"))
            except Exception:
                metrics_data = None

        dataset_rows = 0
        if PLANNER_RAW_DATASET_PATH.is_file():
            try:
                with PLANNER_RAW_DATASET_PATH.open("r", encoding="utf-8") as h:
                    dataset_rows = max(0, sum(1 for _ in h) - 1)
            except Exception:
                dataset_rows = 0

        return {
            "model_available": self.is_trained,
            "model_status": (
                "Trained Scikit-Learn Models"
                if self.is_trained
                else "Rule-Based Transparent Fallback (Insufficient Real Historical Dataset)"
            ),
            "model_version": str(self._bundle.get("model_version")) if self._bundle else None,
            "schema_version": PLANNER_SCHEMA_VERSION,
            "load_error": self.load_error,
            "regressor_name": str(self._bundle.get("regressor_name")) if self._bundle else None,
            "classifier_name": str(self._bundle.get("classifier_name")) if self._bundle else None,
            "clustering_name": "KMeans (k=3)" if self._bundle else None,
            "dataset_samples": (
                int((metrics_data or {}).get("dataset_summary", {}).get("valid_samples", dataset_rows))
                if metrics_data
                else dataset_rows
            ),
            "validation_metrics": metrics_data if self.is_trained else None,
            "model_path": str(self.model_path) if self.model_path else "",
        }


def compute_mock_summary(mock_percentages: list[float]) -> tuple[float | None, float | None, float]:
    """Return (latest_mock_pct, avg_mock_pct, mock_trend) from chronological mock scores."""
    if not mock_percentages:
        return None, None, 0.0
    latest = round(float(mock_percentages[-1]), 2)
    avg = round(float(sum(mock_percentages) / len(mock_percentages)), 2)
    trend = round(float(mock_percentages[-1] - mock_percentages[-2]), 2) if len(mock_percentages) >= 2 else 0.0
    return latest, avg, trend


def label_proficiency_from_score(score: float) -> str:
    if not math.isfinite(score):
        return "Average"
    if score < 55.0:
        return "Weak"
    if score < 75.0:
        return "Average"
    return "Strong"


planner_ml_service = PlannerMLService()
