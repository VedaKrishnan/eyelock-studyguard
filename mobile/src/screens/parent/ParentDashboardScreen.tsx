import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { apiRequest } from "@/api/client";
import { FirebaseNotificationCard } from "@/components/FirebaseNotificationCard";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import { ParentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import { ParentStudentOverview } from "@/types/api";

export function ParentDashboardScreen() {
  const { user, logout } = useAuth();
  const navigation = useNavigation<NativeStackNavigationProp<ParentStackParamList>>();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [students, setStudents] = useState<ParentStudentOverview[]>([]);
  const [linkCode, setLinkCode] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [linking, setLinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lastFetchRef = useRef<number>(0);

  const loadStudents = useCallback(async (isRefresh = false, force = false) => {
    if (!force && !isRefresh && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < 30_000) {
      return;
    }
    if (isRefresh) setRefreshing(true);
    else if (lastFetchRef.current === 0) setLoading(true);
    setError(null);
    try {
      const list = await apiRequest<ParentStudentOverview[]>("/parent/students");
      setStudents(list);
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load linked students");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadStudents(false, false);
    }, [loadStudents])
  );

  const linkStudent = async () => {
    if (!linkCode.trim()) return;
    setLinking(true);
    setError(null);
    try {
      await apiRequest("/parent/link-student", {
        method: "POST",
        body: { student_link_code: linkCode.trim().toUpperCase() },
      });
      setLinkCode("");
      await loadStudents(true);
    } catch (err: any) {
      setError(err?.message || "Could not link student account");
    } finally {
      setLinking(false);
    }
  };

  return (
    <SafeAreaView style={styles.safe} edges={["left", "right", "bottom"]}>
      <ScrollView
        contentContainerStyle={styles.scroll}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={() => loadStudents(true)} />
        }
      >
        <Text style={styles.heading}>Parent Dashboard</Text>
        <Text style={styles.sub}>Signed in as {user?.full_name} ({user?.email})</Text>

        <OfflineBanner />
        <ErrorBanner message={error} onRetry={() => loadStudents()} />

        <Card>
          <Text style={styles.sectionTitle}>Link a Student Account</Text>
          <LabeledInput
            label="Student Link Code"
            value={linkCode}
            onChangeText={setLinkCode}
            autoCapitalize="characters"
            placeholder="e.g., EL-A1B2C3"
          />
          <PrimaryButton
            title="Link Student"
            variant="secondary"
            loading={linking}
            onPress={linkStudent}
          />
        </Card>

        {loading && students.length === 0 ? (
          <LoadingState label="Loading student reports..." />
        ) : students.length === 0 ? (
          <Card>
            <Text style={styles.muted}>
              No students linked yet. Ask your student for the Parent Link Code shown on their Profile screen.
            </Text>
          </Card>
        ) : (
          students.map((st) => (
            <TouchableOpacity
              key={st.student_id}
              activeOpacity={0.85}
              onPress={() =>
                navigation.navigate("StudentReportDetail", {
                  studentId: st.student_id,
                  studentName: st.full_name,
                })
              }
            >
              <Card>
                <Text style={styles.studentName}>{st.full_name}</Text>
                <Text style={styles.muted}>
                  {st.education_level || "Student"} • {st.curriculum || "General"}
                </Text>
                <View style={styles.statsRow}>
                  <Text style={styles.statText}>Sessions: {st.total_sessions}</Text>
                  <Text style={styles.statText}>
                    Time: {Math.round(st.total_study_minutes)}m
                  </Text>
                  <Text style={styles.statText}>
                    Att:{" "}
                    {st.average_attention_score !== null
                      ? `${Math.round(st.average_attention_score)}%`
                      : "—"}
                  </Text>
                  <Text style={styles.statText}>
                    Quiz:{" "}
                    {st.average_quiz_percentage !== null
                      ? `${Math.round(st.average_quiz_percentage)}%`
                      : "—"}
                  </Text>
                </View>
                <Text style={styles.viewLink}>Tap to view full report & email logs →</Text>
              </Card>
            </TouchableOpacity>
          ))
        )}

        <FirebaseNotificationCard role="parent" />

        <Card>
          <Text style={styles.sectionTitle}>Account Security &amp; Biometrics</Text>
          <PrimaryButton
            title="Biometrics, Password & Sessions"
            variant="outline"
            onPress={() => navigation.navigate("AccountSecurity")}
          />
        </Card>

        <PrimaryButton title="Sign Out" variant="danger" onPress={logout} />
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 24, fontWeight: "800", color: colors.text },
    sub: { fontSize: 13, color: colors.textMuted, marginBottom: spacing.md },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 8 },
    muted: { fontSize: 13, color: colors.textMuted },
    studentName: { fontSize: 18, fontWeight: "800", color: colors.primary },
    statsRow: {
      flexDirection: "row",
      flexWrap: "wrap",
      gap: 12,
      marginTop: 10,
      marginBottom: 8,
    },
    statText: { fontSize: 13, fontWeight: "600", color: colors.text },
    viewLink: { fontSize: 13, fontWeight: "700", color: colors.accent },
  });
