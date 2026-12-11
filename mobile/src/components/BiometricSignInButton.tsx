import React, { useEffect, useState } from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import {
  getBiometricAvailability,
  getBiometricConfig,
} from "@/services/biometrics";
import { UserRole } from "@/types/api";

export function BiometricSignInButton({
  role,
  onError,
}: {
  role: UserRole;
  onError: (msg: string) => void;
}) {
  const { loginWithBiometrics } = useAuth();
  const { colors } = useTheme();
  const [readyLabel, setReadyLabel] = useState<string | null>(null);
  const [maskedEmail, setMaskedEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      const [avail, cfg] = await Promise.all([getBiometricAvailability(), getBiometricConfig()]);
      if (!active) return;
      if (avail.supported && avail.enrolled && cfg.enabled && cfg.role === role) {
        setReadyLabel(avail.label);
        setMaskedEmail(cfg.maskedEmail);
      } else {
        setReadyLabel(null);
      }
    })();
    return () => {
      active = false;
    };
  }, [role]);

  if (!readyLabel) return null;

  const triggerBiometric = async () => {
    setBusy(true);
    try {
      await loginWithBiometrics(role);
    } catch (err: any) {
      onError(err?.message || "Biometric sign-in failed. Use your password instead.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.wrap}>
      <TouchableOpacity
        disabled={busy}
        onPress={triggerBiometric}
        style={[
          styles.btn,
          { borderColor: colors.primary, backgroundColor: colors.surfaceAlt },
          busy && { opacity: 0.6 },
        ]}
      >
        <Ionicons name="finger-print-outline" size={20} color={colors.primary} />
        <View style={{ flex: 1 }}>
          <Text style={[styles.title, { color: colors.primary }]}>
            {busy ? "Verifying..." : `Sign in with ${readyLabel}`}
          </Text>
          {maskedEmail ? (
            <Text style={[styles.sub, { color: colors.textMuted }]}>Account: {maskedEmail}</Text>
          ) : null}
        </View>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { marginTop: 10 },
  btn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    borderWidth: 1.5,
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 11,
  },
  title: { fontSize: 14, fontWeight: "700" },
  sub: { fontSize: 11, marginTop: 1 },
});
