import React, { useCallback, useEffect, useMemo, useState } from "react";
import { StyleSheet, Switch, Text, View } from "react-native";
import { apiRequest } from "@/api/client";
import { Card, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import {
  getFirebaseAnalyticsCompatibility,
  isFirebaseClientConfigured,
} from "@/services/firebase";
import { getStoredPushToken, registerMobilePushToken, syncLocalSmartStudyReminders } from "@/services/notifications";
import { spacing, ThemePalette } from "@/theme/tokens";
import { NotificationPreferences } from "@/types/api";

export function FirebaseNotificationCard({ role }: { role: "student" | "parent" }) {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [prefs, setPrefs] = useState<NotificationPreferences | null>(null);
  const [pushToken, setPushToken] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadPrefs = useCallback(async () => {
    try {
      const [p, tok] = await Promise.all([
        apiRequest<NotificationPreferences>("/auth/notification-preferences"),
        getStoredPushToken(),
      ]);
      setPrefs(p);
      setPushToken(tok);
    } catch {
      // Optional settings load should never break screen rendering
    }
  }, []);

  useEffect(() => {
    loadPrefs();
  }, [loadPrefs]);

  const togglePref = async (key: keyof NotificationPreferences, nextVal: boolean) => {
    if (!prefs) return;
    const optimistic = { ...prefs, [key]: nextVal };
    setPrefs(optimistic);
    try {
      const saved = await apiRequest<NotificationPreferences>("/auth/notification-preferences", {
        method: "PUT",
        body: { [key]: nextVal },
      });
      setPrefs(saved);
    } catch {
      setPrefs(prefs);
      setStatusMsg("Could not save notification preference.");
    }
  };

  const syncSmartReminders = async () => {
    setBusy(true);
    try {
      const [localRes, serverRes] = await Promise.all([
        syncLocalSmartStudyReminders(),
        apiRequest<{ reminders: any[]; quiet_hours_active: boolean; dispatched_count: number }>(
          "/student/smart-reminders/dispatch",
          { method: "POST" }
        ).catch(() => null),
      ]);
      if (localRes.skippedQuietHours || serverRes?.quiet_hours_active) {
        setStatusMsg("Quiet hours active — study reminders suppressed until morning.");
      } else {
        setStatusMsg(
          `Smart reminders synced (${localRes.scheduled} local scheduled, ${serverRes?.dispatched_count ?? 0} FCM sent).`
        );
      }
    } finally {
      setBusy(false);
    }
  };

  const requestAndRegisterPush = async () => {
    setBusy(true);
    try {
      const res = await registerMobilePushToken(true);
      setPushToken(res.token);
      setStatusMsg(res.detail);
    } finally {
      setBusy(false);
    }
  };

  const analyticsInfo = getFirebaseAnalyticsCompatibility();
  const firebaseConfigured = isFirebaseClientConfigured();

  return (
    <Card>
      <Text style={styles.sectionTitle}>Firebase &amp; Push Notifications</Text>
      <Text style={styles.meta}>
        Project: eyelockstudyguard • FCM Device: {pushToken ? "Registered" : "Not registered yet"}
      </Text>
      <Text style={styles.meta}>
        Firebase Client Auth/Storage:{" "}
        {firebaseConfigured ? "Configured" : "Set EXPO_PUBLIC_FIREBASE_* in mobile/.env"}
      </Text>
      <Text style={styles.metaSmall}>Analytics: {analyticsInfo.reason}</Text>

      {statusMsg && <Text style={styles.statusBanner}>{statusMsg}</Text>}

      <View style={{ marginVertical: spacing.sm }}>
        <PrimaryButton
          title={pushToken ? "Refresh Android Push Token" : "Enable Android Study Notifications"}
          variant="secondary"
          loading={busy}
          onPress={requestAndRegisterPush}
        />
      </View>

      {prefs && (
        <View style={styles.prefList}>
          <PrefRow
            label="Master Push Notifications"
            value={prefs.push_enabled}
            onChange={(v) => togglePref("push_enabled", v)}
          />
          {role === "student" ? (
            <>
              <PrefRow
                label="Study Timetable Reminders"
                value={prefs.study_reminders_enabled}
                onChange={(v) => togglePref("study_reminders_enabled", v)}
              />
              <PrefRow
                label="Upcoming Exam Reminders"
                value={prefs.exam_reminders_enabled}
                onChange={(v) => togglePref("exam_reminders_enabled", v)}
              />
              <PrefRow
                label="Mock-Test Reminders"
                value={prefs.mock_reminders_enabled}
                onChange={(v) => togglePref("mock_reminders_enabled", v)}
              />
              <PrefRow
                label="Daily Study Goal Reminders"
                value={prefs.goal_reminders_enabled ?? true}
                onChange={(v) => togglePref("goal_reminders_enabled", v)}
              />
              <PrefRow
                label="Missed Session Reminders"
                value={prefs.missed_session_reminders_enabled ?? true}
                onChange={(v) => togglePref("missed_session_reminders_enabled", v)}
              />
              <PrefRow
                label={`Quiet Hours (${String(prefs.quiet_hours_start ?? 22).padStart(2, "0")}:00 - ${String(prefs.quiet_hours_end ?? 7).padStart(2, "0")}:00)`}
                value={prefs.quiet_hours_enabled ?? false}
                onChange={(v) => togglePref("quiet_hours_enabled", v)}
              />
              <View style={{ marginTop: spacing.xs }}>
                <PrimaryButton
                  title="Check & Sync Smart Reminders"
                  variant="outline"
                  loading={busy}
                  onPress={syncSmartReminders}
                />
              </View>
            </>
          ) : (
            <PrefRow
              label="Parent Report Alerts"
              value={prefs.parent_report_alerts_enabled}
              onChange={(v) => togglePref("parent_report_alerts_enabled", v)}
            />
          )}
          <PrefRow
            label="Attention Escalation Alerts"
            value={prefs.attention_alerts_enabled}
            onChange={(v) => togglePref("attention_alerts_enabled", v)}
          />
          <PrefRow
            label="Consent: Realtime Notification Sync"
            value={prefs.firestore_sync_consent}
            onChange={(v) => togglePref("firestore_sync_consent", v)}
          />
        </View>
      )}
    </Card>
  );
}

function PrefRow({
  label,
  value,
  onChange,
}: {
  label: string;
  value: boolean;
  onChange: (next: boolean) => void;
}) {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  return (
    <View style={styles.switchRow}>
      <Text style={styles.switchLabel}>{label}</Text>
      <Switch value={value} onValueChange={onChange} />
    </View>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 6 },
    meta: { fontSize: 12, color: colors.text, marginBottom: 2 },
    metaSmall: { fontSize: 11, color: colors.textMuted, marginBottom: 6 },
    statusBanner: {
      fontSize: 12,
      fontWeight: "600",
      color: colors.primary,
      marginVertical: 4,
    },
    prefList: { marginTop: 4 },
    switchRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      paddingVertical: 4,
    },
    switchLabel: { fontSize: 13, color: colors.text, flex: 1, marginRight: 8 },
  });
