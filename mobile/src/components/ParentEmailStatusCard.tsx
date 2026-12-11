import React, { useMemo } from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";
import { ParentEmailNotification } from "@/types/api";

interface Props {
  submissionLabel?: string;
  notification: ParentEmailNotification | null | undefined;
  resending?: boolean;
  onResend?: () => void;
  onOpenProfile?: () => void;
}

export function ParentEmailStatusCard({
  submissionLabel = "Exam",
  notification,
  resending = false,
  onResend,
  onOpenProfile,
}: Props) {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  if (!notification) return null;

  const isSent = notification.status === "sent";
  const isMissingEmail = !notification.recipient_configured;

  return (
    <View
      style={[
        styles.box,
        isSent ? styles.sentBox : isMissingEmail ? styles.warnBox : styles.failBox,
      ]}
    >
      <Text style={styles.title}>Delivery Confirmation</Text>
      <Text style={styles.line}>✓ {submissionLabel} submitted successfully.</Text>
      <Text style={styles.line}>✓ Result generated successfully.</Text>
      <Text style={[styles.line, styles.boldLine]}>
        {isSent ? "✓" : "!"} {notification.message}
        {notification.masked_recipient ? ` (${notification.masked_recipient})` : ""}
      </Text>

      {notification.failure_reason && !isSent ? (
        <Text style={styles.reason}>Details: {notification.failure_reason}</Text>
      ) : null}

      {isMissingEmail && onOpenProfile ? (
        <TouchableOpacity style={styles.actionBtn} onPress={onOpenProfile}>
          <Text style={styles.actionText}>Open Student Profile</Text>
        </TouchableOpacity>
      ) : null}

      {!isSent && notification.can_resend && onResend ? (
        <TouchableOpacity
          style={[styles.actionBtn, resending && styles.disabledBtn]}
          disabled={resending}
          onPress={onResend}
        >
          <Text style={styles.actionText}>
            {resending ? "Resending Email..." : "Resend Parent Email"}
          </Text>
        </TouchableOpacity>
      ) : null}
    </View>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    box: {
      borderRadius: 12,
      borderWidth: 1,
      padding: spacing.sm,
      marginBottom: spacing.md,
    },
    sentBox: { backgroundColor: colors.successBg, borderColor: colors.successBorder },
    warnBox: { backgroundColor: colors.warningBg, borderColor: colors.warningBorder },
    failBox: { backgroundColor: colors.dangerBg, borderColor: colors.dangerBorder },
    title: { fontSize: 14, fontWeight: "700", color: colors.text, marginBottom: 4 },
    line: { fontSize: 13, color: colors.text, marginTop: 2 },
    boldLine: { fontWeight: "700" },
    reason: { fontSize: 12, color: colors.textMuted, marginTop: 4 },
    actionBtn: {
      marginTop: 8,
      alignSelf: "flex-start",
      backgroundColor: colors.primary,
      paddingHorizontal: 12,
      paddingVertical: 7,
      borderRadius: 8,
    },
    disabledBtn: { opacity: 0.6 },
    actionText: { color: "#FFFFFF", fontSize: 12, fontWeight: "700" },
  });
