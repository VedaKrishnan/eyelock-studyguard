import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { getStoredToken } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LabeledInput, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import {
  BiometricAvailability,
  clearBiometricLogin,
  enableBiometricLogin,
  getBiometricAvailability,
  getBiometricConfig,
} from "@/services/biometrics";
import { spacing, ThemePalette } from "@/theme/tokens";

export function AccountSecurityScreen() {
  const { user, changePassword, logoutAllDevices, deleteAccount } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [bioAvail, setBioAvail] = useState<BiometricAvailability>({
    supported: false,
    enrolled: false,
    types: [],
    label: "Biometric Unlock",
  });
  const [bioEnabled, setBioEnabled] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [changingPw, setChangingPw] = useState(false);

  const [deletePassword, setDeletePassword] = useState("");
  const [deletePhrase, setDeletePhrase] = useState("");
  const [deleting, setDeleting] = useState(false);

  const [busyAllLogout, setBusyAllLogout] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadBiometricState = useCallback(async () => {
    const [avail, cfg] = await Promise.all([getBiometricAvailability(), getBiometricConfig()]);
    setBioAvail(avail);
    setBioEnabled(Boolean(cfg.enabled && user && cfg.role === user.role));
  }, [user]);

  useEffect(() => {
    loadBiometricState();
  }, [loadBiometricState]);

  const toggleBiometrics = async (next: boolean) => {
    if (!user) return;
    setError(null);
    setStatusMsg(null);
    if (next) {
      if (!bioAvail.supported || !bioAvail.enrolled) {
        setError("Enroll a fingerprint or face lock in your Android device settings first.");
        return;
      }
      const token = await getStoredToken();
      if (!token) {
        setError("Active login session required to enable biometric unlock.");
        return;
      }
      await enableBiometricLogin(token, user.role, user.email);
      setBioEnabled(true);
      setStatusMsg(`${bioAvail.label} enabled for quick future sign-in.`);
    } else {
      await clearBiometricLogin();
      setBioEnabled(false);
      setStatusMsg("Biometric sign-in disabled on this device.");
    }
  };

  const handleChangePassword = async () => {
    if (!currentPassword) {
      setError("Enter your current password.");
      return;
    }
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    setChangingPw(true);
    setError(null);
    setStatusMsg(null);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmNewPassword("");
      setStatusMsg("Password updated. All other logged-in devices have been signed out.");
    } catch (err: any) {
      setError(err?.message || "Could not change password");
    } finally {
      setChangingPw(false);
    }
  };

  const handleLogoutAll = () => {
    Alert.alert(
      "Log Out From All Devices",
      "This revokes every active session token and clears biometric quick login on this device.",
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Log Out Everywhere",
          style: "destructive",
          onPress: async () => {
            setBusyAllLogout(true);
            setError(null);
            try {
              await logoutAllDevices();
            } catch (err: any) {
              setError(err?.message || "Could not revoke all sessions");
              setBusyAllLogout(false);
            }
          },
        },
      ]
    );
  };

  const handleDeleteAccount = () => {
    if (!deletePassword) {
      setError("Enter your account password to confirm permanent deletion.");
      return;
    }
    if (deletePhrase.trim().toUpperCase() !== "DELETE") {
      setError("Type DELETE in the confirmation box to delete your account.");
      return;
    }
    Alert.alert(
      "Permanently Delete Account?",
      "This removes your EyeLock StudyGuard account, sessions, tasks, quizzes, and linked records permanently.",
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Delete Permanently",
          style: "destructive",
          onPress: async () => {
            setDeleting(true);
            setError(null);
            try {
              await deleteAccount(deletePassword);
            } catch (err: any) {
              setError(err?.message || "Could not delete account");
              setDeleting(false);
            }
          },
        },
      ]
    );
  };

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Text style={styles.heading}>Account Security</Text>
          <OfflineBanner />
          <ErrorBanner message={error} />
          {statusMsg ? (
            <View style={styles.infoBox}>
              <Text style={styles.infoText}>{statusMsg}</Text>
            </View>
          ) : null}

          <Card>
            <Text style={styles.sectionTitle}>Biometric Sign-In</Text>
            <View style={styles.switchRow}>
              <View style={{ flex: 1, marginRight: 8 }}>
                <Text style={styles.switchLabel}>Enable {bioAvail.label}</Text>
                <Text style={styles.hint}>
                  {bioAvail.supported && bioAvail.enrolled
                    ? "Stores your active session token in Android hardware-backed SecureStore. Password fallback always remains available."
                    : "Not available or no fingerprint/face enrolled on this device."}
                </Text>
              </View>
              <Switch
                value={bioEnabled}
                disabled={!bioAvail.supported || !bioAvail.enrolled}
                onValueChange={toggleBiometrics}
              />
            </View>
          </Card>

          <Card>
            <Text style={styles.sectionTitle}>Change Password</Text>
            <LabeledInput
              label="Current Password"
              value={currentPassword}
              onChangeText={setCurrentPassword}
              secureTextEntry
              placeholder="Enter current password"
            />
            <LabeledInput
              label="New Password"
              value={newPassword}
              onChangeText={setNewPassword}
              secureTextEntry
              placeholder="At least 8 characters"
            />
            <LabeledInput
              label="Confirm New Password"
              value={confirmNewPassword}
              onChangeText={setConfirmNewPassword}
              secureTextEntry
              placeholder="Re-enter new password"
            />
            <PrimaryButton
              title="Update Password"
              onPress={handleChangePassword}
              loading={changingPw}
            />
          </Card>

          <Card>
            <Text style={styles.sectionTitle}>Session Management</Text>
            <Text style={styles.hint}>
              Revoke access tokens on all phones and browsers immediately.
            </Text>
            <View style={{ marginTop: spacing.sm }}>
              <PrimaryButton
                title="Log Out From All Devices"
                variant="outline"
                loading={busyAllLogout}
                onPress={handleLogoutAll}
              />
            </View>
          </Card>

          <Card style={styles.dangerCard}>
            <Text style={styles.dangerTitle}>Delete Account Permanently</Text>
            <Text style={styles.hint}>
              Type DELETE and confirm your password to erase your account and study history.
            </Text>
            <View style={{ marginTop: spacing.sm }}>
              <LabeledInput
                label="Account Password"
                value={deletePassword}
                onChangeText={setDeletePassword}
                secureTextEntry
                placeholder="Enter your password"
              />
              <LabeledInput
                label="Type DELETE to confirm"
                value={deletePhrase}
                onChangeText={setDeletePhrase}
                autoCapitalize="characters"
                placeholder="DELETE"
              />
              <PrimaryButton
                title="Permanently Delete Account"
                variant="danger"
                loading={deleting}
                onPress={handleDeleteAccount}
              />
            </View>
          </Card>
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
    switchRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
    switchLabel: { fontSize: 14, fontWeight: "600", color: colors.text },
    hint: { fontSize: 12, color: colors.textMuted, lineHeight: 18, marginTop: 2 },
    dangerCard: { borderColor: colors.dangerBorder },
    dangerTitle: { fontSize: 16, fontWeight: "700", color: colors.dangerText, marginBottom: 4 },
  });
