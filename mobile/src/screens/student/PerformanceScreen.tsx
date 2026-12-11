import React, { useCallback, useMemo, useRef, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { BarMetricChart } from "@/components/PerformanceChart";
import { Card, ErrorBanner, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import { PerformanceAnalytics, StreakAndAchievements } from "@/types/api";

const PERIODS = ["daily", "weekly", "monthly"] as const;

export function PerformanceScreen() {
  const { colors } = useTheme();
  const navigation = useNavigation<NativeStackNavigationProp<StudentStackParamList>>();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly">("daily");
  const [data, setData] = useState<PerformanceAnalytics | null>(null);
  const [weeklyData, setWeeklyData] = useState<PerformanceAnalytics | null>(null);
  const [streaks, setStreaks] = useState<StreakAndAchievements | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const lastFetchedRef = useRef<{ period: string; ts: number }>({ period: "", ts: 0 });

  const loadAnalytics = useCallback(
    async (selectedPeriod: "daily" | "weekly" | "monthly", force = false) => {
      if (
        !force &&
        lastFetchedRef.current.period === selectedPeriod &&
        Date.now() - lastFetchedRef.current.ts < 30_000
      ) {
        return;
      }
      if (lastFetchedRef.current.ts === 0) setLoading(true);
      setError(null);
      try {
        const [res, wkRes, stRes] = await Promise.all([
          apiRequest<PerformanceAnalytics>(`/analytics/performance?period=${selectedPeriod}`),
          selectedPeriod === "weekly"
            ? Promise.resolve(null)
            : apiRequest<PerformanceAnalytics>("/analytics/performance?period=weekly"),
          apiRequest<StreakAndAchievements>("/analytics/streaks").catch(() => null),
        ]);
        setData(res);
        setWeeklyData(selectedPeriod === "weekly" ? res : wkRes);
        if (stRes) setStreaks(stRes);
        lastFetchedRef.current = { period: selectedPeriod, ts: Date.now() };
      } catch (err: any) {
        setError(err?.message || "Failed to load performance analytics");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useFocusEffect(
    useCallback(() => {
      loadAnalytics(period, false);
    }, [loadAnalytics, period])
  );

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.heading}>Performance Analytics</Text>
        <OfflineBanner />

        <View style={styles.segmentRow}>
          {PERIODS.map((p) => (
            <TouchableOpacity
              key={p}
              onPress={() => setPeriod(p)}
              style={[styles.segment, period === p && styles.segmentActive]}
            >
              <Text style={[styles.segmentText, period === p && styles.segmentTextActive]}>
                {p.toUpperCase()}
              </Text>
            </TouchableOpacity>
          ))}
        </View>

        <ErrorBanner message={error} onRetry={() => loadAnalytics(period, true)} />

        <View style={{ marginBottom: spacing.sm }}>
          <PrimaryButton
            title="Open Topic Quizzes & Review"
            variant="secondary"
            onPress={() => navigation.navigate("Quiz")}
          />
        </View>

        {loading && !data ? (
          <LoadingState label="Computing real study metrics..." />
        ) : data ? (
          <>
            <View style={styles.kpiGrid}>
              <Card style={styles.kpiCard}>
                <Text style={styles.kpiLabel}>Study Hours</Text>
                <Text style={styles.kpiVal}>
                  {(data.total_study_hours ?? data.total_study_minutes / 60).toFixed(1)}h
                </Text>
              </Card>
              <Card style={styles.kpiCard}>
                <Text style={styles.kpiLabel}>Avg Attention</Text>
                <Text style={styles.kpiVal}>
                  {data.overall_attention_score !== null
                    ? `${Math.round(data.overall_attention_score)}%`
                    : "—"}
                </Text>
              </Card>
              <Card style={styles.kpiCard}>
                <Text style={styles.kpiLabel}>Quiz Accuracy</Text>
                <Text style={styles.kpiVal}>
                  {data.overall_quiz_percentage !== null
                    ? `${Math.round(data.overall_quiz_percentage)}%`
                    : "—"}
                </Text>
              </Card>
              <Card style={styles.kpiCard}>
                <Text style={styles.kpiLabel}>Distractions / Done</Text>
                <Text style={styles.kpiVal}>
                  {data.total_distractions ?? 0} / {data.total_completed_tasks}
                </Text>
              </Card>
            </View>

            <Card>
              <BarMetricChart
                title="Daily / Period Study Time (minutes)"
                unit="m"
                color={colors.primary}
                points={data.buckets.map((b) => ({
                  label: b.label,
                  value: b.study_minutes,
                }))}
              />
            </Card>

            <Card>
              <BarMetricChart
                title="Weekly Study Progress (minutes)"
                unit="m"
                color={colors.primaryLight}
                points={(weeklyData || data).buckets.map((b) => ({
                  label: b.label,
                  value: b.study_minutes,
                }))}
              />
            </Card>

            <Card>
              <BarMetricChart
                title="Attention Score Trend (%)"
                unit="%"
                color={colors.accent}
                maxHint={100}
                points={data.buckets.map((b) => ({
                  label: b.label,
                  value: b.average_attention_score,
                }))}
              />
            </Card>

            <Card>
              <BarMetricChart
                title="Quiz Score Trend (%)"
                unit="%"
                color={colors.primaryLight}
                maxHint={100}
                points={data.buckets.map((b) => ({
                  label: b.label,
                  value: b.average_quiz_percentage,
                }))}
              />
            </Card>

            {(data.subject_performance ?? []).length > 0 && (
              <Card>
                <BarMetricChart
                  title="Subject-Wise Quiz Performance (%)"
                  unit="%"
                  color={colors.primary}
                  maxHint={100}
                  points={(data.subject_performance ?? []).map((sp) => ({
                    label: sp.subject_name.slice(0, 8),
                    value: sp.average_quiz_percentage ?? sp.average_attention_score ?? 0,
                  }))}
                />
              </Card>
            )}

            <Card>
              <BarMetricChart
                title="Correct vs Incorrect Quiz Answers"
                unit=""
                color={colors.success}
                points={[
                  { label: "Correct", value: data.total_correct_answers ?? 0 },
                  { label: "Incorrect", value: data.total_incorrect_answers ?? 0 },
                ]}
              />
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Strong & Weak Subjects</Text>
              <Text style={styles.muted}>
                Strong: {(data.strong_subjects ?? []).join(", ") || "None highlighted yet"}
              </Text>
              <Text style={styles.weakTitle}>
                Weak: {(data.weak_subjects ?? []).join(", ") || "None flagged"}
              </Text>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Identified Weak Topics</Text>
              {data.weak_topics.length === 0 ? (
                <Text style={styles.muted}>No weak topics flagged yet.</Text>
              ) : (
                data.weak_topics.map((wt) => (
                  <View key={wt.topic_id} style={styles.weakRow}>
                    <Text style={styles.weakTitle}>{wt.title}</Text>
                    <Text style={styles.muted}>
                      {wt.chapter_name || "Topic"} • Mastery:{" "}
                      {wt.mastery_score !== null ? `${Math.round(wt.mastery_score)}%` : "Pending"}
                    </Text>
                  </View>
                ))
              )}
            </Card>

            {streaks ? (
              <Card>
                <Text style={styles.sectionTitle}>
                  Study Streak ({streaks.current_streak_days}d current • {streaks.longest_streak_days}d best)
                </Text>
                <Text style={styles.muted}>
                  Valid Completed Sessions: {streaks.total_valid_sessions} • Total:{" "}
                  {streaks.total_study_hours}h • Weekly Goal:{" "}
                  {Math.round(streaks.weekly_goal_progress_pct)}%
                </Text>
                {streaks.achievements.map((ach) => (
                  <View key={ach.key} style={styles.achRow}>
                    <View style={{ flex: 1 }}>
                      <Text style={styles.achTitle}>
                        {ach.unlocked ? "✓ " : "○ "}
                        {ach.title}
                      </Text>
                      <Text style={styles.muted}>{ach.description}</Text>
                    </View>
                    <Text
                      style={[
                        styles.achBadge,
                        ach.unlocked ? styles.achUnlocked : styles.achLocked,
                      ]}
                    >
                      {ach.progress}/{ach.target}
                    </Text>
                  </View>
                ))}
              </Card>
            ) : null}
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
    heading: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.sm },
    segmentRow: { flexDirection: "row", gap: 8, marginBottom: spacing.md },
    segment: {
      flex: 1,
      minHeight: 40,
      justifyContent: "center",
      paddingVertical: 9,
      borderRadius: 10,
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
      alignItems: "center",
    },
    segmentActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    segmentText: { fontSize: 12, fontWeight: "700", color: colors.textMuted },
    segmentTextActive: { color: "#FFFFFF" },
    kpiGrid: { flexDirection: "row", flexWrap: "wrap", gap: 10, marginBottom: spacing.sm },
    kpiCard: { flexBasis: "47%", flexGrow: 1, marginBottom: 0 },
    kpiLabel: { fontSize: 12, color: colors.textMuted, fontWeight: "600" },
    kpiVal: { fontSize: 22, fontWeight: "800", color: colors.text, marginTop: 4 },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 6 },
    muted: { fontSize: 13, color: colors.textMuted, lineHeight: 19 },
    weakRow: { paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.border },
    weakTitle: { fontSize: 14, fontWeight: "700", color: colors.warning, marginTop: 4 },
    achRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 10,
      paddingVertical: 8,
      borderTopWidth: 1,
      borderTopColor: colors.border,
      marginTop: 6,
    },
    achTitle: { fontSize: 14, fontWeight: "700", color: colors.text },
    achBadge: {
      fontSize: 11,
      fontWeight: "700",
      paddingHorizontal: 8,
      paddingVertical: 4,
      borderRadius: 10,
      borderWidth: 1,
    },
    achUnlocked: {
      color: colors.successText,
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
    },
    achLocked: {
      color: colors.textMuted,
      backgroundColor: colors.bg,
      borderColor: colors.border,
    },
  });
