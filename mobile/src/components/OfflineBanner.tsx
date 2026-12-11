import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useNetwork } from "@/context/NetworkContext";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

type BannerStyles = ReturnType<typeof createStyles>;
const styleCache = new WeakMap<ThemePalette, BannerStyles>();

function getStyles(colors: ThemePalette): BannerStyles {
  let cached = styleCache.get(colors);
  if (!cached) {
    cached = createStyles(colors);
    styleCache.set(colors, cached);
  }
  return cached;
}

export const OfflineBanner = React.memo(function OfflineBanner() {
  const { isOnline, pendingItems, syncing, lastSyncError, syncNow, checkConnection } = useNetwork();
  const { colors } = useTheme();
  const styles = getStyles(colors);

  if (isOnline && pendingItems.length === 0) {
    return null;
  }

  return (
    <View style={[styles.banner, !isOnline ? styles.offlineBg : styles.pendingBg]}>
      <View style={styles.leftRow}>
        <Ionicons
          name={!isOnline ? "cloud-offline-outline" : "sync-outline"}
          size={18}
          color={!isOnline ? colors.dangerText : colors.warningText}
        />
        <View style={{ flex: 1 }}>
          <Text style={[styles.title, !isOnline ? styles.offlineText : styles.pendingText]}>
            {!isOnline
              ? "Offline — Connection Unavailable"
              : `${pendingItems.length} Unsynchronized Change(s)`}
          </Text>
          <Text style={styles.sub}>
            {pendingItems.length > 0
              ? `${pendingItems.length} local item(s) saved and NOT synced to server yet.`
              : "Changes will be preserved locally until backend connection returns."}
          </Text>
          {lastSyncError ? (
            <Text style={styles.sub} numberOfLines={1}>
              Last error: {lastSyncError}
            </Text>
          ) : null}
        </View>
      </View>

      <TouchableOpacity
        disabled={syncing}
        onPress={isOnline ? syncNow : checkConnection}
        style={[styles.btn, syncing && { opacity: 0.6 }]}
      >
        <Text style={styles.btnText}>
          {syncing ? "Syncing..." : isOnline ? "Sync Now" : "Retry"}
        </Text>
      </TouchableOpacity>
    </View>
  );
});

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    banner: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 10,
      borderRadius: 12,
      borderWidth: 1,
      padding: spacing.sm,
      marginBottom: spacing.md,
    },
    offlineBg: {
      backgroundColor: colors.dangerBg,
      borderColor: colors.dangerBorder,
    },
    pendingBg: {
      backgroundColor: colors.warningBg,
      borderColor: colors.warningBorder,
    },
    leftRow: {
      flex: 1,
      flexDirection: "row",
      alignItems: "center",
      gap: 8,
    },
    title: {
      fontSize: 13,
      fontWeight: "700",
    },
    offlineText: { color: colors.dangerText },
    pendingText: { color: colors.warningText },
    sub: {
      fontSize: 11,
      color: colors.textMuted,
      marginTop: 2,
    },
    btn: {
      backgroundColor: colors.primary,
      paddingHorizontal: 12,
      paddingVertical: 7,
      borderRadius: 8,
    },
    btnText: {
      color: "#FFFFFF",
      fontSize: 12,
      fontWeight: "700",
    },
  });
