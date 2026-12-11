import React, { useCallback, useMemo, useRef, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { Camera } from "expo-camera";
import { Audio } from "expo-av";
import { apiRequest } from "@/api/client";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import { StudySession, StudentCalibrationStatus, StudentProfile, Subject, Topic } from "@/types/api";

function getLocalDateStr(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function StudySetupScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<StudentStackParamList>>();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>("");
  const [selectedTopicId, setSelectedTopicId] = useState<string | null>(null);
  const [chapterName, setChapterName] = useState("");
  const [studyDate, setStudyDate] = useState(getLocalDateStr());
  const [durationMinutes, setDurationMinutes] = useState("25");
  const [alertThresholdSec, setAlertThresholdSec] = useState("6");
  const [cooldownSec, setCooldownSec] = useState("15");
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [startingStatus, setStartingStatus] = useState<string | null>(null);
  const [enforcePinning, setEnforcePinning] = useState(true);
  const [alertSoundEnabled, setAlertSoundEnabled] = useState(true);
  const [alertVolume, setAlertVolume] = useState(0.85);
  const [calibration, setCalibration] = useState<StudentCalibrationStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lastFetchRef = useRef<number>(0);

  const loadData = useCallback(async (force = false) => {
    if (!force && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < 20_000) {
      return;
    }
    if (lastFetchRef.current === 0) setLoading(true);
    setError(null);
    try {
      const [subjsRes, tpsRes, controlsRes, profRes, calRes] = await Promise.allSettled([
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<Topic[]>("/student/topics"),
        apiRequest<{ enforce_screen_pinning: boolean }>("/student/parental-controls", {
          timeoutMs: 4000,
        }),
        apiRequest<StudentProfile>("/student/profile", { timeoutMs: 4000 }),
        apiRequest<StudentCalibrationStatus>("/student/calibration", { timeoutMs: 4000 }),
      ]);
      if (subjsRes.status !== "fulfilled" || tpsRes.status !== "fulfilled") {
        const err =
          subjsRes.status === "rejected"
            ? subjsRes.reason
            : tpsRes.status === "rejected"
            ? tpsRes.reason
            : new Error("Failed to load subjects");
        throw err;
      }
      setSubjects(subjsRes.value);
      setTopics(tpsRes.value);
      if (controlsRes.status === "fulfilled") {
        setEnforcePinning(Boolean(controlsRes.value.enforce_screen_pinning));
      }
      if (profRes.status === "fulfilled") {
        setAlertSoundEnabled(profRes.value.alert_sound_enabled ?? true);
        setAlertVolume(profRes.value.alert_volume ?? 0.85);
      }
      if (calRes.status === "fulfilled") {
        setCalibration(calRes.value);
      }
      setSelectedSubjectId((prev) =>
        prev && subjsRes.value.some((s) => s.id === prev)
          ? prev
          : subjsRes.value[0]?.id || ""
      );
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load subjects");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadData(false);
    }, [loadData])
  );

  // IMPORTANT: Camera and microphone permissions are ONLY requested here when the student taps "Study Now".
  const handleStudyNow = async () => {
    if (!selectedSubjectId) {
      setError("Please add and select a subject first (in Profile).");
      return;
    }
    if (!chapterName.trim()) {
      setError("Please enter the chapter or topic you are studying.");
      return;
    }

    const tappedAt = Date.now();
    setError(null);
    setStarting(true);
    setStartingStatus("Starting study session...");
    try {
      const permT0 = Date.now();
      const existingCam = await Camera.getCameraPermissionsAsync();
      const camPerm =
        existingCam.status === "granted"
          ? existingCam
          : await Camera.requestCameraPermissionsAsync();
      const existingMic = await Audio.getPermissionsAsync();
      const micPerm =
        existingMic.status === "granted"
          ? existingMic
          : await Audio.requestPermissionsAsync();
      const permissionsMs = Date.now() - permT0;

      const cameraGranted = camPerm.status === "granted";
      const micGranted = micPerm.status === "granted";

      const parsedDuration = Math.max(1, Math.min(360, parseInt(durationMinutes, 10) || 25));
      const apiT0 = Date.now();
      const session = await apiRequest<StudySession>("/sessions/start", {
        method: "POST",
        timeoutMs: 8000,
        body: {
          subject_id: selectedSubjectId,
          topic_id: selectedTopicId,
          chapter_name: chapterName.trim(),
          scheduled_date: studyDate.trim(),
          planned_duration_minutes: parsedDuration,
          lock_mode_requested: enforcePinning ? "screen_pinning" : "none",
          lock_mode_actual: "none",
        },
      });
      const sessionApiMs = Date.now() - apiT0;

      if (__DEV__) {
        console.log(
          `[EyeLock Timing] session_start permissions_ms=${permissionsMs} start_api_ms=${sessionApiMs}`
        );
      }

      const parsedThreshold = Math.max(2, Math.min(60, parseInt(alertThresholdSec, 10) || 6));
      const parsedCooldown = Math.max(5, Math.min(120, parseInt(cooldownSec, 10) || 15));

      navigation.replace("ActiveStudySession", {
        session,
        cameraGranted,
        micGranted,
        lockMode: "none",
        lockNote: enforcePinning
          ? "Starting screen pinning asynchronously..."
          : "Screen pinning skipped per parental control settings.",
        enforcePinning,
        alertSoundEnabled,
        alertVolume,
        minDistractionSeconds: parsedThreshold,
        minNoFaceSeconds: parsedThreshold + 4,
        cooldownSeconds: parsedCooldown,
        startupTiming: {
          tappedAt,
          permissionsMs,
          sessionApiMs,
        },
      });
    } catch (err: any) {
      setError(err?.message || "Could not start study session");
    } finally {
      setStarting(false);
      setStartingStatus(null);
    }
  };

  const subjectTopics = topics.filter((t) => t.subject_id === selectedSubjectId);

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        <Text style={styles.heading}>Configure Study Session</Text>
        <ErrorBanner message={error} onRetry={loadData} />

        {loading ? (
          <LoadingState label="Loading subjects..." />
        ) : (
          <Card>
            <Text style={styles.sectionTitle}>1. Select Subject</Text>
            {subjects.length === 0 ? (
              <Text style={styles.muted}>No subjects yet. Add subjects in Profile first.</Text>
            ) : (
              <View style={styles.chipRow}>
                {subjects.map((s) => (
                  <TouchableOpacity
                    key={s.id}
                    onPress={() => {
                      setSelectedSubjectId(s.id);
                      setSelectedTopicId(null);
                    }}
                    style={[styles.chip, selectedSubjectId === s.id && styles.chipActive]}
                  >
                    <Text
                      style={[
                        styles.chipText,
                        selectedSubjectId === s.id && styles.chipTextActive,
                      ]}
                    >
                      {s.name}
                    </Text>
                  </TouchableOpacity>
                ))}
              </View>
            )}

            {subjectTopics.length > 0 && (
              <>
                <Text style={[styles.sectionTitle, { marginTop: spacing.md }]}>
                  Optional Topic
                </Text>
                <View style={styles.chipRow}>
                  {subjectTopics.map((tp) => (
                    <TouchableOpacity
                      key={tp.id}
                      onPress={() => {
                        setSelectedTopicId(tp.id);
                        setChapterName(tp.chapter_name || tp.title);
                      }}
                      style={[styles.chip, selectedTopicId === tp.id && styles.chipActive]}
                    >
                      <Text
                        style={[
                          styles.chipText,
                          selectedTopicId === tp.id && styles.chipTextActive,
                        ]}
                      >
                        {tp.title}
                      </Text>
                    </TouchableOpacity>
                  ))}
                </View>
              </>
            )}

            <View style={{ marginTop: spacing.md }}>
              <LabeledInput
                label="2. Chapter / Focus Area"
                value={chapterName}
                onChangeText={setChapterName}
                placeholder="e.g., Chapter 4 - Thermodynamics"
              />
              <LabeledInput
                label="3. Date (YYYY-MM-DD)"
                value={studyDate}
                onChangeText={setStudyDate}
              />
              <LabeledInput
                label="4. Duration (minutes)"
                value={durationMinutes}
                onChangeText={setDurationMinutes}
                keyboardType="number-pad"
              />
              <LabeledInput
                label="5. Distraction Alert Threshold (seconds)"
                value={alertThresholdSec}
                onChangeText={setAlertThresholdSec}
                keyboardType="number-pad"
                placeholder="6"
              />
              <LabeledInput
                label="6. Warning Cooldown Period (seconds)"
                value={cooldownSec}
                onChangeText={setCooldownSec}
                keyboardType="number-pad"
                placeholder="15"
              />
            </View>

            <Text style={styles.notice}>
              Camera and microphone permissions will be requested only after you tap Study Now, and Android screen pinning will be activated if supported.
            </Text>

            <View
              style={[
                styles.calNotice,
                calibration?.calibrated ? styles.calReady : styles.calNeeded,
              ]}
            >
              <Text style={styles.calText}>
                {calibration?.calibrated
                  ? `Eye-Gaze Calibration: Ready (v${calibration.calibration_version})`
                  : "Calibration Required — calibrate your eye-gaze baseline for highest accuracy."}
              </Text>
              <TouchableOpacity onPress={() => navigation.navigate("GazeCalibration", { returnToSetup: true })}>
                <Text style={styles.calLink}>
                  {calibration?.calibrated ? "Recalibrate" : "Calibrate Now"}
                </Text>
              </TouchableOpacity>
            </View>

            {startingStatus && <Text style={styles.startingStatus}>{startingStatus}</Text>}

            <PrimaryButton
              title="Study Now"
              variant="secondary"
              onPress={handleStudyNow}
              loading={starting}
            />
          </Card>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    sectionTitle: { fontSize: 15, fontWeight: "700", color: colors.text, marginBottom: 8 },
    muted: { fontSize: 13, color: colors.textMuted },
    startingStatus: {
      fontSize: 13,
      fontWeight: "700",
      color: colors.primary,
      textAlign: "center",
      marginBottom: spacing.xs,
    },
    calNotice: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 8,
      padding: 10,
      borderRadius: 10,
      borderWidth: 1,
      marginBottom: spacing.sm,
    },
    calReady: { backgroundColor: colors.successBg, borderColor: colors.successBorder },
    calNeeded: { backgroundColor: colors.warningBg, borderColor: colors.warningBorder },
    calText: { flex: 1, fontSize: 12, fontWeight: "600", color: colors.text },
    calLink: { fontSize: 12, fontWeight: "800", color: colors.primary },
    chipRow: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
    chip: {
      paddingHorizontal: 12,
      paddingVertical: 7,
      borderRadius: 16,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
    },
    chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    chipText: { fontSize: 13, fontWeight: "600", color: colors.text },
    chipTextActive: { color: "#FFFFFF" },
    notice: {
      fontSize: 12,
      color: colors.textMuted,
      marginBottom: spacing.md,
      lineHeight: 18,
    },
  });
