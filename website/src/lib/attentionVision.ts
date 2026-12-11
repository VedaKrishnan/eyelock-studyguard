"use client";

import { FaceLandmarker, FilesetResolver, NormalizedLandmark } from "@mediapipe/tasks-vision";
import { IrisPoint, LocalVisionMetrics } from "@/types/api";

const LEFT_EYE = [33, 160, 158, 133, 153, 144];
const RIGHT_EYE = [362, 385, 387, 263, 373, 380];

export type AttentionClassKey =
  | "focused"
  | "looking_left"
  | "looking_right"
  | "looking_down"
  | "looking_up"
  | "eyes_closed"
  | "no_face";

export interface AttentionClassGuide {
  key: AttentionClassKey;
  label: string;
  instruction: string;
}

export const ATTENTION_CLASS_DEFINITIONS: AttentionClassGuide[] = [
  {
    key: "focused",
    label: "Focused",
    instruction: "Look naturally toward your study screen with eyes open across varied posture & lighting.",
  },
  {
    key: "looking_left",
    label: "Looking Left",
    instruction: "Turn your head and/or shift your gaze clearly to the left of your screen.",
  },
  {
    key: "looking_right",
    label: "Looking Right",
    instruction: "Turn your head and/or shift your gaze clearly to the right of your screen.",
  },
  {
    key: "looking_down",
    label: "Looking Down",
    instruction: "Look down toward your desk, notebook, or lap as when disengaged from the screen.",
  },
  {
    key: "looking_up",
    label: "Looking Up",
    instruction: "Tilt your head or glance clearly upward above the monitor.",
  },
  {
    key: "eyes_closed",
    label: "Eyes Closed",
    instruction: "Keep your face centered while keeping both eyes gently closed.",
  },
  {
    key: "no_face",
    label: "Face Not Detected",
    instruction: "Step outside the camera frame or cover the view cleanly so zero faces appear.",
  },
];

export const CLASS_DISPLAY_MAP: Record<string, string> = {
  focused: "Focused",
  looking_left: "Looking Left",
  looking_right: "Looking Right",
  looking_down: "Looking Down",
  looking_up: "Looking Up",
  eyes_closed: "Eyes Closed",
  no_face: "Face Not Detected",
  multiple_faces: "Multiple Faces Detected",
  looking_away: "Looking Away",
  camera_unavailable: "Camera Unavailable",
};

export interface LocalFrameAnalysis {
  metrics: LocalVisionMetrics;
  faceX: number;
  faceY: number;
  leftIris: IrisPoint | null;
  rightIris: IrisPoint | null;
  estimatedStatus: string;
  previewBand: "Focused" | "Partially attentive" | "Distracted";
  previewScore: number;
  eyeStatus: "open" | "closed" | "not_visible";
  headDirection: string;
}

function dist(a: NormalizedLandmark, b: NormalizedLandmark): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

function roundN(v: number, digits = 4): number {
  const f = 10 ** digits;
  return Math.round(v * f) / f;
}

function computeEar(lm: NormalizedLandmark[], ids: number[]): number {
  const [p1, p2, p3, p4, p5, p6] = ids.map((i) => lm[i]);
  if (!p1 || !p2 || !p3 || !p4 || !p5 || !p6) return 0.28;
  const h = dist(p1, p4);
  if (h < 1e-5) return 0.0;
  return roundN((dist(p2, p6) + dist(p3, p5)) / (2.0 * h), 4);
}

function extractEulerAngles(matrixData?: Float32Array | number[], lm?: NormalizedLandmark[]): {
  yaw: number;
  pitch: number;
  roll: number;
} {
  if (matrixData && matrixData.length >= 16) {
    const r00 = matrixData[0];
    const r10 = matrixData[1];
    const r20 = matrixData[2];
    const r21 = matrixData[6];
    const r22 = matrixData[10];

    const sy = Math.hypot(r00, r10);
    const yaw = Math.atan2(-r20, sy) * (180 / Math.PI);
    const pitch = Math.atan2(r21, r22) * (180 / Math.PI);
    const roll = Math.atan2(r10, r00) * (180 / Math.PI);
    return {
      yaw: roundN(clamp(yaw, -70, 70), 2),
      pitch: roundN(clamp(pitch, -70, 70), 2),
      roll: roundN(clamp(roll, -70, 70), 2),
    };
  }
  if (lm && lm[1] && lm[33] && lm[263]) {
    const midX = (lm[33].x + lm[263].x) / 2;
    const midY = (lm[33].y + lm[263].y) / 2;
    const yaw = (lm[1].x - midX) * 140;
    const pitch = (lm[1].y - midY - 0.07) * 140;
    const roll = Math.atan2(lm[263].y - lm[33].y, lm[263].x - lm[33].x) * (180 / Math.PI);
    return {
      yaw: roundN(clamp(yaw, -70, 70), 2),
      pitch: roundN(clamp(pitch, -70, 70), 2),
      roll: roundN(clamp(roll, -70, 70), 2),
    };
  }
  return { yaw: 0, pitch: 0, roll: 0 };
}

export async function createLocalFaceLandmarker(): Promise<FaceLandmarker> {
  try {
    const modelHead = await fetch("/models/face_landmarker.task", { method: "HEAD" });
    if (!modelHead.ok) {
      throw new Error(`HTTP ${modelHead.status}`);
    }
  } catch (err: unknown) {
    const reason = err instanceof Error ? err.message : "unreachable";
    throw new Error(
      `Missing or unreachable Face Landmarker model (/models/face_landmarker.task: ${reason}).`
    );
  }

  try {
    const vision = await FilesetResolver.forVisionTasks("/mediapipe/wasm");
    return await FaceLandmarker.createFromOptions(vision, {
      baseOptions: {
        modelAssetPath: "/models/face_landmarker.task",
        delegate: "CPU",
      },
      runningMode: "VIDEO",
      numFaces: 2,
      outputFacialTransformationMatrixes: true,
      minFaceDetectionConfidence: 0.45,
      minFacePresenceConfidence: 0.45,
      minTrackingConfidence: 0.45,
    });
  } catch (err: unknown) {
    const reason = err instanceof Error ? err.message : "unknown WASM error";
    throw new Error(`MediaPipe Tasks Vision WASM initialization failed: ${reason}`);
  }
}

export interface TemporalDynamics {
  ear_rolling_mean: number;
  ear_variation: number;
  head_movement_variation: number;
  gaze_stability: number;
  yaw_delta: number;
  pitch_delta: number;
  gaze_delta: number;
}

function meanStd(arr: number[]): { mean: number; std: number } {
  if (arr.length === 0) return { mean: 0, std: 0 };
  const m = arr.reduce((acc, v) => acc + v, 0) / arr.length;
  if (arr.length < 2) return { mean: m, std: 0 };
  const variance = arr.reduce((acc, v) => acc + (v - m) ** 2, 0) / arr.length;
  return { mean: m, std: Math.sqrt(variance) };
}

export class TemporalFeatureTracker {
  private readonly maxLen = 8;
  private earWin: number[] = [];
  private yawWin: number[] = [];
  private pitchWin: number[] = [];
  private gazeXWin: number[] = [];
  private gazeYWin: number[] = [];
  private prevYaw: number | null = null;
  private prevPitch: number | null = null;
  private prevGazeX: number | null = null;
  private prevGazeY: number | null = null;

  reset(): void {
    this.earWin = [];
    this.yawWin = [];
    this.pitchWin = [];
    this.gazeXWin = [];
    this.gazeYWin = [];
    this.prevYaw = null;
    this.prevPitch = null;
    this.prevGazeX = null;
    this.prevGazeY = null;
  }

  update(ear: number, yaw: number, pitch: number, gazeX: number, gazeY: number): TemporalDynamics {
    const yawDelta = this.prevYaw !== null ? Math.abs(yaw - this.prevYaw) : 0;
    const pitchDelta = this.prevPitch !== null ? Math.abs(pitch - this.prevPitch) : 0;
    const gazeDelta =
      this.prevGazeX !== null && this.prevGazeY !== null
        ? Math.hypot(gazeX - this.prevGazeX, gazeY - this.prevGazeY)
        : 0;

    this.earWin.push(ear);
    this.yawWin.push(yaw);
    this.pitchWin.push(pitch);
    this.gazeXWin.push(gazeX);
    this.gazeYWin.push(gazeY);
    if (this.earWin.length > this.maxLen) this.earWin.shift();
    if (this.yawWin.length > this.maxLen) this.yawWin.shift();
    if (this.pitchWin.length > this.maxLen) this.pitchWin.shift();
    if (this.gazeXWin.length > this.maxLen) this.gazeXWin.shift();
    if (this.gazeYWin.length > this.maxLen) this.gazeYWin.shift();

    this.prevYaw = yaw;
    this.prevPitch = pitch;
    this.prevGazeX = gazeX;
    this.prevGazeY = gazeY;

    const earStats = meanStd(this.earWin);
    const yawStats = meanStd(this.yawWin);
    const pitchStats = meanStd(this.pitchWin);
    const gxStats = meanStd(this.gazeXWin);
    const gyStats = meanStd(this.gazeYWin);
    const gazeDisp = gxStats.std + gyStats.std;

    return {
      ear_rolling_mean: roundN(earStats.mean, 4),
      ear_variation: roundN(earStats.std, 4),
      head_movement_variation: roundN(yawStats.std + pitchStats.std, 4),
      gaze_stability: roundN(1.0 / (1.0 + gazeDisp * 4.0), 4),
      yaw_delta: roundN(yawDelta, 3),
      pitch_delta: roundN(pitchDelta, 3),
      gaze_delta: roundN(gazeDelta, 4),
    };
  }
}

export function analyzeMediaPipeLandmarks(
  landmarker: FaceLandmarker,
  videoEl: HTMLVideoElement,
  timestampMs: number,
  lookAwaySeconds: number,
  eyeClosedSeconds: number,
  canvasEl?: HTMLCanvasElement | null,
  temporalTracker?: TemporalFeatureTracker | null
): LocalFrameAnalysis {
  const res = landmarker.detectForVideo(videoEl, timestampMs);
  const faces = res.faceLandmarks || [];
  const faceCount = faces.length;

  if (canvasEl && videoEl.videoWidth > 0 && videoEl.videoHeight > 0) {
    canvasEl.width = videoEl.videoWidth;
    canvasEl.height = videoEl.videoHeight;
    const ctx = canvasEl.getContext("2d");
    if (ctx) {
      ctx.clearRect(0, 0, canvasEl.width, canvasEl.height);
      for (const lm of faces) {
        const xs = lm.map((p) => p.x * canvasEl.width);
        const ys = lm.map((p) => p.y * canvasEl.height);
        const minX = Math.min(...xs);
        const maxX = Math.max(...xs);
        const minY = Math.min(...ys);
        const maxY = Math.max(...ys);

        ctx.strokeStyle = faceCount > 1 ? "#F59E0B" : "#22D3EE";
        ctx.lineWidth = 2;
        ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);

        // Draw subtle full facial landmark mesh points across detected face
        ctx.fillStyle = "rgba(56, 189, 248, 0.55)";
        for (let i = 0; i < lm.length; i++) {
          const pt = lm[i];
          if (pt) {
            ctx.fillRect(pt.x * canvasEl.width - 0.8, pt.y * canvasEl.height - 0.8, 1.6, 1.6);
          }
        }

        ctx.fillStyle = "#3B82F6";
        for (const idx of [...LEFT_EYE, ...RIGHT_EYE]) {
          const p = lm[idx];
          if (p) {
            ctx.beginPath();
            ctx.arc(p.x * canvasEl.width, p.y * canvasEl.height, 2.2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
        if (lm.length >= 478) {
          ctx.fillStyle = "#22D3EE";
          for (const irisIdx of [468, 473]) {
            const ip = lm[irisIdx];
            if (ip) {
              ctx.beginPath();
              ctx.arc(ip.x * canvasEl.width, ip.y * canvasEl.height, 3.0, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }
      }
    }
  }

  if (faceCount === 0) {
    const dyn = temporalTracker
      ? temporalTracker.update(0, 0, 0, 0, 0)
      : {
          ear_rolling_mean: 0,
          ear_variation: 0,
          head_movement_variation: 0,
          gaze_stability: 1,
          yaw_delta: 0,
          pitch_delta: 0,
          gaze_delta: 0,
        };
    return {
      metrics: {
        face_count: 0,
        ear: 0,
        ear_left: 0,
        ear_right: 0,
        yaw_deg: 0,
        pitch_deg: 0,
        roll_deg: 0,
        gaze_direction: "not_visible",
        gaze_offset: 1,
        gaze_x: 0,
        gaze_y: 0,
        center_offset: 1,
        face_confidence: 0,
        face_width: 0,
        face_height: 0,
        look_away_seconds: lookAwaySeconds,
        eye_closed_seconds: 0,
        ...dyn,
        left_iris: null,
        right_iris: null,
      },
      faceX: 0,
      faceY: 0,
      leftIris: null,
      rightIris: null,
      estimatedStatus: "no_face",
      previewBand: "Distracted",
      previewScore: 8,
      eyeStatus: "not_visible",
      headDirection: "absent",
    };
  }

  const lm = faces[0];
  const earLeft = computeEar(lm, LEFT_EYE);
  const earRight = computeEar(lm, RIGHT_EYE);
  const earAvg = roundN((earLeft + earRight) / 2, 4);
  const eyeStatus: "open" | "closed" = earAvg >= 0.21 ? "open" : "closed";

  const matrix = res.facialTransformationMatrixes?.[0]?.data;
  const { yaw, pitch, roll } = extractEulerAngles(matrix, lm);

  const xs = lm.map((p) => p.x);
  const ys = lm.map((p) => p.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);

  const faceWidth = roundN(clamp(maxX - minX, 0, 1), 4);
  const faceHeight = roundN(clamp(maxY - minY, 0, 1), 4);
  const faceX = roundN(clamp((minX + maxX) / 2, 0, 1), 4);
  const faceY = roundN(clamp((minY + maxY) / 2, 0, 1), 4);

  const normDx = (faceX - 0.5) * 2;
  const normDy = (faceY - 0.5) * 2;
  const centerOffset = roundN(Math.min(1, Math.hypot(normDx, normDy)), 4);

  let gazeX = roundN(clamp(yaw / 35, -1, 1), 4);
  let gazeY = roundN(clamp(pitch / 30, -1, 1), 4);
  let leftIris: IrisPoint | null = null;
  let rightIris: IrisPoint | null = null;

  if (lm.length >= 478 && lm[468] && lm[473] && lm[33] && lm[133]) {
    leftIris = { x: roundN(lm[468].x, 4), y: roundN(lm[468].y, 4) };
    rightIris = { x: roundN(lm[473].x, 4), y: roundN(lm[473].y, 4) };
    const span = Math.max(Math.abs(lm[133].x - lm[33].x), 1e-4);
    const irisRatioX = (lm[468].x - Math.min(lm[33].x, lm[133].x)) / span - 0.5;
    gazeX = roundN(clamp(irisRatioX * 2 * 0.65 + gazeX * 0.35, -1, 1), 4);
    if (lm[159] && lm[145]) {
      const eyeMidY = (lm[159].y + lm[145].y) / 2;
      const irisRatioY = (lm[468].y - eyeMidY) / Math.max(span * 0.45, 1e-4);
      gazeY = roundN(clamp(irisRatioY * 0.55 + gazeY * 0.45, -1, 1), 4);
    }
  }
  const gazeOffset = roundN(Math.min(1, Math.hypot(gazeX, gazeY)), 4);

  let gazeDirection = "center";
  if (yaw <= -16 || gazeX <= -0.3) gazeDirection = "left";
  else if (yaw >= 16 || gazeX >= 0.3) gazeDirection = "right";
  else if (pitch >= 15 || gazeY >= 0.3) gazeDirection = "down";
  else if (pitch <= -16 || gazeY <= -0.3) gazeDirection = "up";

  let headDirection = "centered";
  if (yaw <= -18) headDirection = "turned_left";
  else if (yaw >= 18) headDirection = "turned_right";
  else if (pitch >= 16) headDirection = "looking_down";
  else if (pitch <= -18) headDirection = "looking_up";

  let estimatedStatus = "focused";
  let previewScore = 94;
  if (faceCount > 1) {
    estimatedStatus = "multiple_faces";
    previewScore = 44;
  } else if (eyeStatus === "closed") {
    estimatedStatus = "eyes_closed";
    previewScore = eyeClosedSeconds >= 2 ? 32 : 68;
  } else if (headDirection === "looking_down" || gazeDirection === "down") {
    estimatedStatus = "looking_down";
    previewScore = 52;
  } else if (headDirection === "looking_up" || gazeDirection === "up") {
    estimatedStatus = "looking_up";
    previewScore = 54;
  } else if (headDirection === "turned_left" || gazeDirection === "left") {
    estimatedStatus = "looking_left";
    previewScore = 42;
  } else if (headDirection === "turned_right" || gazeDirection === "right") {
    estimatedStatus = "looking_right";
    previewScore = 42;
  }

  const previewBand: "Focused" | "Partially attentive" | "Distracted" =
    previewScore >= 80 ? "Focused" : previewScore >= 50 ? "Partially attentive" : "Distracted";

  const dyn = temporalTracker
    ? temporalTracker.update(earAvg, yaw, pitch, gazeX, gazeY)
    : {
        ear_rolling_mean: earAvg,
        ear_variation: 0,
        head_movement_variation: 0,
        gaze_stability: 1,
        yaw_delta: 0,
        pitch_delta: 0,
        gaze_delta: 0,
      };

  return {
    metrics: {
      face_count: faceCount,
      ear: earAvg,
      ear_left: earLeft,
      ear_right: earRight,
      yaw_deg: yaw,
      pitch_deg: pitch,
      roll_deg: roll,
      gaze_direction: gazeDirection,
      gaze_offset: gazeOffset,
      gaze_x: gazeX,
      gaze_y: gazeY,
      center_offset: centerOffset,
      face_confidence: 0.92,
      face_width: faceWidth,
      face_height: faceHeight,
      look_away_seconds: lookAwaySeconds,
      eye_closed_seconds: eyeClosedSeconds,
      ...dyn,
      left_iris: leftIris,
      right_iris: rightIris,
    },
    faceX,
    faceY,
    leftIris,
    rightIris,
    estimatedStatus,
    previewBand,
    previewScore,
    eyeStatus,
    headDirection,
  };
}
