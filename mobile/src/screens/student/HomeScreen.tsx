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
import { ApiError, apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useNetwork } from "@/context/NetworkContext";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { syncLocalSmartStudyReminders } from "@/services/notifications";
import {
  ActiveSessionCheckpoint,
  clearActiveSessionCheckpoint,
  enqueueSessionEndSync,
  enqueueTaskStatusSync,
  getActiveSessionCheckpoint,
} from "@/services/offlineSync";
import { spacing, ThemePalette } from "@/theme/tokens";
import { HomeDashboard, StreakAndAchievements, StudyTask } from "@/types/api";

const TodoComposer = React.memo(function TodoComposer({
  adding,
  onAdd,
  rowStyle,
  btnStyle,
}: {
  adding: boolean;
  onAdd: (title: string) => Promise<boolean>;
  rowStyle: any;
  btnStyle: any;
}) {
  const [title, setTitle] = useState("");
  const handleAdd = useCallback(async () => {
    const trimmed = title.trim();
    if (!trimmed || adding) return;
    const ok = await onAdd(trimmed);
    if (ok) setTitle("");
  }, [adding, onAdd, title]);

  return (
    <View style={rowStyle}>
      <View style={{ flex: 1 }}>
        <LabeledInput
          label="Quick To-Do"
          value={title}
          onChangeText={setTitle}
          placeholder="e.g., Solve 10 calculus problems"
          containerStyle={{ marginBottom: 0 }}
        />
      </View>
      <PrimaryButton
        title="Add"
        onPress={handleAdd}
        loading={adding}
        style={btnStyle}
      />
    </View>
  );
});

export function HomeScreen() {
  const { colors } = useTheme();
  const { refreshPendingQueue, syncNow } = useNetwork();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const navigation = useNavigation<NativeStackNavigationProp<StudentStackParamList>>();
  const [data, setData] = useState<HomeDashboard | null>(null);
  const [streaks, setStreaks] = useState<StreakAndAchievements | null>(null);
  const [checkpoint, setCheckpoint] = useState<ActiveSessionCheckpoint | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [addingTodo, setAddingTodo] = useState(false);
  const lastFetchRef = useRef<number>(0);
  const lastReminderSyncRef = useRef<number>(0);

  const loadDashboard = useCallback(async (isRefresh = false, force = false) => {
    if (!force && !isRefresh && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < 30_000) {
      const cpOnly = await getActiveSessionCheckpoint();
      setCheckpoint(cpOnly);
      return;
    }
    if (isRefresh) setRefreshing(true);
    else if (lastFetchRef.current === 0) setLoading(true);
    setError(null);
    try {
      const [res, streakRes, cp] = await Promise.all([
        apiRequest<HomeDashboard>("/student/home"),
        apiRequest<StreakAndAchievements>("/analytics/streaks").catch(() => null),
        getActiveSessionCheckpoint(),
      ]);
      setData(res);
      if (streakRes) setStreaks(streakRes);
      setCheckpoint(cp);
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load home dashboard");
      const cp = await getActiveSessionCheckpoint();
      setCheckpoint(cp);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadDashboard(false, false);
      if (Date.now() - lastReminderSyncRef.current > 300_000) {
        lastReminderSyncRef.current = Date.now();
        syncLocalSmartStudyReminders().catch(() => {});
      }
    }, [loadDashboard])
  );

  const recoverOfflineCheckpoint = async () => {
    if (!checkpoint) return;
    await enqueueSessionEndSync({
      sessionId: checkpoint.session.id,
      chapterName: checkpoint.session.chapter_name,
      actualDurationSeconds: checkpoint.elapsedSeconds,
      aborted: false,
    });
    await clearActiveSessionCheckpoint();
    setCheckpoint(null);
    await refreshPendingQueue();
    await syncNow();
    await loadDashboard(true);
  };

  const toggleTodo = async (task: StudyTask) => {
    const nextStatus = task.status === "completed" ? "pending" : "completed";
    try {
      await apiRequest(`/student/tasks/${task.id}`, {
        method: "PATCH",
        body: { status: nextStatus },
      });
      await loadDashboard(true);
    } catch (err: any) {
      if (err instanceof ApiError && (err.status === 0 || err.status === 408)) {
        await enqueueTaskStatusSync({
          taskId: task.id,
          title: task.title,
          status: nextStatus,
        });
        await refreshPendingQueue();
        setData((prev) =>
          prev
            ? {
                ...prev,
                daily_todos: prev.daily_todos.map((t) =>
                  t.id === task.id ? { ...t, status: nextStatus } : t
                ),
              }
            : prev
        );
        return;
      }
      setError(err?.message || "Could not update task");
    }
  };

  const addTodo = useCallback(
    async (title: string): Promise<boolean> => {
      if (!title.trim() || !data) return false;
      setAddingTodo(true);
      try {
        await apiRequest("/student/tasks", {
          method: "POST",
          body: {
            title: title.trim(),
            scheduled_date: data.today,
            planned_duration_minutes: 30,
            is_todo: true,
          },
        });
        await loadDashboard(true, true);
        return true;
      } catch (err: any) {
        setError(err?.message || "Could not add to-do");
        return false;
      } finally {
        setAddingTodo(false);
      }
    },
    [data, loadDashboard]
  );

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <ScrollView
        contentContainerStyle={styles.scroll}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={() => loadDashboard(true)} />
        }
      >
        <Text style={styles.heading}>Today's Study Hub</Text>
        <OfflineBanner />
        <ErrorBanner message={error} onRetry={() => loadDashboard()} />

        {checkpoint ? (
          <Card style={styles.checkpointCard}>
            <Text style={styles.sectionTitle}>Unfinished Study Session Preserved</Text>
            <Text style={styles.emptyText}>
              {checkpoint.session.chapter_name} • {Math.round(checkpoint.elapsedSeconds / 60)}m recorded locally (not finalized on server).
            </Text>
            <View style={{ marginTop: 8 }}>
              <PrimaryButton
                title="Save & Sync Preserved Session"
                variant="secondary"
                onPress={recoverOfflineCheckpoint}
              />
            </View>
          </Card>
        ) : null}

        {loading && !data ? (
          <LoadingState label="Loading your study dashboard..." />
        ) : data ? (
          <>
            <Card style={styles.heroCard}>
              <Text style={styles.heroTitle}>Ready for Deep Focus?</Text>
              <Text style={styles.heroSub}>
                Studied today: {data.total_today_minutes_studied} min • Completed to-dos:{" "}
                {data.completed_today_count}/{data.daily_todos.length} • Upcoming exams:{" "}
                {data.upcoming_exams_count}
              </Text>
              <View style={{ gap: 10 }}>
                <PrimaryButton
                  title="Start Study Session"
                  variant="secondary"
                  onPress={() => navigation.navigate("StudySetup")}
                />
                <PrimaryButton
                  title="Topic Quizzes & Review"
                  variant="primary"
                  onPress={() => navigation.navigate("Quiz")}
                />
              </View>
            </Card>

            {streaks ? (
              <Card>
                <View style={styles.streakHeader}>
                  <Text style={styles.sectionTitle}>Study Streak &amp; Goals</Text>
                  <Text style={styles.streakBadge}>
                    {streaks.current_streak_days} Day Streak
                  </Text>
                </View>
                <Text style={styles.emptyText}>
                  Daily Goal: {streaks.today_study_minutes}/{streaks.daily_goal_minutes} min (
                  {Math.round(streaks.daily_goal_progress_pct)}%) • Weekly:{" "}
                  {streaks.weekly_study_minutes}/{streaks.weekly_goal_minutes} min • Best Streak:{" "}
                  {streaks.longest_streak_days}d
                </Text>
                <View style={styles.progressTrack}>
                  <View
                    style={[
                      styles.progressFill,
                      { width: `${Math.min(100, Math.max(0, streaks.daily_goal_progress_pct))}%` },
                    ]}
                  />
                </View>
              </Card>
            ) : null}

            <Card>
              <Text style={styles.sectionTitle}>Daily To-Do List ({data.today})</Text>
              <TodoComposer
                adding={addingTodo}
                onAdd={addTodo}
                rowStyle={styles.addRow}
                btnStyle={styles.addBtn}
              />

              {data.daily_todos.length === 0 ? (
                <Text style={styles.emptyText}>
                  No to-do items scheduled for today. Add one above or generate a study plan in Exam Planner.
                </Text>
              ) : (
                data.daily_todos.map((item) => {
                  const done = item.status === "completed";
                  return (
                    <TouchableOpacity
                      key={item.id}
                      onPress={() => toggleTodo(item)}
                      style={styles.taskRow}
                    >
                      <View style={[styles.checkbox, done && styles.checkboxDone]}>
                        {done && <Text style={styles.checkmark}>✓</Text>}
                      </View>
                      <View style={{ flex: 1 }}>
                        <Text style={[styles.taskTitle, done && styles.taskTitleDone]}>
                          {item.title}
                        </Text>
                        <Text style={styles.taskMeta}>
                          {item.planned_duration_minutes} min • {item.status}
                        </Text>
                      </View>
                    </TouchableOpacity>
                  );
                })
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Upcoming Study Tasks</Text>
              {data.upcoming_tasks.length === 0 ? (
                <Text style={styles.emptyText}>
                  No upcoming tasks. Create subjects, topics, and exams in Exam Planner to generate a schedule.
                </Text>
              ) : (
                data.upcoming_tasks.map((task) => (
                  <View key={task.id} style={styles.upcomingItem}>
                    <Text style={styles.taskTitle}>{task.title}</Text>
                    <Text style={styles.taskMeta}>
                      Date: {task.scheduled_date} • {task.planned_duration_minutes} min • Priority{" "}
                      {Math.round(task.priority_score)}
                    </Text>
                  </View>
                ))
              )}
            </Card>
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 24, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    heroCard: { backgroundColor: colors.heroCardBg, borderColor: colors.heroCardBg },
    heroTitle: { fontSize: 20, fontWeight: "800", color: "#FFFFFF", marginBottom: 4 },
    heroSub: { fontSize: 13, color: colors.heroCardSub, marginBottom: spacing.md, lineHeight: 19 },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: spacing.sm },
    addRow: { flexDirection: "row", alignItems: "flex-end", gap: 8, marginBottom: spacing.md },
    addBtn: { paddingHorizontal: 16 },
    emptyText: { fontSize: 13, color: colors.textMuted, lineHeight: 19 },
    taskRow: {
      flexDirection: "row",
      alignItems: "center",
      paddingVertical: 10,
      borderTopWidth: 1,
      borderTopColor: colors.border,
      gap: 10,
    },
    checkbox: {
      width: 22,
      height: 22,
      borderRadius: 6,
      borderWidth: 2,
      borderColor: colors.primary,
      alignItems: "center",
      justifyContent: "center",
    },
    checkboxDone: { backgroundColor: colors.success, borderColor: colors.success },
    checkmark: { color: "#FFFFFF", fontWeight: "800", fontSize: 13 },
    taskTitle: { fontSize: 15, fontWeight: "600", color: colors.text },
    taskTitleDone: { textDecorationLine: "line-through", color: colors.textMuted },
    taskMeta: { fontSize: 12, color: colors.textMuted, marginTop: 2 },
    upcomingItem: {
      paddingVertical: 8,
      borderTopWidth: 1,
      borderTopColor: colors.border,
    },
    checkpointCard: {
      backgroundColor: colors.warningBg,
      borderColor: colors.warningBorder,
    },
    streakHeader: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      gap: 8,
    },
    streakBadge: {
      fontSize: 12,
      fontWeight: "800",
      color: colors.successText,
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      borderRadius: 12,
      paddingHorizontal: 10,
      paddingVertical: 3,
    },
    progressTrack: {
      height: 8,
      borderRadius: 6,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
      overflow: "hidden",
      marginTop: 8,
    },
    progressFill: { height: "100%", backgroundColor: colors.accent },
  });
