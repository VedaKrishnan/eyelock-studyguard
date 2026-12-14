import { FirebaseApp, getApp, getApps, initializeApp } from "firebase/app";
import {
  Auth,
  User,
  createUserWithEmailAndPassword,
  getAuth,
  reload,
  sendEmailVerification,
  signInWithEmailAndPassword,
  signOut,
} from "firebase/auth";

const firebaseConfig = {
  apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY || "",
  authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN || "",
  projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID || "",
  storageBucket: process.env.NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET || "",
  messagingSenderId: process.env.NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID || "",
  appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID || "",
};

function getFirebaseApp(): FirebaseApp {
  if (
    !firebaseConfig.apiKey ||
    !firebaseConfig.authDomain ||
    !firebaseConfig.projectId ||
    !firebaseConfig.appId
  ) {
    throw new Error("Firebase Authentication is not configured for this website.");
  }
  return getApps().length ? getApp() : initializeApp(firebaseConfig);
}

function getFirebaseAuth(): Auth {
  return getAuth(getFirebaseApp());
}

function isEmailAlreadyInUse(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    error.code === "auth/email-already-in-use"
  );
}

export async function createFirebaseStudentUser(
  email: string,
  password: string
): Promise<User> {
  const auth = getFirebaseAuth();
  let user: User;
  try {
    user = (await createUserWithEmailAndPassword(auth, email, password)).user;
  } catch (error) {
    if (!isEmailAlreadyInUse(error)) throw error;
    user = (await signInWithEmailAndPassword(auth, email, password)).user;
  }
  await reload(user);
  if (user.emailVerified) {
    await signOut(auth);
    throw new Error("This email is already verified. Please sign in.");
  }
  return user;
}

export async function sendFirebaseStudentVerification(user: User): Promise<void> {
  await sendEmailVerification(user, {
    url: `${window.location.origin}/auth/student?verified=1`,
    handleCodeInApp: false,
  });
}

export async function signInVerifiedFirebaseStudent(
  email: string,
  password: string
): Promise<string> {
  const auth = getFirebaseAuth();
  const user = (await signInWithEmailAndPassword(auth, email, password)).user;
  await reload(user);
  if (!user.emailVerified) {
    await signOut(auth);
    throw new Error("Please verify your email using the Firebase link before signing in.");
  }
  return user.getIdToken(true);
}

export async function resendFirebaseStudentVerification(
  email: string,
  password: string
): Promise<void> {
  const auth = getFirebaseAuth();
  const user = (await signInWithEmailAndPassword(auth, email, password)).user;
  try {
    await reload(user);
    if (user.emailVerified) {
      throw new Error("Your email is already verified. Please sign in.");
    }
    await sendFirebaseStudentVerification(user);
  } finally {
    await signOut(auth);
  }
}

export async function signOutFirebaseStudent(): Promise<void> {
  await signOut(getFirebaseAuth());
}
