"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { FaceLandmarker } from "@mediapipe/tasks-vision";
import {
  AlertTriangle,
  Camera,
  Clock,
  Cpu,
  Database,
  Eye,
  Maximize2,
  Minimize2,
  ShieldAlert,
  Square,
  UserCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import Link from "next/link";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { useNetwork } from "@/context/NetworkContext";
import { API_BASE_URL, ApiError, apiRequest } from "@/lib/api";
import {
  analyzeMediaPipeLandmarks,
  CLASS_DISPLAY_MAP,
  createLocalFaceLandmarker,
  TemporalFeatureTracker,
} from "@/lib/attentionVision";
import { enqueuePendingSync, saveSessionCheckpoint } from "@/lib/offlineSync";
import {
  AttentionConfig,
  AttentionModelStatus,
  AttentionSampleResponse,
  FocusViolationCategory,
  FocusViolationOut,
  StudySession,
  Subject,
} from "@/types/api";

interface TimelinePoint {
  time: string;
  score: number;
}

interface WarningLogItem {
  id: string;
  timestamp: string;
  level: number;
  message: string;
  beep: boolean;
}

interface FocusViolationLogItem {
  id: string;
  category: FocusViolationCategory;
  detail: string;
  timestamp: string;
  thresholdReached: boolean;
}

const FOCUS_CATEGORY_BADGE: Record<FocusViolationCategory, string> = {
  tab_switch: "Tab Switch",
  window_blur: "Window Blur",
  fullscreen_exit: "Full-Screen Exit",
  browser_minimized: "Browser Minimized",
  camera_interrupted: "Camera Interrupted",
};

function playWebAlertBeep() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    gain.gain.setValueAtTime(0.15, ctx.currentTime);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
    setTimeout(() => {
      ctx.close().catch(() => {});
    }, 450);
  } catch {
    // Ignore audio context block before user interaction
  }
}

export default function StudentCameraMonitorPage() {
  const { checkingAuth } = useRequireRole("student");
  const { isConnected } = useNetwork();
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const [chapterName, setChapterName] = useState("");
  const [durationMinutes, setDurationMinutes] = useState("25");
  const [warningThreshold, setWarningThreshold] = useState("3");
  const [beepEnabled, setBeepEnabled] = useState(true);
  const [config, setConfig] = useState<AttentionConfig | null>(null);
  const [modelStatusInfo, setModelStatusInfo] = useState<AttentionModelStatus | null>(null);

  const [activeSession, setActiveSession] = useState<StudySession | null>(null);
  const [completedSession, setCompletedSession] = useState<StudySession | null>(null);
  const [cameraGranted, setCameraGranted] = useState(false);
  const [cameraStatus, setCameraStatus] = useState<string>("Idle");
  const [fps, setFps] = useState<number>(0);
  const [monitoring, setMonitoring] = useState(false);
  const [starting, setStarting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [score, setScore] = useState<number>(100);
  const [band, setBand] = useState<string>("Waiting");
  const [visualState, setVisualState] = useState<string>("idle");
  const [predictedClass, setPredictedClass] = useState<string>("idle");
  const [predictionConfidence, setPredictionConfidence] = useState<number | null>(null);
  const [uncertainPrediction, setUncertainPrediction] = useState<boolean>(false);
  const [modelModeLabel, setModelModeLabel] = useState<string>("Rule-Based Baseline");
  const [latencyMs, setLatencyMs] = useState<number>(0);
  const [gazeStability, setGazeStability] = useState<number>(1);
  const [faceCount, setFaceCount] = useState<number>(0);
  const [eyeStatus, setEyeStatus] = useState<string>("unknown");
  const [ear, setEar] = useState<number>(0);
  const [headDirection, setHeadDirection] = useState<string>("centered");
  const [gazeDirection, setGazeDirection] = useState<string>("center");
  const [lookAwaySeconds, setLookAwaySeconds] = useState<number>(0);
  const [eyeClosedSeconds, setEyeClosedSeconds] = useState<number>(0);
  const [warnings, setWarnings] = useState<WarningLogItem[]>([]);
  const [timeline, setTimeline] = useState<TimelinePoint[]>([]);
  const [latestWarning, setLatestWarning] = useState<string | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [fullscreenSupported, setFullscreenSupported] = useState(true);
  const [fullscreenNotice, setFullscreenNotice] = useState<string | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [focusViolationCount, setFocusViolationCount] = useState(0);
  const [focusViolations, setFocusViolations] = useState<FocusViolationLogItem[]>([]);
  const [focusLockBanner, setFocusLockBanner] = useState<string | null>(null);
  const [cameraInterrupted, setCameraInterrupted] = useState(false);

  const monitorStageRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const landmarkerRef = useRef<FaceLandmarker | null>(null);
  const temporalTrackerRef = useRef<TemporalFeatureTracker>(new TemporalFeatureTracker());
  const latestMetricsRef = useRef<ReturnType<typeof analyzeMediaPipeLandmarks> | null>(null);
  const lookAwayAccRef = useRef(0);
  const eyeClosedAccRef = useRef(0);
  const startingRef = useRef(false);
  const endingSessionRef = useRef(false);
  const monitoringRef = useRef(false);
  const wasFullscreenRef = useRef(false);
  const lastFrameTsRef = useRef<number>(0);
  const lastLoopTsRef = useRef<number>(0);
  const activeSessionRef = useRef<StudySession | null>(null);
  const scoreRef = useRef<number>(100);
  const lastEventTsByCatRef = useRef<Record<string, number>>({});
  const blurTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    activeSessionRef.current = activeSession;
  }, [activeSession]);

  useEffect(() => {
    monitoringRef.current = monitoring;
  }, [monitoring]);

  useEffect(() => {
    scoreRef.current = score;
  }, [score]);

  const stopCameraTracksOnly = useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.onended = null;
        track.stop();
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    if (landmarkerRef.current) {
      landmarkerRef.current.close();
      landmarkerRef.current = null;
    }
    if (canvasRef.current) {
      const ctx = canvasRef.current.getContext("2d");
      ctx?.clearRect(0, 0, canvasRef.current.width, canvasRef.current.height);
    }
    lastFrameTsRef.current = 0;
    lastLoopTsRef.current = 0;
    setFps(0);
    setCameraGranted(false);
  }, []);

  const stopCameraResources = useCallback(() => {
    stopCameraTracksOnly();
    setMonitoring(false);
  }, [stopCameraTracksOnly]);

  const recordFocusLockEvent = useCallback(
    (category: FocusViolationCategory, detail: string) => {
      const sess = activeSessionRef.current;
      if (!sess || !monitoringRef.current || endingSessionRef.current) return;

      const nowMs = Date.now();
      const prevCatTs = lastEventTsByCatRef.current[category] || 0;
      if (nowMs - prevCatTs < 2500) {
        return;
      }
      lastEventTsByCatRef.current[category] = nowMs;

      const threshold = Math.max(1, parseInt(warningThreshold, 10) || 3);
      const clientEventId = `${sess.id.slice(0, 8)}_${category}_${nowMs}`;
      const occurredIso = new Date(nowMs).toISOString();
      const timeStr = new Date(nowMs).toLocaleTimeString();

      setFocusViolationCount((prev) => {
        const nextCount = prev + 1;
        const thresholdReached = nextCount >= threshold;
        const label = FOCUS_CATEGORY_BADGE[category];
        const msg = thresholdReached
          ? `Repeated focus interruptions (${nextCount}/${threshold}): ${label}. Please return to full-screen study mode.`
          : `Focus interruption noticed (${nextCount}/${threshold}): ${label}. Timer and attention history remain intact.`;
        setFocusLockBanner(msg);
        setFocusViolations((items) => [
          {
            id: clientEventId,
            category,
            detail,
            timestamp: timeStr,
            thresholdReached,
          },
          ...items.slice(0, 29),
        ]);
        if (thresholdReached && beepEnabled) {
          playWebAlertBeep();
        }
        return nextCount;
      });

      const bodyPayload = {
        event_category: category,
        detail,
        client_event_id: clientEventId,
        warning_threshold: threshold,
        occurred_at: occurredIso,
        current_attention_score: scoreRef.current,
      };

      void apiRequest<FocusViolationOut>(`/sessions/${sess.id}/focus-violation`, {
        method: "POST",
        body: bodyPayload,
      })
        .then((res) => {
          setFocusViolationCount(res.focus_violation_count);
          if (res.warning_message) {
            setFocusLockBanner(res.warning_message);
          }
        })
        .catch((err: unknown) => {
          if (err instanceof ApiError && (err.status === 0 || err.status === 408)) {
            enqueuePendingSync({
              idempotencyKey: `focus_violation:${clientEventId}`,
              label: `Focus event: ${FOCUS_CATEGORY_BADGE[category]}`,
              path: `/sessions/${sess.id}/focus-violation`,
              method: "POST",
              body: bodyPayload,
            });
          }
        });
    },
    [beepEnabled, warningThreshold]
  );

  const attachCameraTrackWatchers = useCallback(
    (stream: MediaStream) => {
      for (const track of stream.getVideoTracks()) {
        track.onended = () => {
          if (!monitoringRef.current || endingSessionRef.current) return;
          stopCameraTracksOnly();
          setCameraInterrupted(true);
          setCameraStatus("Camera Interrupted");
          recordFocusLockEvent(
            "camera_interrupted",
            "Webcam video track ended or permission revoked mid-session"
          );
        };
      }
    },
    [recordFocusLockEvent, stopCameraTracksOnly]
  );

  useEffect(() => {
    const handleUnload = () => stopCameraResources();
    window.addEventListener("pagehide", handleUnload);
    window.addEventListener("beforeunload", handleUnload);
    return () => {
      window.removeEventListener("pagehide", handleUnload);
      window.removeEventListener("beforeunload", handleUnload);
      stopCameraResources();
    };
  }, [stopCameraResources]);

  useEffect(() => {
    if (typeof document === "undefined") return;
    setFullscreenSupported(Boolean(document.fullscreenEnabled));

    const onFullscreenChange = () => {
      const active = Boolean(document.fullscreenElement);
      const exitedFromFullscreen = wasFullscreenRef.current && !active;
      wasFullscreenRef.current = active;
      setIsFullscreen(active);

      if (exitedFromFullscreen && monitoringRef.current && !endingSessionRef.current) {
        setFullscreenNotice(
          "Full-screen exited — your study session continues normally. Re-enter full screen whenever ready."
        );
        recordFocusLockEvent("fullscreen_exit", "Student exited browser full-screen mode");
      } else if (active) {
        setFullscreenNotice(null);
      }
    };

    const onVisibilityChange = () => {
      if (!monitoringRef.current || endingSessionRef.current) return;
      if (document.hidden) {
        if (blurTimerRef.current) {
          clearTimeout(blurTimerRef.current);
          blurTimerRef.current = null;
        }
        const minimized =
          typeof window !== "undefined" &&
          (window.outerWidth === 0 ||
            window.outerHeight === 0 ||
            window.screenX < -10000 ||
            window.screenY < -10000);
        if (minimized) {
          recordFocusLockEvent("browser_minimized", "Browser window minimized during study session");
        } else {
          recordFocusLockEvent("tab_switch", "Browser tab became hidden / switched away");
        }
      }
    };

    const onWindowBlur = () => {
      if (!monitoringRef.current || endingSessionRef.current) return;
      if (blurTimerRef.current) clearTimeout(blurTimerRef.current);
      // Wait briefly so tab_switch/browser_minimized from visibilitychange preempts generic window blur
      blurTimerRef.current = setTimeout(() => {
        blurTimerRef.current = null;
        if (monitoringRef.current && !endingSessionRef.current && !document.hidden) {
          recordFocusLockEvent("window_blur", "Study browser window lost OS focus to another window");
        }
      }, 180);
    };

    const onWindowFocus = () => {
      if (blurTimerRef.current) {
        clearTimeout(blurTimerRef.current);
        blurTimerRef.current = null;
      }
    };

    document.addEventListener("fullscreenchange", onFullscreenChange);
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("blur", onWindowBlur);
    window.addEventListener("focus", onWindowFocus);
    return () => {
      if (blurTimerRef.current) clearTimeout(blurTimerRef.current);
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("blur", onWindowBlur);
      window.removeEventListener("focus", onWindowFocus);
    };
  }, [recordFocusLockEvent]);

  useEffect(() => {
    if (!monitoring || !activeSession) return;
    const timer = setInterval(() => {
      setElapsedSeconds((prev) => {
        const next = prev + 1;
        if (next % 5 === 0) {
          const subjName =
            subjects.find((s) => s.id === activeSession.subject_id)?.name || "Subject";
          saveSessionCheckpoint({
            sessionId: activeSession.id,
            subjectId: activeSession.subject_id,
            subjectName: subjName,
            chapterName: activeSession.chapter_name,
            plannedMinutes: activeSession.planned_duration_minutes,
            startedAt: activeSession.started_at,
            elapsedSeconds: next,
            lastUpdatedAt: new Date().toISOString(),
          });
        }
        return next;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [activeSession, monitoring, subjects]);

  const enterFullScreen = async () => {
    setFullscreenNotice(null);
    const el = monitorStageRef.current;
    if (!el || typeof el.requestFullscreen !== "function" || !document.fullscreenEnabled) {
      setIsFullscreen(false);
      setFullscreenNotice(
        "Full-screen mode is not supported or allowed in this browser. Study monitoring remains active in normal window mode."
      );
      return;
    }
    try {
      await el.requestFullscreen();
      setIsFullscreen(Boolean(document.fullscreenElement));
    } catch {
      setIsFullscreen(false);
      setFullscreenNotice(
        "Browser declined full-screen permission. You can safely continue your study session in normal window mode."
      );
    }
  };

  const exitFullScreen = async () => {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      }
    } catch {
      // Fall through — session continues unaffected
    }
    setIsFullscreen(false);
  };

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [subjs, cfg, modelSt] = await Promise.all([
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<AttentionConfig>("/sessions/attention-config", { auth: false }),
        apiRequest<AttentionModelStatus>("/sessions/attention-model/status", { auth: false }),
      ]);
      setSubjects(subjs);
      setConfig(cfg);
      setModelStatusInfo(modelSt);
      setModelModeLabel(modelSt.model_status);
      if (subjs.length > 0 && !selectedSubjectId) {
        setSelectedSubjectId(subjs[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to initialize monitor configuration");
    } finally {
      setLoading(false);
    }
  }, [selectedSubjectId]);

  useEffect(() => {
    if (!checkingAuth) loadInitial();
  }, [checkingAuth, loadInitial]);

  const retryCameraDuringSession = async () => {
    if (!monitoringRef.current) return;
    setError(null);
    setCameraInterrupted(false);
    setCameraStatus("Reconnecting Camera...");
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error("Browser camera API unavailable.");
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      streamRef.current = stream;
      attachCameraTrackWatchers(stream);
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      if (!landmarkerRef.current) {
        landmarkerRef.current = await createLocalFaceLandmarker();
      }
      setCameraGranted(true);
      setCameraStatus("Active (MediaPipe VIDEO WASM)");
    } catch (err: unknown) {
      stopCameraTracksOnly();
      setCameraInterrupted(true);
      setCameraStatus("Permission / Camera Lost");
      setError(err instanceof Error ? err.message : "Could not re-acquire camera stream.");
    }
  };

  const startMonitoring = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSubjectId) {
      setError("Please create and select a subject in Profile/Planner first.");
      return;
    }
    if (!chapterName.trim()) {
      setError("Please enter a chapter or topic before starting.");
      return;
    }
    if (monitoring || startingRef.current) return;

    // Request browser Fullscreen synchronously inside the direct Start Study Session click handler
    const stageEl = monitorStageRef.current;
    if (
      typeof document !== "undefined" &&
      stageEl &&
      typeof stageEl.requestFullscreen === "function" &&
      document.fullscreenEnabled &&
      !document.fullscreenElement
    ) {
      stageEl
        .requestFullscreen()
        .then(() => {
          wasFullscreenRef.current = Boolean(document.fullscreenElement);
          setIsFullscreen(Boolean(document.fullscreenElement));
          setFullscreenNotice(null);
        })
        .catch(() => {
          setIsFullscreen(false);
          setFullscreenNotice(
            "Browser declined full-screen permission on start. You can continue studying in normal window mode or click Re-Enter Full Screen."
          );
        });
    } else if (typeof document !== "undefined" && !document.fullscreenEnabled) {
      setFullscreenNotice(
        "Full-screen API is unavailable in this browser. Continuing study session in normal window mode."
      );
    }

    startingRef.current = true;
    endingSessionRef.current = false;
    setStarting(true);
    setCameraStatus("Requesting Camera & Model");
    setCameraInterrupted(false);
    setError(null);
    setSuccess(null);
    setCompletedSession(null);
    setWarnings([]);
    setFocusViolationCount(0);
    setFocusViolations([]);
    setFocusLockBanner(null);
    lastEventTsByCatRef.current = {};
    setTimeline([]);
    setLatestWarning(null);
    lookAwayAccRef.current = 0;
    eyeClosedAccRef.current = 0;

    try {
      stopCameraResources();

      let mediaGranted = false;
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          throw new Error("Browser camera API unavailable (requires HTTPS or localhost).");
        }
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
          audio: false,
        });
        streamRef.current = stream;
        attachCameraTrackWatchers(stream);
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }
        landmarkerRef.current = await createLocalFaceLandmarker();
        mediaGranted = true;
        setCameraGranted(true);
        setCameraStatus("Active (MediaPipe VIDEO WASM)");
      } catch (camErr: unknown) {
        stopCameraResources();
        mediaGranted = false;
        setCameraGranted(false);
        const detail = camErr instanceof Error ? camErr.message : "Camera or MediaPipe model error.";
        const isModelErr = detail.includes("model") || detail.includes("WASM");
        setCameraStatus(isModelErr ? "Model Error" : "Permission Denied");
        setError(
          isModelErr
            ? `${detail} Camera stream was safely released.`
            : `Camera permission denied or unavailable (${detail}). Session cannot verify visual attention without camera access.`
        );
      }

      const todayStr = new Date().toISOString().slice(0, 10);
      const mins = Math.min(360, Math.max(1, parseInt(durationMinutes, 10) || 25));
      const session = await apiRequest<StudySession>("/sessions/start", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          chapter_name: chapterName.trim(),
          scheduled_date: todayStr,
          planned_duration_minutes: mins,
          lock_mode_requested: "browser_fullscreen_monitor",
          lock_mode_actual: mediaGranted ? "browser_camera_local_ml" : "camera_denied",
        },
      });
      const subjName = subjects.find((s) => s.id === selectedSubjectId)?.name || "Subject";
      setElapsedSeconds(0);
      saveSessionCheckpoint({
        sessionId: session.id,
        subjectId: session.subject_id,
        subjectName: subjName,
        chapterName: session.chapter_name,
        plannedMinutes: session.planned_duration_minutes,
        startedAt: session.started_at,
        elapsedSeconds: 0,
        lastUpdatedAt: new Date().toISOString(),
      });
      setActiveSession(session);
      setMonitoring(true);
      setSuccess(
        mediaGranted
          ? "Study session started. Video frames stay local in your browser; focus-lock events and derived attention metrics are tracked."
          : "Session started without camera permission (`camera_unavailable` recorded)."
      );
    } catch (err: unknown) {
      stopCameraResources();
      setError(err instanceof Error ? err.message : "Could not start camera monitoring");
    } finally {
      startingRef.current = false;
      setStarting(false);
    }
  };

  const stopMonitoring = async () => {
    const sess = activeSessionRef.current;
    endingSessionRef.current = true;
    stopCameraResources();
    setCameraStatus("Camera Released");
    if (document.fullscreenElement) {
      await document.exitFullscreen().catch(() => {});
      wasFullscreenRef.current = false;
      setIsFullscreen(false);
    }
    if (!sess) {
      endingSessionRef.current = false;
      return;
    }
    try {
      const ended = await apiRequest<StudySession>(`/sessions/${sess.id}/end`, {
        method: "POST",
        body: { aborted: false, lock_mode_released: true },
      });
      saveSessionCheckpoint(null);
      setActiveSession(null);
      setCompletedSession(ended);
      setSuccess("Study session ended, camera released safely, and report saved to PostgreSQL.");
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.status === 0 || err.status === 408)) {
        enqueuePendingSync({
          idempotencyKey: `session_end:${sess.id}`,
          label: `Finalize session: ${sess.chapter_name}`,
          path: `/sessions/${sess.id}/end`,
          method: "POST",
          body: { aborted: false, lock_mode_released: true },
        });
        saveSessionCheckpoint({
          sessionId: sess.id,
          subjectId: sess.subject_id,
          subjectName: subjects.find((s) => s.id === sess.subject_id)?.name || "Subject",
          chapterName: sess.chapter_name,
          plannedMinutes: sess.planned_duration_minutes,
          startedAt: sess.started_at,
          elapsedSeconds,
          lastUpdatedAt: new Date().toISOString(),
          pendingEnd: true,
        });
        setActiveSession(null);
        setError(
          "Network unavailable while ending session. Session completion has been queued locally and will sync automatically when reconnected."
        );
      } else {
        setError(err instanceof Error ? err.message : "Failed to finalize study session");
      }
    } finally {
      endingSessionRef.current = false;
    }
  };

  // Efficient local MediaPipe Face Landmarker loop (~3 FPS to avoid overheating / battery drain)
  useEffect(() => {
    if (!monitoring || !cameraGranted) return;
    const timer = setInterval(() => {
      const video = videoRef.current;
      const lm = landmarkerRef.current;
      if (!video || !lm || video.readyState < 2 || video.videoWidth === 0) return;

      const nowMs = performance.now();
      const monoTs = Math.max(Math.floor(nowMs), lastFrameTsRef.current + 1);
      lastFrameTsRef.current = monoTs;

      if (lastLoopTsRef.current > 0) {
        const dtSec = Math.max((nowMs - lastLoopTsRef.current) / 1000, 0.001);
        const instantFps = 1 / dtSec;
        setFps((prev) => (prev === 0 ? instantFps : prev * 0.8 + instantFps * 0.2));
      }
      lastLoopTsRef.current = nowMs;

      const prevAway = lookAwayAccRef.current;
      const prevClosed = eyeClosedAccRef.current;
      const result = analyzeMediaPipeLandmarks(
        lm,
        video,
        monoTs,
        prevAway,
        prevClosed,
        canvasRef.current,
        temporalTrackerRef.current
      );

      if (result.eyeStatus === "closed") {
        eyeClosedAccRef.current = Math.round((prevClosed + 0.35) * 10) / 10;
      } else {
        eyeClosedAccRef.current = 0;
      }

      if (
        result.estimatedStatus === "looking_left" ||
        result.estimatedStatus === "looking_right" ||
        result.estimatedStatus === "looking_down" ||
        result.estimatedStatus === "looking_up" ||
        result.estimatedStatus === "no_face"
      ) {
        lookAwayAccRef.current = Math.round((prevAway + 0.35) * 10) / 10;
      } else {
        lookAwayAccRef.current = 0;
      }

      latestMetricsRef.current = {
        ...result,
        metrics: {
          ...result.metrics,
          look_away_seconds: lookAwayAccRef.current,
          eye_closed_seconds: eyeClosedAccRef.current,
        },
      };

      setFaceCount(result.metrics.face_count);
      setEyeStatus(result.eyeStatus);
      setEar(result.metrics.ear);
      setHeadDirection(result.headDirection);
      setGazeDirection(result.metrics.gaze_direction);
      setLookAwaySeconds(lookAwayAccRef.current);
      setEyeClosedSeconds(eyeClosedAccRef.current);
      setGazeStability(result.metrics.gaze_stability ?? 1);
      setVisualState(result.estimatedStatus);
      setPredictedClass((prev) => (modelStatusInfo?.model_available ? prev : result.estimatedStatus));
    }, 350);

    return () => clearInterval(timer);
  }, [cameraGranted, modelStatusInfo?.model_available, monitoring]);

  // Persist derived attention metrics to FastAPI every 3 seconds with cooldown enforcement
  useEffect(() => {
    if (!monitoring || !activeSession) return;
    const sender = setInterval(async () => {
      const snap = latestMetricsRef.current;
      try {
        const res = await apiRequest<AttentionSampleResponse>(
          `/sessions/${activeSession.id}/attention`,
          {
            method: "POST",
            body: {
              local_metrics: cameraGranted && snap ? snap.metrics : undefined,
              camera_permission_granted: cameraGranted,
              cooldown_seconds: 15,
            },
          }
        );

        const displayScore = Math.round(res.smoothed_score ?? res.attention_score);
        setScore(displayScore);
        setBand(res.attention_band);
        setVisualState(res.state_label);
        setPredictedClass(res.predicted_class);
        setPredictionConfidence(res.prediction_confidence);
        setUncertainPrediction(res.uncertain_prediction);
        setModelModeLabel(res.model_status);
        setLatencyMs(res.inference_latency_ms ?? 0);
        setTimeline((prev) => [
          ...prev.slice(-24),
          { time: new Date().toLocaleTimeString([], { minute: "2-digit", second: "2-digit" }), score: displayScore },
        ]);

        if (res.warning_message && !res.cooldown_active && res.warning_level > 0) {
          setLatestWarning(res.warning_message);
          setWarnings((prev) => [
            {
              id: res.id,
              timestamp: new Date(res.recorded_at).toLocaleTimeString(),
              level: res.warning_level,
              message: res.warning_message || "",
              beep: res.beep_triggered,
            },
            ...prev.slice(0, 19),
          ]);
          if (res.beep_triggered && beepEnabled) {
            playWebAlertBeep();
          }
        }
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to save attention sample");
      }
    }, 3000);

    return () => clearInterval(sender);
  }, [activeSession, beepEnabled, cameraGranted, monitoring]);

  if (checkingAuth || loading) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading EyeLock Camera Monitor..." />
      </div>
    );
  }

  const bandColor =
    band === "Focused"
      ? "text-emerald-400"
      : band === "Partially attentive"
        ? "text-amber-400"
        : "text-rose-400";

  return (
    <AppShell
      role="student"
      title="AI Camera Attention Monitor"
      subtitle="Privacy-first local MediaPipe Face Landmarker & attention estimator."
    >
      <StatusBanner error={error} success={success} onRetry={loadInitial} />

      {completedSession && (
        <div className="mb-6 rounded-2xl border border-emerald-500/40 bg-emerald-500/10 p-5 backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-emerald-300">
                Study Session Completed
              </p>
              <h2 className="mt-1 text-lg font-bold text-slate-900 dark:text-white">
                {completedSession.chapter_name} ({Math.round(completedSession.actual_duration_seconds / 60)} min)
              </h2>
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
                Attention:{" "}
                {completedSession.average_attention_score !== null
                  ? `${Math.round(completedSession.average_attention_score)}%`
                  : "N/A"}{" "}
                • Distractions: {completedSession.distraction_count} • Status: {completedSession.status}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                href={`/student/sessions/${completedSession.id}/summary`}
                className="sg-btn-secondary shrink-0"
              >
                View Session Summary
              </Link>
              <Link
                href={`/student/quiz?sessionId=${completedSession.id}`}
                className="sg-btn-primary shrink-0"
              >
                Take Topic Quiz Now →
              </Link>
            </div>
          </div>
        </div>
      )}

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-cyanbrand-500/30 bg-navy-900/80 p-4 text-xs text-slate-300 backdrop-blur">
        <div>
          <p className="font-semibold text-cyanbrand-400">Privacy &amp; Ethical Disclosure</p>
          <p className="mt-1">
            {config?.disclaimer ||
              "Estimated visual attention based on camera cues only — not a definitive psychological diagnosis."}
            {" "}Raw video frames stay in your browser and are never recorded or stored.
          </p>
        </div>
        <Link href="/student/attention-dataset" className="sg-btn-ghost shrink-0 text-xs">
          <Database className="h-4 w-4 text-cyanbrand-400" />
          Collect Training Dataset
        </Link>
      </div>

      <div
        ref={monitorStageRef}
        className={isFullscreen ? "min-h-screen overflow-y-auto bg-navy-950 p-4 sm:p-6" : ""}
      >
        {isFullscreen && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-cyanbrand-500/40 bg-navy-900 px-4 py-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-cyanbrand-500">
                Full-Screen Focus Monitoring Active
              </p>
              <p className="text-sm font-bold text-slate-900 dark:text-white">
                {activeSession?.chapter_name || chapterName || "Study Session"}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-navy-950 px-3 py-1.5 text-sm font-bold tabular-nums">
                <Clock className="h-4 w-4 text-cyanbrand-500" />
                {String(Math.floor(elapsedSeconds / 60)).padStart(2, "0")}:
                {String(elapsedSeconds % 60).padStart(2, "0")}
              </span>
              <button type="button" onClick={exitFullScreen} className="sg-btn-ghost text-xs">
                <Minimize2 className="h-4 w-4" />
                Exit Full Screen
              </button>
              <button type="button" onClick={stopMonitoring} className="sg-btn-danger text-xs">
                <Square className="h-4 w-4" />
                Stop Session
              </button>
            </div>
          </div>
        )}

        {focusLockBanner && monitoring && (
          <div
            role="alert"
            className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-500/50 bg-rose-500/15 px-4 py-3 text-xs sm:text-sm"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-500" />
              <div>
                <p className="font-bold text-rose-600 dark:text-rose-200">{focusLockBanner}</p>
                <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">
                  Focus interruptions recorded: <strong>{focusViolationCount}</strong> (threshold {warningThreshold})
                  {!isConnected ? " • Network disconnected (samples will resume syncing once online)" : ""}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {fullscreenSupported && !isFullscreen && (
                <button type="button" onClick={enterFullScreen} className="sg-btn-primary py-1.5 text-xs">
                  <Maximize2 className="h-3.5 w-3.5" />
                  Re-Enter Full Screen
                </button>
              )}
              <button
                type="button"
                onClick={() => setFocusLockBanner(null)}
                className="sg-btn-ghost py-1.5 text-xs"
              >
                Acknowledge
              </button>
            </div>
          </div>
        )}

        {fullscreenNotice && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyanbrand-500/30 bg-cyanbrand-500/10 px-4 py-2.5 text-xs text-slate-700 dark:text-slate-200">
            <span>{fullscreenNotice}</span>
            {fullscreenSupported && !isFullscreen && (
              <button type="button" onClick={enterFullScreen} className="sg-btn-secondary py-1 text-xs">
                <Maximize2 className="h-3.5 w-3.5" />
                Re-Enter Full Screen
              </button>
            )}
          </div>
        )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Camera Preview & Session Controls */}
        <section className="sg-card space-y-4 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  monitoring && cameraGranted ? "animate-pulse bg-emerald-400" : "bg-slate-600"
                }`}
              />
              <span className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                {cameraStatus}
                {monitoring && cameraGranted ? ` • ${fps.toFixed(1)} FPS` : ""}
              </span>
              {monitoring && (
                <span className="ml-2 inline-flex items-center gap-1 rounded-lg bg-navy-800 px-2.5 py-0.5 text-xs font-bold tabular-nums text-cyanbrand-600 dark:text-cyanbrand-400">
                  <Clock className="h-3.5 w-3.5" />
                  {String(Math.floor(elapsedSeconds / 60)).padStart(2, "0")}:
                  {String(elapsedSeconds % 60).padStart(2, "0")}
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {fullscreenSupported && (
                <button
                  type="button"
                  onClick={isFullscreen ? exitFullScreen : enterFullScreen}
                  className="sg-btn-secondary py-1.5 text-xs"
                >
                  {isFullscreen ? (
                    <>
                      <Minimize2 className="h-4 w-4" />
                      Exit Full Screen
                    </>
                  ) : (
                    <>
                      <Maximize2 className="h-4 w-4" />
                      Enter Full Screen
                    </>
                  )}
                </button>
              )}
              <button
                type="button"
                onClick={() => setBeepEnabled((b) => !b)}
                className="sg-btn-ghost py-1.5 text-xs"
              >
                {beepEnabled ? <Volume2 className="h-4 w-4 text-cyanbrand-400" /> : <VolumeX className="h-4 w-4" />}
                {beepEnabled ? "Beep On" : "Beep Muted"}
              </button>
            </div>
          </div>

          <div className="relative aspect-video w-full overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 sg-preserve-white">
            <video ref={videoRef} muted playsInline className="h-full w-full object-cover" />
            <canvas
              ref={canvasRef}
              className="pointer-events-none absolute inset-0 h-full w-full object-cover"
            />
            {monitoring && cameraGranted && (
              <div className="pointer-events-none absolute left-3 top-3 rounded-lg border border-cyanbrand-500/40 bg-navy-950/80 px-2.5 py-1 text-[11px] font-semibold text-cyanbrand-300 backdrop-blur">
                {faceCount > 0 ? `Face Present (${faceCount})` : "No Face"} • {fps.toFixed(1)} FPS
              </div>
            )}
            {(!monitoring || !cameraGranted) && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-navy-950/90 p-6 text-center">
                <Camera className="h-10 w-10 text-cyanbrand-400" />
                <p className="text-sm font-medium text-slate-300">
                  {cameraInterrupted
                    ? "Camera stream was interrupted mid-session. Study timer stays active — reconnect your camera below."
                    : monitoring
                      ? "Camera permission denied — raw frames unavailable."
                      : "Configure your session below and click Start Study Session to enter full-screen and request front camera permission."}
                </p>
                {monitoring && (
                  <button
                    type="button"
                    onClick={retryCameraDuringSession}
                    className="sg-btn-secondary py-1.5 text-xs"
                  >
                    Retry Camera Stream
                  </button>
                )}
              </div>
            )}
          </div>

          {latestWarning && monitoring && (
            <div className="flex items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-sm font-semibold text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>{latestWarning}</span>
            </div>
          )}

          {!monitoring ? (
            <form onSubmit={startMonitoring} className="grid gap-3 sm:grid-cols-6">
              <select
                aria-label="Select subject"
                className="sg-input sm:col-span-2"
                value={selectedSubjectId}
                onChange={(e) => setSelectedSubjectId(e.target.value)}
              >
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
              <input
                className="sg-input sm:col-span-2"
                value={chapterName}
                onChange={(e) => setChapterName(e.target.value)}
                placeholder="Chapter or topic (e.g., Optics)"
              />
              <input
                type="number"
                min={1}
                max={360}
                className="sg-input"
                value={durationMinutes}
                onChange={(e) => setDurationMinutes(e.target.value)}
                placeholder="Minutes"
                title="Planned duration (minutes)"
              />
              <select
                aria-label="Focus warning threshold"
                className="sg-input"
                value={warningThreshold}
                onChange={(e) => setWarningThreshold(e.target.value)}
                title="Repeated focus violation warning threshold"
              >
                <option value="2">Warn @ 2 exits</option>
                <option value="3">Warn @ 3 exits</option>
                <option value="5">Warn @ 5 exits</option>
              </select>
              <button type="submit" disabled={starting} className="sg-btn-primary sm:col-span-6">
                <Maximize2 className="h-4 w-4" />
                {starting
                  ? "Starting Session & Full-Screen..."
                  : "Start Study Session (Auto Full-Screen)"}
              </button>
            </form>
          ) : (
            <button type="button" onClick={stopMonitoring} className="sg-btn-danger w-full">
              <Square className="h-4 w-4" />
              Stop Monitoring &amp; Release Camera
            </button>
          )}
        </section>

        {/* Live Telemetry Cards */}
        <section className="space-y-4">
          <div className="sg-card">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase text-slate-400">Estimated Visual Attention</p>
              <span
                className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                  modelStatusInfo?.model_available
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                    : "border-cyanbrand-500/40 bg-cyanbrand-500/15 text-cyanbrand-300"
                }`}
              >
                {modelModeLabel}
              </span>
            </div>
            <div className="mt-2 flex items-baseline justify-between">
              <p className={`text-4xl font-extrabold ${bandColor}`}>{score}%</p>
              <span className={`text-sm font-bold ${bandColor}`}>{band}</span>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2 border-t border-slate-800/80 pt-2 text-xs">
              <div>
                <p className="text-[11px] text-slate-400">Predicted Class</p>
                <p className="font-bold text-white">
                  {CLASS_DISPLAY_MAP[predictedClass] || CLASS_DISPLAY_MAP[visualState] || visualState}
                  {uncertainPrediction ? " (Uncertain)" : ""}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-slate-400">Confidence</p>
                <p className="font-bold text-cyanbrand-400">
                  {predictionConfidence !== null
                    ? `${Math.round(predictionConfidence * 100)}%`
                    : "Baseline Rules"}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-slate-400">Inference Latency</p>
                <p className="font-semibold text-slate-200">{latencyMs.toFixed(2)} ms</p>
              </div>
              <div>
                <p className="text-[11px] text-slate-400">Gaze Stability / Schema</p>
                <p className="font-semibold text-emerald-300">
                  {gazeStability.toFixed(2)} • v{modelStatusInfo?.feature_schema_version || "2.0"}
                </p>
              </div>
            </div>
          </div>

          <div className="sg-card grid grid-cols-2 gap-3 text-xs">
            <div>
              <p className="text-slate-400">Face Detection</p>
              <p className="mt-1 flex items-center gap-1 font-bold text-white">
                <UserCheck className="h-3.5 w-3.5 text-cyanbrand-400" />
                {faceCount === 0 ? "No Face" : faceCount === 1 ? "1 Face" : `${faceCount} Faces`}
              </p>
            </div>
            <div>
              <p className="text-slate-400">Eye Status (EAR)</p>
              <p className="mt-1 flex items-center gap-1 font-bold text-white">
                <Eye className="h-3.5 w-3.5 text-electric-500" />
                {eyeStatus} ({ear.toFixed(2)})
              </p>
            </div>
            <div>
              <p className="text-slate-400">Head Direction</p>
              <p className="mt-1 font-bold text-cyanbrand-300">{headDirection}</p>
            </div>
            <div>
              <p className="text-slate-400">Gaze Direction</p>
              <p className="mt-1 font-bold text-slate-100">{gazeDirection}</p>
            </div>
            <div>
              <p className="text-slate-400">Look-Away Duration</p>
              <p className="mt-1 font-bold text-amber-300">{lookAwaySeconds.toFixed(1)}s</p>
            </div>
            <div>
              <p className="text-slate-400">Eye-Closed Duration</p>
              <p className="mt-1 font-bold text-rose-300">{eyeClosedSeconds.toFixed(1)}s</p>
            </div>
            <div>
              <p className="text-slate-400">Live FPS &amp; Camera</p>
              <p className="mt-1 font-bold text-cyanbrand-400">
                {fps.toFixed(1)} FPS • {cameraGranted ? "Active" : cameraStatus}
              </p>
            </div>
          </div>

          <div className="sg-card">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-1.5 text-sm font-bold text-slate-900 dark:text-white">
                <ShieldAlert className="h-4 w-4 text-rose-500" />
                Focus Lock Events ({focusViolationCount})
              </h2>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  isFullscreen
                    ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                    : "bg-amber-500/15 text-amber-600 dark:text-amber-300"
                }`}
              >
                {isFullscreen ? "Full Screen Locked" : "Window Mode"}
              </span>
            </div>
            {focusViolations.length === 0 ? (
              <p className="text-xs text-slate-500 dark:text-slate-400">
                No tab switches, window blurs, minimizations, camera drops, or full-screen exits recorded.
              </p>
            ) : (
              <ul className="max-h-36 space-y-2 overflow-y-auto text-xs mb-3">
                {focusViolations.map((fv) => (
                  <li key={fv.id} className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2">
                    <div className="flex justify-between text-[11px] font-semibold text-rose-600 dark:text-rose-300">
                      <span>{FOCUS_CATEGORY_BADGE[fv.category]}</span>
                      <span>{fv.timestamp}</span>
                    </div>
                    <p className="mt-0.5 text-slate-700 dark:text-slate-200">{fv.detail}</p>
                  </li>
                ))}
              </ul>
            )}

            <h3 className="mb-2 mt-3 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Visual Attention Warnings ({warnings.length})
            </h3>
            {warnings.length === 0 ? (
              <p className="text-xs text-slate-400">No warnings emitted in this session.</p>
            ) : (
              <ul className="max-h-44 space-y-2 overflow-y-auto text-xs">
                {warnings.map((w) => (
                  <li key={w.id} className="rounded-lg border border-slate-800 bg-navy-950/70 p-2">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>Level {w.level}{w.beep ? " • Beep" : ""}</span>
                      <span>{w.timestamp}</span>
                    </div>
                    <p className="mt-0.5 font-medium text-amber-200">{w.message}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      {/* Live Attention Graph */}
      <section className="sg-card mt-6">
        <h2 className="mb-3 text-base font-bold text-slate-900 dark:text-white">Real-Time Session Attention Graph</h2>
        {timeline.length === 0 ? (
          <p className="text-xs text-slate-400">
            Attention samples will plot here every 3 seconds once monitoring begins.
          </p>
        ) : (
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={timeline}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
                <XAxis dataKey="time" stroke="var(--sg-chart-tick)" fontSize={11} />
                <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" fontSize={11} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "var(--sg-tooltip-bg)",
                    borderColor: "var(--sg-tooltip-border)",
                    color: "var(--sg-tooltip-text)",
                    borderRadius: "10px",
                  }}
                />
                <Line
                  type="monotone"
                  dataKey="score"
                  stroke="#06B6D4"
                  strokeWidth={2.5}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>
      </div>

      {/* Model Status & Real Evaluation Dashboard */}
      <section className="sg-card mt-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-cyanbrand-400" />
            <h2 className="text-base font-bold text-white">
              Attention Model Status &amp; Test Evaluation
            </h2>
          </div>
          <span className="text-xs text-slate-400">
            Status:{" "}
            <strong className="text-cyanbrand-400">
              {modelStatusInfo?.model_status || "Rule-Based Baseline"}
            </strong>
            {modelStatusInfo?.model_version ? ` (v${modelStatusInfo.model_version})` : ""}
          </span>
        </div>

        {!modelStatusInfo?.model_available || !modelStatusInfo.evaluation_metrics ? (
          <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-4 text-xs text-slate-300">
            <p className="font-semibold text-amber-300">
              No compatible v{modelStatusInfo?.feature_schema_version || "2.0"} trained ML model artifact active — operating in Rule-Based Baseline mode.
            </p>
            {modelStatusInfo?.model_load_error && (
              <p className="mt-1 rounded bg-rose-500/10 px-2 py-1 text-rose-300">
                Compatibility check: {modelStatusInfo.model_load_error}
              </p>
            )}
            <p className="mt-1 text-slate-400">
              Collect multi-participant labeled webcam sessions using{" "}
              <Link href="/student/attention-dataset" className="text-cyanbrand-400 underline">
                /student/attention-dataset
              </Link>
              , then run <code className="text-slate-200">backend/ml/train_attention_model.py</code> to compare Random Forest, Extra Trees, Calibrated SVM, and Gradient Boosting on grouped splits.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
              <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-400">Selected Model</p>
                <p className="mt-1 font-bold text-white">
                  {modelStatusInfo.evaluation_metrics.selected_model_name}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-400">Untouched Test Accuracy / Macro F1</p>
                <p className="mt-1 font-bold text-emerald-400">
                  {(modelStatusInfo.evaluation_metrics.test.accuracy * 100).toFixed(1)}% /{" "}
                  {(modelStatusInfo.evaluation_metrics.test.f1_macro * 100).toFixed(1)}%
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-400">Calibration (Brier / ECE)</p>
                <p className="mt-1 font-bold text-cyanbrand-400">
                  {modelStatusInfo.evaluation_metrics.test.calibration
                    ? `${modelStatusInfo.evaluation_metrics.test.calibration.multiclass_brier_score.toFixed(3)} / ${modelStatusInfo.evaluation_metrics.test.calibration.expected_calibration_error.toFixed(3)}`
                    : "n/a"}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-400">Dataset / Grouped By</p>
                <p className="mt-1 font-bold text-white">
                  {modelStatusInfo.evaluation_metrics.dataset_summary.valid_samples} samples (
                  {modelStatusInfo.evaluation_metrics.grouping_strategy})
                </p>
              </div>
            </div>

            {/* 4-Model Validation Comparison Table */}
            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-navy-950/70 p-3 text-xs">
              <p className="mb-2 font-semibold text-slate-300">
                Validation Model Comparison &amp; Rule-Baseline Delta
              </p>
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-1 pr-3">Candidate Model</th>
                    <th className="py-1 pr-3">Grouped CV F1</th>
                    <th className="py-1 pr-3">Val Accuracy</th>
                    <th className="py-1 pr-3">Val Macro F1</th>
                  </tr>
                </thead>
                <tbody>
                  {modelStatusInfo.evaluation_metrics.model_comparison_validation.map((row) => (
                    <tr key={row.model_name} className="border-b border-slate-900/80 text-slate-200">
                      <td className="py-1 pr-3 font-semibold">{row.model_name}</td>
                      <td className="py-1 pr-3">
                        {row.grouped_cv_f1_macro !== null ? `${(row.grouped_cv_f1_macro * 100).toFixed(1)}%` : "n/a"}
                      </td>
                      <td className="py-1 pr-3">{(row.validation_accuracy * 100).toFixed(1)}%</td>
                      <td className="py-1 pr-3 text-cyanbrand-400">{(row.validation_f1_macro * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {modelStatusInfo.evaluation_metrics.baseline_and_previous_comparison && (
                <p className="mt-2 text-[11px] text-slate-400">
                  Rule-Based Baseline Test Accuracy:{" "}
                  <strong className="text-white">
                    {(
                      modelStatusInfo.evaluation_metrics.baseline_and_previous_comparison
                        .rule_based_baseline_test.accuracy * 100
                    ).toFixed(1)}
                    %
                  </strong>{" "}
                  (Delta:{" "}
                  <strong className="text-emerald-400">
                    {modelStatusInfo.evaluation_metrics.baseline_and_previous_comparison
                      .accuracy_delta_vs_rule_baseline >= 0
                      ? "+"
                      : ""}
                    {(
                      modelStatusInfo.evaluation_metrics.baseline_and_previous_comparison
                        .accuracy_delta_vs_rule_baseline * 100
                    ).toFixed(1)}
                    %
                  </strong>
                  )
                </p>
              )}
            </div>

            {modelStatusInfo.confusion_matrix_available && (
              <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                <p className="mb-2 text-xs font-semibold text-slate-300">
                  Untouched Test Confusion Matrix
                </p>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={`${API_BASE_URL}/sessions/attention-model/confusion-matrix?v=${encodeURIComponent(
                    modelStatusInfo.model_version || "2"
                  )}`}
                  alt="Untouched Test Confusion Matrix"
                  className="max-h-80 rounded-lg border border-slate-800 object-contain"
                />
              </div>
            )}
          </div>
        )}
      </section>

      <section className="sg-card mt-6 text-xs text-slate-600 dark:text-slate-300 space-y-1.5">
        <p className="font-bold text-slate-900 dark:text-white">
          Browser Focus Lock Scope &amp; Institutional Kiosk Deployment
        </p>
        <p>
          Standard web browsers cannot block operating-system shortcuts such as <code>Alt+Tab</code>, the Windows key, app switching, or external applications. Instead, EyeLock StudyGuard uses the W3C Fullscreen API, <code>visibilitychange</code>, window <code>blur</code>/<code>focus</code>, and MediaStream track checks to detect focus interruptions transparently without automatically labeling any event as cheating.
        </p>
        <p>
          For institutions needing strict OS-level restrictions, pair the backend with managed-device kiosk profiles (ChromeOS Managed Kiosk, Windows Assigned Access / kiosk browser shell, or the EyeLock Android app&apos;s native Kotlin Screen Pinning module).
        </p>
      </section>
    </AppShell>
  );
}
