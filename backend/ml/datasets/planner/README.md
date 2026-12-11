# EyeLock StudyGuard — Exam Planner ML Dataset

Stores anonymized, consent-verified historical academic performance & mock progression snapshots (`collected_performance.csv`) contributed via `POST /api/v1/planner/ml/contribute`.

Never stores student names. Requires `>= 30` real labeled outcomes across `>= 3` anonymized participants before running:

```powershell
Set-Location "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend"
.\.venv\Scripts\python.exe ml\train_planner_models.py --csv ml\datasets\planner\collected_performance.csv
```
