import React, { useCallback, useMemo, useState } from "react";
import { Alert, Linking, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect } from "@react-navigation/native";
import { Camera } from "expo-camera";
import { Audio } from "expo-av";
import * as Notifications from "expo-notifications";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";
import { PrivacyOverview, PrivacyPurgeResult } from "@/types/api";

export function PrivacyDashboardScreen() {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [overview, setOverview] = useState<PrivacyOverview | null>(null);
  const [camPerm, setCamPerm] = useState("unknown");
  const [micPerm, setMicPerm] = useState("unknown");
  const [notifPerm, setNotifPerm] = useState("unknown");
  const [loading, setLoading] = useState(true);
  const [purging, setPurging] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, cam, mic, notif] = await Promise.all([
        apiRequest<PrivacyOverview>("/student/privacy-overview"),
        Camera.getCameraPermissionsAsync(),
        Audio.getPermissionsAsync(),
        Notifications.getPermissionsAsync(),
      ]);
      setOverview(ov);
      setCamPerm(cam.status);
      setMicPerm(mic.status);
      setNotifPerm(notif.status);
    } catch (err: any) {
      setError(err?.message || "Could not load privacy dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadAll();
    }, [loadAll])
  );

  const confirmPurge = (
    title: string,
    payload: {
      delete_chat_history?: boolean;
      delete_attention_samples?: boolean;
      delete_learning_materials?: boolean;
    }
  ) => {
    Alert.alert(title, "This permanently removes the selected records from PostgreSQL.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete",
        style: "destructive",
        onPress: async () => {
          setPurging(true);
          setError(null);
          setStatusMsg(null);
          try {
            const res = await apiRequest<PrivacyPurgeResult>("/student/privacy/purge-data", {
              method: "POST",
              body: payload,
            });
            setStatusMsg(res.message);
            await loadAll();
          } catch (err: any) {
            setError(err?.message || "Failed to delete selected records");
          } finally {
            setPurging(false);
          }
        },
      },
    ]);
  };

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.heading}>Privacy Dashboard</Text>
        <OfflineBanner />
        <ErrorBanner message={error} onRetry={loadAll} />
        {statusMsg ? (
          <View style={styles.infoBox}>
            <Text style={styles.infoText}>{statusMsg}</Text>
          </View>
        ) : null}

        {loading && !overview ? (
          <LoadingState label="Loading privacy status..." />
        ) : overview ? (
          <>
            <Card>
              <Text style={styles.sectionTitle}>Camera &amp; Microphone Usage</Text>
              <View style={styles.pillRow}>
                <Text style={styles.safeBadge}>
                  Raw Video Stored: {overview.raw_camera_video_stored ? "Yes" : "No (Never Stored)"}
                </Text>
                <Text style={styles.safeBadge}>
                  Raw Audio Stored: {overview.raw_microphone_audio_stored ? "Yes" : "No (Never Stored)"}
                </Text>
              </View>
              <Text style={styles.bodyText}>{overview.camera_usage_note}</Text>
              <Text style={[styles.bodyText, { marginTop: 6 }]}>{overview.microphone_usage_note}</Text>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Device Permissions</Text>
              <View style={styles.row}>
                <Text style={styles.rowLabel}>Camera Permission</Text>
                <Text style={styles.rowValue}>{camPerm.toUpperCase()}</Text>
              </View>
              <View style={styles.row}>
                <Text style={styles.rowLabel}>Microphone Permission</Text>
                <Text style={styles.rowValue}>{micPerm.toUpperCase()}</Text>
              </View>
              <View style={styles.row}>
                <Text style={styles.rowLabel}>Notifications Permission</Text>
                <Text style={styles.rowValue}>{notifPerm.toUpperCase()}</Text>
              </View>
              <View style={{ marginTop: spacing.sm }}>
                <PrimaryButton
                  title="Manage Android Permissions in Settings"
                  variant="outline"
                  onPress={() => Linking.openSettings()}
                />
              </View>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Stored Study Information</Text>
              {overview.stored_data_notes.map((note, idx) => (
                <Text key={idx} style={styles.noteLine}>
                  • {note}
                </Text>
              ))}
              <View style={styles.countsGrid}>
                <CountTile label="Sessions" value={overview.study_sessions_count} styles={styles} />
                <CountTile label="Attention Samples" value={overview.attention_samples_count} styles={styles} />
                <CountTile label="Quizzes" value={overview.quizzes_count} styles={styles} />
                <CountTile label="AI Chat Msgs" value={overview.chat_messages_count} styles={styles} />
                <CountTile label="RAG Notes" value={overview.learning_materials_count} styles={styles} />
                <CountTile label="Email Logs" value={overview.email_logs_count} styles={styles} />
              </View>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Selective Data Deletion</Text>
              <Text style={styles.bodyText}>
                Remove optional logs anytime without deleting your core account or parent link.
              </Text>
              <View style={styles.btnStack}>
                <PrimaryButton
                  title={`Clear AI Chat History (${overview.chat_messages_count})`}
                  variant="outline"
                  disabled={purging || overview.chat_messages_count === 0}
                  onPress={() =>
                    confirmPurge("Delete AI Chat History?", { delete_chat_history: true })
                  }
                />
                <PrimaryButton
                  title={`Clear Attention Sample Logs (${overview.attention_samples_count})`}
                  variant="outline"
                  disabled={purging || overview.attention_samples_count === 0}
                  onPress={() =>
                    confirmPurge("Delete Attention Sample Logs?", {
                      delete_attention_samples: true,
                    })
                  }
                />
                <PrimaryButton
                  title={`Clear Saved RAG Notes (${overview.learning_materials_count})`}
                  variant="danger"
                  disabled={purging || overview.learning_materials_count === 0}
                  onPress={() =>
                    confirmPurge("Delete Saved Study Notes?", {
                      delete_learning_materials: true,
                    })
                  }
                />
              </View>
            </Card>
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

function CountTile({
  label,
  value,
  styles,
}: {
  label: string;
  value: number;
  styles: ReturnType<typeof createStyles>;
}) {
  return (
    <View style={styles.countTile}>
      <Text style={styles.countVal}>{value}</Text>
      <Text style={styles.countLabel}>{label}</Text>
    </View>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    infoBox: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      borderRadius: 10,
      padding: spacing.sm,
      marginBottom: spacing.md,
    },
    infoText: { color: colors.successText, fontSize: 13, fontWeight: "600" },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 8 },
    pillRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 8 },
    safeBadge: {
      fontSize: 11,
      fontWeight: "700",
      color: colors.successText,
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      borderRadius: 10,
      paddingHorizontal: 8,
      paddingVertical: 4,
    },
    bodyText: { fontSize: 13, color: colors.textMuted, lineHeight: 19 },
    noteLine: { fontSize: 13, color: colors.text, lineHeight: 19, marginBottom: 3 },
    row: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      paddingVertical: 8,
      borderTopWidth: 1,
      borderTopColor: colors.border,
    },
    rowLabel: { fontSize: 14, color: colors.text, fontWeight: "600" },
    rowValue: { fontSize: 12, color: colors.primary, fontWeight: "700" },
    countsGrid: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: spacing.sm },
    countTile: {
      flexBasis: "30%",
      flexGrow: 1,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: 10,
      padding: 10,
      alignItems: "center",
    },
    countVal: { fontSize: 18, fontWeight: "800", color: colors.text },
    countLabel: { fontSize: 11, color: colors.textMuted, marginTop: 2, textAlign: "center" },
    btnStack: { gap: 10, marginTop: spacing.sm },
  });
