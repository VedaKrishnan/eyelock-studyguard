# EyeLock StudyGuard Mobile Firebase Setup

This mobile app uses an **Expo Development Build** (`expo-dev-client`, Expo SDK 52, React Native `0.76.9`) with package name `com.eyelock.studyguard`.

## Configured in Code
- Android package name in `mobile/app.json`: `com.eyelock.studyguard`
- `android.googleServicesFile` in `mobile/app.json`: `./google-services.json`
- Config plugin in `mobile/plugins/withEyeLockKiosk.js` copies `mobile/google-services.json` into `mobile/android/app/google-services.json` during prebuild if present.
- Android Gradle (`mobile/android/build.gradle` and `mobile/android/app/build.gradle`) wires `com.google.gms:google-services:4.4.2` and applies `com.google.gms.google-services` automatically when `android/app/google-services.json` exists.
- Expo-compatible push notifications (`mobile/src/services/notifications.ts`) using `expo-notifications`, `expo-device`, and backend `/api/v1/auth/device-token` registration, refresh listener, and logout cleanup.
- Firebase Email/Password registration and email verification for students, plus Firebase Storage upload helpers (`mobile/src/services/firebase.ts`). Parent authentication continues to use the existing FastAPI flow.
- Notification preference & Firestore sync consent controls (`mobile/src/components/FirebaseNotificationCard.tsx`) embedded in Student Profile and Parent Dashboard.
- Firebase JS Analytics note: `firebase/analytics` is browser-only and not supported in React Native runtime; reported honestly in `getFirebaseAnalyticsCompatibility()`.

## Remaining Manual Setup Required Before Live Firebase Testing
1. Download `google-services.json` for Android package `com.eyelock.studyguard` from Firebase Console (`eyelockstudyguard`) and place it at:
   - `mobile/google-services.json` (and run `npx expo prebuild --platform android` or copy to `mobile/android/app/google-services.json`).
2. Copy `mobile/.env.example` keys into `mobile/.env` and fill in the Firebase client values from Firebase Console (`EXPO_PUBLIC_FIREBASE_API_KEY`, `EXPO_PUBLIC_FIREBASE_MESSAGING_SENDER_ID`, `EXPO_PUBLIC_FIREBASE_APP_ID`). Never put service-account private keys in `mobile/.env`.
3. Configure the website's public Firebase client values in `website/.env` using the `NEXT_PUBLIC_FIREBASE_*` keys shown in `website/.env.example`. Add the website domain to Firebase Authentication's authorized domains.
4. Enable Email/Password in Firebase Authentication. Students receive Firebase verification links after registration; after verifying, they can return to the app or website and sign in.
5. On the backend, set `FIREBASE_CREDENTIALS_PATH` to a securely stored Firebase Admin service-account JSON file so the API can verify Firebase ID tokens. Do not put this private file in the mobile or website app.
6. Configure Storage rules in Firebase Console if using Firebase Storage uploads, then rebuild the Android development client (`npx expo run:android`) after placing `google-services.json`.
