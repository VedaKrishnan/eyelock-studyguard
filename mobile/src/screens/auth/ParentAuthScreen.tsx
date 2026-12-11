import React, { useMemo, useState } from "react";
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
import { BiometricSignInButton } from "@/components/BiometricSignInButton";
import { ForgotPasswordCard } from "@/components/ForgotPasswordCard";
import { Card, ErrorBanner, LabeledInput, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export function ParentAuthScreen() {
  const { loginParent, registerParent } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [studentLinkCode, setStudentLinkCode] = useState("");
  const [relationshipLabel, setRelationshipLabel] = useState("Parent");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [forgotPasswordMode, setForgotPasswordMode] = useState(false);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const submit = async () => {
    const cleanEmail = email.trim();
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
    setLoading(true);
    try {
      if (mode === "login") {
        await loginParent(cleanEmail, password);
      } else {
        await registerParent({
          email: cleanEmail,
          password,
          full_name: cleanName,
          student_link_code: studentLinkCode.trim() || undefined,
          relationship_label: relationshipLabel.trim() || "Parent",
        });
      }
    } catch (err: any) {
      setError(err?.message || "Authentication failed");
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
              : `Parent ${mode === "login" ? "Login" : "Registration"}`}
          </Text>
          {!forgotPasswordMode && (
            <View style={styles.switchRow}>
              <TouchableOpacity
                onPress={() => {
                  setMode("login");
                  setError(null);
                  setInfoMsg(null);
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
          ) : (
            <Card>
            {mode === "register" && (
              <LabeledInput
                label="Full Name"
                value={fullName}
                onChangeText={setFullName}
                placeholder="e.g., Priya Patel"
              />
            )}
            <LabeledInput
              label="Parent Email (receives automated reports)"
              value={email}
              onChangeText={setEmail}
              autoCapitalize="none"
              keyboardType="email-address"
              placeholder="parent@example.com"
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
                  label="Student Link Code (optional — can also link later)"
                  value={studentLinkCode}
                  onChangeText={setStudentLinkCode}
                  autoCapitalize="characters"
                  placeholder="e.g., EL-A1B2C3"
                />
                <LabeledInput
                  label="Relationship"
                  value={relationshipLabel}
                  onChangeText={setRelationshipLabel}
                  placeholder="Parent / Guardian"
                />
              </>
            )}
            <PrimaryButton
              title={mode === "login" ? "Sign In as Parent" : "Create Parent Account"}
              variant="secondary"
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
                <BiometricSignInButton role="parent" onError={(msg) => setError(msg)} />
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
    tabActive: { backgroundColor: colors.accent, borderColor: colors.accent },
    tabText: { fontWeight: "600", color: colors.textMuted },
    tabTextActive: { color: "#FFFFFF" },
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
