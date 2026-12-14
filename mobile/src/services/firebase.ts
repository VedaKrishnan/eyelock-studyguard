import type AsyncStorageStatic from "@react-native-async-storage/async-storage";
import { FirebaseApp, getApp, getApps, initializeApp } from "firebase/app";
import * as FirebaseAuth from "firebase/auth";
import { getDownloadURL, getStorage, ref, uploadBytes } from "firebase/storage";
import { apiRequest } from "@/api/client";

const FIREBASE_CONFIG = {
  apiKey: process.env.EXPO_PUBLIC_FIREBASE_API_KEY || "",
  authDomain: process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN || "eyelockstudyguard.firebaseapp.com",
  projectId: process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID || "eyelockstudyguard",
  storageBucket: process.env.EXPO_PUBLIC_FIREBASE_STORAGE_BUCKET || "eyelockstudyguard.firebasestorage.app",
  messagingSenderId: process.env.EXPO_PUBLIC_FIREBASE_MESSAGING_SENDER_ID || "",
  appId: process.env.EXPO_PUBLIC_FIREBASE_APP_ID || "",
};

let authInstance: FirebaseAuth.Auth | null = null;

export function isFirebaseClientConfigured(): boolean {
  return Boolean(
    FIREBASE_CONFIG.apiKey && FIREBASE_CONFIG.projectId && FIREBASE_CONFIG.appId
  );
}

export function getFirebaseAppInstance(): FirebaseApp | null {
  if (!isFirebaseClientConfigured()) {
    return null;
  }
  if (getApps().length > 0) {
    return getApp();
  }
  return initializeApp(FIREBASE_CONFIG);
}

function getSafeAsyncStorage(): typeof AsyncStorageStatic | null {
  try {
    // Load lazily so missing native RNCAsyncStorage in an older dev-client APK
    // never throws during module evaluation before registerRootComponent("main").
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require("@react-native-async-storage/async-storage");
    return (mod?.default ?? mod) as typeof AsyncStorageStatic;
  } catch {
    return null;
  }
}

export function getFirebaseAuthInstance(): FirebaseAuth.Auth | null {
  const app = getFirebaseAppInstance();
  if (!app) return null;
  if (authInstance) return authInstance;

  try {
    const asyncStorage = getSafeAsyncStorage();
    const rnPersistence = (
      FirebaseAuth as unknown as {
        getReactNativePersistence?: (storage: typeof AsyncStorageStatic) => FirebaseAuth.Persistence;
      }
    ).getReactNativePersistence;

    authInstance =
      rnPersistence && asyncStorage
        ? FirebaseAuth.initializeAuth(app, { persistence: rnPersistence(asyncStorage) })
        : FirebaseAuth.getAuth(app);
  } catch {
    authInstance = FirebaseAuth.getAuth(app);
  }
  return authInstance;
}

function requireFirebaseAuth(): FirebaseAuth.Auth {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    throw new Error(
      "Firebase Authentication is not configured. Check the EXPO_PUBLIC_FIREBASE_* settings."
    );
  }
  return auth;
}

export async function createFirebaseStudentUser(
  email: string,
  password: string
): Promise<FirebaseAuth.User> {
  const auth = requireFirebaseAuth();
  let user: FirebaseAuth.User;
  try {
    user = (await FirebaseAuth.createUserWithEmailAndPassword(auth, email, password)).user;
  } catch (error) {
    if (
      typeof error !== "object" ||
      error === null ||
      !("code" in error) ||
      error.code !== "auth/email-already-in-use"
    ) {
      throw error;
    }
    user = (await FirebaseAuth.signInWithEmailAndPassword(auth, email, password)).user;
  }
  await FirebaseAuth.reload(user);
  if (user.emailVerified) {
    await FirebaseAuth.signOut(auth);
    throw new Error("This email is already verified. Please sign in.");
  }
  return user;
}

export async function sendFirebaseStudentVerification(user: FirebaseAuth.User): Promise<void> {
  await FirebaseAuth.sendEmailVerification(user);
}

export async function signInVerifiedFirebaseStudent(
  email: string,
  password: string
): Promise<string> {
  const auth = requireFirebaseAuth();
  const user = (await FirebaseAuth.signInWithEmailAndPassword(auth, email, password)).user;
  await FirebaseAuth.reload(user);
  if (!user.emailVerified) {
    await FirebaseAuth.signOut(auth);
    throw new Error("Please verify your email using the Firebase link before signing in.");
  }
  return user.getIdToken(true);
}

export async function resendFirebaseStudentVerification(
  email: string,
  password: string
): Promise<void> {
  const auth = requireFirebaseAuth();
  const user = (await FirebaseAuth.signInWithEmailAndPassword(auth, email, password)).user;
  try {
    await FirebaseAuth.reload(user);
    if (user.emailVerified) {
      throw new Error("Your email is already verified. Please sign in.");
    }
    await FirebaseAuth.sendEmailVerification(user);
  } finally {
    await FirebaseAuth.signOut(auth);
  }
}

/**
 * Optionally authenticate with Firebase Auth alongside the primary FastAPI PostgreSQL session.
 * Never throws or blocks PostgreSQL login if Firebase client keys are unset or user does not exist yet.
 */
export async function syncFirebaseSessionOnLogin(
  email: string,
  password: string,
  createIfMissing = false
): Promise<{ synced: boolean; uid: string | null }> {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    return { synced: false, uid: null };
  }
  try {
    const cred = await FirebaseAuth.signInWithEmailAndPassword(auth, email, password);
    const idToken = await cred.user.getIdToken();
    await apiRequest("/auth/firebase/verify", {
      method: "POST",
      body: { id_token: idToken },
      auth: false,
    }).catch(() => {});
    return { synced: true, uid: cred.user.uid };
  } catch {
    if (createIfMissing) {
      try {
        const created = await FirebaseAuth.createUserWithEmailAndPassword(auth, email, password);
        return { synced: true, uid: created.user.uid };
      } catch {
        return { synced: false, uid: null };
      }
    }
    return { synced: false, uid: null };
  }
}

export async function signOutFirebaseSession(): Promise<void> {
  const auth = getFirebaseAuthInstance();
  if (!auth) return;
  try {
    await FirebaseAuth.signOut(auth);
  } catch {
    // Ignore non-fatal Firebase signOut errors
  }
}

/**
 * Upload a permitted file/media object to Firebase Storage under the user's scoped path.
 * Raw monitoring camera frames are NEVER uploaded automatically without explicit permission.
 */
export async function uploadPermittedStudyFile(params: {
  userId: string;
  fileUri: string;
  fileName: string;
  contentType?: string;
}): Promise<{ storagePath: string; downloadUrl: string }> {
  const app = getFirebaseAppInstance();
  if (!app) {
    throw new Error(
      "Firebase Storage is not configured. Set EXPO_PUBLIC_FIREBASE_API_KEY and EXPO_PUBLIC_FIREBASE_APP_ID in mobile/.env."
    );
  }
  const storage = getStorage(app);
  const safeName = params.fileName.replace(/[^a-zA-Z0-9._-]/g, "_");
  const storagePath = `users/${params.userId}/permitted_uploads/${Date.now()}_${safeName}`;
  const storageRef = ref(storage, storagePath);

  const response = await fetch(params.fileUri);
  const blob = await response.blob();
  await uploadBytes(storageRef, blob, {
    contentType: params.contentType || "application/octet-stream",
  });
  const downloadUrl = await getDownloadURL(storageRef);
  return { storagePath, downloadUrl };
}

/**
 * Compatibility note: `firebase/analytics` in the JS SDK relies on browser DOM/gtag APIs
 * and is unsupported in React Native JS runtimes without native `@react-native-firebase/analytics`.
 */
export function getFirebaseAnalyticsCompatibility(): {
  supported: boolean;
  reason: string;
} {
  return {
    supported: false,
    reason:
      "Browser-only firebase/analytics is skipped in React Native JS runtime; native @react-native-firebase/analytics requires google-services.json and native plugin setup.",
  };
}
