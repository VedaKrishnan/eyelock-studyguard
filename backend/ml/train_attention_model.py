r"""Leakage-free v2 dataset validation, 4-model grouped comparison (RF, ExtraTrees, SVM, GradientBoosting),
calibration analysis, participant/condition breakdown, and baseline/previous-model comparison.

Usage examples (PowerShell from backend/):
  .\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw --validate-only
  .\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import (
    ExtraTreesClassifier,
    GradientBoostingClassifier,
    RandomForestClassifier,
)
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.utils.class_weight import compute_sample_weight

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.ml_service import (  # noqa: E402
    ATTENTION_CLASSES,
    AttentionFeatures,
    AttentionMLScorer,
    DATASET_CSV_COLUMNS,
    FEATURE_BOUNDS,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
)

DEFAULT_RAW_DIR = BACKEND_ROOT / "ml" / "datasets" / "raw"
DEFAULT_PROCESSED_CSV = BACKEND_ROOT / "ml" / "datasets" / "processed" / "validated_attention_dataset.csv"
DEFAULT_MODEL_OUT = BACKEND_ROOT / "ml" / "models" / "attention_rf.joblib"
DEFAULT_METRICS_OUT = BACKEND_ROOT / "ml" / "models" / "attention_metrics.json"
DEFAULT_CM_IMAGE_OUT = BACKEND_ROOT / "ml" / "models" / "confusion_matrix.png"


def validate_and_load_csv(
    csv_path: Path,
    processed_out: Path | None = DEFAULT_PROCESSED_CSV,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Load, validate, and deduplicate CSV dataset rows against v2 schema & physical bounds."""
    if csv_path.is_dir():
        csv_files = sorted(p for p in csv_path.glob("*.csv") if p.is_file())
        if not csv_files:
            raise FileNotFoundError(f"No labeled CSV files found in directory: {csv_path}")
    elif csv_path.is_file():
        csv_files = [csv_path]
    else:
        raise FileNotFoundError(f"Labeled CSV dataset not found: {csv_path}")

    total_rows = 0
    removed_invalid = 0
    removed_duplicates = 0
    seen_sample_ids: set[str] = set()
    seen_session_ts_label: set[tuple[str, str, str]] = set()
    prev_sig_by_session: dict[tuple[str, str], tuple[float, float, float, float, float]] = {}
    valid_records: list[dict[str, Any]] = []

    for fpath in csv_files:
        with fpath.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError(f"CSV file '{fpath}' has no header row.")
            missing_cols = [c for c in DATASET_CSV_COLUMNS if c not in reader.fieldnames]
            if missing_cols:
                raise ValueError(
                    f"CSV '{fpath.name}' is missing required v{FEATURE_SCHEMA_VERSION} schema columns: {missing_cols}"
                )

            for row in reader:
                total_rows += 1
                label = str(row.get("label") or "").strip().lower()
                if label not in ATTENTION_CLASSES:
                    removed_invalid += 1
                    continue

                sample_id = str(row.get("sample_id") or "").strip()
                participant_id = str(row.get("participant_id") or "").strip()
                session_id = str(row.get("session_id") or "").strip()
                timestamp = str(row.get("timestamp") or "").strip()
                lighting = str(row.get("lighting_condition") or "normal").strip().lower()
                camera_pos = str(row.get("camera_position") or "center").strip().lower()

                if not sample_id or not participant_id or not session_id or not timestamp:
                    removed_invalid += 1
                    continue

                if sample_id in seen_sample_ids:
                    removed_duplicates += 1
                    continue
                dedup_key = (session_id, timestamp, label)
                if dedup_key in seen_session_ts_label:
                    removed_duplicates += 1
                    continue

                feat_vals: list[float] = []
                valid_row = True
                for feat in FEATURE_NAMES:
                    raw_val = row.get(feat)
                    if raw_val is None or str(raw_val).strip() == "":
                        valid_row = False
                        break
                    try:
                        val = float(raw_val)
                    except (TypeError, ValueError):
                        valid_row = False
                        break
                    lo, hi = FEATURE_BOUNDS[feat]
                    if not math.isfinite(val) or val < lo or val > hi:
                        valid_row = False
                        break
                    feat_vals.append(val)

                if not valid_row:
                    removed_invalid += 1
                    continue

                feat_map = dict(zip(FEATURE_NAMES, feat_vals))
                if label != "no_face" and feat_map["face_confidence"] <= 0.0:
                    removed_invalid += 1
                    continue

                if label != "no_face":
                    sig = (
                        round(feat_map["ear_average"], 4),
                        round(feat_map["yaw"], 2),
                        round(feat_map["pitch"], 2),
                        round(feat_map["gaze_x"], 4),
                        round(feat_map["gaze_y"], 4),
                    )
                    if prev_sig_by_session.get((session_id, label)) == sig:
                        removed_duplicates += 1
                        continue
                    prev_sig_by_session[(session_id, label)] = sig

                seen_sample_ids.add(sample_id)
                seen_session_ts_label.add(dedup_key)
                clean_row = {
                    "sample_id": sample_id,
                    "participant_id": participant_id,
                    "session_id": session_id,
                    "timestamp": timestamp,
                    "lighting_condition": lighting,
                    "camera_position": camera_pos,
                    "label": label,
                    **feat_map,
                }
                valid_records.append(clean_row)

    if not valid_records:
        raise ValueError(
            "Dataset validation found 0 valid labeled rows after removing invalid/duplicate entries."
        )

    if processed_out is not None:
        processed_out.parent.mkdir(parents=True, exist_ok=True)
        with processed_out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(DATASET_CSV_COLUMNS))
            writer.writeheader()
            for rec in valid_records:
                writer.writerow({col: rec[col] for col in DATASET_CSV_COLUMNS})

    X = np.array([[rec[f] for f in FEATURE_NAMES] for rec in valid_records], dtype=np.float64)
    y = np.array([rec["label"] for rec in valid_records], dtype=str)
    participants = np.array([rec["participant_id"] for rec in valid_records], dtype=str)
    sessions = np.array([rec["session_id"] for rec in valid_records], dtype=str)
    lighting_arr = np.array([rec["lighting_condition"] for rec in valid_records], dtype=str)
    camera_arr = np.array([rec["camera_position"] for rec in valid_records], dtype=str)

    class_counts = dict(Counter(y.tolist()))
    min_cls = min(class_counts.values())
    max_cls = max(class_counts.values())
    imbalance_ratio = round(float(max_cls / max(min_cls, 1)), 2)

    summary = {
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "total_raw_rows": total_rows,
        "valid_samples": len(valid_records),
        "removed_invalid_rows": removed_invalid,
        "removed_duplicate_rows": removed_duplicates,
        "participants_count": len(set(participants.tolist())),
        "sessions_count": len(set(sessions.tolist())),
        "participant_distribution": dict(Counter(participants.tolist())),
        "session_distribution": dict(Counter(sessions.tolist())),
        "lighting_distribution": dict(Counter(lighting_arr.tolist())),
        "camera_position_distribution": dict(Counter(camera_arr.tolist())),
        "class_distribution": {k: class_counts[k] for k in ATTENTION_CLASSES if k in class_counts},
        "missing_classes": [k for k in ATTENTION_CLASSES if k not in class_counts],
        "imbalance_ratio": imbalance_ratio,
        "imbalance_warning": (
            f"Class imbalance detected (max/min ratio {imbalance_ratio}:1)."
            if imbalance_ratio >= 2.0
            else None
        ),
        "processed_dataset_path": str(processed_out) if processed_out else None,
    }
    return X, y, participants, sessions, lighting_arr, camera_arr, summary


def _choose_group_split_indices(
    y: np.ndarray,
    groups: np.ndarray,
    *,
    test_ratio: float = 0.15,
    val_ratio: float = 0.15,
    random_state: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Split strictly by participant or recording session into ~70% train / 15% val / 15% test."""
    unique_groups = np.unique(groups)
    if len(unique_groups) < 3:
        raise ValueError(
            f"Need at least 3 distinct groups (participants or recording sessions) to create "
            f"leakage-free Train/Validation/Test splits; found {len(unique_groups)}."
        )

    indices = np.arange(len(y))
    n_labels_total = len(set(y.tolist()))
    best_split: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
    best_score = -1e9

    for seed in range(random_state, random_state + 40):
        gss_outer = GroupShuffleSplit(
            n_splits=1, test_size=(test_ratio + val_ratio), random_state=seed
        )
        train_idx, temp_idx = next(gss_outer.split(indices, y, groups))
        temp_groups = groups[temp_idx]
        if len(np.unique(temp_groups)) < 2:
            continue

        rel_test = test_ratio / (test_ratio + val_ratio)
        gss_inner = GroupShuffleSplit(n_splits=1, test_size=rel_test, random_state=seed + 100)
        val_rel, test_rel = next(gss_inner.split(temp_idx, y[temp_idx], temp_groups))
        val_idx = temp_idx[val_rel]
        test_idx = temp_idx[test_rel]

        cov_train = len(set(y[train_idx].tolist()))
        cov_val = len(set(y[val_idx].tolist()))
        cov_test = len(set(y[test_idx].tolist()))
        ratio_err = (
            abs(len(train_idx) / len(y) - 0.70)
            + abs(len(val_idx) / len(y) - 0.15)
            + abs(len(test_idx) / len(y) - 0.15)
        )
        score = (cov_train * 10 + cov_val * 6 + cov_test * 6) - ratio_err * 20
        if cov_train == n_labels_total and score > best_score:
            best_score = score
            best_split = (train_idx, val_idx, test_idx)

    if best_split is None:
        gss_outer = GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=random_state)
        train_idx, temp_idx = next(gss_outer.split(indices, y, groups))
        gss_inner = GroupShuffleSplit(n_splits=1, test_size=0.50, random_state=random_state)
        val_rel, test_rel = next(gss_inner.split(temp_idx, y[temp_idx], groups[temp_idx]))
        best_split = (train_idx, temp_idx[val_rel], temp_idx[test_rel])

    tr, va, te = best_split
    g_tr, g_va, g_te = set(groups[tr].tolist()), set(groups[va].tolist()), set(groups[te].tolist())
    assert g_tr.isdisjoint(g_va) and g_tr.isdisjoint(g_te) and g_va.isdisjoint(g_te), (
        "Data leakage detected between split groups!"
    )
    return tr, va, te


def _compute_calibration_metrics(
    y_true: np.ndarray,
    probs: np.ndarray,
    classes: list[str],
    n_bins: int = 5,
) -> dict[str, Any]:
    """Compute multiclass Brier score and Expected Calibration Error (ECE) on predicted confidences."""
    class_to_idx = {c: i for i, c in enumerate(classes)}
    pred_indices = np.argmax(probs, axis=1)
    confidences = np.max(probs, axis=1)
    correct = np.array([1.0 if classes[int(pred_indices[i])] == y_true[i] else 0.0 for i in range(len(y_true))])

    # Multiclass Brier score
    one_hot = np.zeros_like(probs)
    for i, lbl in enumerate(y_true):
        if lbl in class_to_idx:
            one_hot[i, class_to_idx[lbl]] = 1.0
    brier = float(np.mean(np.sum((probs - one_hot) ** 2, axis=1)))

    # Reliability bins & ECE
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    reliability_bins: list[dict[str, Any]] = []
    for b_idx in range(n_bins):
        lo, hi = bins[b_idx], bins[b_idx + 1]
        if b_idx == n_bins - 1:
            mask = (confidences >= lo) & (confidences <= hi)
        else:
            mask = (confidences >= lo) & (confidences < hi)
        count = int(np.sum(mask))
        if count > 0:
            avg_conf = float(np.mean(confidences[mask]))
            emp_acc = float(np.mean(correct[mask]))
            ece += (count / len(y_true)) * abs(emp_acc - avg_conf)
            reliability_bins.append(
                {
                    "range": f"{lo:.1f}-{hi:.1f}",
                    "count": count,
                    "mean_confidence": round(avg_conf, 4),
                    "empirical_accuracy": round(emp_acc, 4),
                }
            )
        else:
            reliability_bins.append(
                {"range": f"{lo:.1f}-{hi:.1f}", "count": 0, "mean_confidence": None, "empirical_accuracy": None}
            )

    return {
        "multiclass_brier_score": round(brier, 4),
        "expected_calibration_error": round(float(ece), 4),
        "mean_confidence": round(float(np.mean(confidences)), 4),
        "reliability_bins": reliability_bins,
    }


def _evaluate_rule_baseline(
    X_split: np.ndarray,
    y_split: np.ndarray,
    labels_order: list[str],
) -> dict[str, Any]:
    """Evaluate existing Rule-Based Baseline on identical untouched Test set for fair comparison."""
    baseline_scorer = AttentionMLScorer(model_path=None, metrics_path=None, confusion_matrix_path=None)
    preds: list[str] = []
    idx = {name: i for i, name in enumerate(FEATURE_NAMES)}

    for row in X_split:
        fc = float(row[idx["face_confidence"]])
        fw = float(row[idx["face_width"]])
        fh = float(row[idx["face_height"]])
        ear_avg = float(row[idx["ear_average"]])
        feat = AttentionFeatures(
            face_detected=fc > 0.0 and (fw > 0.0 or fh > 0.0),
            eyes_detected=ear_avg >= baseline_scorer.thresholds.ear_closed_threshold,
            center_offset=0.0,
            face_area_ratio=fw * fh,
            brightness_norm=0.55,
            audio_excess=0.0,
            ear=ear_avg,
            ear_left=float(row[idx["ear_left"]]),
            ear_right=float(row[idx["ear_right"]]),
            yaw_deg=float(row[idx["yaw"]]),
            pitch_deg=float(row[idx["pitch"]]),
            roll_deg=float(row[idx["roll"]]),
            gaze_offset=float(math.hypot(row[idx["gaze_x"]], row[idx["gaze_y"]])),
            gaze_x=float(row[idx["gaze_x"]]),
            gaze_y=float(row[idx["gaze_y"]]),
            face_confidence=fc,
            face_width=fw,
            face_height=fh,
            eye_closed_seconds=float(row[idx["eye_closure_duration"]]),
            look_away_seconds=float(row[idx["looking_away_duration"]]),
            ear_rolling_mean=float(row[idx["ear_rolling_mean"]]),
            ear_variation=float(row[idx["ear_variation"]]),
            head_movement_variation=float(row[idx["head_movement_variation"]]),
            gaze_stability=float(row[idx["gaze_stability"]]),
            yaw_delta=float(row[idx["yaw_delta"]]),
            pitch_delta=float(row[idx["pitch_delta"]]),
            gaze_delta=float(row[idx["gaze_delta"]]),
            face_count=1 if fc > 0.0 else 0,
        )
        preds.append(baseline_scorer.predict_baseline_class(feat))

    y_pred = np.array(preds, dtype=str)
    return {
        "samples": int(len(y_split)),
        "accuracy": round(float(accuracy_score(y_split, y_pred)), 4),
        "precision_macro": round(
            float(precision_score(y_split, y_pred, labels=labels_order, average="macro", zero_division=0)), 4
        ),
        "recall_macro": round(
            float(recall_score(y_split, y_pred, labels=labels_order, average="macro", zero_division=0)), 4
        ),
        "f1_macro": round(
            float(f1_score(y_split, y_pred, labels=labels_order, average="macro", zero_division=0)), 4
        ),
        "f1_weighted": round(
            float(f1_score(y_split, y_pred, labels=labels_order, average="weighted", zero_division=0)), 4
        ),
    }


def _subgroup_breakdown(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    group_values: np.ndarray,
    labels_order: list[str],
) -> dict[str, dict[str, Any]]:
    breakdown: dict[str, dict[str, Any]] = {}
    for g in sorted(set(group_values.tolist())):
        mask = group_values == g
        yt = y_true[mask]
        yp = y_pred[mask]
        breakdown[g] = {
            "samples": int(len(yt)),
            "accuracy": round(float(accuracy_score(yt, yp)), 4),
            "f1_macro": round(
                float(f1_score(yt, yp, labels=labels_order, average="macro", zero_division=0)), 4
            ),
        }
    return breakdown


def _evaluate_split(
    model: Pipeline,
    X_split: np.ndarray,
    y_split: np.ndarray,
    labels_order: list[str],
    *,
    include_full_report: bool = False,
    participants_split: np.ndarray | None = None,
    lighting_split: np.ndarray | None = None,
    camera_split: np.ndarray | None = None,
) -> dict[str, Any]:
    preds = model.predict(X_split)
    cm = confusion_matrix(y_split, preds, labels=labels_order)
    prec_per = precision_score(y_split, preds, labels=labels_order, average=None, zero_division=0)
    rec_per = recall_score(y_split, preds, labels=labels_order, average=None, zero_division=0)
    f1_per = f1_score(y_split, preds, labels=labels_order, average=None, zero_division=0)
    supports = [int(np.sum(y_split == lbl)) for lbl in labels_order]

    per_class = {
        lbl: {
            "precision": round(float(prec_per[i]), 4),
            "recall": round(float(rec_per[i]), 4),
            "f1": round(float(f1_per[i]), 4),
            "support": supports[i],
        }
        for i, lbl in enumerate(labels_order)
    }

    out: dict[str, Any] = {
        "samples": int(len(y_split)),
        "accuracy": round(float(accuracy_score(y_split, preds)), 4),
        "precision_macro": round(
            float(precision_score(y_split, preds, average="macro", zero_division=0)), 4
        ),
        "recall_macro": round(
            float(recall_score(y_split, preds, average="macro", zero_division=0)), 4
        ),
        "f1_macro": round(float(f1_score(y_split, preds, average="macro", zero_division=0)), 4),
        "precision_weighted": round(
            float(precision_score(y_split, preds, average="weighted", zero_division=0)), 4
        ),
        "recall_weighted": round(
            float(recall_score(y_split, preds, average="weighted", zero_division=0)), 4
        ),
        "f1_weighted": round(
            float(f1_score(y_split, preds, average="weighted", zero_division=0)), 4
        ),
        "labels": labels_order,
        "per_class": per_class,
        "confusion_matrix": cm.tolist(),
    }

    if hasattr(model, "predict_proba"):
        probs = model.predict_proba(X_split)
        model_classes = [str(c) for c in model.classes_]
        out["calibration"] = _compute_calibration_metrics(y_split, probs, model_classes)

    if participants_split is not None:
        out["by_participant"] = _subgroup_breakdown(y_split, preds, participants_split, labels_order)
    if lighting_split is not None:
        out["by_lighting_condition"] = _subgroup_breakdown(y_split, preds, lighting_split, labels_order)
    if camera_split is not None:
        out["by_camera_position"] = _subgroup_breakdown(y_split, preds, camera_split, labels_order)
    if include_full_report:
        out["classification_report"] = classification_report(
            y_split, preds, labels=labels_order, zero_division=0
        )
    return out


def _save_confusion_matrix_plot(
    cm: list[list[int]],
    labels: list[str],
    out_path: Path,
    title: str,
) -> None:
    arr = np.array(cm, dtype=int)
    fig, ax = plt.subplots(figsize=(8.4, 7.0), dpi=160)
    fig.patch.set_facecolor("#0b132b")
    ax.set_facecolor("#0b132b")
    im = ax.imshow(arr, interpolation="nearest", cmap="Blues")
    cbar = fig.colorbar(im, ax=ax)
    cbar.ax.yaxis.set_tick_params(color="#cbd5e1")
    plt.setp(plt.getp(cbar.ax.axes, "yticklabels"), color="#cbd5e1")

    ax.set_xticks(np.arange(len(labels)))
    ax.set_yticks(np.arange(len(labels)))
    ax.set_xticklabels(labels, rotation=32, ha="right", color="#e2e8f0", fontsize=9)
    ax.set_yticklabels(labels, color="#e2e8f0", fontsize=9)
    ax.set_xlabel("Predicted Visual Attention Class", color="#22d3ee", fontsize=10, labelpad=8)
    ax.set_ylabel("True Labeled Class", color="#22d3ee", fontsize=10, labelpad=8)
    ax.set_title(title, color="#f8fafc", fontsize=11, pad=12)

    thresh = arr.max() / 2.0 if arr.size else 0
    for i in range(arr.shape[0]):
        for j in range(arr.shape[1]):
            ax.text(
                j,
                i,
                str(arr[i, j]),
                ha="center",
                va="center",
                color="#0b132b" if arr[i, j] > thresh else "#f8fafc",
                fontsize=9,
                fontweight="bold",
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path, facecolor=fig.get_facecolor())
    plt.close(fig)


def train_compare_and_evaluate(
    X: np.ndarray,
    y: np.ndarray,
    participants: np.ndarray,
    sessions: np.ndarray,
    dataset_summary: dict[str, Any],
    *,
    lighting: np.ndarray | None = None,
    camera_positions: np.ndarray | None = None,
    model_out: Path = DEFAULT_MODEL_OUT,
    metrics_out: Path = DEFAULT_METRICS_OUT,
    cm_image_out: Path = DEFAULT_CM_IMAGE_OUT,
    random_state: int = 42,
) -> dict[str, Any]:
    """Compare RF, ExtraTrees, SVM, and GradientBoosting on grouped splits without leakage."""
    unique_labels = set(y.tolist())
    if len(unique_labels) < 2:
        raise ValueError("Need at least 2 distinct attention classes to train.")

    n_participants = len(np.unique(participants))
    if n_participants >= 3:
        grouping_key = "participant_id"
        groups = participants
    else:
        grouping_key = "session_id"
        groups = sessions

    train_idx, val_idx, test_idx = _choose_group_split_indices(
        y, groups, test_ratio=0.15, val_ratio=0.15, random_state=random_state
    )
    X_train, y_train, g_train = X[train_idx], y[train_idx], groups[train_idx]
    X_val, y_val = X[val_idx], y[val_idx]
    X_test, y_test = X[test_idx], y[test_idx]

    labels_order = [lbl for lbl in ATTENTION_CLASSES if lbl in unique_labels]

    # Check if previous evaluation exists for comparison before overwriting
    previous_metrics: dict[str, Any] | None = None
    if metrics_out.is_file():
        try:
            prev = json.loads(metrics_out.read_text(encoding="utf-8"))
            if isinstance(prev, dict) and "test" in prev:
                previous_metrics = {
                    "model_version": prev.get("model_version"),
                    "selected_model_name": prev.get("selected_model_name"),
                    "test_accuracy": prev["test"].get("accuracy"),
                    "test_f1_macro": prev["test"].get("f1_macro"),
                }
        except Exception:
            previous_metrics = None

    _, min_class_train = np.unique(y_train, return_counts=True)
    min_cls_in_train = int(np.min(min_class_train))

    candidate_specs: list[tuple[str, list[dict[str, Any]]]] = [
        (
            "RandomForestClassifier",
            [
                {"n_estimators": 160, "max_depth": 10, "min_samples_leaf": 2},
                {"n_estimators": 260, "max_depth": 16, "min_samples_leaf": 1},
            ],
        ),
        (
            "ExtraTreesClassifier",
            [
                {"n_estimators": 160, "max_depth": 12, "min_samples_leaf": 2},
                {"n_estimators": 260, "max_depth": 18, "min_samples_leaf": 1},
            ],
        ),
        (
            "CalibratedSVC",
            [
                {"C": 1.0, "gamma": "scale"},
                {"C": 5.0, "gamma": "scale"},
            ],
        ),
        (
            "GradientBoostingClassifier",
            [
                {"n_estimators": 100, "learning_rate": 0.08, "max_depth": 3},
                {"n_estimators": 150, "learning_rate": 0.10, "max_depth": 4},
            ],
        ),
    ]

    n_train_groups = len(np.unique(g_train))
    cv_splitter = None
    if n_train_groups >= 3:
        n_splits = min(3, n_train_groups)
        try:
            cv_splitter = StratifiedGroupKFold(n_splits=n_splits)
        except Exception:
            cv_splitter = GroupKFold(n_splits=n_splits)

    def _build_pipeline(name: str, p: dict[str, Any], max_cls_count_for_cv: int) -> tuple[Pipeline, bool]:
        if name == "RandomForestClassifier":
            clf = RandomForestClassifier(
                **p, class_weight="balanced_subsample", random_state=random_state, n_jobs=-1
            )
            return Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler()), ("clf", clf)]), False
        if name == "ExtraTreesClassifier":
            clf = ExtraTreesClassifier(
                **p, class_weight="balanced", random_state=random_state, n_jobs=-1
            )
            return Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler()), ("clf", clf)]), False
        if name == "CalibratedSVC":
            base_svc = SVC(**p, kernel="rbf", class_weight="balanced", random_state=random_state)
            if max_cls_count_for_cv >= 3:
                clf = CalibratedClassifierCV(base_svc, cv=min(3, max_cls_count_for_cv), method="sigmoid")
            else:
                clf = SVC(**p, kernel="rbf", probability=True, class_weight="balanced", random_state=random_state)
            return Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler()), ("clf", clf)]), False
        clf = GradientBoostingClassifier(**p, random_state=random_state)
        return Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler()), ("clf", clf)]), True

    train_start = time.perf_counter()
    comparison: list[dict[str, Any]] = []
    best_model_name = ""
    best_pipeline: Pipeline | None = None
    best_params: dict[str, Any] = {}
    best_val_eval: dict[str, Any] | None = None
    best_selector_score = -1.0

    for model_name, param_grid in candidate_specs:
        family_best_val = None
        family_best_pipe = None
        family_best_params: dict[str, Any] = {}
        family_best_cv = None
        family_best_key = -1.0

        for params in param_grid:
            cv_f1_scores: list[float] = []
            if cv_splitter is not None:
                for cv_tr, cv_va in cv_splitter.split(X_train, y_train, g_train):
                    y_cv_tr = y_train[cv_tr]
                    if len(set(y_cv_tr.tolist())) < 2:
                        continue
                    _, cv_counts = np.unique(y_cv_tr, return_counts=True)
                    cv_pipe, needs_sw = _build_pipeline(model_name, params, int(np.min(cv_counts)))
                    if needs_sw:
                        sw = compute_sample_weight("balanced", y_cv_tr)
                        cv_pipe.fit(X_train[cv_tr], y_cv_tr, clf__sample_weight=sw)
                    else:
                        cv_pipe.fit(X_train[cv_tr], y_cv_tr)
                    cv_pred = cv_pipe.predict(X_train[cv_va])
                    cv_f1_scores.append(
                        float(f1_score(y_train[cv_va], cv_pred, average="macro", zero_division=0))
                    )

            pipe, needs_sw = _build_pipeline(model_name, params, min_cls_in_train)
            if needs_sw:
                sw_train = compute_sample_weight("balanced", y_train)
                pipe.fit(X_train, y_train, clf__sample_weight=sw_train)
            else:
                pipe.fit(X_train, y_train)

            val_eval = _evaluate_split(pipe, X_val, y_val, labels_order)
            selector_key = val_eval["f1_macro"] + 0.05 * val_eval["accuracy"]
            if selector_key > family_best_key:
                family_best_key = selector_key
                family_best_val = val_eval
                family_best_pipe = pipe
                family_best_params = params
                family_best_cv = round(float(np.mean(cv_f1_scores)), 4) if cv_f1_scores else None

        assert family_best_val is not None and family_best_pipe is not None
        comparison.append(
            {
                "model_name": model_name,
                "best_params": family_best_params,
                "grouped_cv_f1_macro": family_best_cv,
                "validation_accuracy": family_best_val["accuracy"],
                "validation_f1_macro": family_best_val["f1_macro"],
                "validation_f1_weighted": family_best_val["f1_weighted"],
            }
        )
        if family_best_key > best_selector_score:
            best_selector_score = family_best_key
            best_model_name = model_name
            best_pipeline = family_best_pipe
            best_params = family_best_params
            best_val_eval = family_best_val

    training_time_seconds = round(time.perf_counter() - train_start, 3)

    assert best_pipeline is not None and best_val_eval is not None
    eval_start = time.perf_counter()
    test_eval = _evaluate_split(
        best_pipeline,
        X_test,
        y_test,
        labels_order,
        include_full_report=True,
        participants_split=participants[test_idx],
        lighting_split=lighting[test_idx] if lighting is not None else None,
        camera_split=camera_positions[test_idx] if camera_positions is not None else None,
    )
    baseline_test_eval = _evaluate_rule_baseline(X_test, y_test, labels_order)
    evaluation_time_seconds = round(time.perf_counter() - eval_start, 3)

    now_iso = datetime.now(timezone.utc).isoformat()
    model_version = f"2.0.0-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    comparison_summary: dict[str, Any] = {
        "rule_based_baseline_test": baseline_test_eval,
        "accuracy_delta_vs_rule_baseline": round(
            test_eval["accuracy"] - baseline_test_eval["accuracy"], 4
        ),
        "f1_macro_delta_vs_rule_baseline": round(
            test_eval["f1_macro"] - baseline_test_eval["f1_macro"], 4
        ),
        "previous_trained_model": previous_metrics,
    }
    if previous_metrics and isinstance(previous_metrics.get("test_accuracy"), (int, float)):
        comparison_summary["accuracy_delta_vs_previous_model"] = round(
            test_eval["accuracy"] - float(previous_metrics["test_accuracy"]), 4
        )
        comparison_summary["f1_macro_delta_vs_previous_model"] = round(
            test_eval["f1_macro"] - float(previous_metrics["test_f1_macro"]), 4
        )

    metrics: dict[str, Any] = {
        "model_version": model_version,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "selected_model_name": best_model_name,
        "selected_model_params": best_params,
        "trained_at": now_iso,
        "grouping_strategy": grouping_key,
        "feature_names": list(FEATURE_NAMES),
        "supported_classes": labels_order,
        "split_counts": {
            "train_samples": int(len(X_train)),
            "validation_samples": int(len(X_val)),
            "test_samples": int(len(X_test)),
            "train_groups": len(set(groups[train_idx].tolist())),
            "validation_groups": len(set(groups[val_idx].tolist())),
            "test_groups": len(set(groups[test_idx].tolist())),
        },
        "dataset_summary": dataset_summary,
        "model_comparison_validation": comparison,
        "validation": best_val_eval,
        "test": test_eval,
        "baseline_and_previous_comparison": comparison_summary,
        "training_time_seconds": training_time_seconds,
        "evaluation_time_seconds": evaluation_time_seconds,
    }

    model_out.parent.mkdir(parents=True, exist_ok=True)
    metrics_out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "pipeline": best_pipeline,
            "model_name": best_model_name,
            "model_version": model_version,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "feature_names": list(FEATURE_NAMES),
            "class_labels": labels_order,
            "dataset_info": dataset_summary,
            "trained_at": now_iso,
        },
        model_out,
    )
    metrics_out.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    _save_confusion_matrix_plot(
        test_eval["confusion_matrix"],
        labels_order,
        cm_image_out,
        title=f"EyeLock Untouched Test Confusion Matrix ({best_model_name})",
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate real EyeLock v2 dataset, compare RF/ExtraTrees/SVM/GB without leakage, and evaluate on untouched test split."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_RAW_DIR,
        help="Path to labeled CSV file or directory containing CSV files (default: backend/ml/datasets/raw)",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate and clean the dataset without training models.",
    )
    parser.add_argument("--model-out", type=Path, default=DEFAULT_MODEL_OUT)
    parser.add_argument("--metrics-out", type=Path, default=DEFAULT_METRICS_OUT)
    parser.add_argument("--cm-out", type=Path, default=DEFAULT_CM_IMAGE_OUT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    X, y, participants, sessions, lighting_arr, camera_arr, summary = validate_and_load_csv(args.csv)
    print("Dataset Validation Summary:")
    print(json.dumps(summary, indent=2))

    if args.validate_only:
        return

    metrics = train_compare_and_evaluate(
        X,
        y,
        participants,
        sessions,
        summary,
        lighting=lighting_arr,
        camera_positions=camera_arr,
        model_out=args.model_out,
        metrics_out=args.metrics_out,
        cm_image_out=args.cm_out,
        random_state=args.seed,
    )
    print("\nTraining Complete!")
    print(
        json.dumps(
            {
                "selected_model_name": metrics["selected_model_name"],
                "selected_model_params": metrics["selected_model_params"],
                "model_version": metrics["model_version"],
                "feature_schema_version": metrics["feature_schema_version"],
                "grouping_strategy": metrics["grouping_strategy"],
                "split_counts": metrics["split_counts"],
                "model_comparison_validation": metrics["model_comparison_validation"],
                "test_accuracy": metrics["test"]["accuracy"],
                "test_f1_macro": metrics["test"]["f1_macro"],
                "test_calibration": metrics["test"].get("calibration"),
                "baseline_and_previous_comparison": metrics["baseline_and_previous_comparison"],
            },
            indent=2,
        )
    )
    print("\nUntouched Test Classification Report:")
    print(metrics["test"]["classification_report"])


if __name__ == "__main__":
    main()
