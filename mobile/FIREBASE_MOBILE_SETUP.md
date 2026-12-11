# EyeLock StudyGuard Mobile Firebase Setup

This mobile app uses an **Expo Development Build** (`expo-dev-client`, Expo SDK 52, React Native `0.76.9`) with package name `com.eyelock.studyguard`.

## Configured in Code
- Android package name in `mobile/app.json`: `com.eyelock.studyguard`
- `android.googleServicesFile` in `mobile/app.json`: `./google-services.json`
- Config plugin in `mobile/plugins/withEyeLockKiosk.js` copies `mobile/google-services.json` into `mobile/android/app/google-services.json` during prebuild if present.
- Android Gradle (`mobile/android/build.gradle` and `mobile/android/app/build.gradle`) wires `com.google.gms:google-services:4.4.2` and applies `com.google.gms.google-services` automatically when `android/app/google-services.json` exists.
- Expo-compatible push notifications (`mobile/src/services/notifications.ts`) using `expo-notifications`, `expo-device`, and backend `/api/v1/auth/device-token` registration, refresh listener, and logout cleanup.
- Optional non-blocking Firebase Auth session sync and Firebase Storage upload helper (`mobile/src/services/firebase.ts`), keeping PostgreSQL + FastAPI JWT as the primary system.
- Notification preference & Firestore sync consent controls (`mobile/src/components/FirebaseNotificationCard.tsx`) embedded in Student Profile and Parent Dashboard.
- Firebase JS Analytics note: `firebase/analytics` is browser-only and not supported in React Native runtime; reported honestly in `getFirebaseAnalyticsCompatibility()`.

## Remaining Manual Setup Required Before Live Firebase Testing
1. Download `google-services.json` for Android package `com.eyelock.studyguard` from Firebase Console (`eyelockstudyguard`) and place it at:
   - `mobile/google-services.json` (and run `npx expo prebuild --platform android` or copy to `mobile/android/app/google-services.json`).
2. Copy `mobile/.env.example` keys into `mobile/.env` (keeping `EXPO_PUBLIC_API_URL=http://10.142.221.32:8000/api/v1`) and fill in the Firebase Web/Android client keys from Firebase Console (`EXPO_PUBLIC_FIREBASE_API_KEY`, `EXPO_PUBLIC_FIREBASE_MESSAGING_SENDER_ID`, `EXPO_PUBLIC_FIREBASE_APP_ID`). Never put service-account private keys in `mobile/.env`.
3. On the backend, set `FIREBASE_CREDENTIALS_PATH` in `backend/.env` to a local Firebase Admin service-account JSON file outside `mobile/` and `website/` to send real FCM notifications and verify Firebase ID tokens.
4. Enable Email/Password in Firebase Authentication and configure Storage rules in Firebase Console (`eyelockstudyguard`) if using Firebase Auth sync or Firebase Storage uploads.
5. Rebuild and install the Android development client (`npx expo run:android`) after placing `google-services.json`.
