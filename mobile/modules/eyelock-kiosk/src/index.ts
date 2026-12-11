import { NativeModules, Platform } from "react-native";

export type LockTaskMode = "none" | "pinned" | "locked";

export interface LockTaskState {
  mode: LockTaskMode;
  isDeviceOwner: boolean;
  isLockTaskPermitted: boolean;
  note: string;
}

interface NativeEyeLockKiosk {
  startScreenPinning(): Promise<LockTaskState>;
  stopScreenPinning(): Promise<LockTaskState>;
  getLockTaskState(): Promise<LockTaskState>;
  playAlertBeep(durationMs: number, level?: number, volumeScale?: number): Promise<boolean>;
  stopAlertBeep(): Promise<void>;
}

export interface NativeVisionResult {
  faceCount: number;
  faceConfidence: number;
  earLeft: number;
  earRight: number;
  earAverage: number;
  yawDeg: number;
  pitchDeg: number;
  rollDeg: number;
  gazeX: number;
  gazeY: number;
  gazeDirection: string;
  gazeOffset: number;
  centerOffset: number;
  faceWidth: number;
  faceHeight: number;
  brightnessNorm: number;
  inferenceMs: number;
  visionBackend: string;
  leftIris?: { x: number; y: number };
  rightIris?: { x: number; y: number };
}

interface NativeEyeLockVision {
  getVisionStatus(): Promise<{ available: boolean; backend: string; error: string | null }>;
  releaseVision(): Promise<void>;
  analyzeImageUri(uriString: StringLike, isFrontCamera: boolean): Promise<NativeVisionResult>;
}

type StringLike = string;

const nativeModule: NativeEyeLockKiosk | undefined =
  Platform.OS === "android" ? NativeModules.EyeLockKiosk : undefined;

const nativeVisionModule: NativeEyeLockVision | undefined =
  Platform.OS === "android" ? NativeModules.EyeLockVision : undefined;

export function isNativeKioskAvailable(): boolean {
  return Boolean(nativeModule);
}

export async function startScreenPinning(): Promise<LockTaskState> {
  if (!nativeModule) {
    return {
      mode: "none",
      isDeviceOwner: false,
      isLockTaskPermitted: false,
      note: "Native Kotlin screen pinning module requires an Android Development Build / APK (unavailable in Expo Go).",
    };
  }
  return nativeModule.startScreenPinning();
}

export async function stopScreenPinning(): Promise<LockTaskState> {
  if (!nativeModule) {
    return {
      mode: "none",
      isDeviceOwner: false,
      isLockTaskPermitted: false,
      note: "No active native screen pinning.",
    };
  }
  return nativeModule.stopScreenPinning();
}

export async function getLockTaskState(): Promise<LockTaskState> {
  if (!nativeModule) {
    return {
      mode: "none",
      isDeviceOwner: false,
      isLockTaskPermitted: false,
      note: "Native Kotlin kiosk module not loaded.",
    };
  }
  return nativeModule.getLockTaskState();
}

export async function playAlertBeep(
  durationMs = 450,
  level = 1,
  volumeScale = 0.85
): Promise<boolean> {
  if (!nativeModule) {
    return false;
  }
  return nativeModule.playAlertBeep(durationMs, level, volumeScale);
}

export async function stopAlertBeep(): Promise<void> {
  if (!nativeModule) {
    return;
  }
  return nativeModule.stopAlertBeep();
}

export function isNativeVisionAvailable(): boolean {
  return Boolean(nativeVisionModule);
}

export async function getNativeVisionStatus(): Promise<{
  available: boolean;
  backend: string;
  error: string | null;
}> {
  if (!nativeVisionModule) {
    return {
      available: false,
      backend: "unavailable",
      error: "Native EyeLockVision module unavailable",
    };
  }
  return nativeVisionModule.getVisionStatus();
}

export async function analyzeImageUriNative(
  uriString: string,
  isFrontCamera = true
): Promise<NativeVisionResult | null> {
  if (!nativeVisionModule) {
    return null;
  }
  return nativeVisionModule.analyzeImageUri(uriString, isFrontCamera);
}

export async function releaseNativeVision(): Promise<void> {
  if (!nativeVisionModule) {
    return;
  }
  return nativeVisionModule.releaseVision();
}
