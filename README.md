# EyeLock StudyGuard

AI-powered student study monitoring, adaptive exam planning, and parent progress reporting application.

## Architecture Overview

- `backend/`: Python **FastAPI** API server, **PostgreSQL** ORM via **SQLAlchemy 2.0**, **Alembic** migrations, **Scikit-learn** attention & weakness-priority models, **OpenCV** camera attention feature extraction, **Ollama + Llama** AI tutoring and topic quiz generation, **Firebase Cloud Messaging (FCM)** push reminders, and **SMTP** parent email reporting with retry handling.
- `mobile/`: **React Native + Expo + TypeScript** Android application with separate Student and Parent portals, custom **Kotlin** native Android module (`modules/eyelock-kiosk`) for Android Screen Pinning (`startLockTask` / `stopLockTask`), LockTask mode verification, and hardware alert beep (`ToneGenerator`), wired via Expo config plugin (`plugins/withEyeLockKiosk.js`).
- `website/`: **Next.js + TypeScript** web companion portal for Student (Home, Exam Planner, AI Chat, Performance, Profile) and Parent (Linked Student Reports, Weekly Charts, Email Delivery Status).

## Exact Commands to Run

### 1. Start PostgreSQL & Configure Backend

1. Ensure PostgreSQL 16 is running and create the database:
   ```sql
   CREATE DATABASE eyelock_studyguard;
   ```
2. Copy environment configuration and set your secrets:
   ```powershell
   cd backend
   Copy-Item .env.example .env
   ```
   Update `DATABASE_URL`, `JWT_SECRET_KEY`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, the email settings, and `FIREBASE_CREDENTIALS_PATH` in `backend\.env`.
   For Gmail delivery, use `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, and `SMTP_USE_TLS=true`; set `SMTP_USERNAME` and `SMTP_FROM_EMAIL` to the Gmail sender address and `SMTP_PASSWORD` to a Gmail App Password. Create an App Password only after enabling 2-Step Verification. Keep all credentials in environment variables and never commit them.
3. Run Alembic migrations:
   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```
4. Start the FastAPI backend:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
   ```

### 2. Start Ollama with Llama

```powershell
ollama serve
ollama pull llama3.2
```

### 3. Run Backend Automated Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

### 4. Run Mobile TypeScript & Android Build

1. Configure API URL (`http://10.0.2.2:8000/api/v1` for Android Emulator, or `http://<YOUR_LAN_IP>:8000/api/v1` for a physical Android phone):
   ```powershell
   cd mobile
   Copy-Item .env.example .env
   ```
2. Typecheck:
   ```powershell
   npm run typecheck
   ```
3. Build & run the Android native dev build (required for the Kotlin Screen Pinning module, camera, and mic):
   ```powershell
   npx expo prebuild --platform android
   npx expo run:android
   ```

### 5. Run Next.js Website Portal

```powershell
cd website
Copy-Item .env.example .env.local
npm run typecheck
npm run build
npm run dev
```

## Features Requiring Physical-Device Testing or External Credentials

- **Android Screen Pinning / Kiosk Mode & Hardware Beep (`EyeLockKioskModule.kt`)**: Verified structurally and via TypeScript checks; requires an Android Development Build (`expo run:android`) on an Android device/emulator to execute `startLockTask()` / `stopLockTask()` and `ToneGenerator`. Note: standard Android Screen Pinning (`LOCK_TASK_MODE_PINNED`) allows users to unpin via system gestures and is explicitly labeled as not full device lockdown unless provisioned as a Device Owner (`LOCK_TASK_MODE_LOCKED`).
- **Live Camera & Microphone Permissions**: Requested only after tapping **Study Now**; requires physical Android hardware or an emulator with virtual camera/mic enabled.
- **Ollama + Llama**: Requires a running Ollama daemon (`ollama serve`) with a pulled model (`llama3.2`).
- **Email delivery**: Gmail SMTP (`smtp.gmail.com:587` with STARTTLS) is the primary provider for registration OTP and parent verification/report emails. Configure `SMTP_USERNAME`, `SMTP_FROM_EMAIL`, and `SMTP_PASSWORD` using the Gmail sender address and a Gmail App Password; the backend uses a bounded `SMTP_TIMEOUT_SECONDS` (10 seconds by default). Do not use a normal Gmail account password.
- **Optional Resend fallback**: Resend is disabled by default. To enable it, configure `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, set `RESEND_FALLBACK_ENABLED=true`, and provide a comma-separated `RESEND_FALLBACK_RECIPIENTS` allowlist. In Resend testing mode, allowlist only the verified account recipient. Use `*` only if the verified sender/domain is authorized to deliver to all recipients. Fallback requests time out after `RESEND_TIMEOUT_SECONDS` (5 seconds by default).
- **Firebase Cloud Messaging (FCM)**: Requires a Firebase service account JSON (`FIREBASE_CREDENTIALS_PATH`) and native `google-services.json` for device token generation on Android.
