import React, { useEffect, useMemo, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import {
  clearConfiguredHttpsApiUrl,
  getApiBaseUrl,
  hydrateApiBaseUrl,
  isBuildTimeHttpsConfigured,
  pingBackendHealth,
  setConfiguredHttpsApiUrl,
} from "@/api/client";
import { Card, LabeledInput, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { AuthStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";

type Props = NativeStackScreenProps<AuthStackParamList, "RoleSelect">;

export function RoleSelectScreen({ navigation }: Props) {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [serverUrl, setServerUrl] = useState("");
  const [activeUrl, setActiveUrl] = useState("");
  const [showServerConfig, setShowServerConfig] = useState(false);
  const [checkingServer, setCheckingServer] = useState(false);
  const [serverStatus, setServerStatus] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      const current = await hydrateApiBaseUrl();
      setActiveUrl(current);
      if (current) {
        setServerUrl(current);
      } else {
        setShowServerConfig(true);
      }
    })();
  }, []);

  const handleSaveAndVerifyServer = async () => {
    setServerError(null);
    setServerStatus(null);
    setCheckingServer(true);
    try {
      const normalized = await setConfiguredHttpsApiUrl(serverUrl);
      const reachable = await pingBackendHealth(6000, normalized);
      setActiveUrl(normalized);
      setServerUrl(normalized);
      if (reachable) {
        setServerStatus(`Connected cleanly to ${normalized}`);
        setShowServerConfig(false);
      } else {
        setServerError(
          `Saved ${normalized}, but /health did not respond. Verify your HTTPS FastAPI deployment is online.`
        );
      }
    } catch (err: any) {
      setServerError(err?.message || "Invalid HTTPS backend URL.");
    } finally {
      setCheckingServer(false);
    }
  };

  const handleResetServer = async () => {
    await clearConfiguredHttpsApiUrl();
    const cur = getApiBaseUrl();
    setActiveUrl(cur);
    setServerUrl(cur);
    setServerError(null);
    setServerStatus(null);
  };

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.container} showsVerticalScrollIndicator={false}>
        <Text style={styles.brand}>EyeLock StudyGuard</Text>
        <Text style={styles.subtitle}>
          AI-powered study monitoring, adaptive exam planning, and parent progress reporting.
        </Text>

        <Card>
          <Text style={styles.roleTitle}>Student Portal</Text>
          <Text style={styles.roleDesc}>
            Plan exams, chat with your AI Llama tutor, run focus-monitored study sessions, and track your performance.
          </Text>
          <PrimaryButton
            title="Continue as Student"
            onPress={() => navigation.navigate("StudentAuth")}
          />
        </Card>

        <Card>
          <Text style={styles.roleTitle}>Parent Portal</Text>
          <Text style={styles.roleDesc}>
            Link your student account, view verified study reports, quiz results, weak topics, and automated email summaries.
          </Text>
          <PrimaryButton
            title="Continue as Parent"
            variant="secondary"
            onPress={() => navigation.navigate("ParentAuth")}
          />
        </Card>

        <Card>
          <View style={styles.serverHeader}>
            <Text style={styles.serverTitle}>Backend Server (HTTPS)</Text>
            <TouchableOpacity onPress={() => setShowServerConfig((v) => !v)}>
              <Text style={styles.linkText}>
                {showServerConfig ? "Hide" : activeUrl ? "Change" : "Configure"}
              </Text>
            </TouchableOpacity>
          </View>
          <Text style={styles.serverMeta}>
            {activeUrl
              ? `Configured: ${activeUrl}${isBuildTimeHttpsConfigured() ? " (Embedded)" : ""}`
              : "No public HTTPS backend URL configured yet. Enter your deployed FastAPI HTTPS URL before signing in."}
          </Text>

          {serverStatus ? <Text style={styles.serverOk}>{serverStatus}</Text> : null}
          {serverError ? <Text style={styles.serverErr}>{serverError}</Text> : null}

          {showServerConfig && (
            <View style={{ marginTop: spacing.sm }}>
              <LabeledInput
                label="Public HTTPS FastAPI URL"
                value={serverUrl}
                onChangeText={setServerUrl}
                autoCapitalize="none"
                autoCorrect={false}
                placeholder="https://api.your-domain.com/api/v1"
              />
              <PrimaryButton
                title="Save & Test Connection"
                variant="secondary"
                loading={checkingServer}
                onPress={handleSaveAndVerifyServer}
              />
              {activeUrl && !isBuildTimeHttpsConfigured() ? (
                <TouchableOpacity onPress={handleResetServer} style={{ marginTop: spacing.sm }}>
                  <Text style={[styles.linkText, { color: colors.danger, textAlign: "center" }]}>
                    Clear Saved Server URL
                  </Text>
                </TouchableOpacity>
              ) : null}
            </View>
          )}
        </Card>
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    container: { flexGrow: 1, padding: spacing.lg, justifyContent: "center" },
    brand: { fontSize: 28, fontWeight: "800", color: colors.primary, marginBottom: 8 },
    subtitle: { fontSize: 15, color: colors.textMuted, marginBottom: spacing.xl, lineHeight: 22 },
    roleTitle: { fontSize: 18, fontWeight: "700", color: colors.text, marginBottom: 6 },
    roleDesc: { fontSize: 14, color: colors.textMuted, marginBottom: spacing.md, lineHeight: 20 },
    serverHeader: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      marginBottom: 4,
    },
    serverTitle: { fontSize: 14, fontWeight: "700", color: colors.text },
    serverMeta: { fontSize: 12, color: colors.textMuted, lineHeight: 18 },
    linkText: { fontSize: 12, fontWeight: "700", color: colors.primary },
    serverOk: { fontSize: 12, fontWeight: "600", color: colors.success, marginTop: 6 },
    serverErr: { fontSize: 12, fontWeight: "600", color: colors.danger, marginTop: 6 },
  });
