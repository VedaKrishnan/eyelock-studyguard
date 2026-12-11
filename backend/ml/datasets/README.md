# EyeLock StudyGuard — Multi-Participant Attention Dataset & Training Guide (Schema v2.0)

> **Important:** EyeLock StudyGuard estimates visual attention (`Focused`, `Looking Left`, `Looking Right`, `Looking Down`, `Looking Up`, `Eyes Closed`, `No Face`) plus `multiple_faces` detection. Looking away is **not** a definitive measure of lack of concentration. No synthetic training data or fabricated metrics are ever stored.

## Folder Structure

```text
backend/ml/
├── datasets/
│   ├── README.md
│   ├── raw/
│   │   └── collected_samples.csv            # Saved via /student/attention-dataset (consent-verified, anonymized)
│   └── processed/
│       └── validated_attention_dataset.csv  # Cleaned & deduplicated v2.0 dataset generated during training
├── models/
│   ├── face_landmarker.task
│   ├── attention_rf.joblib                  # Saved winning sklearn Pipeline + v2.0 feature schema
│   ├── attention_metrics.json               # Untouched test evaluation + calibration + baseline comparison
│   └── confusion_matrix.png
└── train_attention_model.py
```

## Exact v2.0 CSV Schema (27 Columns)

`sample_id,participant_id,session_id,timestamp,lighting_condition,camera_position,ear_left,ear_right,ear_average,yaw,pitch,roll,gaze_x,gaze_y,face_confidence,face_width,face_height,eye_closure_duration,looking_away_duration,ear_rolling_mean,ear_variation,head_movement_variation,gaze_stability,yaw_delta,pitch_delta,gaze_delta,label`

## Multi-Participant Collection Guidelines

- Obtain explicit consent in `/student/attention-dataset`.
- Record **multiple independent sessions per participant** across **Bright**, **Normal**, and **Dim** lighting and **Center**, **Low Angle**, **High Angle**, and **Side Offset** camera positions.
- Target **at least 1,000 valid samples per class** as an initial multi-participant collection goal (not a guaranteed accuracy target).

## Training & Evaluation Commands (PowerShell)

```powershell
Set-Location "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend"
.\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw --validate-only
.\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw
```

`train_attention_model.py` compares **Random Forest**, **Extra Trees**, **Calibrated SVM**, and **Gradient Boosting** on strict participant/session-grouped splits (~70% train / 15% val / 15% untouched test) and reports calibration (Brier & ECE), participant/condition breakdowns, and deltas against the rule-based baseline.
