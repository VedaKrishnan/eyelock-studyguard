import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import { SessionSummary } from "@/types/api";

type Props = NativeStackScreenProps<StudentStackParamList, "StudySessionSummary">;

function formatSeconds(totalSec: number): string {
  const s = Math.max(0, Math.round(totalSec));
  const mins = Math.floor(s / 60);
  const secs = s % 60;
  if (mins >= 60) {
    const hrs = Math.floor(mins / 60);
    const remM = mins % 60;
    return `${hrs}h ${remM}m ${secs}s`;
  }
  return `${mins}m ${secs}s`;
}

export function StudySessionSummaryScreen({ route, navigation }: Props) {
  const { session, queuedOffline = false } = route.params;
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [summary, setSummary] = useState<SessionSummary | null>(null);
  const [loading, setLoading] = useState(!queuedOffline);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<SessionSummary>(`/sessions/${session.id}/summary`);
      setSummary(res);
    } catch (err: any) {
      setError(err?.message || "Could not load session summary");
    } finally {
      setLoading(false);
    }
  }, [session.id]);

  useEffect(() => {
    if (!queuedOffline) {
      loadSummary();
    }
  }, [loadSummary, queuedOffline]);

  const durationSec = summary?.actual_duration_seconds ?? session.actual_duration_seconds;
  const distractionCount =
    summary?.distraction_events_count ?? session.distraction_count ?? 0;

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.heading}>Study Session Summary</Text>
        <OfflineBanner />
        <ErrorBanner message={error} onRetry={loadSummary} />

        {queuedOffline ? (
          <Card style={styles.offlineCard}>
            <Text style={styles.offlineTitle}>Session Saved Offline (Not Synced Yet)</Text>
            <Text style={styles.offlineDesc}>
              Topic: {session.chapter_name} • Duration: {formatSeconds(durationSec)}.
              This session has been queued locally and will synchronize once Wi-Fi/internet returns.
            </Text>
          </Card>
        ) : null}

        {loading && !summary ? (
          <LoadingState label="Loading session analytics..." />
        ) : (
          <>
            <Card style={styles.heroCard}>
              <Text style={styles.heroTitle}>{summary?.subject_name || "Study Session"}</Text>
              <Text style={styles.heroSub}>
                Topics: {summary?.topics_covered.join(" • ") || session.chapter_name}
              </Text>
              <View style={styles.kpiRow}>
                <View style={styles.kpiItem}>
                  <Text style={styles.kpiLabel}>Actual Duration</Text>
                  <Text style={styles.kpiVal}>{formatSeconds(durationSec)}</Text>
                </View>
                <View style={styles.kpiItem}>
                  <Text style={styles.kpiLabel}>Valid Attention</Text>
                  <Text style={styles.kpiVal}>
                    {summary?.attention_percentage !== null &&
                    summary?.attention_percentage !== undefined
                      ? `${Math.round(summary.attention_percentage)}%`
                      : session.average_attention_score !== null
                      ? `${Math.round(session.average_attention_score)}%`
                      : "N/A"}
                  </Text>
                </View>
                <View style={styles.kpiItem}>
                  <Text style={styles.kpiLabel}>Distractions</Text>
                  <Text style={styles.kpiVal}>{distractionCount}</Text>
                </View>
              </View>
              {summary ? (
                <Text style={styles.obsNote}>
                  Based on {summary.valid_observations_count} valid camera observations (out of{" "}
                  {summary.total_observations_count} total).
                </Text>
              ) : null}
              <View style={{ marginTop: spacing.md }}>
                <PrimaryButton
                  title={queuedOffline ? "Open Quiz Hub" : "Take Topic Quiz Now"}
                  variant="secondary"
                  onPress={() =>
                    queuedOffline
                      ? navigation.replace("Quiz")
                      : navigation.replace("Quiz", { session })
                  }
                />
              </View>
            </Card>

            {summary ? (
              <>
                <Card>
                  <Text style={styles.sectionTitle}>Daily Study Goal Progress</Text>
                  <Text style={styles.muted}>
                    {summary.today_study_minutes} / {summary.daily_goal_minutes} min studied today (
                    {Math.round(summary.daily_goal_progress_pct)}%)
                  </Text>
                  <View style={styles.progressTrack}>
                    <View
                      style={[
                        styles.progressFill,
                        { width: `${Math.min(100, Math.max(0, summary.daily_goal_progress_pct))}%` },
                      ]}
                    />
                  </View>
                </Card>

                <Card>
                  <Text style={styles.sectionTitle}>Distraction Events</Text>
                  {summary.distraction_events.length === 0 ? (
                    <Text style={styles.muted}>No sustained distraction events recorded.</Text>
                  ) : (
                    Object.entries(summary.distraction_reason_counts).map(([reason, count]) => (
                      <View key={reason} style={styles.listRow}>
                        <Text style={styles.rowTitle}>{reason}</Text>
                        <Text style={styles.muted}>{count} event(s)</Text>
                      </View>
                    ))
                  )}
                </Card>

                <Card>
                  <Text style={styles.sectionTitle}>Suggestions for Next Session</Text>
                  {summary.suggestions.map((tip, idx) => (
                    <Text key={idx} style={styles.tipText}>
                      • {tip}
                    </Text>
                  ))}
                </Card>
              </>
            ) : null}

            <View style={styles.actions}>
              <PrimaryButton
                title={queuedOffline ? "Open Quiz Hub" : "Continue to Topic Quiz"}
                variant="secondary"
                onPress={() =>
                  queuedOffline
                    ? navigation.replace("Quiz")
                    : navigation.replace("Quiz", { session })
                }
              />
              <PrimaryButton
                title="Back to Study Hub"
                variant="outline"
                onPress={() => navigation.popToTop()}
              />
            </View>
          </>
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
    offlineCard: {
      backgroundColor: colors.warningBg,
      borderColor: colors.warningBorder,
    },
    offlineTitle: { fontSize: 15, fontWeight: "700", color: colors.warningText, marginBottom: 4 },
    offlineDesc: { fontSize: 13, color: colors.text, lineHeight: 19 },
    heroCard: { backgroundColor: colors.heroCardBg, borderColor: colors.heroCardBg },
    heroTitle: { fontSize: 20, fontWeight: "800", color: "#FFFFFF" },
    heroSub: { fontSize: 13, color: colors.heroCardSub, marginTop: 4, marginBottom: spacing.md },
    kpiRow: { flexDirection: "row", justifyContent: "space-between", gap: 8 },
    kpiItem: {
      flex: 1,
      backgroundColor: "rgba(255,255,255,0.12)",
      borderRadius: 10,
      padding: 10,
    },
    kpiLabel: { fontSize: 11, color: colors.heroCardSub, fontWeight: "600" },
    kpiVal: { fontSize: 17, fontWeight: "800", color: "#FFFFFF", marginTop: 2 },
    obsNote: { fontSize: 11, color: colors.heroCardSub, marginTop: spacing.sm },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 6 },
    muted: { fontSize: 13, color: colors.textMuted, lineHeight: 19 },
    progressTrack: {
      height: 10,
      borderRadius: 6,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
      overflow: "hidden",
      marginTop: 8,
    },
    progressFill: { height: "100%", backgroundColor: colors.accent },
    listRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      paddingVertical: 6,
      borderTopWidth: 1,
      borderTopColor: colors.border,
      marginTop: 4,
    },
    rowTitle: { fontSize: 14, fontWeight: "600", color: colors.text },
    tipText: { fontSize: 13, color: colors.text, lineHeight: 20, marginTop: 4 },
    actions: { gap: 10, marginTop: spacing.xs },
  });
