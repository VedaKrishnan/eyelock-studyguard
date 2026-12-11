"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FaceLandmarker } from "@mediapipe/tasks-vision";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Database,
  Download,
  Play,
  RotateCcw,
  ShieldCheck,
  Square,
  UploadCloud,
  Users,
} from "lucide-react";
import Link from "next/link";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  ATTENTION_CLASS_DEFINITIONS,
  AttentionClassKey,
  analyzeMediaPipeLandmarks,
  createLocalFaceLandmarker,
  LocalFrameAnalysis,
  TemporalFeatureTracker,
} from "@/lib/attentionVision";
import { DatasetSamplePayload, DatasetSummaryResponse } from "@/types/api";

const TARGET_SAMPLES_PER_CLASS = 1000;

function newUuidLike(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `smp_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export default function AttentionDatasetCollectorPage() {
  const { checkingAuth } = useRequireRole("student");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [consentGiven, setConsentGiven] = useState(false);
  const [participantCode, setParticipantCode] = useState("");
  const [lightingCondition, setLightingCondition] = useState<"bright" | "normal" | "dim">("normal");
  const [cameraPosition, setCameraPosition] = useState<
    "center" | "low_angle" | "high_angle" | "side_offset"
  >("center");
  const [selectedLabel, setSelectedLabel] = useState<AttentionClassKey>("focused");

  const [cameraActive, setCameraActive] = useState(false);
  const [recording, setRecording] = useState(false);
  const [saving, setSaving] = useState(false);
  const [currentSessionId, setCurrentSessionId] = useState<string>("");
  const [liveAnalysis, setLiveAnalysis] = useState<LocalFrameAnalysis | null>(null);
  const [skippedNotice, setSkippedNotice] = useState<string | null>(null);

  const [sessionSamples, setSessionSamples] = useState<DatasetSamplePayload[]>([]);
  const [serverSummary, setServerSummary] = useState<DatasetSummaryResponse | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const landmarkerRef = useRef<FaceLandmarker | null>(null);
  const temporalTrackerRef = useRef<TemporalFeatureTracker>(new TemporalFeatureTracker());
  const lookAwayAccRef = useRef(0);
  const eyeClosedAccRef = useRef(0);
  const lastSampleTsRef = useRef<string>("");
  const prevFrameSigRef = useRef<string>("");

  const stopCamera = useCallback(() => {
    setRecording(false);
    setCameraActive(false);
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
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
  }, []);

  useEffect(() => {
    return () => {
      stopCamera();
    };
  }, [stopCamera]);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const summary = await apiRequest<DatasetSummaryResponse>("/sessions/attention-dataset/summary");
      setServerSummary(summary);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load dataset summary");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadSummary();
  }, [checkingAuth, loadSummary]);

  const startCamera = async () => {
    if (!consentGiven) {
      setError("Please confirm participant consent before activating the camera.");
      return;
    }
    setError(null);
    setSuccess(null);
    setSkippedNotice(null);
    try {
      stopCamera();
      temporalTrackerRef.current.reset();
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error("Browser camera API unavailable.");
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      landmarkerRef.current = await createLocalFaceLandmarker();
      setCameraActive(true);
    } catch (err: unknown) {
      stopCamera();
      setError(err instanceof Error ? err.message : "Camera permission denied or unavailable");
    }
  };

  const toggleRecording = () => {
    if (!consentGiven) {
      setError("Participant consent is required before recording samples.");
      return;
    }
    if (!cameraActive) {
      setError("Enable the camera preview before starting sample recording.");
      return;
    }
    setError(null);
    setSkippedNotice(null);
    if (!recording) {
      const sess = `rec_${new Date().toISOString().replace(/[:.]/g, "-")}_${Math.random().toString(36).slice(2, 6)}`;
      setCurrentSessionId(sess);
      lookAwayAccRef.current = 0;
      eyeClosedAccRef.current = 0;
      prevFrameSigRef.current = "";
      temporalTrackerRef.current.reset();
      setRecording(true);
      setSuccess(
        `Independent session ${sess} started (${lightingCondition} lighting, ${cameraPosition} camera).`
      );
    } else {
      setRecording(false);
      setSuccess("Recording paused. Save session samples to server or export CSV.");
    }
  };

  // Feature extraction + validated collection loop
  useEffect(() => {
    if (!cameraActive) return;
    const timer = setInterval(() => {
      const video = videoRef.current;
      const lm = landmarkerRef.current;
      if (!video || !lm || video.readyState < 2) return;

      const prevAway = lookAwayAccRef.current;
      const prevClosed = eyeClosedAccRef.current;
      const analysis = analyzeMediaPipeLandmarks(
        lm,
        video,
        performance.now(),
        prevAway,
        prevClosed,
        canvasRef.current,
        temporalTrackerRef.current
      );

      if (analysis.eyeStatus === "closed") {
        eyeClosedAccRef.current = Math.round((prevClosed + 0.25) * 100) / 100;
      } else {
        eyeClosedAccRef.current = 0;
      }
      if (
        analysis.estimatedStatus === "looking_left" ||
        analysis.estimatedStatus === "looking_right" ||
        analysis.estimatedStatus === "looking_down" ||
        analysis.estimatedStatus === "looking_up" ||
        analysis.estimatedStatus === "no_face"
      ) {
        lookAwayAccRef.current = Math.round((prevAway + 0.25) * 100) / 100;
      } else {
        lookAwayAccRef.current = 0;
      }

      setLiveAnalysis(analysis);

      if (!recording || !currentSessionId) return;

      // Reject ambiguous or misaligned frames
      if (analysis.metrics.face_count > 1) {
        setSkippedNotice("Skipped frame: multiple faces detected.");
        return;
      }
      if (selectedLabel === "no_face" && analysis.metrics.face_count !== 0) {
        setSkippedNotice("Skipped frame: face visible while collecting 'No Face'.");
        return;
      }
      if (selectedLabel !== "no_face" && analysis.metrics.face_count !== 1) {
        setSkippedNotice(`Skipped frame: 0 faces detected while collecting '${selectedLabel}'.`);
        return;
      }

      const isoTs = new Date().toISOString();
      if (isoTs === lastSampleTsRef.current) return;

      if (selectedLabel !== "no_face") {
        const sig = `${selectedLabel}:${analysis.metrics.ear.toFixed(4)}:${analysis.metrics.yaw_deg.toFixed(2)}:${analysis.metrics.pitch_deg.toFixed(2)}:${(analysis.metrics.gaze_x ?? 0).toFixed(4)}:${(analysis.metrics.gaze_y ?? 0).toFixed(4)}`;
        if (sig === prevFrameSigRef.current) {
          setSkippedNotice("Skipped duplicate/frozen frame.");
          return;
        }
        prevFrameSigRef.current = sig;
      }

      lastSampleTsRef.current = isoTs;
      setSkippedNotice(null);

      const sample: DatasetSamplePayload = {
        sample_id: newUuidLike(),
        session_id: currentSessionId,
        timestamp: isoTs,
        lighting_condition: lightingCondition,
        camera_position: cameraPosition,
        ear_left: analysis.metrics.ear_left ?? analysis.metrics.ear,
        ear_right: analysis.metrics.ear_right ?? analysis.metrics.ear,
        ear_average: analysis.metrics.ear,
        yaw: analysis.metrics.yaw_deg,
        pitch: analysis.metrics.pitch_deg,
        roll: analysis.metrics.roll_deg,
        gaze_x: analysis.metrics.gaze_x ?? 0,
        gaze_y: analysis.metrics.gaze_y ?? 0,
        face_confidence: analysis.metrics.face_confidence ?? 0.92,
        face_width: analysis.metrics.face_width ?? 0,
        face_height: analysis.metrics.face_height ?? 0,
        eye_closure_duration: eyeClosedAccRef.current,
        looking_away_duration: lookAwayAccRef.current,
        ear_rolling_mean: analysis.metrics.ear_rolling_mean ?? analysis.metrics.ear,
        ear_variation: analysis.metrics.ear_variation ?? 0,
        head_movement_variation: analysis.metrics.head_movement_variation ?? 0,
        gaze_stability: analysis.metrics.gaze_stability ?? 1,
        yaw_delta: analysis.metrics.yaw_delta ?? 0,
        pitch_delta: analysis.metrics.pitch_delta ?? 0,
        gaze_delta: analysis.metrics.gaze_delta ?? 0,
        label: selectedLabel,
      };

      setSessionSamples((prev) => [...prev, sample]);
    }, 250);

    return () => clearInterval(timer);
  }, [cameraActive, cameraPosition, currentSessionId, lightingCondition, recording, selectedLabel]);

  const sessionCountsByClass = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const def of ATTENTION_CLASS_DEFINITIONS) counts[def.key] = 0;
    for (const s of sessionSamples) {
      counts[s.label] = (counts[s.label] || 0) + 1;
    }
    return counts;
  }, [sessionSamples]);

  const handleSaveToServer = async () => {
    if (!consentGiven) {
      setError("Participant consent is required before saving samples.");
      return;
    }
    if (sessionSamples.length === 0) {
      setError("No recorded samples in buffer to save.");
      return;
    }
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<DatasetSummaryResponse>("/sessions/attention-dataset/samples", {
        method: "POST",
        body: {
          consent_given: consentGiven,
          participant_code: participantCode.trim() || undefined,
          samples: sessionSamples,
        },
      });
      setServerSummary(updated);
      setSessionSamples([]);
      setSuccess(
        `Saved ${updated.saved_now} validated v2 samples under anonymized participant ${updated.participant_id} (skipped ${updated.skipped_duplicates} duplicates, ${updated.skipped_invalid} invalid).`
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save samples to backend dataset");
    } finally {
      setSaving(false);
    }
  };

  const handleExportCsv = () => {
    if (sessionSamples.length === 0) {
      setError("No samples in current buffer to export.");
      return;
    }
    const pid = serverSummary?.participant_id || "p_anonymized";
    const headers = [
      "sample_id",
      "participant_id",
      "session_id",
      "timestamp",
      "lighting_condition",
      "camera_position",
      "ear_left",
      "ear_right",
      "ear_average",
      "yaw",
      "pitch",
      "roll",
      "gaze_x",
      "gaze_y",
      "face_confidence",
      "face_width",
      "face_height",
      "eye_closure_duration",
      "looking_away_duration",
      "ear_rolling_mean",
      "ear_variation",
      "head_movement_variation",
      "gaze_stability",
      "yaw_delta",
      "pitch_delta",
      "gaze_delta",
      "label",
    ];
    const rows = sessionSamples.map((s) =>
      [
        s.sample_id,
        pid,
        s.session_id,
        s.timestamp,
        s.lighting_condition,
        s.camera_position,
        s.ear_left,
        s.ear_right,
        s.ear_average,
        s.yaw,
        s.pitch,
        s.roll,
        s.gaze_x,
        s.gaze_y,
        s.face_confidence,
        s.face_width,
        s.face_height,
        s.eye_closure_duration,
        s.looking_away_duration,
        s.ear_rolling_mean,
        s.ear_variation,
        s.head_movement_variation,
        s.gaze_stability,
        s.yaw_delta,
        s.pitch_delta,
        s.gaze_delta,
        s.label,
      ].join(",")
    );
    const csvContent = [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `eyelock_v2_dataset_${currentSessionId || "samples"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (checkingAuth || loading) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading Multi-Participant Dataset Collector..." />
      </div>
    );
  }

  const activeGuide =
    ATTENTION_CLASS_DEFINITIONS.find((d) => d.key === selectedLabel) || ATTENTION_CLASS_DEFINITIONS[0];

  return (
    <AppShell
      role="student"
      title="Multi-Participant Dataset Collector (v2.0 Schema)"
      subtitle="Collect anonymized, consent-verified temporal MediaPipe features across students, lighting, and camera positions."
    >
      <StatusBanner error={error} success={success} onRetry={loadSummary} />

      {/* Consent + Participant + Environment Setup */}
      <section className="sg-card mb-6 space-y-4 border-cyanbrand-500/30">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 text-xs text-slate-300">
            <p className="flex items-center gap-1.5 font-semibold text-cyanbrand-400">
              <ShieldCheck className="h-4 w-4" />
              Consent, Anonymization &amp; Condition Metadata
            </p>
            <p>
              Raw video frames stay local and are never recorded. Participant aliases are SHA-256 hashed on the backend into opaque IDs so personal names are never stored in CSV datasets.
            </p>
          </div>
          <Link href="/student/monitor" className="sg-btn-ghost shrink-0 text-xs">
            Back to Live Monitor
          </Link>
        </div>

        <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-slate-800 bg-navy-950/70 p-3 text-xs text-slate-200">
          <input
            type="checkbox"
            checked={consentGiven}
            onChange={(e) => setConsentGiven(e.target.checked)}
            className="h-4 w-4 accent-cyanbrand-400"
          />
          <span>
            I confirm explicit participant consent to extract and save anonymized facial/eye numerical features for attention model training.
          </span>
        </label>

        <div className="grid gap-3 sm:grid-cols-3 text-xs">
          <div>
            <label className="mb-1 block text-slate-400">Participant Slot (hashed cleanly, no names)</label>
            <input
              className="sg-input"
              value={participantCode}
              onChange={(e) => setParticipantCode(e.target.value)}
              placeholder="e.g. participant-02 (blank = your account)"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">Lighting Condition</label>
            <select
              aria-label="Lighting condition"
              className="sg-input"
              value={lightingCondition}
              onChange={(e) => setLightingCondition(e.target.value as "bright" | "normal" | "dim")}
            >
              <option value="bright">Bright / Window Light</option>
              <option value="normal">Normal Indoor</option>
              <option value="dim">Dim / Low Ambient</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400">Camera Position</label>
            <select
              aria-label="Camera position"
              className="sg-input"
              value={cameraPosition}
              onChange={(e) =>
                setCameraPosition(
                  e.target.value as "center" | "low_angle" | "high_angle" | "side_offset"
                )
              }
            >
              <option value="center">Centered Laptop / Screen</option>
              <option value="low_angle">Low Desk Angle</option>
              <option value="high_angle">High Monitor Mount</option>
              <option value="side_offset">Side Offset Webcam</option>
            </select>
          </div>
        </div>
      </section>

      {serverSummary?.imbalance_warning && (
        <div className="mb-6 flex items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
          <span>
            <strong>Dataset Quality Check:</strong> {serverSummary.imbalance_warning} Collect more samples for underrepresented classes before training.
          </span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Camera + Class Picker */}
        <section className="sg-card space-y-4 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  recording ? "animate-pulse bg-rose-400" : cameraActive ? "bg-emerald-400" : "bg-slate-600"
                }`}
              />
              <span className="text-xs font-bold uppercase tracking-wider text-slate-200">
                {recording
                  ? `Recording: ${activeGuide.label} (${currentSessionId})`
                  : cameraActive
                    ? "Camera Ready — Select Class & Start Recording"
                    : "Camera Stopped"}
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              {!cameraActive ? (
                <button type="button" onClick={startCamera} className="sg-btn-primary text-xs">
                  <Camera className="h-4 w-4" />
                  Enable Camera
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={toggleRecording}
                    className={recording ? "sg-btn-danger text-xs" : "sg-btn-primary text-xs"}
                  >
                    {recording ? <Square className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                    {recording ? "Pause Recording" : "Start Recording Session"}
                  </button>
                  <button type="button" onClick={stopCamera} className="sg-btn-ghost text-xs">
                    Stop Camera
                  </button>
                </>
              )}
            </div>
          </div>

          <div className="relative aspect-video w-full overflow-hidden rounded-2xl border border-slate-800 bg-navy-950">
            <video ref={videoRef} muted playsInline className="h-full w-full object-cover" />
            <canvas
              ref={canvasRef}
              className="pointer-events-none absolute inset-0 h-full w-full object-cover"
            />
            {!cameraActive && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-navy-950/90 p-6 text-center">
                <Camera className="h-10 w-10 text-cyanbrand-400" />
                <p className="text-sm text-slate-300">
                  Confirm consent above and click <strong className="text-white">Enable Camera</strong> to capture v2.0 temporal attention features.
                </p>
              </div>
            )}
          </div>

          {skippedNotice && (
            <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
              {skippedNotice}
            </p>
          )}

          {/* 7-Class Selector */}
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Target Attention Class
            </p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {ATTENTION_CLASS_DEFINITIONS.map((cls) => {
                const selected = selectedLabel === cls.key;
                return (
                  <button
                    key={cls.key}
                    type="button"
                    onClick={() => setSelectedLabel(cls.key)}
                    className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                      selected
                        ? "border-cyanbrand-400 bg-cyanbrand-500/15 font-bold text-white"
                        : "border-slate-800 bg-navy-950/60 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    <div>{cls.label}</div>
                    <div className="mt-0.5 text-[11px] text-cyanbrand-400">
                      Buf: {sessionCountsByClass[cls.key] || 0} | Saved: {serverSummary?.class_counts?.[cls.key] ?? 0}
                    </div>
                  </button>
                );
              })}
            </div>
            <p className="mt-2 rounded-xl border border-slate-800 bg-navy-950/60 px-3 py-2 text-xs text-slate-300">
              <strong className="text-cyanbrand-400">Guidance ({activeGuide.label}):</strong> {activeGuide.instruction}
            </p>
          </div>
        </section>

        {/* Actions, Live 20 Features, and Class/Participant/Condition Distribution */}
        <section className="space-y-4">
          <div className="sg-card">
            <h2 className="mb-2 flex items-center gap-2 text-sm font-bold text-white">
              <Database className="h-4 w-4 text-cyanbrand-400" />
              Dataset Quality &amp; Actions
            </h2>
            <p className="text-xs text-slate-400">
              Session Buffer: <strong className="text-white">{sessionSamples.length}</strong> samples
              <br />
              Saved Dataset: <strong className="text-cyanbrand-400">{serverSummary?.total_samples ?? 0}</strong> samples •{" "}
              <strong className="text-white">{serverSummary?.participants_count ?? 0}</strong> participants •{" "}
              <strong className="text-white">{serverSummary?.sessions_count ?? 0}</strong> sessions
              {serverSummary?.imbalance_ratio ? ` • Imbalance ${serverSummary.imbalance_ratio}:1` : ""}
            </p>

            <div className="mt-3 space-y-2">
              <button
                type="button"
                onClick={handleSaveToServer}
                disabled={saving || sessionSamples.length === 0 || !consentGiven}
                className="sg-btn-primary w-full text-xs"
              >
                <UploadCloud className="h-4 w-4" />
                {saving ? "Saving Validated v2 Samples..." : `Save ${sessionSamples.length} Samples to Server`}
              </button>
              <button
                type="button"
                onClick={handleExportCsv}
                disabled={sessionSamples.length === 0}
                className="sg-btn-ghost w-full text-xs"
              >
                <Download className="h-4 w-4" />
                Export Session v2 CSV
              </button>
              <button
                type="button"
                onClick={() => {
                  setSessionSamples([]);
                  setSuccess("Cleared local unsaved buffer.");
                }}
                disabled={sessionSamples.length === 0}
                className="sg-btn-ghost w-full text-xs text-slate-400"
              >
                <RotateCcw className="h-4 w-4" />
                Clear Session Buffer
              </button>
            </div>
          </div>

          <div className="sg-card space-y-2 text-xs">
            <h3 className="font-bold text-white">Live 20-Feature Extraction Preview</h3>
            {liveAnalysis ? (
              <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                <div>EAR Avg / Roll: <strong className="text-cyanbrand-400">{liveAnalysis.metrics.ear.toFixed(3)} / {(liveAnalysis.metrics.ear_rolling_mean ?? liveAnalysis.metrics.ear).toFixed(3)}</strong></div>
                <div>EAR Var: <strong className="text-white">{(liveAnalysis.metrics.ear_variation ?? 0).toFixed(3)}</strong></div>
                <div>Yaw / Pitch: <strong className="text-white">{liveAnalysis.metrics.yaw_deg}° / {liveAnalysis.metrics.pitch_deg}°</strong></div>
                <div>Head Var: <strong className="text-white">{(liveAnalysis.metrics.head_movement_variation ?? 0).toFixed(2)}</strong></div>
                <div>Gaze X / Y: <strong className="text-cyanbrand-400">{(liveAnalysis.metrics.gaze_x ?? 0).toFixed(2)} / {(liveAnalysis.metrics.gaze_y ?? 0).toFixed(2)}</strong></div>
                <div>Gaze Stability: <strong className="text-emerald-300">{(liveAnalysis.metrics.gaze_stability ?? 1).toFixed(2)}</strong></div>
              </div>
            ) : (
              <p className="text-slate-400">Enable camera to inspect real-time v2.0 temporal features.</p>
            )}
          </div>

          <div className="sg-card space-y-2 text-xs">
            <h3 className="font-bold text-white">
              Class Progress (Collection Target: {TARGET_SAMPLES_PER_CLASS}/class)
            </h3>
            <div className="space-y-1.5">
              {ATTENTION_CLASS_DEFINITIONS.map((cls) => {
                const count = (serverSummary?.class_counts?.[cls.key] ?? 0) + (sessionCountsByClass[cls.key] || 0);
                const pct = Math.min(100, Math.round((count / TARGET_SAMPLES_PER_CLASS) * 100));
                return (
                  <div key={cls.key}>
                    <div className="flex justify-between text-[11px]">
                      <span className="text-slate-300">{cls.label}</span>
                      <span className="font-semibold text-cyanbrand-400">{count} / {TARGET_SAMPLES_PER_CLASS}</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div className="h-full bg-cyanbrand-500 transition-all" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
            <ul className="mt-2 space-y-1 border-t border-slate-800 pt-2 text-[11px] text-slate-400">
              <li className="flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Record across multiple participants &amp; sessions</li>
              <li className="flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Cover Bright, Normal, and Dim lighting</li>
              <li className="flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Vary camera angles &amp; natural sitting distances</li>
            </ul>
          </div>
        </section>
      </div>

      {/* Participant, Session, Lighting & Camera Condition Coverage */}
      <section className="sg-card mt-6 grid gap-4 md:grid-cols-3 text-xs">
        <div>
          <h3 className="mb-2 flex items-center gap-1.5 font-bold text-white">
            <Users className="h-4 w-4 text-cyanbrand-400" />
            Anonymized Participants ({serverSummary?.participants_count ?? 0})
          </h3>
          {Object.keys(serverSummary?.participant_counts || {}).length === 0 ? (
            <p className="text-slate-400">No participant samples saved yet.</p>
          ) : (
            <ul className="max-h-36 space-y-1 overflow-y-auto text-[11px]">
              {Object.entries(serverSummary?.participant_counts || {}).map(([pid, cnt]) => (
                <li key={pid} className="flex justify-between rounded bg-navy-950/70 px-2 py-1">
                  <span className="font-mono text-slate-300">{pid}</span>
                  <span className="font-semibold text-cyanbrand-400">{cnt}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <h3 className="mb-2 font-bold text-white">
            Recording Sessions ({serverSummary?.sessions_count ?? 0})
          </h3>
          {Object.keys(serverSummary?.session_counts || {}).length === 0 ? (
            <p className="text-slate-400">No independent recording sessions yet.</p>
          ) : (
            <ul className="max-h-36 space-y-1 overflow-y-auto text-[11px]">
              {Object.entries(serverSummary?.session_counts || {}).map(([sid, cnt]) => (
                <li key={sid} className="flex justify-between rounded bg-navy-950/70 px-2 py-1">
                  <span className="truncate pr-2 font-mono text-slate-300">{sid}</span>
                  <span className="shrink-0 font-semibold text-cyanbrand-400">{cnt}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <h3 className="mb-2 font-bold text-white">Lighting &amp; Camera Coverage</h3>
          <div className="space-y-2 text-[11px]">
            <div>
              <p className="text-slate-400">Lighting:</p>
              <p className="text-slate-200">
                {Object.entries(serverSummary?.lighting_counts || {})
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(" • ") || "None yet"}
              </p>
            </div>
            <div>
              <p className="text-slate-400">Camera Angles:</p>
              <p className="text-slate-200">
                {Object.entries(serverSummary?.camera_position_counts || {})
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(" • ") || "None yet"}
              </p>
            </div>
          </div>
        </div>
      </section>
    </AppShell>
  );
}
