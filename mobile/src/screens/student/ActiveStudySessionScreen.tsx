import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  AppState,
  BackHandler,
  InteractionManager,
  ScrollView,
  StyleSheet,
  Text,
  TextStyle,
  TouchableOpacity,
  useWindowDimensions,
  Vibration,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { CameraView } from "expo-camera";
import * as FileSystem from "expo-file-system";
import { Audio } from "expo-av";
import { useKeepAwake } from "expo-keep-awake";
import { ApiError, apiRequest } from "@/api/client";
import { AttentionTimelinePoint, LiveAttentionChart } from "@/components/LiveAttentionChart";
import { Card, ErrorBanner, PrimaryButton } from "@/components/UI";
import { useNetwork } from "@/context/NetworkContext";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import {
  clearActiveSessionCheckpoint,
  enqueueSessionEndSync,
  saveActiveSessionCheckpoint,
} from "@/services/offlineSync";
import { spacing, ThemePalette } from "@/theme/tokens";
import { AttentionSampleResponse, StudySession } from "@/types/api";
import {
  analyzeImageUriNative,
  isNativeVisionAvailable,
  LockTaskMode,
  playAlertBeep,
  releaseNativeVision,
  startScreenPinning,
  stopAlertBeep,
  stopScreenPinning,
} from "../../../modules/eyelock-kiosk/src";

type Props = NativeStackScreenProps<StudentStackParamList, "ActiveStudySession">;

interface StartupPerfMetrics {
  startSessionApiMs: number | null;
  cameraInitMs: number | null;
  firstFrameCaptureMs: number | null;
  firstBackendAnalysisMs: number | null;
  firstBackendRoundTripMs: number | null;
  firstResultAfterReadyMs: number | null;
  totalTapToFirstResultMs: number | null;
}

const STATE_DISPLAY_LABELS: Record<string, string> = {
  focused: "Focused",
  looking_left: "Looking Left",
  looking_right: "Looking Right",
  looking_down: "Looking Down",
  looking_up: "Looking Up",
  looking_away: "Looking Away",
  head_turned: "Head Turned",
  eyes_closed: "Eyes Closed",
  no_face: "Face Not Detected",
  multiple_faces: "Multiple Faces Detected",
  low_light: "Low Light",
  low_confidence: "Low Confidence",
  camera_blocked: "Camera Blocked",
  camera_unavailable: "Camera Unavailable",
  camera_error: "Camera Error",
  noisy_environment: "Noisy Environment",
};

function formatClockSeconds(totalSec: number): string {
  const s = Math.max(0, Math.round(totalSec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function formatDisplayLabel(value: string | null | undefined): string {
  if (!value) return "Unknown";
  if (STATE_DISPLAY_LABELS[value]) return STATE_DISPLAY_LABELS[value];
  return value
    .split("_")
    .map((part) => (part ? part[0].toUpperCase() + part.slice(1) : ""))
    .join(" ");
}

const SessionCountdown = React.memo(function SessionCountdown({
  initialSeconds,
  monitoringActive,
  elapsedSecondsRef,
  onTimeUp,
  textStyle,
}: {
  initialSeconds: number;
  monitoringActive: boolean;
  elapsedSecondsRef: React.MutableRefObject<number>;
  onTimeUp: () => void;
  textStyle: TextStyle;
}) {
  const [secondsLeft, setSecondsLeft] = useState(initialSeconds);
  const onTimeUpRef = useRef(onTimeUp);
  onTimeUpRef.current = onTimeUp;

  useEffect(() => {
    if (!monitoringActive) return;
    const timer = setInterval(() => {
      elapsedSecondsRef.current += 1;
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          clearInterval(timer);
          onTimeUpRef.current();
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [elapsedSecondsRef, monitoringActive]);

  const mins = String(Math.floor(secondsLeft / 60)).padStart(2, "0");
  const secs = String(secondsLeft % 60).padStart(2, "0");
  return (
    <Text style={textStyle}>
      {mins}:{secs}
    </Text>
  );
});

export function ActiveStudySessionScreen({ route, navigation }: Props) {
  useKeepAwake();
  const { colors } = useTheme();
  const { refreshPendingQueue } = useNetwork();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const { height: windowHeight } = useWindowDimensions();
  const {
    session,
    cameraGranted,
    micGranted,
    lockMode: initialLockMode,
    lockNote: initialLockNote,
    enforcePinning = true,
    alertSoundEnabled = true,
    alertVolume = 0.85,
    minDistractionSeconds = 6,
    minNoFaceSeconds = 10,
    cooldownSeconds = 15,
    startupTiming,
  } = route.params;

  const [monitoringActive, setMonitoringActive] = useState(true);
  const [appActive, setAppActive] = useState(AppState.currentState === "active");
  const [lockMode, setLockMode] = useState<LockTaskMode>(initialLockMode);
  const [lockNote, setLockNote] = useState(initialLockNote);

  const [cameraMountEnabled, setCameraMountEnabled] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [cameraMountKey, setCameraMountKey] = useState(0);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [connectionProblem, setConnectionProblem] = useState(false);

  const [attentionScore, setAttentionScore] = useState<number | null>(null);
  const [attentionBand, setAttentionBand] = useState("Waiting");
  const [stateLabel, setStateLabel] = useState("waiting_for_sample");
  const [modelStatus, setModelStatus] = useState("Waiting");
  const [confidence, setConfidence] = useState<number | null>(null);
  const [faceCount, setFaceCount] = useState<number | null>(null);
  const [eyeStatus, setEyeStatus] = useState("waiting");
  const [earValue, setEarValue] = useState<number | null>(null);
  const [gazeDirection, setGazeDirection] = useState("waiting");
  const [headPoseStatus, setHeadPoseStatus] = useState("waiting");
  const [calibrated, setCalibrated] = useState<boolean | null>(null);
  const [calibrationVersion, setCalibrationVersion] = useState<number | null>(null);
  const [focusedSeconds, setFocusedSeconds] = useState(0);
  const [distractedSeconds, setDistractedSeconds] = useState(0);
  const [visionEngineLabel, setVisionEngineLabel] = useState("MediaPipe Android");
  const [lastDetectionTime, setLastDetectionTime] = useState<string | null>(null);
  const [timelinePoints, setTimelinePoints] = useState<AttentionTimelinePoint[]>([]);
  const [perfMetrics, setPerfMetrics] = useState<StartupPerfMetrics>({
    startSessionApiMs: startupTiming?.sessionApiMs ?? null,
    cameraInitMs: null,
    firstFrameCaptureMs: null,
    firstBackendAnalysisMs: null,
    firstBackendRoundTripMs: null,
    firstResultAfterReadyMs: null,
    totalTapToFirstResultMs: null,
  });

  const [warningLevel, setWarningLevel] = useState(0);
  const [warningMessage, setWarningMessage] = useState<string | null>(null);
  const [warningReason, setWarningReason] = useState<string | null>(null);
  const [distractionCount, setDistractionCount] = useState(0);
  const [beepCount, setBeepCount] = useState(0);
  const [ending, setEnding] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cameraRef = useRef<CameraView | null>(null);
  const recordingRef = useRef<Audio.Recording | null>(null);
  const finishedRef = useRef(false);
  const isSamplingRef = useRef(false);
  const mountAtRef = useRef<number>(Date.now());
  const cameraReadyAtRef = useRef<number | null>(null);
  const firstResultLoggedRef = useRef(false);
  const elapsedSecondsRef = useRef(0);
  const attentionScoreRef = useRef<number | null>(null);
  const distractionCountRef = useRef(0);

  attentionScoreRef.current = attentionScore;
  distractionCountRef.current = distractionCount;

  useEffect(() => {
    const sub = AppState.addEventListener("change", (nextState) => {
      setAppActive(nextState === "active");
    });
    return () => sub.remove();
  }, []);

  // Mount CameraView once transition settles (~1 frame) so Fabric attaches instanceHandle before topCameraReady fires
  useEffect(() => {
    if (!cameraGranted || !monitoringActive) return;
    let done = false;
    const enable = () => {
      if (!done) {
        done = true;
        setCameraMountEnabled(true);
      }
    };
    const task = InteractionManager.runAfterInteractions(enable);
    const timer = setTimeout(enable, 100);
    return () => {
      done = true;
      task.cancel();
      clearTimeout(timer);
    };
  }, [cameraGranted, monitoringActive]);

  // Large front-camera preview occupying ~48% of screen height without clipping
  const cameraHeight = useMemo(
    () => Math.min(440, Math.max(300, Math.round(windowHeight * 0.48))),
    [windowHeight]
  );

  // Activate screen pinning asynchronously after navigation so session UI appears immediately
  useEffect(() => {
    let active = true;
    if (!enforcePinning) {
      return undefined;
    }
    (async () => {
      try {
        const state = await startScreenPinning();
        if (active) {
          setLockMode(state.mode);
          setLockNote(state.note);
        }
      } catch {
        if (active) {
          setLockMode("none");
          setLockNote("Screen pinning unavailable on this device.");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [enforcePinning]);

  // Hardware back button guard while session is active
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      Alert.alert(
        "Active Study Session",
        "Use 'Complete Session & Take Quiz' or 'Abort Session' to safely release monitoring and screen restrictions."
      );
      return true;
    });
    return () => sub.remove();
  }, []);

  // Optional microphone ambient metering while monitoring is active
  useEffect(() => {
    let mounted = true;
    (async () => {
      if (!micGranted) return;
      try {
        await Audio.setAudioModeAsync({
          allowsRecordingIOS: true,
          playsInSilentModeIOS: true,
        });
        const { recording } = await Audio.Recording.createAsync(
          Audio.RecordingOptionsPresets.LOW_QUALITY
        );
        if (mounted) {
          recordingRef.current = recording;
        } else {
          await recording.stopAndUnloadAsync();
        }
      } catch {
        // Mic metering is optional; proceed cleanly without crashing
      }
    })();
    return () => {
      mounted = false;
      stopAlertBeep().catch(() => {});
      releaseNativeVision().catch(() => {});
      if (recordingRef.current) {
        recordingRef.current.stopAndUnloadAsync().catch(() => {});
        recordingRef.current = null;
      }
    };
  }, [micGranted]);

  const finishSession = useCallback(
    async (aborted: boolean) => {
      if (finishedRef.current) return;
      finishedRef.current = true;
      setEnding(true);
      setMonitoringActive(false);

      const recordedElapsed = elapsedSecondsRef.current;
      const latestAttention = attentionScoreRef.current;
      const latestDistractions = distractionCountRef.current;

      try {
        await stopAlertBeep().catch(() => {});
        await releaseNativeVision().catch(() => {});
        if (recordingRef.current) {
          await recordingRef.current.stopAndUnloadAsync().catch(() => {});
          recordingRef.current = null;
        }
        await stopScreenPinning().catch(() => {});
        try {
          const completed = await apiRequest<StudySession>(`/sessions/${session.id}/end`, {
            method: "POST",
            timeoutMs: 10000,
            body: {
              actual_duration_seconds: recordedElapsed,
              aborted,
              lock_mode_released: true,
            },
          });
          await clearActiveSessionCheckpoint();
          if (aborted) {
            if (navigation.canGoBack()) {
              navigation.popToTop();
            } else {
              navigation.navigate("StudentTabs");
            }
          } else {
            navigation.replace("StudySessionSummary", { session: completed });
          }
        } catch (netErr: any) {
          if (netErr instanceof ApiError && (netErr.status === 0 || netErr.status === 408)) {
            await enqueueSessionEndSync({
              sessionId: session.id,
              chapterName: session.chapter_name,
              actualDurationSeconds: recordedElapsed,
              aborted,
            });
            await clearActiveSessionCheckpoint();
            await refreshPendingQueue();
            if (aborted) {
              navigation.popToTop();
            } else {
              navigation.replace("StudySessionSummary", {
                session: {
                  ...session,
                  actual_duration_seconds: recordedElapsed,
                  average_attention_score: latestAttention,
                  distraction_count: latestDistractions,
                  status: "completed",
                },
                queuedOffline: true,
              });
            }
            return;
          }
          throw netErr;
        }
      } catch (err: any) {
        finishedRef.current = false;
        setError(err?.message || "Failed to finalize study session");
      } finally {
        setEnding(false);
      }
    },
    [navigation, refreshPendingQueue, session]
  );

  // Persist unfinished session checkpoint every 10s without triggering parent re-renders
  useEffect(() => {
    if (!monitoringActive) return;
    const cpTimer = setInterval(() => {
      if (elapsedSecondsRef.current <= 0) return;
      saveActiveSessionCheckpoint({
        session,
        elapsedSeconds: elapsedSecondsRef.current,
        distractionCount: distractionCountRef.current,
        lastAttentionScore: attentionScoreRef.current,
        updatedAt: new Date().toISOString(),
      });
    }, 10000);
    return () => clearInterval(cpTimer);
  }, [monitoringActive, session]);

  const handleCameraReady = useCallback(() => {
    const now = Date.now();
    if (cameraReadyAtRef.current === null) {
      cameraReadyAtRef.current = now;
      const camInitMs = now - mountAtRef.current;
      setPerfMetrics((prev) => ({ ...prev, cameraInitMs: camInitMs }));
      if (__DEV__) {
        console.log(
          `[EyeLock Timing] camera_ready ms=${camInitMs} start_api_ms=${startupTiming?.sessionApiMs ?? "na"}`
        );
      }
    }
    setCameraReady(true);
    setCameraError(null);
  }, [startupTiming?.sessionApiMs]);

  // Safety fallback if native topCameraReady event was dropped during Fabric mount
  useEffect(() => {
    if (!cameraGranted || !monitoringActive || !cameraMountEnabled || cameraReady || cameraError) {
      return;
    }
    const timer = setTimeout(async () => {
      if (cameraReadyAtRef.current !== null || !cameraRef.current) return;
      try {
        await cameraRef.current.getAvailablePictureSizesAsync();
        handleCameraReady();
      } catch {
        // Wait for normal onCameraReady or onMountError
      }
    }, 1800);
    return () => clearTimeout(timer);
  }, [cameraError, cameraGranted, cameraMountEnabled, cameraReady, handleCameraReady, monitoringActive]);

  const handleRetryCamera = useCallback(() => {
    setCameraError(null);
    setCameraReady(false);
    cameraReadyAtRef.current = null;
    mountAtRef.current = Date.now();
    setCameraMountKey((k) => k + 1);
  }, []);

  const runAttentionSample = useCallback(async () => {
    if (!monitoringActive || finishedRef.current || isSamplingRef.current) return;
    if (cameraGranted && (!cameraRef.current || !cameraReady || cameraError)) return;

    isSamplingRef.current = true;
    if (attentionScoreRef.current === null) {
      setIsAnalyzing(true);
    }
    let capturedTempUri: string | null = null;
    try {
      let frameBase64: string | null = null;
      let localMetrics: Record<string, unknown> | null = null;
      const captureT0 = Date.now();
      const useNativeMediaPipe = isNativeVisionAvailable();
      if (cameraGranted && cameraRef.current) {
        const photo = await cameraRef.current.takePictureAsync({
          base64: !useNativeMediaPipe,
          quality: 0.4,
          skipProcessing: true,
          shutterSound: false,
        });
        capturedTempUri = photo?.uri ?? null;
        if (!photo?.uri && !photo?.base64) {
          throw new Error("Camera capture returned an empty frame");
        }
        if (useNativeMediaPipe && photo.uri) {
          try {
            const nv = await analyzeImageUriNative(photo.uri, true);
            if (nv) {
              setVisionEngineLabel("Android MediaPipe FaceLandmarker");
              localMetrics = {
                face_count: nv.faceCount,
                ear: nv.earAverage,
                ear_left: nv.earLeft,
                ear_right: nv.earRight,
                yaw_deg: nv.yawDeg,
                pitch_deg: nv.pitchDeg,
                roll_deg: nv.rollDeg,
                gaze_direction: nv.gazeDirection,
                gaze_offset: nv.gazeOffset,
                gaze_x: nv.gazeX,
                gaze_y: nv.gazeY,
                center_offset: nv.centerOffset,
                face_confidence: nv.faceConfidence,
                face_width: nv.faceWidth,
                face_height: nv.faceHeight,
                brightness_norm: nv.brightnessNorm,
                vision_backend: nv.visionBackend,
                left_iris: nv.leftIris ?? null,
                right_iris: nv.rightIris ?? null,
              };
            }
          } catch (nativeErr: any) {
            if (__DEV__) {
              console.warn("[EyeLockVision] Native MediaPipe error:", nativeErr?.message);
            }
            throw new Error(nativeErr?.message || "On-device MediaPipe analysis failed");
          }
        }
        if (!localMetrics) {
          setVisionEngineLabel("Backend OpenCV Fallback");
          frameBase64 = photo.base64 ?? null;
        }
      }
      const captureEnd = Date.now();
      const captureMs = captureEnd - captureT0;

      let audioDb: number | null = null;
      if (recordingRef.current) {
        const status = await recordingRef.current.getStatusAsync();
        if (status.isRecording && typeof status.metering === "number") {
          audioDb = status.metering;
        }
      }

      const apiT0 = Date.now();
      const res = await apiRequest<AttentionSampleResponse>(
        `/sessions/${session.id}/attention`,
        {
          method: "POST",
          timeoutMs: 8000,
          body: {
            frame_base64: localMetrics ? null : frameBase64,
            local_metrics: localMetrics,
            audio_level_db: audioDb,
            camera_permission_granted: cameraGranted,
            mic_permission_granted: micGranted,
            cooldown_seconds: cooldownSeconds,
            min_look_away_seconds: minDistractionSeconds,
            min_eye_closed_seconds: minDistractionSeconds,
            min_no_face_seconds: minNoFaceSeconds,
            beep_on_warning: true,
          },
        }
      );
      const apiEnd = Date.now();
      const roundTripMs = apiEnd - apiT0;

      if (!firstResultLoggedRef.current) {
        firstResultLoggedRef.current = true;
        const readyAt = cameraReadyAtRef.current ?? mountAtRef.current;
        const afterReadyMs = apiEnd - readyAt;
        const tapOrigin = startupTiming?.tappedAt ?? mountAtRef.current;
        const totalMs = apiEnd - tapOrigin;
        const camInitMs =
          cameraReadyAtRef.current !== null ? cameraReadyAtRef.current - mountAtRef.current : null;
        const backendMs = res.analysis_ms ?? null;

        setPerfMetrics({
          startSessionApiMs: startupTiming?.sessionApiMs ?? null,
          cameraInitMs: camInitMs,
          firstFrameCaptureMs: captureMs,
          firstBackendAnalysisMs: backendMs,
          firstBackendRoundTripMs: roundTripMs,
          firstResultAfterReadyMs: afterReadyMs,
          totalTapToFirstResultMs: totalMs,
        });

        if (__DEV__) {
          console.log(
            `[EyeLock Timing] first_result capture_ms=${captureMs} roundtrip_ms=${roundTripMs} backend_ms=${backendMs ?? "na"} after_cam_ready_ms=${afterReadyMs} total_from_tap_ms=${totalMs}`
          );
        }
      }

      const resolvedScore = res.smoothed_score ?? res.attention_score;
      const resolvedLabel = res.predicted_class || res.state_label;
      const timeLabel = new Date(res.recorded_at || Date.now()).toLocaleTimeString([], {
        hour12: false,
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });

      setError(null);
      setConnectionProblem(false);
      setCameraError(null);
      setAttentionScore(resolvedScore);
      setAttentionBand(res.attention_band || "Focused");
      setStateLabel(res.state_label || resolvedLabel);
      setModelStatus(res.model_status || res.classifier_mode || "Rule-Based Baseline");
      setConfidence(res.prediction_confidence ?? res.face_confidence ?? null);
      setFaceCount(res.face_count ?? (res.face_detected ? 1 : 0));
      setEyeStatus(res.eye_status || (res.eyes_detected ? "open" : "closed"));
      setEarValue(res.eye_aspect_ratio ?? null);
      setGazeDirection(res.gaze_direction || "unknown");
      setHeadPoseStatus(res.head_pose_status || "unknown");
      setCalibrated(Boolean(res.calibrated));
      setCalibrationVersion(res.calibration_version ?? null);
      setFocusedSeconds(res.focused_seconds ?? 0);
      setDistractedSeconds(res.distracted_seconds ?? 0);
      setLastDetectionTime(timeLabel);

      // Update live attention chart only on valid non-error observations
      const nonGraphStates = new Set([
        "camera_unavailable",
        "camera_error",
        "invalid_frame",
        "low_confidence",
      ]);
      if (!nonGraphStates.has(res.state_label)) {
        setTimelinePoints((prev) => [
          ...prev.slice(-29),
          {
            time: timeLabel,
            score: resolvedScore,
            stateLabel: res.state_label,
          },
        ]);
      }

      if (res.state_label === "focused") {
        setWarningLevel(0);
        setWarningMessage(null);
        setWarningReason(null);
      } else if (res.warning_level >= 1) {
        setWarningLevel(res.warning_level);
        setWarningReason(formatDisplayLabel(res.state_label || resolvedLabel));
        setWarningMessage(
          res.warning_message || "Please focus on your studies and look at the screen."
        );
      }
      setDistractionCount(res.distraction_count);
      setBeepCount(res.beep_count);

      if (res.beep_triggered && monitoringActive && !finishedRef.current && alertSoundEnabled) {
        const level = res.warning_level >= 1 ? res.warning_level : 1;
        const durationMs = level >= 3 ? 650 : level === 2 ? 480 : 320;
        const beeped = await playAlertBeep(durationMs, level, alertVolume).catch(() => false);
        if (!beeped) {
          Vibration.vibrate(250);
        }
      }
    } catch (err: any) {
      const isConn =
        err instanceof ApiError && (err.status === 0 || err.status === 408 || err.status >= 502);
      setConnectionProblem(isConn);
      setError(err?.message || "Camera attention detection failed");
    } finally {
      if (capturedTempUri) {
        FileSystem.deleteAsync(capturedTempUri, { idempotent: true }).catch(() => {});
      }
      isSamplingRef.current = false;
      setIsAnalyzing((prev) => (prev ? false : prev));
    }
  }, [
    alertSoundEnabled,
    alertVolume,
    cameraError,
    cameraGranted,
    cameraReady,
    cooldownSeconds,
    micGranted,
    minDistractionSeconds,
    minNoFaceSeconds,
    monitoringActive,
    session.id,
    startupTiming?.sessionApiMs,
    startupTiming?.tappedAt,
  ]);

  // Trigger first capture right after camera is ready, then non-overlapping interval every 3.5s while app is active
  useEffect(() => {
    if (!monitoringActive || !appActive) return;
    if (cameraGranted && (!cameraReady || cameraError)) return;

    const initialTimer = setTimeout(() => {
      runAttentionSample();
    }, 200);

    const sampleInterval = setInterval(() => {
      runAttentionSample();
    }, 3500);

    return () => {
      clearTimeout(initialTimer);
      clearInterval(sampleInterval);
    };
  }, [appActive, cameraError, cameraGranted, cameraReady, monitoringActive, runAttentionSample]);

  const lockBannerTitle =
    lockMode === "locked"
      ? "Managed Kiosk LockTask Active"
      : lockMode === "pinned"
      ? "Android Screen Pinning Active (Not Full Device Lockdown)"
      : "Screen Pinning Inactive";

  const monitoringStatusText = !monitoringActive
    ? "Stopped"
    : cameraError
    ? "Camera Error"
    : connectionProblem
    ? "Connection problem"
    : !cameraGranted
    ? "Camera Permission Denied"
    : !cameraReady
    ? "Initializing camera"
    : isAnalyzing && attentionScore === null
    ? "Analyzing attention"
    : attentionScore !== null
    ? "Analyzing attention"
    : "Camera ready";

  const isFocusedState =
    attentionScore !== null &&
    attentionScore >= 60 &&
    stateLabel !== "no_face" &&
    stateLabel !== "multiple_faces";

  const statusPillBg =
    cameraError || connectionProblem
      ? "#DC2626"
      : !cameraGranted || !cameraReady
      ? "#475569"
      : isAnalyzing && attentionScore === null
      ? "#1D4ED8"
      : isFocusedState
      ? "#0F766E"
      : "#D97706";

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView
        contentContainerStyle={styles.scrollContent}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Session Header & Timer (immediately visible & interactive) */}
        <View style={styles.lockBadge}>
          <Text style={styles.lockBadgeTitle}>{lockBannerTitle}</Text>
          <Text style={styles.lockBadgeSub}>{lockNote}</Text>
        </View>

        <Card style={styles.headerCard}>
          <View style={styles.headerRow}>
            <View style={styles.headerLeft}>
              <Text style={styles.chapter}>{session.chapter_name}</Text>
              <Text style={styles.subMeta}>
                Target {session.planned_duration_minutes} min • {monitoringStatusText}
              </Text>
            </View>
            <SessionCountdown
              initialSeconds={session.planned_duration_minutes * 60}
              monitoringActive={monitoringActive}
              elapsedSecondsRef={elapsedSecondsRef}
              onTimeUp={() => finishSession(false)}
              textStyle={styles.timer}
            />
          </View>
        </Card>

        <ErrorBanner message={cameraError || error} />

        {warningLevel >= 1 && warningMessage && (
          <View
            style={[
              styles.warningBox,
              warningLevel >= 3
                ? styles.warningCritical
                : warningLevel === 2
                ? styles.warningOrange
                : styles.warningAmber,
            ]}
          >
            <View style={styles.warningHeaderRow}>
              <Text style={styles.warningTitle}>⚠️ YOU ARE DISTRACTED!</Text>
              <View
                style={[
                  styles.warningLevelBadge,
                  warningLevel >= 3
                    ? styles.warningLevelCriticalBg
                    : warningLevel === 2
                    ? styles.warningLevelOrangeBg
                    : styles.warningLevelAmberBg,
                ]}
              >
                <Text style={styles.warningLevelBadgeText}>Level {warningLevel}/3</Text>
              </View>
            </View>
            {warningReason && (
              <Text style={styles.warningReasonText}>Reason: {warningReason}</Text>
            )}
            <Text style={styles.warningText}>{warningMessage}</Text>
          </View>
        )}

        {/* Large Front-Camera Preview (~48% screen height), non-blocking loading inside camera area only */}
        <View style={[styles.cameraWrap, { height: cameraHeight }]}>
          {monitoringActive && cameraGranted ? (
            cameraError ? (
              <View style={styles.cameraFallback}>
                <Text style={styles.cameraErrorTitle}>Camera Failed to Initialize</Text>
                <Text style={styles.cameraFallbackText}>{cameraError}</Text>
                <TouchableOpacity style={styles.retryBtn} onPress={handleRetryCamera}>
                  <Text style={styles.retryBtnText}>Retry Camera</Text>
                </TouchableOpacity>
              </View>
            ) : (
              <>
                {cameraMountEnabled && (
                  <CameraView
                    key={cameraMountKey}
                    ref={cameraRef}
                    style={styles.camera}
                    facing="front"
                    pictureSize="640x480"
                    animateShutter={false}
                    onCameraReady={handleCameraReady}
                    onMountError={(event) => {
                      setCameraReady(false);
                      setCameraError(
                        event?.message || "Failed to initialize front camera preview"
                      );
                    }}
                  />
                )}

                {!cameraReady && (
                  <View style={styles.cameraLoadingOverlay}>
                    <ActivityIndicator size="large" color="#38BDF8" />
                    <Text style={styles.cameraLoadingText}>Initializing camera...</Text>
                  </View>
                )}

                {/* Top & Bottom Live Status Overlays */}
                <View style={styles.overlayTopRow} pointerEvents="none">
                  <View style={[styles.statusPill, { backgroundColor: statusPillBg }]}>
                    <Text style={styles.statusPillText}>{monitoringStatusText}</Text>
                  </View>
                  <View style={styles.overlayChip}>
                    <Text style={styles.overlayChipText}>
                      Faces: {faceCount !== null ? faceCount : "--"}
                    </Text>
                  </View>
                </View>

                <View style={styles.overlayBottomBar} pointerEvents="none">
                  <View style={styles.overlayBottomLeft}>
                    <Text style={styles.overlayPrimaryText}>
                      {attentionScore !== null
                        ? formatDisplayLabel(stateLabel)
                        : cameraReady
                        ? "Analyzing attention..."
                        : "Camera ready soon..."}
                    </Text>
                    <Text style={styles.overlaySubText}>
                      Eyes: {formatDisplayLabel(eyeStatus)} • Gaze:{" "}
                      {formatDisplayLabel(gazeDirection)}
                    </Text>
                  </View>
                  <View style={styles.scoreBadge}>
                    <Text style={styles.scoreBadgeValue}>
                      {attentionScore !== null ? `${Math.round(attentionScore)}%` : "--"}
                    </Text>
                    <Text style={styles.scoreBadgeLabel}>{attentionBand}</Text>
                  </View>
                </View>
              </>
            )
          ) : (
            <View style={styles.cameraFallback}>
              <Text style={styles.cameraFallbackText}>
                {cameraGranted
                  ? "Camera stopped."
                  : "Camera permission denied — attention cannot be visually verified."}
              </Text>
            </View>
          )}
        </View>

        {/* Live Session Attention Timeline directly below camera preview */}
        <Card style={styles.cardBlock}>
          <LiveAttentionChart points={timelinePoints} height={156} />
        </Card>

        {/* Live Detection Telemetry Grid */}
        <Card style={styles.cardBlock}>
          <View style={styles.sectionHeaderRow}>
            <Text style={styles.sectionTitle}>Live Detection Metrics</Text>
            <Text style={styles.calChip}>
              {calibrated === null
                ? "Checking calibration..."
                : calibrated
                ? `Calibrated v${calibrationVersion ?? 1}`
                : "Calibration Required"}
            </Text>
          </View>
          <View style={styles.metricsGrid}>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Face Detection</Text>
              <Text style={styles.metricValue}>
                {!cameraGranted
                  ? "Camera Unavailable"
                  : faceCount === null
                  ? "Waiting..."
                  : faceCount === 0
                  ? stateLabel === "low_light"
                    ? "Low Light"
                    : "Face Not Detected"
                  : faceCount > 1
                  ? `Multiple (${faceCount})`
                  : stateLabel === "low_confidence"
                  ? "Low Confidence"
                  : "Detected (1)"}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Attention Score</Text>
              <Text style={styles.metricValue}>
                {attentionScore !== null
                  ? `${Math.round(attentionScore)}% (${attentionBand})`
                  : "Waiting..."}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Gaze State</Text>
              <Text style={styles.metricValue}>{formatDisplayLabel(stateLabel)}</Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Head Pose</Text>
              <Text style={styles.metricValue}>{formatDisplayLabel(headPoseStatus)}</Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Eye State</Text>
              <Text style={styles.metricValue}>
                {formatDisplayLabel(eyeStatus)}
                {earValue !== null ? ` (EAR ${earValue.toFixed(2)})` : ""}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Detection Confidence</Text>
              <Text style={styles.metricValue}>
                {confidence !== null ? `${Math.round(confidence * 100)}%` : "N/A"}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Focused / Distracted</Text>
              <Text style={styles.metricValue}>
                {formatClockSeconds(focusedSeconds)} / {formatClockSeconds(distractedSeconds)}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Distractions / Beeps</Text>
              <Text style={styles.metricValue}>
                {distractionCount} / {beepCount}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Vision & Classifier</Text>
              <Text style={styles.metricValue}>
                {visionEngineLabel.includes("Android") ? "Android MediaPipe" : "Server Fallback"} •{" "}
                {modelStatus}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={styles.metricLabel}>Last Detection Time</Text>
              <Text style={styles.metricValue}>{lastDetectionTime ?? "Not sampled yet"}</Text>
            </View>
          </View>

          <Text style={styles.timingText}>
            Startup Timing — API:{" "}
            {perfMetrics.startSessionApiMs !== null ? `${perfMetrics.startSessionApiMs}ms` : "--"} •
            Cam Init:{" "}
            {perfMetrics.cameraInitMs !== null ? `${perfMetrics.cameraInitMs}ms` : "--"} • 1st
            Capture:{" "}
            {perfMetrics.firstFrameCaptureMs !== null
              ? `${perfMetrics.firstFrameCaptureMs}ms`
              : "--"}{" "}
            • Backend:{" "}
            {perfMetrics.firstBackendAnalysisMs !== null
              ? `${perfMetrics.firstBackendAnalysisMs}ms`
              : "--"}{" "}
            • Ready→1st:{" "}
            {perfMetrics.firstResultAfterReadyMs !== null
              ? `${perfMetrics.firstResultAfterReadyMs}ms`
              : "--"}{" "}
            • Total:{" "}
            {perfMetrics.totalTapToFirstResultMs !== null
              ? `${perfMetrics.totalTapToFirstResultMs}ms`
              : "--"}
          </Text>

          <Text style={styles.disclaimer}>
            Visual attention estimate only — not a psychological diagnosis.
          </Text>
        </Card>

        {/* Session Actions */}
        <View style={styles.actions}>
          <PrimaryButton
            title="Complete Session & Take Quiz"
            variant="secondary"
            loading={ending}
            onPress={() => finishSession(false)}
          />
          <PrimaryButton
            title="Abort Session"
            variant="danger"
            disabled={ending}
            onPress={() => finishSession(true)}
          />
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scrollContent: {
      padding: spacing.md,
      gap: spacing.sm,
      paddingBottom: spacing.xl,
    },
    lockBadge: {
      backgroundColor: colors.surfaceAlt,
      borderColor: colors.infoBorder,
      borderWidth: 1,
      borderRadius: 10,
      padding: 10,
    },
    lockBadgeTitle: { fontSize: 13, fontWeight: "700", color: colors.primary },
    lockBadgeSub: { fontSize: 11, color: colors.textMuted, marginTop: 2 },
    headerCard: {
      paddingVertical: 12,
    },
    headerRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: spacing.sm,
    },
    headerLeft: {
      flex: 1,
    },
    chapter: { fontSize: 16, fontWeight: "700", color: colors.text },
    subMeta: { fontSize: 12, color: colors.textMuted, marginTop: 2 },
    timer: { fontSize: 32, fontWeight: "800", color: colors.primary },
    warningBox: {
      padding: 12,
      borderRadius: 12,
      borderWidth: 2,
      gap: 4,
    },
    warningAmber: { backgroundColor: colors.warningBg, borderColor: colors.warning },
    warningOrange: { backgroundColor: colors.warningBg, borderColor: "#EA580C" },
    warningCritical: { backgroundColor: colors.dangerBg, borderColor: colors.danger },
    warningHeaderRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      gap: 8,
    },
    warningTitle: {
      fontSize: 15,
      fontWeight: "900",
      color: colors.dangerText,
      flex: 1,
    },
    warningLevelBadge: {
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: 999,
    },
    warningLevelAmberBg: { backgroundColor: "#D97706" },
    warningLevelOrangeBg: { backgroundColor: "#EA580C" },
    warningLevelCriticalBg: { backgroundColor: "#DC2626" },
    warningLevelBadgeText: {
      color: "#FFFFFF",
      fontSize: 11,
      fontWeight: "800",
    },
    warningReasonText: {
      fontSize: 12,
      fontWeight: "700",
      color: colors.warningText,
    },
    warningText: { fontSize: 13, fontWeight: "700", color: colors.text },
    cameraWrap: {
      width: "100%",
      borderRadius: 16,
      overflow: "hidden",
      backgroundColor: "#0F172A",
      borderWidth: 1,
      borderColor: colors.border,
    },
    camera: { flex: 1 },
    cameraLoadingOverlay: {
      ...StyleSheet.absoluteFillObject,
      backgroundColor: "rgba(15, 23, 42, 0.72)",
      alignItems: "center",
      justifyContent: "center",
      gap: 10,
    },
    cameraLoadingText: {
      color: "#E2E8F0",
      fontSize: 13,
      fontWeight: "600",
    },
    overlayTopRow: {
      position: "absolute",
      top: 10,
      left: 10,
      right: 10,
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
    },
    statusPill: {
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: 999,
    },
    statusPillText: {
      color: "#FFFFFF",
      fontSize: 11,
      fontWeight: "700",
    },
    overlayChip: {
      backgroundColor: "rgba(15, 23, 42, 0.78)",
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: 999,
    },
    overlayChipText: {
      color: "#F8FAFC",
      fontSize: 11,
      fontWeight: "700",
    },
    overlayBottomBar: {
      position: "absolute",
      bottom: 10,
      left: 10,
      right: 10,
      backgroundColor: "rgba(15, 23, 42, 0.82)",
      borderRadius: 12,
      paddingHorizontal: 12,
      paddingVertical: 9,
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: spacing.sm,
    },
    overlayBottomLeft: {
      flex: 1,
    },
    overlayPrimaryText: {
      color: "#FFFFFF",
      fontSize: 14,
      fontWeight: "700",
    },
    overlaySubText: {
      color: "#CBD5E1",
      fontSize: 11,
      marginTop: 2,
    },
    scoreBadge: {
      alignItems: "flex-end",
    },
    scoreBadgeValue: {
      color: "#38BDF8",
      fontSize: 18,
      fontWeight: "800",
    },
    scoreBadgeLabel: {
      color: "#E2E8F0",
      fontSize: 10,
      fontWeight: "600",
    },
    cameraFallback: {
      flex: 1,
      alignItems: "center",
      justifyContent: "center",
      padding: 16,
      gap: 10,
    },
    cameraErrorTitle: {
      color: "#FCA5A5",
      fontSize: 15,
      fontWeight: "700",
    },
    cameraFallbackText: { color: "#E2E8F0", textAlign: "center", fontSize: 13 },
    retryBtn: {
      backgroundColor: colors.primaryLight,
      paddingHorizontal: 16,
      paddingVertical: 9,
      borderRadius: 10,
      marginTop: 4,
    },
    retryBtnText: {
      color: "#FFFFFF",
      fontSize: 13,
      fontWeight: "700",
    },
    cardBlock: {
      paddingVertical: 12,
    },
    sectionHeaderRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      marginBottom: spacing.xs,
    },
    calChip: {
      fontSize: 11,
      fontWeight: "700",
      color: colors.primary,
    },
    sectionTitle: {
      fontSize: 14,
      fontWeight: "700",
      color: colors.text,
    },
    metricsGrid: {
      flexDirection: "row",
      flexWrap: "wrap",
      gap: spacing.xs,
    },
    metricCell: {
      flexBasis: "47%",
      flexGrow: 1,
      backgroundColor: colors.bg,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.border,
      padding: 9,
    },
    metricLabel: {
      fontSize: 11,
      color: colors.textMuted,
    },
    metricValue: {
      fontSize: 13,
      fontWeight: "700",
      color: colors.text,
      marginTop: 2,
    },
    timingText: {
      fontSize: 11,
      color: colors.textMuted,
      marginTop: spacing.xs,
      textAlign: "center",
    },
    disclaimer: { fontSize: 10, color: colors.textMuted, marginTop: 4, textAlign: "center" },
    actions: { gap: 10, marginTop: 4 },
  });
