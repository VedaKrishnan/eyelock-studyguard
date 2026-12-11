import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { NativeStackNavigationProp } from "@react-navigation/native-stack";
import * as Clipboard from "expo-clipboard";
import { Ionicons } from "@expo/vector-icons";
import { apiRequest } from "@/api/client";
import { FirebaseNotificationCard } from "@/components/FirebaseNotificationCard";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemeMode, ThemePalette } from "@/theme/tokens";
import {
  AttentionModelStatus,
  ParentEmailVerificationResponse,
  StudentCalibrationStatus,
  StudentProfile,
  Subject,
} from "@/types/api";

const THEME_OPTIONS: Array<{ mode: ThemeMode; label: string; icon: keyof typeof Ionicons.glyphMap }> = [
  { mode: "light", label: "Light", icon: "sunny-outline" },
  { mode: "dark", label: "Dark", icon: "moon-outline" },
  { mode: "system", label: "System", icon: "phone-portrait-outline" },
];

export function ProfileScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<StudentStackParamList>>();
  const { logout } = useAuth();
  const { colors, themeMode, resolvedTheme, setThemeMode } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [calibration, setCalibration] = useState<StudentCalibrationStatus | null>(null);
  const [modelStatus, setModelStatus] = useState<AttentionModelStatus | null>(null);
  const [alertSoundEnabled, setAlertSoundEnabled] = useState(true);
  const [alertVolume, setAlertVolume] = useState(0.85);
  const [savingAudio, setSavingAudio] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [fullName, setFullName] = useState("");
  const [educationLevel, setEducationLevel] = useState("");
  const [curriculum, setCurriculum] = useState("");
  const [course, setCourse] = useState("");
  const [dailyGoal, setDailyGoal] = useState("120");
  const [parentEmail, setParentEmail] = useState("");
  const [editingParentEmail, setEditingParentEmail] = useState(false);
  const [savingParentEmail, setSavingParentEmail] = useState(false);
  const [sendingVerification, setSendingVerification] = useState(false);
  const [verificationCode, setVerificationCode] = useState("");
  const [verifyingCode, setVerifyingCode] = useState(false);
  const [parentEmailStatus, setParentEmailStatus] = useState<string | null>(null);
  const [copySuccess, setCopySuccess] = useState<string | null>(null);

  const [newSubjName, setNewSubjName] = useState("");
  const [newSubjWeak, setNewSubjWeak] = useState(false);
  const lastFetchRef = useRef<number>(0);

  const loadAll = useCallback(async (force = true) => {
    if (!force && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < 30_000) {
      return;
    }
    if (lastFetchRef.current === 0) setLoading(true);
    setError(null);
    try {
      const [prof, subjs, calRes, modRes] = await Promise.all([
        apiRequest<StudentProfile>("/student/profile"),
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<StudentCalibrationStatus>("/student/calibration").catch(() => null),
        apiRequest<AttentionModelStatus>("/sessions/attention-model/status").catch(() => null),
      ]);
      setProfile(prof);
      setSubjects(subjs);
      if (calRes) setCalibration(calRes);
      if (modRes) setModelStatus(modRes);
      setAlertSoundEnabled(prof.alert_sound_enabled ?? true);
      setAlertVolume(prof.alert_volume ?? 0.85);
      setFullName(prof.user.full_name);
      setEducationLevel(prof.education_level);
      setCurriculum(prof.curriculum);
      setCourse(prof.course);
      setDailyGoal(String(prof.daily_study_goal_minutes));
      setParentEmail(prof.parent_email || "");
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load profile");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadAll(false);
    }, [loadAll])
  );

  const saveProfile = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await apiRequest<StudentProfile>("/student/profile", {
        method: "PATCH",
        body: {
          full_name: fullName.trim(),
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
          daily_study_goal_minutes: Math.max(15, parseInt(dailyGoal, 10) || 120),
        },
      });
      setProfile(updated);
    } catch (err: any) {
      setError(err?.message || "Could not update profile");
    } finally {
      setSaving(false);
    }
  };

  const copyStudentCode = async () => {
    if (!profile?.link_code) return;
    setError(null);
    try {
      await Clipboard.setStringAsync(profile.link_code);
      setCopySuccess("Student code copied successfully!");
    } catch (err: any) {
      setError(err?.message || "Could not copy student code to clipboard");
    }
  };

  const saveParentEmail = async () => {
    const trimmed = parentEmail.trim().toLowerCase();
    const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!trimmed || !emailPattern.test(trimmed)) {
      setParentEmailStatus(null);
      setError("Please enter a valid parent email address (automated reports cannot be sent without a valid email).");
      return;
    }
    setSavingParentEmail(true);
    setError(null);
    setParentEmailStatus(null);
    try {
      const updated = await apiRequest<StudentProfile>("/student/profile", {
        method: "PATCH",
        body: { parent_email: trimmed },
      });
      setProfile(updated);
      setParentEmail(updated.parent_email || "");
      setEditingParentEmail(false);
      setParentEmailStatus(
        updated.parent_email_verified
          ? "Parent email saved and verified!"
          : "Parent email saved! Send verification and enter the 6-digit code (or click the inbox link) to enable exam reports."
      );
    } catch (err: any) {
      setError(err?.message || "Could not save parent email");
    } finally {
      setSavingParentEmail(false);
    }
  };

  const sendParentVerification = async () => {
    setSendingVerification(true);
    setError(null);
    setParentEmailStatus(null);
    try {
      const res = await apiRequest<ParentEmailVerificationResponse>(
        "/student/parent-email/send-verification",
        { method: "POST" }
      );
      if (res.sent || res.already_verified) {
        setParentEmailStatus(res.message);
      } else {
        setError(res.failure_reason ? `${res.message} (${res.failure_reason})` : res.message);
      }
      await loadAll();
    } catch (err: any) {
      setError(err?.message || "Failed to send verification email");
    } finally {
      setSendingVerification(false);
    }
  };

  const confirmVerificationCode = async () => {
    if (!verificationCode.trim()) return;
    setVerifyingCode(true);
    setError(null);
    setParentEmailStatus(null);
    try {
      const updated = await apiRequest<StudentProfile>("/student/parent-email/verify", {
        method: "POST",
        body: { code: verificationCode.trim() },
      });
      setProfile(updated);
      setVerificationCode("");
      setParentEmailStatus("Parent email verified! Automatic exam reports are now active.");
    } catch (err: any) {
      setError(err?.message || "Invalid or expired verification code");
    } finally {
      setVerifyingCode(false);
    }
  };

  const addSubject = async () => {
    if (!newSubjName.trim()) return;
    setError(null);
    try {
      await apiRequest("/student/subjects", {
        method: "POST",
        body: {
          name: newSubjName.trim(),
          is_weak: newSubjWeak,
          manual_priority: newSubjWeak ? 5 : 3,
        },
      });
      setNewSubjName("");
      setNewSubjWeak(false);
      await loadAll();
    } catch (err: any) {
      setError(err?.message || "Could not add subject");
    }
  };

  const toggleWeakSubject = async (subj: Subject) => {
    try {
      await apiRequest(`/student/subjects/${subj.id}`, {
        method: "PATCH",
        body: { is_weak: !subj.is_weak },
      });
      await loadAll();
    } catch (err: any) {
      setError(err?.message || "Failed to update subject");
    }
  };

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Text style={styles.heading}>Student Profile</Text>
          <OfflineBanner />
          <ErrorBanner message={error} onRetry={loadAll} />

          <Card>
            <Text style={styles.sectionTitle}>Appearance &amp; Theme</Text>
            <Text style={styles.codeHint}>
              Current: {themeMode === "system" ? `System (${resolvedTheme})` : themeMode}
            </Text>
            <View style={styles.themeRow}>
              {THEME_OPTIONS.map((opt) => {
                const active = themeMode === opt.mode;
                return (
                  <TouchableOpacity
                    key={opt.mode}
                    onPress={() => setThemeMode(opt.mode)}
                    style={[styles.themeChip, active && styles.themeChipActive]}
                    accessibilityRole="button"
                    accessibilityState={{ selected: active }}
                  >
                    <Ionicons
                      name={opt.icon}
                      size={16}
                      color={active ? "#FFFFFF" : colors.text}
                    />
                    <Text style={[styles.themeChipText, active && styles.themeChipTextActive]}>
                      {opt.label}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>
          </Card>

        {loading && !profile ? (
          <LoadingState label="Loading profile..." />
        ) : profile ? (
          <>
            <Card style={styles.codeCard}>
              <Text style={styles.codeLabel}>Student Code (Parent Link Code)</Text>
              <View style={styles.codeRow}>
                <Text style={styles.codeVal}>{profile.link_code}</Text>
                <TouchableOpacity
                  onPress={copyStudentCode}
                  style={styles.copyBtn}
                  accessibilityLabel="Copy student code"
                >
                  <Ionicons name="copy-outline" size={20} color={colors.primary} />
                  <Text style={styles.copyBtnText}>Copy</Text>
                </TouchableOpacity>
              </View>
              {copySuccess && <Text style={styles.successBanner}>{copySuccess}</Text>}
              <Text style={styles.codeHint}>
                Share this code with your parent so they can link their Parent account to view your reports.
              </Text>
              {profile.linked_parents.length > 0 && (
                <Text style={styles.linkedInfo}>
                  Linked Parents: {profile.linked_parents.map((p) => p.full_name).join(", ")}
                </Text>
              )}
            </Card>

            <Card>
              <View style={styles.parentHeader}>
                <Text style={styles.sectionTitle}>Parent Email for Reports</Text>
                {!editingParentEmail && profile.parent_email && (
                  <TouchableOpacity
                    onPress={() => {
                      setParentEmail(profile.parent_email || "");
                      setParentEmailStatus(null);
                      setEditingParentEmail(true);
                    }}
                    style={styles.pill}
                  >
                    <Text style={styles.pillText}>Edit</Text>
                  </TouchableOpacity>
                )}
              </View>

              {!editingParentEmail && profile.parent_email ? (
                <>
                  <View style={styles.parentEmailBox}>
                    <Ionicons name="mail-outline" size={18} color={colors.accent} />
                    <Text style={styles.parentEmailVal} selectable>
                      {profile.parent_email}
                    </Text>
                  </View>

                  <View style={styles.statusPillRow}>
                    <View
                      style={[
                        styles.statusBadge,
                        profile.parent_email_status === "verified"
                          ? styles.badgeVerified
                          : profile.parent_email_status === "delivery_failed"
                          ? styles.badgeFailed
                          : styles.badgePending,
                      ]}
                    >
                      <Text
                        style={[
                          styles.statusBadgeText,
                          profile.parent_email_status === "verified"
                            ? styles.badgeVerifiedText
                            : profile.parent_email_status === "delivery_failed"
                            ? styles.badgeFailedText
                            : styles.badgePendingText,
                        ]}
                      >
                        {profile.parent_email_status === "verified"
                          ? "Verified"
                          : profile.parent_email_status === "delivery_failed"
                          ? "Delivery Failed"
                          : "Pending Verification"}
                      </Text>
                    </View>
                  </View>

                  {!profile.parent_email_verified ? (
                    <View style={styles.verifyBox}>
                      <Text style={styles.verifyHint}>
                        Verify this address via the one-time inbox link or 6-digit code before exam reports are sent.
                      </Text>
                      <PrimaryButton
                        title={
                          profile.parent_email_last_sent_at
                            ? "Resend Verification"
                            : "Send Verification Email"
                        }
                        variant="secondary"
                        loading={sendingVerification}
                        onPress={sendParentVerification}
                      />
                      <View style={{ marginTop: 10 }}>
                        <LabeledInput
                          label="6-Digit Verification Code"
                          value={verificationCode}
                          onChangeText={setVerificationCode}
                          keyboardType="number-pad"
                          placeholder="e.g., 482910"
                        />
                        <PrimaryButton
                          title="Verify Code"
                          loading={verifyingCode}
                          onPress={confirmVerificationCode}
                        />
                      </View>
                    </View>
                  ) : null}

                  <View style={styles.deliveryMetaBox}>
                    <Text style={styles.deliveryMetaText}>
                      Last Email Delivery:{" "}
                      {profile.last_email_status
                        ? profile.last_email_status.toUpperCase()
                        : "None yet"}
                      {profile.last_email_sent_at
                        ? ` • ${new Date(profile.last_email_sent_at).toLocaleString()}`
                        : ""}
                    </Text>
                    {profile.last_email_error ? (
                      <Text style={styles.deliveryErrorText}>
                        Details: {profile.last_email_error}
                      </Text>
                    ) : null}
                  </View>
                </>
              ) : (
                <>
                  {!profile.parent_email && (
                    <Text style={styles.warnBanner}>
                      Enter your parent&apos;s email below so daily, weekly, and monthly PDF reports can be sent automatically.
                    </Text>
                  )}
                  <LabeledInput
                    label="Parent Email Address"
                    value={parentEmail}
                    onChangeText={setParentEmail}
                    keyboardType="email-address"
                    autoCapitalize="none"
                    placeholder="parent@example.com"
                  />
                  <View style={styles.editBtnRow}>
                    <View style={{ flex: 1 }}>
                      <PrimaryButton
                        title="Save Email"
                        onPress={saveParentEmail}
                        loading={savingParentEmail}
                      />
                    </View>
                    {profile.parent_email ? (
                      <View style={{ flex: 1 }}>
                        <PrimaryButton
                          title="Cancel"
                          variant="outline"
                          onPress={() => {
                            setParentEmail(profile.parent_email || "");
                            setEditingParentEmail(false);
                          }}
                        />
                      </View>
                    ) : null}
                  </View>
                </>
              )}
              {parentEmailStatus && <Text style={styles.successBanner}>{parentEmailStatus}</Text>}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Academic Information</Text>
              <LabeledInput label="Full Name" value={fullName} onChangeText={setFullName} />
              <LabeledInput
                label="Education Level"
                value={educationLevel}
                onChangeText={setEducationLevel}
                placeholder="e.g., Grade 12 / Undergraduate"
              />
              <LabeledInput
                label="Curriculum"
                value={curriculum}
                onChangeText={setCurriculum}
                placeholder="e.g., CBSE / IB / B.Tech"
              />
              <LabeledInput
                label="Course"
                value={course}
                onChangeText={setCourse}
                placeholder="e.g., Computer Science"
              />
              <LabeledInput
                label="Daily Study Goal (minutes)"
                value={dailyGoal}
                onChangeText={setDailyGoal}
                keyboardType="number-pad"
              />
              <PrimaryButton title="Save Profile" onPress={saveProfile} loading={saving} />
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Eye-Gaze Calibration & Attention Model</Text>
              <Text style={styles.codeHint}>
                {calibration?.calibrated
                  ? `Calibrated (v${calibration.calibration_version}) • Center (${calibration.baseline_gaze_x.toFixed(
                      2
                    )}, ${calibration.baseline_gaze_y.toFixed(2)}) • Yaw ±${
                      calibration.yaw_threshold_deg
                    }°`
                  : "Calibration Required — calibrate your personal eye-gaze and head-pose baseline before studying."}
              </Text>
              <Text style={[styles.codeHint, { marginTop: 4, marginBottom: spacing.sm }]}>
                Model: {modelStatus?.model_status || "Rule-Based Baseline"}
                {modelStatus?.model_available
                  ? ` (${modelStatus.model_version})`
                  : " (No trained ML model yet — calibrated landmark baseline active)"}
              </Text>
              <PrimaryButton
                title={calibration?.calibrated ? "Recalibrate Eye Gaze" : "Calibrate Eye Gaze"}
                variant="secondary"
                onPress={() => navigation.navigate("GazeCalibration")}
              />
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Distraction Alert Audio</Text>
              <View style={styles.switchRow}>
                <Text style={styles.switchLabel}>Play audible beep alert when distracted</Text>
                <Switch
                  value={alertSoundEnabled}
                  disabled={savingAudio}
                  onValueChange={async (val) => {
                    setAlertSoundEnabled(val);
                    setSavingAudio(true);
                    try {
                      await apiRequest("/student/profile", {
                        method: "PATCH",
                        body: { alert_sound_enabled: val },
                      });
                    } catch (err: any) {
                      setError(err?.message || "Could not update audio setting");
                    } finally {
                      setSavingAudio(false);
                    }
                  }}
                />
              </View>
              <Text style={styles.codeHint}>Alert Volume: {Math.round(alertVolume * 100)}%</Text>
              <View style={[styles.editBtnRow, { marginTop: 8 }]}>
                {[0.5, 0.75, 1.0].map((v) => {
                  const selected = Math.abs(alertVolume - v) < 0.05;
                  return (
                    <TouchableOpacity
                      key={v}
                      disabled={savingAudio}
                      onPress={async () => {
                        setAlertVolume(v);
                        setSavingAudio(true);
                        try {
                          await apiRequest("/student/profile", {
                            method: "PATCH",
                            body: { alert_volume: v },
                          });
                        } catch (err: any) {
                          setError(err?.message || "Could not save alert volume");
                        } finally {
                          setSavingAudio(false);
                        }
                      }}
                      style={[
                        styles.pill,
                        selected && { backgroundColor: colors.primary, borderColor: colors.primary },
                      ]}
                    >
                      <Text style={[styles.pillText, selected && { color: "#FFFFFF" }]}>
                        {Math.round(v * 100)}%
                      </Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Subjects</Text>
              <LabeledInput
                label="Add Subject"
                value={newSubjName}
                onChangeText={setNewSubjName}
                placeholder="e.g., Physics, Linear Algebra"
              />
              <View style={styles.switchRow}>
                <Text style={styles.switchLabel}>Mark as Weak Subject (prioritized in planner)</Text>
                <Switch value={newSubjWeak} onValueChange={setNewSubjWeak} />
              </View>
              <PrimaryButton title="Add Subject" onPress={addSubject} variant="secondary" />

              <View style={{ marginTop: spacing.md }}>
                {subjects.map((subj) => (
                  <View key={subj.id} style={styles.subjectRow}>
                    <View style={{ flex: 1 }}>
                      <Text style={styles.subjectName}>{subj.name}</Text>
                      <Text style={styles.subjectMeta}>
                        {subj.is_weak ? "Weak Subject (High Priority)" : "Standard Priority"}
                      </Text>
                    </View>
                    <TouchableOpacity
                      onPress={() => toggleWeakSubject(subj)}
                      style={[styles.pill, subj.is_weak && styles.pillWeak]}
                    >
                      <Text style={[styles.pillText, subj.is_weak && styles.pillTextWeak]}>
                        {subj.is_weak ? "Weak" : "Mark Weak"}
                      </Text>
                    </TouchableOpacity>
                  </View>
                ))}
              </View>
            </Card>

            <FirebaseNotificationCard role="student" />

            <Card>
              <Text style={styles.sectionTitle}>Privacy &amp; Account Security</Text>
              <View style={{ gap: 10 }}>
                <PrimaryButton
                  title="Privacy & Permissions Dashboard"
                  variant="outline"
                  onPress={() => navigation.navigate("PrivacyDashboard")}
                />
                <PrimaryButton
                  title="Account Security, Biometrics & Password"
                  variant="outline"
                  onPress={() => navigation.navigate("AccountSecurity")}
                />
              </View>
            </Card>

            <PrimaryButton title="Sign Out" variant="danger" onPress={logout} />
          </>
        ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    themeRow: { flexDirection: "row", gap: 8, marginTop: spacing.sm },
    themeChip: {
      flex: 1,
      minHeight: 42,
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "center",
      gap: 6,
      paddingVertical: 8,
      paddingHorizontal: 10,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
    },
    themeChipActive: {
      backgroundColor: colors.primary,
      borderColor: colors.primary,
    },
    themeChipText: { fontSize: 13, fontWeight: "700", color: colors.text },
    themeChipTextActive: { color: "#FFFFFF" },
    codeCard: { backgroundColor: colors.surfaceAlt, borderColor: colors.infoBorder },
    codeLabel: { fontSize: 12, fontWeight: "700", color: colors.primary, textTransform: "uppercase" },
    codeRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, marginVertical: 4 },
    codeVal: { fontSize: 24, fontWeight: "800", color: colors.text, flexShrink: 1 },
    copyBtn: {
      flexDirection: "row",
      alignItems: "center",
      gap: 5,
      paddingHorizontal: 12,
      paddingVertical: 6,
      borderRadius: 10,
      backgroundColor: colors.infoBg,
      borderWidth: 1,
      borderColor: colors.infoBorder,
    },
    copyBtnText: { fontSize: 13, fontWeight: "700", color: colors.infoText },
    parentHeader: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      gap: 8,
      marginBottom: spacing.xs,
    },
    parentEmailBox: {
      flexDirection: "row",
      alignItems: "center",
      gap: 8,
      padding: 10,
      borderRadius: 10,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
    },
    parentEmailVal: { flex: 1, fontSize: 15, fontWeight: "700", color: colors.text },
    editBtnRow: { flexDirection: "row", gap: 10 },
    successBanner: { fontSize: 13, fontWeight: "700", color: colors.successText, marginTop: 6 },
    warnBanner: { fontSize: 13, fontWeight: "600", color: colors.warningText, marginTop: 4 },
    codeHint: { fontSize: 13, color: colors.textMuted, lineHeight: 18 },
    linkedInfo: { fontSize: 13, fontWeight: "600", color: colors.accent, marginTop: 6 },
    sectionTitle: { flexShrink: 1, fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: spacing.sm },
    switchRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      marginBottom: spacing.sm,
    },
    switchLabel: { fontSize: 13, color: colors.text, flex: 1, marginRight: 8 },
    subjectRow: {
      flexDirection: "row",
      alignItems: "center",
      gap: 8,
      paddingVertical: 10,
      borderTopWidth: 1,
      borderTopColor: colors.border,
    },
    subjectName: { fontSize: 15, fontWeight: "700", color: colors.text },
    subjectMeta: { fontSize: 12, color: colors.textMuted },
    pill: {
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 12,
      borderWidth: 1,
      borderColor: colors.border,
    },
    pillWeak: { backgroundColor: colors.warningBg, borderColor: colors.warningBorder },
    pillText: { fontSize: 12, fontWeight: "600", color: colors.textMuted },
    pillTextWeak: { color: colors.warningText },
    statusPillRow: { flexDirection: "row", marginTop: 8 },
    statusBadge: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 12, borderWidth: 1 },
    statusBadgeText: { fontSize: 12, fontWeight: "700" },
    badgeVerified: { backgroundColor: colors.successBg, borderColor: colors.successBorder },
    badgeVerifiedText: { color: colors.successText },
    badgePending: { backgroundColor: colors.warningBg, borderColor: colors.warningBorder },
    badgePendingText: { color: colors.warningText },
    badgeFailed: { backgroundColor: colors.dangerBg, borderColor: colors.dangerBorder },
    badgeFailedText: { color: colors.dangerText },
    verifyBox: {
      marginTop: 10,
      padding: 10,
      borderRadius: 10,
      backgroundColor: colors.warningBg,
      borderWidth: 1,
      borderColor: colors.warningBorder,
    },
    verifyHint: { fontSize: 12, color: colors.warningText, marginBottom: 8, lineHeight: 17 },
    deliveryMetaBox: {
      marginTop: 10,
      padding: 8,
      borderRadius: 8,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
    },
    deliveryMetaText: { fontSize: 12, color: colors.textMuted, fontWeight: "600" },
    deliveryErrorText: { fontSize: 12, color: colors.dangerText, marginTop: 4 },
  });
