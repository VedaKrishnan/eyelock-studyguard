import React, { useEffect, useMemo, useState } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { BiometricSignInButton } from "@/components/BiometricSignInButton";
import { ForgotPasswordCard } from "@/components/ForgotPasswordCard";
import { Card, ErrorBanner, LabeledInput, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export function StudentAuthScreen() {
  const {
    loginStudent,
    registerStudent,
    verifyStudentRegistrationOtp,
    resendStudentRegistrationOtp,
    resendStudentVerification,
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

  const [pendingLoginVerification, setPendingLoginVerification] = useState(false);
  const [forgotPasswordMode, setForgotPasswordMode] = useState(false);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [otpStep, setOtpStep] = useState(false);
  const [otpPending, setOtpPending] = useState(false);
  const [otpDigits, setOtpDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const [otpExpiresAt, setOtpExpiresAt] = useState<number | null>(null);
  const [otpCooldownUntil, setOtpCooldownUntil] = useState<number | null>(null);
  const [clockNow, setClockNow] = useState(Date.now());
  const otpDigitRefs = React.useRef<Array<TextInput | null>>([]);
  const otpCode = otpDigits.join("");

  useEffect(() => {
    if (!otpPending) return;
    const timer = setInterval(() => setClockNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [otpPending]);

  useEffect(() => {
    if (!otpStep) return;
    const timer = setTimeout(() => otpDigitRefs.current[0]?.focus(), 300);
    return () => clearTimeout(timer);
  }, [otpStep]);

  const expirySeconds =
    otpExpiresAt === null ? 0 : Math.max(0, Math.ceil((otpExpiresAt - clockNow) / 1000));
  const resendCooldownSeconds =
    otpCooldownUntil === null
      ? 0
      : Math.max(0, Math.ceil((otpCooldownUntil - clockNow) / 1000));

  const closeOtpModal = () => {
    setOtpStep(false);
    setError(null);
  };

  const handleOtpDigitChange = (index: number, value: string) => {
    const digits = value.replace(/\D/g, "");
    const next = [...otpDigits];
    if (digits.length > 1) {
      for (let offset = 0; offset < digits.length && index + offset < 6; offset += 1) {
        next[index + offset] = digits[offset];
      }
      setOtpDigits(next);
      const nextIndex = index + digits.length;
      if (nextIndex < 6) otpDigitRefs.current[nextIndex]?.focus();
      else otpDigitRefs.current[5]?.blur();
      return;
    }

    next[index] = digits.slice(-1);
    setOtpDigits(next);
    if (next[index] && index < 5) otpDigitRefs.current[index + 1]?.focus();
  };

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
      if (!educationLevel.trim() || !curriculum.trim() || !course.trim()) {
        setError("Please enter your education level, curriculum, and course.");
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
        const response = await registerStudent({
          email: cleanEmail,
          password,
          full_name: cleanName,
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
        });
        setOtpDigits(["", "", "", "", "", ""]);
        setOtpExpiresAt(Date.now() + response.expires_in_seconds * 1000);
        setOtpCooldownUntil(Date.now() + response.cooldown_seconds * 1000);
        setOtpPending(true);
        setOtpStep(true);
        setInfoMsg(response.message);
      }
    } catch (err: any) {
      const msg = err?.message || "Authentication failed";
      setError(msg);
      if (msg.toLowerCase().includes("verify your email")) {
        setPendingLoginVerification(true);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleResendVerification = async () => {
    setError(null);
    setLoading(true);
    try {
      await resendStudentVerification(email.trim().toLowerCase(), password);
      setInfoMsg("Verification email sent. Please check your inbox and verify your email.");
    } catch (err: any) {
      setError(err?.message || "Could not resend the verification email.");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyRegistrationOtp = async () => {
    const cleanEmail = email.trim().toLowerCase();
    if (!/^\d{6}$/.test(otpCode)) {
      setError("Enter the 6-digit code from your email.");
      return;
    }
    if (expirySeconds <= 0) {
      setError("This verification code has expired. Request a new code to continue.");
      return;
    }
    setError(null);
    setLoading(true);
    try {
      await verifyStudentRegistrationOtp(cleanEmail, otpCode, password);
      setInfoMsg("Email verified. Your student account is ready.");
      setOtpStep(false);
      setOtpPending(false);
    } catch (err: any) {
      setError(err?.message || "Could not verify the email code.");
    } finally {
      setLoading(false);
    }
  };

  const handleResendRegistrationOtp = async () => {
    setError(null);
    setLoading(true);
    try {
      const response = await resendStudentRegistrationOtp(email.trim().toLowerCase());
      setInfoMsg(response.message);
      setOtpDigits(["", "", "", "", "", ""]);
      setOtpExpiresAt(Date.now() + response.expires_in_seconds * 1000);
      setOtpCooldownUntil(Date.now() + response.cooldown_seconds * 1000);
    } catch (err: any) {
      setError(err?.message || "Could not resend the verification code.");
    } finally {
      setLoading(false);
    }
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
              ? "Verify Your Email"
              : `Student ${mode === "login" ? "Login" : "Registration"}`}
          </Text>

          {!forgotPasswordMode && !otpPending && (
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

          {pendingLoginVerification && !forgotPasswordMode && !otpPending && (
            <View style={styles.pendingVerifyRow}>
              <PrimaryButton
                title="Resend verification email"
                variant="secondary"
                onPress={handleResendVerification}
                loading={loading}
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
          ) : otpPending && !otpStep ? (
            <Card>
              <Text style={styles.otpDescription}>
                A six-digit verification code was sent to {email.trim().toLowerCase()}.
              </Text>
              <PrimaryButton
                title="Continue Email Verification"
                onPress={() => setOtpStep(true)}
                style={styles.secondaryButton}
              />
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
                title={mode === "login" ? "Sign In as Student" : "Create Account"}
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
      <Modal
        visible={otpStep}
        transparent
        animationType="fade"
        onRequestClose={closeOtpModal}
      >
        <View style={styles.modalBackdrop}>
          <KeyboardAvoidingView
            behavior={Platform.OS === "ios" ? "padding" : undefined}
            style={styles.modalKeyboardAvoiding}
          >
            <View style={styles.modalCard}>
              <TouchableOpacity
                onPress={closeOtpModal}
                accessibilityRole="button"
                accessibilityLabel="Close email verification"
                style={styles.modalClose}
              >
                <Text style={styles.modalCloseText}>Close</Text>
              </TouchableOpacity>
              <Text style={styles.modalTitle}>Verify Your Email</Text>
              <Text style={styles.otpDescription}>
                {infoMsg ||
                  `Enter the six-digit code sent to ${email.trim().toLowerCase()}.`}
              </Text>
              <Text style={styles.digitInputLabel}>6-Digit Email Code</Text>
              <View style={styles.digitsRow}>
                {otpDigits.map((digit, index) => (
                  <TextInput
                    key={index}
                    ref={(ref) => {
                      otpDigitRefs.current[index] = ref;
                    }}
                    value={digit}
                    onChangeText={(value) => handleOtpDigitChange(index, value)}
                    onKeyPress={({ nativeEvent }) => {
                      if (nativeEvent.key === "Backspace" && !otpDigits[index] && index > 0) {
                        otpDigitRefs.current[index - 1]?.focus();
                      }
                    }}
                    accessibilityLabel={`Verification code digit ${index + 1} of 6`}
                    keyboardType="number-pad"
                    maxLength={6}
                    autoComplete={index === 0 ? "one-time-code" : "off"}
                    textContentType={index === 0 ? "oneTimeCode" : "none"}
                    selectTextOnFocus
                    style={styles.digitInput}
                  />
                ))}
              </View>
              <ErrorBanner message={error} />
              <Text style={styles.otpTiming}>
                {expirySeconds > 0
                  ? `Code expires in ${Math.floor(expirySeconds / 60)}:${String(
                      expirySeconds % 60
                    ).padStart(2, "0")}`
                  : "Code expired. Request a new code to continue."}
              </Text>
              <PrimaryButton
                title="Verify OTP"
                onPress={handleVerifyRegistrationOtp}
                loading={loading}
                disabled={otpCode.length !== 6 || expirySeconds <= 0}
              />
              <PrimaryButton
                title={
                  resendCooldownSeconds > 0
                    ? `Resend OTP (${resendCooldownSeconds}s)`
                    : "Resend OTP"
                }
                variant="secondary"
                onPress={handleResendRegistrationOtp}
                loading={loading}
                disabled={resendCooldownSeconds > 0}
                style={styles.secondaryButton}
              />
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>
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
    otpDescription: {
      color: colors.textMuted,
      fontSize: 13,
      lineHeight: 19,
      marginBottom: spacing.md,
    },
    otpTiming: {
      color: colors.textMuted,
      fontSize: 12,
      marginTop: -spacing.xs,
      marginBottom: spacing.md,
    },
    secondaryButton: { marginTop: spacing.sm },
    modalBackdrop: {
      flex: 1,
      justifyContent: "center",
      alignItems: "center",
      padding: spacing.md,
      backgroundColor: "rgba(0, 0, 0, 0.68)",
    },
    modalKeyboardAvoiding: {
      width: "100%",
      alignItems: "center",
    },
    modalCard: {
      width: "100%",
      maxWidth: 420,
      padding: spacing.md,
      borderRadius: 16,
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
    },
    modalClose: {
      alignSelf: "flex-end",
      paddingVertical: spacing.xs,
      paddingHorizontal: spacing.sm,
    },
    modalCloseText: { color: colors.textMuted, fontSize: 14, fontWeight: "600" },
    modalTitle: {
      color: colors.text,
      fontSize: 21,
      fontWeight: "800",
      textAlign: "center",
      marginBottom: spacing.sm,
    },
    digitInputLabel: {
      color: colors.text,
      fontSize: 13,
      fontWeight: "600",
      marginBottom: spacing.xs,
    },
    digitsRow: {
      flexDirection: "row",
      justifyContent: "center",
      gap: 8,
      marginBottom: spacing.md,
    },
    digitInput: {
      flex: 1,
      maxWidth: 48,
      height: 54,
      padding: 0,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: 10,
      backgroundColor: colors.inputBg,
      color: colors.text,
      fontSize: 22,
      fontWeight: "700",
      textAlign: "center",
    },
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
