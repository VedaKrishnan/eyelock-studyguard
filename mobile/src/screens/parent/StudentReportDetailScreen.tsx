import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ScrollView, StyleSheet, Switch, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { apiRequest } from "@/api/client";
import { BarMetricChart } from "@/components/PerformanceChart";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { ParentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import {
  EmailDeliveryDetail,
  EmailDeliveryLog,
  ParentalControlSettings,
  ParentStudentReport,
} from "@/types/api";

type Props = NativeStackScreenProps<ParentStackParamList, "StudentReportDetail">;

export function StudentReportDetailScreen({ route }: Props) {
  const { studentId, studentName } = route.params;
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [report, setReport] = useState<ParentStudentReport | null>(null);
  const [period, setPeriod] = useState<"daily" | "weekly">("weekly");
  const [controls, setControls] = useState<ParentalControlSettings | null>(null);
  const [maxDailyInput, setMaxDailyInput] = useState("180");
  const [savingControls, setSavingControls] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sendingType, setSendingType] = useState<string | null>(null);
  const [previewEmail, setPreviewEmail] = useState<EmailDeliveryDetail | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<ParentStudentReport>(
        `/parent/students/${studentId}/report`
      );
      setReport(res);
      if (res.parental_controls) {
        setControls(res.parental_controls);
        setMaxDailyInput(String(res.parental_controls.max_daily_study_minutes));
      }
    } catch (err: any) {
      setError(err?.message || "Failed to load student report");
    } finally {
      setLoading(false);
    }
  }, [studentId]);

  useEffect(() => {
    loadReport();
  }, [loadReport]);

  const saveControls = async () => {
    if (!controls) return;
    setSavingControls(true);
    setInfoMsg(null);
    setError(null);
    const maxMins = Math.min(720, Math.max(15, parseInt(maxDailyInput, 10) || 180));
    try {
      const updated = await apiRequest<ParentalControlSettings>(
        `/parent/students/${studentId}/controls`,
        {
          method: "PATCH",
          body: {
            enforce_screen_pinning: controls.enforce_screen_pinning,
            notify_on_distraction_beep: controls.notify_on_distraction_beep,
            receive_email_reports: controls.receive_email_reports,
            max_daily_study_minutes: maxMins,
          },
        }
      );
      setControls(updated);
      setMaxDailyInput(String(updated.max_daily_study_minutes));
      setInfoMsg("Parental control settings saved.");
    } catch (err: any) {
      setError(err?.message || "Failed to update parental controls");
    } finally {
      setSavingControls(false);
    }
  };

  const sendSummary = async (
    reportType: "daily_summary" | "weekly_summary" | "monthly_summary"
  ) => {
    setSendingType(reportType);
    setInfoMsg(null);
    setError(null);
    try {
      const logs = await apiRequest<EmailDeliveryLog[]>(
        `/parent/students/${studentId}/send-summary`,
        {
          method: "POST",
          body: { report_type: reportType },
        }
      );
      const status = logs[0]?.status || "queued";
      setInfoMsg(`Summary (${reportType}) status: ${status}`);
      await loadReport();
    } catch (err: any) {
      setError(err?.message || "Could not dispatch summary email");
    } finally {
      setSendingType(null);
    }
  };

  const chartData =
    period === "daily" && report?.analytics_daily
      ? report.analytics_daily
      : report?.analytics_weekly;

  const openEmailPreview = async (logId: string) => {
    try {
      const detail = await apiRequest<EmailDeliveryDetail>(`/parent/email-logs/${logId}`);
      setPreviewEmail(detail);
    } catch (err: any) {
      setError(err?.message || "Could not load email preview");
    }
  };

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.heading}>{studentName}'s Report</Text>
        <ErrorBanner message={error} onRetry={loadReport} />
        {infoMsg && (
          <View style={styles.infoBox}>
            <Text style={styles.infoText}>{infoMsg}</Text>
          </View>
        )}

        {loading && !report ? (
          <LoadingState label="Loading verified student report..." />
        ) : report ? (
          <>
            <View style={styles.switchRow}>
              {(["daily", "weekly"] as const).map((p) => (
                <TouchableOpacity
                  key={p}
                  onPress={() => setPeriod(p)}
                  style={[styles.tab, period === p && styles.tabActive]}
                >
                  <Text style={[styles.tabText, period === p && styles.tabTextActive]}>
                    {p === "daily" ? "Daily" : "Weekly"} Chart
                  </Text>
                </TouchableOpacity>
              ))}
            </View>

            {chartData && (
              <Card>
                <BarMetricChart
                  title={period === "daily" ? "Daily Study Minutes" : "Weekly Study Minutes"}
                  unit="m"
                  color={colors.primary}
                  points={chartData.buckets.map((b) => ({
                    label: b.label,
                    value: b.study_minutes,
                  }))}
                />
              </Card>
            )}

            {controls && (
              <Card>
                <Text style={styles.sectionTitle}>Parental Control Settings</Text>
                <View style={styles.switchControl}>
                  <Text style={styles.muted}>Enforce Screen Pinning</Text>
                  <Switch
                    value={controls.enforce_screen_pinning}
                    onValueChange={(v) =>
                      setControls({ ...controls, enforce_screen_pinning: v })
                    }
                  />
                </View>
                <View style={styles.switchControl}>
                  <Text style={styles.muted}>Audible Beep on Distractions</Text>
                  <Switch
                    value={controls.notify_on_distraction_beep}
                    onValueChange={(v) =>
                      setControls({ ...controls, notify_on_distraction_beep: v })
                    }
                  />
                </View>
                <View style={styles.switchControl}>
                  <Text style={styles.muted}>Receive Automated Email Reports</Text>
                  <Switch
                    value={controls.receive_email_reports}
                    onValueChange={(v) =>
                      setControls({ ...controls, receive_email_reports: v })
                    }
                  />
                </View>
                <LabeledInput
                  label="Daily Max Study Minutes"
                  value={maxDailyInput}
                  onChangeText={setMaxDailyInput}
                  keyboardType="number-pad"
                />
                <PrimaryButton
                  title="Save Controls"
                  variant="secondary"
                  loading={savingControls}
                  onPress={saveControls}
                />
              </Card>
            )}

            <Card>
              <Text style={styles.sectionTitle}>Recent Distraction History</Text>
              {!report.recent_distractions || report.recent_distractions.length === 0 ? (
                <Text style={styles.muted}>No distractions logged yet.</Text>
              ) : (
                report.recent_distractions.slice(0, 8).map((d) => (
                  <View key={d.id} style={styles.row}>
                    <Text style={styles.rowTitle}>{d.chapter_name} — Warning {d.warning_level}</Text>
                    <Text style={styles.muted}>
                      {d.reason} • Score: {Math.round(d.attention_score)}%
                      {d.beep_triggered ? " • Beep triggered" : ""}
                    </Text>
                  </View>
                ))
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Recent Study Sessions</Text>
              {report.recent_sessions.length === 0 ? (
                <Text style={styles.muted}>No study sessions recorded yet.</Text>
              ) : (
                report.recent_sessions.map((s) => (
                  <View key={s.id} style={styles.row}>
                    <Text style={styles.rowTitle}>{s.chapter_name}</Text>
                    <Text style={styles.muted}>
                      {s.scheduled_date} • {Math.round(s.actual_duration_seconds / 60)}m • Att:{" "}
                      {s.average_attention_score !== null
                        ? `${Math.round(s.average_attention_score)}%`
                        : "N/A"}{" "}
                      • Distractions: {s.distraction_count}
                    </Text>
                  </View>
                ))
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Recent Quiz Results</Text>
              {report.recent_quizzes.length === 0 ? (
                <Text style={styles.muted}>No quizzes completed yet.</Text>
              ) : (
                report.recent_quizzes.map((q) => (
                  <View key={q.id} style={styles.row}>
                    <Text style={styles.rowTitle}>{q.title}</Text>
                    <Text style={styles.muted}>
                      Score: {q.score ?? 0}/{q.max_score} (
                      {q.percentage !== null ? `${Math.round(q.percentage)}%` : "Pending"})
                    </Text>
                  </View>
                ))
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Send Email Summary Now</Text>
              <View style={styles.btnStack}>
                <PrimaryButton
                  title="Send Daily Summary Email"
                  loading={sendingType === "daily_summary"}
                  onPress={() => sendSummary("daily_summary")}
                />
                <PrimaryButton
                  title="Send Weekly Summary Email"
                  variant="secondary"
                  loading={sendingType === "weekly_summary"}
                  onPress={() => sendSummary("weekly_summary")}
                />
                <PrimaryButton
                  title="Send Monthly Summary Email"
                  variant="outline"
                  loading={sendingType === "monthly_summary"}
                  onPress={() => sendSummary("monthly_summary")}
                />
              </View>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Subject &amp; Improvement Summary</Text>
              <Text style={styles.muted}>
                Strong Subjects: {(report.strong_subjects ?? []).join(", ") || "In progress"}
              </Text>
              <Text style={styles.muted}>
                Weak Subjects: {(report.weak_subjects ?? []).join(", ") || "None flagged"}
              </Text>
              <Text style={styles.muted}>
                Quiz Answers: {report.total_correct_answers ?? 0} correct /{" "}
                {report.total_incorrect_answers ?? 0} incorrect
              </Text>
            </Card>

            {(report.subject_performance ?? []).length > 0 && (
              <Card>
                <BarMetricChart
                  title="Subject-Wise Quiz Performance (%)"
                  unit="%"
                  color={colors.primary}
                  maxHint={100}
                  points={(report.subject_performance ?? []).map((sp) => ({
                    label: sp.subject_name.slice(0, 8),
                    value: sp.average_quiz_percentage ?? sp.average_attention_score ?? 0,
                  }))}
                />
              </Card>
            )}

            <Card>
              <Text style={styles.sectionTitle}>Email Delivery Status Logs</Text>
              {report.email_logs.length === 0 ? (
                <Text style={styles.muted}>No email reports triggered yet.</Text>
              ) : (
                report.email_logs.map((log) => (
                  <View key={log.id} style={styles.row}>
                    <Text style={styles.rowTitle}>
                      {log.report_type} — {log.status.toUpperCase()}
                    </Text>
                    <Text style={styles.muted}>
                      To: {log.recipient_email} • Retries: {log.retry_count}/{log.max_retries}
                    </Text>
                    <TouchableOpacity onPress={() => openEmailPreview(log.id)}>
                      <Text style={styles.linkText}>Preview Email Report</Text>
                    </TouchableOpacity>
                    {log.last_error ? (
                      <Text style={styles.errDetail}>{log.last_error}</Text>
                    ) : null}
                  </View>
                ))
              )}
            </Card>

            {previewEmail && (
              <Card>
                <Text style={styles.sectionTitle}>Email Report Preview</Text>
                <Text style={styles.rowTitle}>{previewEmail.subject_line}</Text>
                <Text style={styles.muted}>{previewEmail.body_text}</Text>
                <PrimaryButton
                  title="Close Preview"
                  variant="outline"
                  onPress={() => setPreviewEmail(null)}
                />
              </Card>
            )}
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 22, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    switchRow: { flexDirection: "row", gap: 10, marginBottom: spacing.md },
    tab: {
      flex: 1,
      minHeight: 40,
      justifyContent: "center",
      paddingVertical: 8,
      borderRadius: 10,
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
      alignItems: "center",
    },
    tabActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    tabText: { fontWeight: "600", color: colors.textMuted },
    tabTextActive: { color: "#FFFFFF" },
    switchControl: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      paddingVertical: 6,
    },
    infoBox: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      padding: 10,
      borderRadius: 10,
      marginBottom: spacing.md,
    },
    infoText: { color: colors.successText, fontWeight: "600", fontSize: 13 },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 6 },
    muted: { fontSize: 13, color: colors.textMuted },
    row: { paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.border },
    rowTitle: { fontSize: 14, fontWeight: "700", color: colors.text },
    errDetail: { fontSize: 12, color: colors.danger, marginTop: 2 },
    linkText: { fontSize: 12, color: colors.primary, fontWeight: "700", marginTop: 4 },
    btnStack: { gap: 8 },
  });
