import React, { useEffect, useMemo, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { ApiError } from "@/api/client";
import { BiometricSignInButton } from "@/components/BiometricSignInButton";
import { ForgotPasswordCard } from "@/components/ForgotPasswordCard";
import { Card, ErrorBanner, LabeledInput, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export function StudentAuthScreen() {
  const {
    loginStudent,
    requestStudentRegistrationOtp,
    verifyStudentRegistrationOtp,
    resendStudentRegistrationOtp,
  } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [educationLevel, setEducationLevel] = useState("");
  const [curriculum, setCurriculum] = useState("");
  const [course, setCourse] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Student registration email OTP state
  const [otpStep, setOtpStep] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [otpMaskedEmail, setOtpMaskedEmail] = useState("");
  const [otpInfo, setOtpInfo] = useState<string | null>(null);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [pendingLoginVerification, setPendingLoginVerification] = useState(false);
  const [forgotPasswordMode, setForgotPasswordMode] = useState(false);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = setInterval(() => {
      setResendCooldown((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [resendCooldown]);

  const submit = async () => {
    const cleanEmail = email.trim().toLowerCase();
    const cleanName = fullName.trim();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (!password) {
      setError("Please enter your password.");
      return;
    }
    if (mode === "register") {
      if (cleanName.length < 2) {
        setError("Full name must be at least 2 characters.");
        return;
      }
      if (password.length < 8) {
        setError("Password must be at least 8 characters.");
        return;
      }
    }

    setError(null);
    setPendingLoginVerification(false);
    setLoading(true);
    try {
      if (mode === "login") {
        await loginStudent(cleanEmail, password);
      } else {
        const res = await requestStudentRegistrationOtp({
          email: cleanEmail,
          password,
          full_name: cleanName,
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
        });
        setOtpMaskedEmail(res.masked_email);
        setOtpInfo(res.message);
        setOtpCode("");
        setResendCooldown(res.cooldown_seconds || 60);
        setOtpStep(true);
      }
    } catch (err: any) {
      const msg = err?.message || "Authentication failed";
      setError(msg);
      if (err instanceof ApiError && err.status === 403 && msg.toLowerCase().includes("otp")) {
        setPendingLoginVerification(true);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyOtp = async () => {
    const cleanedOtp = otpCode.trim();
    if (!/^\d{6}$/.test(cleanedOtp)) {
      setError("Please enter the 6-digit verification code sent to your email.");
      return;
    }
    setError(null);
    setLoading(true);
    try {
      await verifyStudentRegistrationOtp(email.trim().toLowerCase(), cleanedOtp, password);
    } catch (err: any) {
      setError(err?.message || "OTP verification failed");
    } finally {
      setLoading(false);
    }
  };

  const handleResendOtp = async () => {
    if (resendCooldown > 0) return;
    setError(null);
    setLoading(true);
    try {
      const res = await resendStudentRegistrationOtp(email.trim().toLowerCase());
      setOtpMaskedEmail(res.masked_email);
      setOtpInfo(res.message);
      setResendCooldown(res.cooldown_seconds || 60);
    } catch (err: any) {
      setError(err?.message || "Could not resend OTP");
    } finally {
      setLoading(false);
    }
  };

  const openOtpFromPendingLogin = async () => {
    setError(null);
    setPendingLoginVerification(false);
    setOtpCode("");
    setOtpMaskedEmail(email.trim().toLowerCase());
    setOtpInfo("Enter your 6-digit OTP or tap Resend OTP to receive a fresh verification code.");
    setOtpStep(true);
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
          <Text style={styles.title}>
            {forgotPasswordMode
              ? "Forgot Password"
              : otpStep
              ? "Verify Student Email"
              : `Student ${mode === "login" ? "Login" : "Registration"}`}
          </Text>

          {!otpStep && !forgotPasswordMode && (
            <View style={styles.switchRow}>
              <TouchableOpacity
                onPress={() => {
                  setMode("login");
                  setError(null);
                  setInfoMsg(null);
                  setPendingLoginVerification(false);
                }}
                style={[styles.tab, mode === "login" && styles.tabActive]}
              >
                <Text style={[styles.tabText, mode === "login" && styles.tabTextActive]}>
                  Login
                </Text>
              </TouchableOpacity>
              <TouchableOpacity
                onPress={() => {
                  setMode("register");
                  setError(null);
                  setInfoMsg(null);
                  setPendingLoginVerification(false);
                }}
                style={[styles.tab, mode === "register" && styles.tabActive]}
              >
                <Text style={[styles.tabText, mode === "register" && styles.tabTextActive]}>
                  Register
                </Text>
              </TouchableOpacity>
            </View>
          )}

          {infoMsg ? (
            <View style={styles.infoBanner}>
              <Text style={styles.infoBannerText}>{infoMsg}</Text>
            </View>
          ) : null}

          <ErrorBanner message={error} />

          {pendingLoginVerification && !otpStep && !forgotPasswordMode && (
            <View style={styles.pendingVerifyRow}>
              <PrimaryButton
                title="Enter / Resend Email OTP"
                variant="secondary"
                onPress={openOtpFromPendingLogin}
              />
            </View>
          )}

          {forgotPasswordMode ? (
            <ForgotPasswordCard
              initialEmail={email}
              onClose={() => {
                setForgotPasswordMode(false);
                setError(null);
              }}
              onResetSuccess={(msg, resetEmail) => {
                setEmail(resetEmail);
                setPassword("");
                setForgotPasswordMode(false);
                setMode("login");
                setInfoMsg(msg);
              }}
            />
          ) : otpStep ? (
            <Card>
              <Text style={styles.otpHeading}>6-Digit Email Verification</Text>
              <Text style={styles.otpSubtitle}>
                {otpInfo ||
                  `Enter the 6-digit verification code sent to ${otpMaskedEmail || email.trim()}.`}
              </Text>
              <Text style={styles.otpMeta}>Valid for 5 minutes • Single-use code</Text>
              <LabeledInput
                label="6-Digit OTP Code"
                value={otpCode}
                onChangeText={(txt) => setOtpCode(txt.replace(/\D/g, "").slice(0, 6))}
                keyboardType="number-pad"
                maxLength={6}
                placeholder="e.g., 482910"
              />
              <View style={styles.otpActionStack}>
                <PrimaryButton
                  title="Verify & Activate Account"
                  onPress={handleVerifyOtp}
                  loading={loading}
                />
                <PrimaryButton
                  title={
                    resendCooldown > 0
                      ? `Resend OTP (${resendCooldown}s)`
                      : "Resend OTP"
                  }
                  variant="secondary"
                  disabled={resendCooldown > 0 || loading}
                  onPress={handleResendOtp}
                />
                <PrimaryButton
                  title="Back to Registration"
                  variant="outline"
                  disabled={loading}
                  onPress={() => {
                    setOtpStep(false);
                    setOtpCode("");
                    setError(null);
                  }}
                />
              </View>
            </Card>
          ) : (
            <Card>
              {mode === "register" && (
                <LabeledInput
                  label="Full Name"
                  value={fullName}
                  onChangeText={setFullName}
                  placeholder="e.g., Maya Patel"
                />
              )}
              <LabeledInput
                label="Email"
                value={email}
                onChangeText={setEmail}
                autoCapitalize="none"
                keyboardType="email-address"
                placeholder="student@school.edu"
              />
              <LabeledInput
                label="Password"
                value={password}
                onChangeText={setPassword}
                secureTextEntry
                placeholder="At least 8 characters"
              />
              {mode === "register" && (
                <>
                  <LabeledInput
                    label="Education Level"
                    value={educationLevel}
                    onChangeText={setEducationLevel}
                    placeholder="e.g., Grade 12 / Undergraduate"
                  />
                  <LabeledInput
                    label="Curriculum"
                    value={curriculum}
                    onChangeText={setCurriculum}
                    placeholder="e.g., CBSE / IB / BSc CS"
                  />
                  <LabeledInput
                    label="Course / Stream"
                    value={course}
                    onChangeText={setCourse}
                    placeholder="e.g., Science / Computer Science"
                  />
                </>
              )}
              <PrimaryButton
                title={mode === "login" ? "Sign In as Student" : "Send Verification OTP"}
                onPress={submit}
                loading={loading}
              />
              {mode === "login" && (
                <>
                  <TouchableOpacity
                    onPress={() => {
                      setError(null);
                      setInfoMsg(null);
                      setForgotPasswordMode(true);
                    }}
                    style={styles.forgotLink}
                  >
                    <Text style={styles.forgotText}>Forgot Password?</Text>
                  </TouchableOpacity>
                  <BiometricSignInButton role="student" onError={(msg) => setError(msg)} />
                </>
              )}
            </Card>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.lg, paddingBottom: spacing.xl },
    title: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    switchRow: { flexDirection: "row", gap: 10, marginBottom: spacing.md },
    tab: {
      flex: 1,
      minHeight: 44,
      justifyContent: "center",
      paddingVertical: 10,
      borderRadius: 10,
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
      alignItems: "center",
    },
    tabActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    tabText: { fontWeight: "600", color: colors.textMuted },
    tabTextActive: { color: "#FFFFFF" },
    pendingVerifyRow: { marginBottom: spacing.md },
    otpHeading: { fontSize: 18, fontWeight: "700", color: colors.text, marginBottom: 6 },
    otpSubtitle: { fontSize: 13, color: colors.text, lineHeight: 19, marginBottom: 4 },
    otpMeta: { fontSize: 12, color: colors.textMuted, marginBottom: spacing.md },
    otpActionStack: { gap: 10, marginTop: spacing.xs },
    infoBanner: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      borderRadius: 10,
      padding: spacing.sm,
      marginBottom: spacing.md,
    },
    infoBannerText: { color: colors.successText, fontSize: 13, fontWeight: "600" },
    forgotLink: { alignSelf: "flex-end", marginTop: spacing.sm, paddingVertical: 4 },
    forgotText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  });
