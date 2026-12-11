import React, { useEffect, useMemo, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { Card, ErrorBanner, LabeledInput, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export function ForgotPasswordCard({
  initialEmail,
  onClose,
  onResetSuccess,
}: {
  initialEmail: string;
  onClose: () => void;
  onResetSuccess: (message: string, emailUsed: string) => void;
}) {
  const { requestForgotPasswordOtp, resetPasswordWithOtp } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [email, setEmail] = useState(initialEmail);
  const [step, setStep] = useState<"request" | "verify">("request");
  const [info, setInfo] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setInterval(() => setCooldown((c) => (c > 0 ? c - 1 : 0)), 1000);
    return () => clearInterval(t);
  }, [cooldown]);

  const sendOtp = async () => {
    const clean = email.trim().toLowerCase();
    if (!clean || !clean.includes("@")) {
      setError("Enter a valid account email address.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await requestForgotPasswordOtp(clean);
      setInfo(res.message);
      setCooldown(res.cooldown_seconds || 60);
      setStep("verify");
    } catch (err: any) {
      setError(err?.message || "Could not send password reset code.");
    } finally {
      setBusy(false);
    }
  };

  const submitReset = async () => {
    const clean = email.trim().toLowerCase();
    const cleanedCode = code.trim();
    if (!/^\d{6}$/.test(cleanedCode)) {
      setError("Enter the 6-digit OTP code from your email.");
      return;
    }
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const msg = await resetPasswordWithOtp(clean, cleanedCode, newPassword);
      onResetSuccess(msg, clean);
    } catch (err: any) {
      setError(err?.message || "Could not reset password.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <Text style={styles.title}>Reset Password via Email OTP</Text>
      <Text style={styles.sub}>
        {step === "request"
          ? "We will send a 6-digit verification code (5-minute expiry) to your registered email."
          : info || "Enter the 6-digit code and choose a new password."}
      </Text>
      <ErrorBanner message={error} />

      <LabeledInput
        label="Account Email"
        value={email}
        onChangeText={setEmail}
        autoCapitalize="none"
        keyboardType="email-address"
        editable={step === "request"}
        placeholder="you@example.com"
      />

      {step === "verify" ? (
        <>
          <LabeledInput
            label="6-Digit Reset OTP"
            value={code}
            onChangeText={(txt) => setCode(txt.replace(/\D/g, "").slice(0, 6))}
            keyboardType="number-pad"
            maxLength={6}
            placeholder="e.g., 482910"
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
            value={confirmPassword}
            onChangeText={setConfirmPassword}
            secureTextEntry
            placeholder="Re-enter new password"
          />
        </>
      ) : null}

      <View style={styles.btnStack}>
        {step === "request" ? (
          <PrimaryButton title="Send Reset OTP" onPress={sendOtp} loading={busy} />
        ) : (
          <>
            <PrimaryButton title="Reset Password" onPress={submitReset} loading={busy} />
            <PrimaryButton
              title={cooldown > 0 ? `Resend Code (${cooldown}s)` : "Resend Reset Code"}
              variant="secondary"
              disabled={cooldown > 0 || busy}
              onPress={sendOtp}
            />
          </>
        )}
        <PrimaryButton title="Back to Login" variant="outline" disabled={busy} onPress={onClose} />
      </View>
    </Card>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    title: { fontSize: 18, fontWeight: "700", color: colors.text, marginBottom: 4 },
    sub: { fontSize: 13, color: colors.textMuted, lineHeight: 19, marginBottom: spacing.md },
    btnStack: { gap: 10, marginTop: spacing.xs },
  });
