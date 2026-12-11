import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Camera, CameraView } from "expo-camera";
import { apiRequest } from "@/api/client";
import { Card, ErrorBanner, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import { AttentionModelStatus, StudentCalibrationStatus } from "@/types/api";
import {
  analyzeImageUriNative,
  getNativeVisionStatus,
  NativeVisionResult,
} from "../../../modules/eyelock-kiosk/src";

type Props = NativeStackScreenProps<StudentStackParamList, "GazeCalibration">;

type TargetKey = "center" | "left" | "right" | "up" | "down";

interface CalibrationStep {
  key: TargetKey;
  title: string;
  instruction: string;
  badge: string;
}

const STEPS: CalibrationStep[] = [
  {
    key: "center",
    title: "1. Screen Centre",
    instruction: "Look directly at the center dot with your normal study posture.",
    badge: "● Center",
  },
  {
    key: "left",
    title: "2. Left Side",
    instruction: "Look toward the LEFT edge of the screen naturally.",
    badge: "← Left",
  },
  {
    key: "right",
    title: "3. Right Side",
    instruction: "Look toward the RIGHT edge of the screen naturally.",
    badge: "→ Right",
  },
  {
    key: "up",
    title: "4. Upper Side",
    instruction: "Look slightly UP toward the top edge of the screen.",
    badge: "↑ Up",
  },
  {
    key: "down",
    title: "5. Lower Side",
    instruction: "Look slightly DOWN toward the bottom of the screen.",
    badge: "↓ Down",
  },
];

interface CollectedObs {
  target: TargetKey;
  gaze_x: number;
  gaze_y: number;
  yaw_deg: number;
  pitch_deg: number;
  ear: number;
  face_confidence: number;
  roll_deg: number;
  ear_left: number;
  ear_right: number;
  face_width: number;
  face_height: number;
}

const FRAMES_PER_STEP = 3;

export function GazeCalibrationScreen({ navigation }: Props) {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [cameraGranted, setCameraGranted] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [visionStatus, setVisionStatus] = useState("Checking MediaPipe...");
  const [stepIdx, setStepIdx] = useState(0);
  const [lightingNote, setLightingNote] = useState<"bright" | "normal" | "dim">("normal");
  const [capturing, setCapturing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [livePreview, setLivePreview] = useState<NativeVisionResult | null>(null);
  const [collected, setCollected] = useState<CollectedObs[]>([]);
  const [savedCal, setSavedCal] = useState<StudentCalibrationStatus | null>(null);
  const [modelStatus, setModelStatus] = useState<AttentionModelStatus | null>(null);
  const [consentDatasetSave, setConsentDatasetSave] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cameraRef = useRef<CameraView | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    (async () => {
      try {
        const perm = await Camera.getCameraPermissionsAsync();
        const res =
          perm.status === "granted" ? perm : await Camera.requestCameraPermissionsAsync();
        if (mountedRef.current) {
          setCameraGranted(res.status === "granted");
        }
      } catch {
        if (mountedRef.current) setCameraGranted(false);
      }

      try {
        const vst = await getNativeVisionStatus();
        if (mountedRef.current) {
          setVisionStatus(
            vst.available ? `Active (${vst.backend})` : `Unavailable: ${vst.error || "missing"}`
          );
        }
      } catch {
        if (mountedRef.current) setVisionStatus("Native vision unavailable");
      }

      const [calRes, modRes] = await Promise.allSettled([
        apiRequest<StudentCalibrationStatus>("/student/calibration"),
        apiRequest<AttentionModelStatus>("/sessions/attention-model/status"),
      ]);
      if (!mountedRef.current) return;
      if (calRes.status === "fulfilled") setSavedCal(calRes.value);
      if (modRes.status === "fulfilled") setModelStatus(modRes.value);
    })();
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const currentStep = STEPS[stepIdx];
  const countsByStep: Record<TargetKey, number> = {
    center: 0,
    left: 0,
    right: 0,
    up: 0,
    down: 0,
  };
  for (const item of collected) {
    countsByStep[item.target] += 1;
  }
  const allStepsReady = STEPS.every((s) => countsByStep[s.key] >= FRAMES_PER_STEP);

  const captureCurrentStep = useCallback(async () => {
    if (!cameraRef.current || !cameraReady || capturing) return;
    setError(null);
    setStatusMessage(`Capturing ${FRAMES_PER_STEP} valid frames for ${currentStep.title}...`);
    setCapturing(true);

    try {
      const accepted: CollectedObs[] = [];
      let attempts = 0;
      while (accepted.length < FRAMES_PER_STEP && attempts < 8 && mountedRef.current) {
        attempts += 1;
        const photo = await cameraRef.current.takePictureAsync({
          base64: false,
          quality: 0.45,
          skipProcessing: true,
          shutterSound: false,
        });
        if (!photo?.uri) continue;
        const metrics = await analyzeImageUriNative(photo.uri, true);
        if (!metrics) {
          throw new Error(
            "On-device MediaPipe EyeLockVision module is not available in this build."
          );
        }
        setLivePreview(metrics);

        if (metrics.brightnessNorm < 0.08) {
          setStatusMessage("Lighting is too dim — improve lighting and retry capture.");
          continue;
        }
        if (metrics.faceCount !== 1) {
          setStatusMessage(
            metrics.faceCount === 0
              ? "No face detected — keep your face centered in the frame."
              : "Multiple faces detected — ensure only one student is visible."
          );
          continue;
        }
        if (metrics.faceConfidence < 0.45) {
          setStatusMessage("Low detection confidence — hold steady and look at target.");
          continue;
        }

        accepted.push({
          target: currentStep.key,
          gaze_x: metrics.gazeX,
          gaze_y: metrics.gazeY,
          yaw_deg: metrics.yawDeg,
          pitch_deg: metrics.pitchDeg,
          ear: metrics.earAverage,
          face_confidence: metrics.faceConfidence,
          roll_deg: metrics.rollDeg,
          ear_left: metrics.earLeft,
          ear_right: metrics.earRight,
          face_width: metrics.faceWidth,
          face_height: metrics.faceHeight,
        });

        await new Promise((r) => setTimeout(r, 250));
      }

      if (accepted.length < FRAMES_PER_STEP) {
        setError(
          `Only captured ${accepted.length}/${FRAMES_PER_STEP} valid frames for ${currentStep.title}. Ensure good lighting and hold steady.`
        );
        return;
      }

      setCollected((prev) => [
        ...prev.filter((item) => item.target !== currentStep.key),
        ...accepted,
      ]);
      setStatusMessage(`Captured ${FRAMES_PER_STEP}/${FRAMES_PER_STEP} valid frames for ${currentStep.title}.`);
      if (stepIdx < STEPS.length - 1) {
        setStepIdx((idx) => idx + 1);
      }
    } catch (err: any) {
      setError(err?.message || "Calibration capture failed");
    } finally {
      if (mountedRef.current) setCapturing(false);
    }
  }, [cameraReady, capturing, currentStep, stepIdx]);

  const handleSaveCalibration = async () => {
    if (!allStepsReady) {
      setError("Complete all 5 calibration positions before saving.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const saved = await apiRequest<StudentCalibrationStatus>("/student/calibration", {
        method: "POST",
        body: {
          observations: collected.map((o) => ({
            target: o.target,
            gaze_x: o.gaze_x,
            gaze_y: o.gaze_y,
            yaw_deg: o.yaw_deg,
            pitch_deg: o.pitch_deg,
            ear: o.ear,
            face_confidence: o.face_confidence,
          })),
          lighting_note: lightingNote,
        },
      });
      setSavedCal(saved);

      // Optional explicit-consent labeled observation contribution to real dataset pipeline
      if (consentDatasetSave) {
        const labelMap: Record<TargetKey, string> = {
          center: "focused",
          left: "looking_left",
          right: "looking_right",
          up: "looking_up",
          down: "looking_down",
        };
        const calSessionId = `mob_cal_${Date.now()}`;
        await apiRequest("/sessions/attention-dataset/samples", {
          method: "POST",
          body: {
            consent_given: true,
            samples: collected.map((o, i) => ({
              sample_id: `${calSessionId}_${o.target}_${i}`,
              session_id: calSessionId,
              timestamp: new Date(Date.now() + i * 250).toISOString(),
              lighting_condition: lightingNote,
              camera_position: "center",
              ear_left: o.ear_left,
              ear_right: o.ear_right,
              ear_average: o.ear,
              yaw: o.yaw_deg,
              pitch: o.pitch_deg,
              roll: o.roll_deg,
              gaze_x: o.gaze_x,
              gaze_y: o.gaze_y,
              face_confidence: o.face_confidence,
              face_width: o.face_width,
              face_height: o.face_height,
              eye_closure_duration: 0,
              looking_away_duration: o.target === "center" ? 0 : 2,
              label: labelMap[o.target],
            })),
          },
        }).catch(() => {});
      }

      setStatusMessage(
        `Calibration v${saved.calibration_version} saved! Baseline gaze (${saved.baseline_gaze_x.toFixed(
          2
        )}, ${saved.baseline_gaze_y.toFixed(2)}), Yaw ±${saved.yaw_threshold_deg}°.`
      );
    } catch (err: any) {
      setError(err?.message || "Could not save calibration");
    } finally {
      setSaving(false);
    }
  };

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.heading}>Individual Eye-Gaze Calibration</Text>
        <Text style={styles.sub}>Vision Engine: {visionStatus}</Text>

        <ErrorBanner message={error} />

        {statusMessage && (
          <View style={styles.statusBanner}>
            <Text style={styles.statusBannerText}>{statusMessage}</Text>
          </View>
        )}

        {/* Step Indicator */}
        <View style={styles.stepRow}>
          {STEPS.map((st, idx) => {
            const done = countsByStep[st.key] >= FRAMES_PER_STEP;
            const active = idx === stepIdx;
            return (
              <TouchableOpacity
                key={st.key}
                style={[
                  styles.stepPill,
                  done && styles.stepPillDone,
                  active && styles.stepPillActive,
                ]}
                onPress={() => setStepIdx(idx)}
              >
                <Text
                  style={[
                    styles.stepPillText,
                    (done || active) && styles.stepPillTextActive,
                  ]}
                >
                  {st.badge} ({countsByStep[st.key]}/{FRAMES_PER_STEP})
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>

        {/* Camera Preview with directional guide */}
        <View style={styles.cameraBox}>
          {cameraGranted ? (
            <>
              <CameraView
                ref={cameraRef}
                style={styles.camera}
                facing="front"
                pictureSize="640x480"
                animateShutter={false}
                onCameraReady={() => setCameraReady(true)}
              />
              {!cameraReady && (
                <View style={styles.camOverlay}>
                  <ActivityIndicator size="large" color="#38BDF8" />
                  <Text style={styles.camOverlayText}>Initializing camera...</Text>
                </View>
              )}
              <View style={styles.targetOverlay} pointerEvents="none">
                <Text style={styles.targetTitle}>{currentStep.title}</Text>
                <Text style={styles.targetHint}>{currentStep.instruction}</Text>
              </View>
            </>
          ) : (
            <View style={styles.camOverlay}>
              <Text style={styles.camOverlayText}>
                Camera permission is required for eye-gaze calibration.
              </Text>
            </View>
          )}
        </View>

        {livePreview && (
          <Card style={styles.cardBlock}>
            <Text style={styles.metaLine}>
              Last Frame: Faces {livePreview.faceCount} • Conf{" "}
              {Math.round(livePreview.faceConfidence * 100)}% • Gaze ({livePreview.gazeX.toFixed(2)},{" "}
              {livePreview.gazeY.toFixed(2)}) • Yaw {livePreview.yawDeg}° • Pitch{" "}
              {livePreview.pitchDeg}° • EAR {livePreview.earAverage.toFixed(2)}
            </Text>
          </Card>
        )}

        <Card style={styles.cardBlock}>
          <Text style={styles.label}>Room Lighting Condition</Text>
          <View style={styles.chipRow}>
            {(["bright", "normal", "dim"] as const).map((mode) => (
              <TouchableOpacity
                key={mode}
                style={[styles.chip, lightingNote === mode && styles.chipActive]}
                onPress={() => setLightingNote(mode)}
              >
                <Text
                  style={[
                    styles.chipText,
                    lightingNote === mode && styles.chipTextActive,
                  ]}
                >
                  {mode.toUpperCase()}
                </Text>
              </TouchableOpacity>
            ))}
          </View>

          <View style={styles.switchRow}>
            <Text style={styles.switchLabel}>
              Consent to contribute anonymized numeric landmark features (no raw images) to improve future model training
            </Text>
            <Switch value={consentDatasetSave} onValueChange={setConsentDatasetSave} />
          </View>

          <View style={styles.btnGap}>
            <PrimaryButton
              title={
                capturing
                  ? "Capturing Valid Frames..."
                  : `Capture ${currentStep.title} (${countsByStep[currentStep.key]}/${FRAMES_PER_STEP})`
              }
              onPress={captureCurrentStep}
              loading={capturing}
              disabled={!cameraReady}
            />
            <PrimaryButton
              title={savedCal?.calibrated ? "Save Recalibration" : "Save Calibration"}
              variant="secondary"
              onPress={handleSaveCalibration}
              loading={saving}
              disabled={!allStepsReady}
            />
            {savedCal?.calibrated && (
              <PrimaryButton
                title="Done"
                variant="outline"
                onPress={() => navigation.goBack()}
              />
            )}
          </View>
        </Card>

        <Card style={styles.cardBlock}>
          <Text style={styles.label}>Saved Calibration & Model Status</Text>
          {savedCal?.calibrated ? (
            <Text style={styles.metaLine}>
              Active Calibration: v{savedCal.calibration_version} • Center Gaze (
              {savedCal.baseline_gaze_x.toFixed(2)}, {savedCal.baseline_gaze_y.toFixed(2)}) • Yaw ±
              {savedCal.yaw_threshold_deg}° • EAR Cutoff {savedCal.ear_closed_threshold.toFixed(2)}
            </Text>
          ) : (
            <Text style={styles.metaLine}>Not calibrated yet. Using default baseline.</Text>
          )}
          <Text style={[styles.metaLine, { marginTop: 6 }]}>
            Classifier: {modelStatus?.model_status || "Rule-Based Baseline"} (
            {modelStatus?.model_available
              ? `Model ${modelStatus.model_version}`
              : "Not yet trained — using calibrated landmark baseline"}
            )
          </Text>
        </Card>
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, gap: spacing.sm, paddingBottom: spacing.xl },
    heading: { fontSize: 22, fontWeight: "800", color: colors.text },
    sub: { fontSize: 12, color: colors.textMuted },
    statusBanner: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      borderRadius: 10,
      padding: 10,
    },
    statusBannerText: { fontSize: 13, fontWeight: "700", color: colors.successText },
    stepRow: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
    stepPill: {
      paddingHorizontal: 9,
      paddingVertical: 6,
      borderRadius: 12,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.surface,
    },
    stepPillDone: { backgroundColor: colors.successBg, borderColor: colors.successBorder },
    stepPillActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    stepPillText: { fontSize: 11, fontWeight: "700", color: colors.text },
    stepPillTextActive: { color: "#FFFFFF" },
    cameraBox: {
      height: 300,
      borderRadius: 16,
      overflow: "hidden",
      backgroundColor: "#0F172A",
    },
    camera: { flex: 1 },
    camOverlay: {
      ...StyleSheet.absoluteFillObject,
      backgroundColor: "rgba(15, 23, 42, 0.72)",
      alignItems: "center",
      justifyContent: "center",
      padding: 16,
      gap: 8,
    },
    camOverlayText: { color: "#F8FAFC", fontSize: 13, fontWeight: "600", textAlign: "center" },
    targetOverlay: {
      position: "absolute",
      bottom: 10,
      left: 10,
      right: 10,
      backgroundColor: "rgba(15, 23, 42, 0.84)",
      borderRadius: 12,
      padding: 10,
    },
    targetTitle: { color: "#38BDF8", fontSize: 14, fontWeight: "800" },
    targetHint: { color: "#E2E8F0", fontSize: 12, marginTop: 2 },
    cardBlock: { paddingVertical: 12 },
    label: { fontSize: 13, fontWeight: "700", color: colors.text, marginBottom: 6 },
    metaLine: { fontSize: 12, color: colors.textMuted, lineHeight: 18 },
    chipRow: { flexDirection: "row", gap: 8, marginBottom: spacing.sm },
    chip: {
      paddingHorizontal: 12,
      paddingVertical: 6,
      borderRadius: 14,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
    },
    chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    chipText: { fontSize: 12, fontWeight: "700", color: colors.text },
    chipTextActive: { color: "#FFFFFF" },
    switchRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 8,
      marginBottom: spacing.sm,
    },
    switchLabel: { flex: 1, fontSize: 12, color: colors.textMuted },
    btnGap: { gap: 8 },
  });
