# EyeLock StudyGuard – AI Camera Attention Detection & Training System

## Disclaimer
EyeLock StudyGuard classifies **estimated visual attention** based solely on front-camera visual cues (`Focused`, `Looking Left`, `Looking Right`, `Looking Down`, `Looking Up`, `Eyes Closed`, `Face Not Detected`, plus separate `multiple_faces` detection). It is **not** a psychological or cognitive diagnosis.

## End-to-End Architecture

- **Dataset Collector Website ([/student/attention-dataset](../../website/src/app/student/attention-dataset/page.tsx))**:
  - Uses local browser `@mediapipe/tasks-vision` (`FaceLandmarker`) to extract the exact 13 numerical features (`ear_left`, `ear_right`, `ear_average`, `yaw`, `pitch`, `roll`, `gaze_x`, `gaze_y`, `face_confidence`, `face_width`, `face_height`, `eye_closure_duration`, `looking_away_duration`) plus iris coordinates.
  - Prevents ambiguous/duplicate rows, tracks per-class counts (`500–1,000` target per class), exports CSV (`DATASET_CSV_COLUMNS`), and saves validated sessions via `POST /api/v1/sessions/attention-dataset/samples` with anonymized participant IDs (`p_<hash>`).
- **Leakage-Free Training & Comparison ([train_attention_model.py](train_attention_model.py))**:
  - Cleans & validates CSVs (`processed/validated_attention_dataset.csv`).
  - Splits strictly by `participant_id` (when `>= 3` participants exist) or `session_id` (**70% Train / 15% Validation / 15% Test**) so frames from one recording never appear in both Train and Test.
  - Compares tuned `RandomForestClassifier`, `ExtraTreesClassifier`, and `SVC(probability=True)` using grouped cross-validation + validation Macro-F1, then evaluates the winning model once on the untouched Test split (`attention_rf.joblib`, `attention_metrics.json`, `confusion_matrix.png`).
- **Backend Real-Time Prediction & Fallback ([ml_service.py](../app/services/ml_service.py), [vision_service.py](../app/services/vision_service.py), [sessions.py](../app/api/v1/sessions.py))**:
  - Loads `backend/ml/models/attention_rf.joblib` if trained, outputting `predicted_class`, `prediction_confidence`, `class_probabilities`, `model_status` (`Trained Model` vs `Rule-Based Baseline`), sliding-window smoothing, confidence threshold (`0.55`), EMA score smoothing, and cooldown-protected warnings (`15s`).
  - Exposes `GET /api/v1/sessions/attention-model/status` and `GET /api/v1/sessions/attention-model/confusion-matrix`.

## Exact PowerShell Commands

```powershell
# 1. Install backend dependencies
Set-Location "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Start backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 3. Start website (new PowerShell window) and open dataset collector
Set-Location "C:\Users\vedak\.antigravity-ide\pdd eyelock\website"
npm run dev
# Visit http://localhost:3000/student/attention-dataset to collect & save/export labeled classes

# 4. Validate collected dataset
Set-Location "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend"
.\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw --validate-only

# 5. Train, compare models (RF vs ExtraTrees vs SVM), and evaluate on untouched test set
.\.venv\Scripts\python.exe ml\train_attention_model.py --csv ml\datasets\raw

# 6. Verify saved model status via API
Invoke-RestMethod http://localhost:8000/api/v1/sessions/attention-model/status | ConvertTo-Json -Depth 5
```
