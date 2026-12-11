r"""Real training, grouped model comparison, and evaluation for EyeLock Exam Planner ML models:
  1. RandomForestRegressor (vs GradientBoostingRegressor / Ridge) -> Expected Marks (0..100)
  2. RandomForestClassifier (vs ExtraTreesClassifier) -> Proficiency (Weak / Average / Strong)
  3. KMeans (k=3) -> Performance Pattern Clustering

Never fabricates data. Requires a real labeled historical performance CSV.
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
from typing import Any

import joblib
import numpy as np
from sklearn.cluster import KMeans
from sklearn.ensemble import (
    ExtraTreesClassifier,
    GradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    r2_score,
    root_mean_squared_error,
    silhouette_score,
)
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.planner_ml_service import (  # noqa: E402
    PLANNER_DATASET_COLUMNS,
    PLANNER_FEATURE_NAMES,
    PLANNER_METRICS_PATH,
    PLANNER_MODEL_PATH,
    PLANNER_RAW_DATASET_PATH,
    PLANNER_SCHEMA_VERSION,
    PROFICIENCY_CLASSES,
)


def validate_and_load_planner_csv(
    csv_path: Path = PLANNER_RAW_DATASET_PATH,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    if not csv_path.is_file():
        raise FileNotFoundError(f"Planner dataset CSV not found: {csv_path}")

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    removed_invalid = 0
    removed_dups = 0

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Planner dataset CSV has no header.")
        missing = [c for c in PLANNER_DATASET_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise ValueError(f"Planner dataset missing required columns: {missing}")

        for row in reader:
            rid = str(row.get("record_id") or "").strip()
            pid = str(row.get("participant_id") or "").strip()
            prof = str(row.get("proficiency_class") or "").strip()
            if not rid or not pid or prof not in PROFICIENCY_CLASSES:
                removed_invalid += 1
                continue
            if rid in seen_ids:
                removed_dups += 1
                continue
            try:
                y_marks = float(row["final_exam_marks"])
                if not math.isfinite(y_marks) or y_marks < 0.0 or y_marks > 100.0:
                    raise ValueError("final_exam_marks out of bounds")
                feats = [float(row[f]) for f in PLANNER_FEATURE_NAMES]
                if not all(math.isfinite(v) for v in feats):
                    raise ValueError("non-finite feature")
            except (TypeError, ValueError, KeyError):
                removed_invalid += 1
                continue

            seen_ids.add(rid)
            records.append(
                {
                    "participant_id": pid,
                    "feats": feats,
                    "marks": y_marks,
                    "proficiency": prof,
                }
            )

    if len(records) < 30:
        raise ValueError(
            f"Only {len(records)} valid labeled planner records found; collect at least 30 real records across participants/subjects before training."
        )

    X = np.array([r["feats"] for r in records], dtype=np.float64)
    y_marks = np.array([r["marks"] for r in records], dtype=np.float64)
    y_prof = np.array([r["proficiency"] for r in records], dtype=str)
    groups = np.array([r["participant_id"] for r in records], dtype=str)

    summary = {
        "valid_samples": len(records),
        "removed_invalid_rows": removed_invalid,
        "removed_duplicate_rows": removed_dups,
        "participants_count": len(set(groups.tolist())),
        "proficiency_distribution": dict(Counter(y_prof.tolist())),
        "marks_mean": round(float(np.mean(y_marks)), 2),
        "marks_std": round(float(np.std(y_marks)), 2),
    }
    return X, y_marks, y_prof, groups, summary


def train_planner_suite(
    X: np.ndarray,
    y_marks: np.ndarray,
    y_prof: np.ndarray,
    groups: np.ndarray,
    summary: dict[str, Any],
    *,
    model_out: Path = PLANNER_MODEL_PATH,
    metrics_out: Path = PLANNER_METRICS_PATH,
    random_state: int = 42,
) -> dict[str, Any]:
    unique_groups = np.unique(groups)
    if len(unique_groups) < 3:
        raise ValueError(
            f"Need at least 3 distinct anonymized participants to split without leakage; found {len(unique_groups)}."
        )

    idx = np.arange(len(y_marks))
    gss1 = GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=random_state)
    tr_idx, temp_idx = next(gss1.split(idx, y_prof, groups))
    gss2 = GroupShuffleSplit(n_splits=1, test_size=0.50, random_state=random_state + 1)
    va_rel, te_rel = next(gss2.split(temp_idx, y_prof[temp_idx], groups[temp_idx]))
    va_idx, te_idx = temp_idx[va_rel], temp_idx[te_rel]

    assert set(groups[tr_idx]).isdisjoint(set(groups[va_idx]))
    assert set(groups[tr_idx]).isdisjoint(set(groups[te_idx]))

    X_tr, X_va, X_te = X[tr_idx], X[va_idx], X[te_idx]
    ym_tr, ym_va, ym_te = y_marks[tr_idx], y_marks[va_idx], y_marks[te_idx]
    yp_tr, yp_va, yp_te = y_prof[tr_idx], y_prof[va_idx], y_prof[te_idx]

    # 1. Regression comparison: RandomForestRegressor vs GradientBoostingRegressor vs Ridge
    reg_candidates = {
        "RandomForestRegressor": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("reg", RandomForestRegressor(n_estimators=160, max_depth=8, random_state=random_state)),
        ]),
        "GradientBoostingRegressor": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("reg", GradientBoostingRegressor(n_estimators=120, learning_rate=0.08, max_depth=3, random_state=random_state)),
        ]),
        "Ridge": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("reg", Ridge(alpha=1.0)),
        ]),
    }
    reg_comp: list[dict[str, Any]] = []
    best_reg_name = ""
    best_reg_pipe = None
    best_reg_rmse = float("inf")
    for name, pipe in reg_candidates.items():
        pipe.fit(X_tr, ym_tr)
        preds_va = pipe.predict(X_va)
        rmse = float(root_mean_squared_error(ym_va, preds_va))
        mae = float(mean_absolute_error(ym_va, preds_va))
        r2 = float(r2_score(ym_va, preds_va))
        reg_comp.append({"model": name, "val_rmse": round(rmse, 3), "val_mae": round(mae, 3), "val_r2": round(r2, 4)})
        if rmse < best_reg_rmse:
            best_reg_rmse = rmse
            best_reg_name = name
            best_reg_pipe = pipe

    assert best_reg_pipe is not None
    reg_preds_te = best_reg_pipe.predict(X_te)
    reg_test_metrics = {
        "selected_model": best_reg_name,
        "test_rmse": round(float(root_mean_squared_error(ym_te, reg_preds_te)), 3),
        "test_mae": round(float(mean_absolute_error(ym_te, reg_preds_te)), 3),
        "test_r2": round(float(r2_score(ym_te, reg_preds_te)), 4),
    }

    # 2. Classification comparison: RandomForestClassifier vs ExtraTreesClassifier
    clf_candidates = {
        "RandomForestClassifier": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(n_estimators=160, max_depth=8, class_weight="balanced", random_state=random_state)),
        ]),
        "ExtraTreesClassifier": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", ExtraTreesClassifier(n_estimators=160, max_depth=10, class_weight="balanced", random_state=random_state)),
        ]),
    }
    clf_comp: list[dict[str, Any]] = []
    best_clf_name = ""
    best_clf_pipe = None
    best_clf_f1 = -1.0
    for name, pipe in clf_candidates.items():
        pipe.fit(X_tr, yp_tr)
        preds_va = pipe.predict(X_va)
        acc = float(accuracy_score(yp_va, preds_va))
        f1_m = float(f1_score(yp_va, preds_va, average="macro", zero_division=0))
        clf_comp.append({"model": name, "val_accuracy": round(acc, 4), "val_f1_macro": round(f1_m, 4)})
        if f1_m > best_clf_f1:
            best_clf_f1 = f1_m
            best_clf_name = name
            best_clf_pipe = pipe

    assert best_clf_pipe is not None
    clf_preds_te = best_clf_pipe.predict(X_te)
    clf_test_metrics = {
        "selected_model": best_clf_name,
        "test_accuracy": round(float(accuracy_score(yp_te, clf_preds_te)), 4),
        "test_f1_macro": round(float(f1_score(yp_te, clf_preds_te, average="macro", zero_division=0)), 4),
    }

    # 3. K-Means Pattern Clustering (k=3)
    kmeans_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("km", KMeans(n_clusters=3, n_init=10, random_state=random_state)),
    ])
    kmeans_pipe.fit(X_tr)
    km_tr_labels = kmeans_pipe.predict(X_tr)
    km_te_labels = kmeans_pipe.predict(X_te)

    # Map clusters semantically by average final_exam_marks in training split
    cluster_means: list[tuple[int, float]] = []
    for cid in range(3):
        mask = km_tr_labels == cid
        cluster_means.append((cid, float(np.mean(ym_tr[mask])) if np.any(mask) else 50.0))
    cluster_means.sort(key=lambda item: item[1])
    semantic_names = ["Needs Intensive Support", "Steady Progress", "Exam Ready"]
    cluster_labels = {cid: semantic_names[idx] for idx, (cid, _) in enumerate(cluster_means)}

    X_te_scaled = kmeans_pipe[:-1].transform(X_te)
    sil = (
        round(float(silhouette_score(X_te_scaled, km_te_labels)), 4)
        if len(set(km_te_labels.tolist())) >= 2 and len(X_te) > 3
        else None
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    model_version = f"1.0.0-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    metrics: dict[str, Any] = {
        "model_version": model_version,
        "schema_version": PLANNER_SCHEMA_VERSION,
        "trained_at": now_iso,
        "dataset_summary": summary,
        "split_counts": {
            "train": int(len(X_tr)),
            "validation": int(len(X_va)),
            "test": int(len(X_te)),
        },
        "regression_comparison_val": reg_comp,
        "regression_test": reg_test_metrics,
        "classification_comparison_val": clf_comp,
        "classification_test": clf_test_metrics,
        "clustering": {
            "algorithm": "KMeans(n_clusters=3)",
            "test_silhouette_score": sil,
            "cluster_labels": {str(k): v for k, v in cluster_labels.items()},
        },
    }

    model_out.parent.mkdir(parents=True, exist_ok=True)
    metrics_out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "schema_version": PLANNER_SCHEMA_VERSION,
            "model_version": model_version,
            "feature_names": list(PLANNER_FEATURE_NAMES),
            "regressor": best_reg_pipe,
            "regressor_name": best_reg_name,
            "classifier": best_clf_pipe,
            "classifier_name": best_clf_name,
            "kmeans": kmeans_pipe,
            "cluster_labels": cluster_labels,
            "trained_at": now_iso,
        },
        model_out,
    )
    metrics_out.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train EyeLock Exam Planner ML suite on real collected CSV.")
    parser.add_argument("--csv", type=Path, default=PLANNER_RAW_DATASET_PATH)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--model-out", type=Path, default=PLANNER_MODEL_PATH)
    parser.add_argument("--metrics-out", type=Path, default=PLANNER_METRICS_PATH)
    args = parser.parse_args()

    X, y_marks, y_prof, groups, summary = validate_and_load_planner_csv(args.csv)
    print(json.dumps(summary, indent=2))
    if args.validate_only:
        return
    metrics = train_planner_suite(
        X, y_marks, y_prof, groups, summary, model_out=args.model_out, metrics_out=args.metrics_out
    )
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
