import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useNavigation } from "@react-navigation/native";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { ParentEmailStatusCard } from "@/components/ParentEmailStatusCard";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";
import {
  ExamAttemptOut,
  ExamAttemptResult,
  ExamSchedule,
  ParentEmailNotification,
  PlannerDashboard,
  StudyTask,
  Subject,
  TaskStatus,
  Topic,
} from "@/types/api";

export function PlannerScreen() {
  const navigation = useNavigation<any>();
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [exams, setExams] = useState<ExamSchedule[]>([]);
  const [dashboard, setDashboard] = useState<PlannerDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [selectedSubjectId, setSelectedSubjectId] = useState<string>("");
  const [completedPct, setCompletedPct] = useState("0");
  const [prevMarks, setPrevMarks] = useState("");
  const [difficulty, setDifficulty] = useState("3");
  const [confidence, setConfidence] = useState("3");
  const [revisionsReq, setRevisionsReq] = useState("2");
  const [dailyHours, setDailyHours] = useState("2.5");

  const [topicTitle, setTopicTitle] = useState("");
  const [chapterName, setChapterName] = useState("");
  const [topicMinutes, setTopicMinutes] = useState("45");
  const [topicWeak, setTopicWeak] = useState(false);

  const [examTitle, setExamTitle] = useState("");
  const [examDate, setExamDate] = useState(
    new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10)
  );

  const [mockTitle, setMockTitle] = useState("");
  const [mockScore, setMockScore] = useState("");
  const [mockMax, setMockMax] = useState("100");
  const [mockNotif, setMockNotif] = useState<ParentEmailNotification | null>(null);
  const [lastMockId, setLastMockId] = useState<string | null>(null);
  const [resendingMock, setResendingMock] = useState(false);

  const [examChapter, setExamChapter] = useState("");
  const [activeAttempt, setActiveAttempt] = useState<ExamAttemptOut | null>(null);
  const [examAnswers, setExamAnswers] = useState<Record<string, number>>({});
  const [examResult, setExamResult] = useState<ExamAttemptResult | null>(null);
  const [examStartedAt, setExamStartedAt] = useState<number>(Date.now());
  const [examBusy, setExamBusy] = useState(false);
  const [resendingExam, setResendingExam] = useState(false);
  const lastFetchRef = useRef<number>(0);

  const loadData = useCallback(async (force = true) => {
    if (!force && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < 30_000) {
      return;
    }
    if (lastFetchRef.current === 0) setLoading(true);
    setError(null);
    try {
      const [subjs, tps, exs, dash] = await Promise.all([
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<Topic[]>("/student/topics"),
        apiRequest<ExamSchedule[]>("/planner/exams"),
        apiRequest<PlannerDashboard>("/planner/dashboard"),
      ]);
      setSubjects(subjs);
      setTopics(tps);
      setExams(exs);
      setDashboard(dash);
      setSelectedSubjectId((prev) =>
        prev && subjs.some((s) => s.id === prev) ? prev : subjs[0]?.id || ""
      );
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load exam planner");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadData(false);
    }, [loadData])
  );

  useEffect(() => {
    const subj = subjects.find((s) => s.id === selectedSubjectId);
    if (!subj) return;
    setCompletedPct(String(subj.completed_syllabus_pct ?? 0));
    setPrevMarks(
      subj.previous_exam_marks !== null && subj.previous_exam_marks !== undefined
        ? String(subj.previous_exam_marks)
        : ""
    );
    setDifficulty(String(subj.manual_priority ?? 3));
    setConfidence(String(subj.confidence_rating ?? 3));
    setRevisionsReq(String(subj.revision_required_count ?? 2));
  }, [selectedSubjectId, subjects]);

  const saveSubjectMetrics = async () => {
    if (!selectedSubjectId) return;
    setError(null);
    setActionMsg(null);
    try {
      await apiRequest(`/student/subjects/${selectedSubjectId}`, {
        method: "PATCH",
        body: {
          completed_syllabus_pct: Math.min(100, Math.max(0, Number(completedPct) || 0)),
          previous_exam_marks: prevMarks.trim() ? Number(prevMarks) : null,
          manual_priority: Math.min(5, Math.max(1, parseInt(difficulty, 10) || 3)),
          confidence_rating: Math.min(5, Math.max(1, parseInt(confidence, 10) || 3)),
          revision_required_count: Math.max(0, parseInt(revisionsReq, 10) || 2),
        },
      });
      setActionMsg("Saved subject metrics & updated predictions.");
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Could not update subject preparation details");
    }
  };

  const logMockTest = async () => {
    if (!selectedSubjectId || !mockTitle.trim() || !mockScore.trim()) return;
    setError(null);
    setActionMsg(null);
    try {
      const res = await apiRequest<{
        mock_test: { id: string };
        regenerated_tasks_count: number;
        overall_readiness_score: number;
        parent_email_notification?: ParentEmailNotification | null;
      }>("/planner/mock-tests", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: mockTitle.trim(),
          score: Number(mockScore),
          max_score: Math.max(1, Number(mockMax) || 100),
          auto_regenerate_timetable: true,
        },
      });
      setMockTitle("");
      setMockScore("");
      setLastMockId(res.mock_test?.id || null);
      setMockNotif(res.parent_email_notification || null);
      setActionMsg(
        `Mock saved! Readiness ${res.overall_readiness_score}% • Revised ${res.regenerated_tasks_count} task slots.`
      );
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Failed to log mock test");
    }
  };

  const resendMockEmail = async () => {
    if (!lastMockId) return;
    setResendingMock(true);
    setError(null);
    try {
      const updated = await apiRequest<ParentEmailNotification>(
        `/planner/mock-tests/${lastMockId}/resend-email`,
        { method: "POST" }
      );
      setMockNotif(updated);
    } catch (err: any) {
      setError(err?.message || "Could not resend parent email");
    } finally {
      setResendingMock(false);
    }
  };

  const startExamAttempt = async () => {
    if (!selectedSubjectId) return;
    const subjName = subjects.find((s) => s.id === selectedSubjectId)?.name || "Subject";
    setExamBusy(true);
    setError(null);
    setActionMsg(null);
    setExamResult(null);
    setExamAnswers({});
    try {
      const started = await apiRequest<ExamAttemptOut>("/planner/exam-attempts/start", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: `${subjName} Practice Exam`,
          chapter_name: examChapter.trim() || "Core Syllabus",
          num_questions: 5,
        },
      });
      setActiveAttempt(started);
      setExamStartedAt(Date.now());
      setActionMsg("Exam started. Parent email will only be sent after final submission.");
    } catch (err: any) {
      setError(err?.message || "Could not start exam");
    } finally {
      setExamBusy(false);
    }
  };

  const pauseExamAttempt = async () => {
    if (!activeAttempt) return;
    setExamBusy(true);
    setError(null);
    try {
      const paused = await apiRequest<ExamAttemptOut>(
        `/planner/exam-attempts/${activeAttempt.id}/pause`,
        { method: "POST" }
      );
      setActiveAttempt(paused);
      setActionMsg("Exam paused. No email was sent.");
    } catch (err: any) {
      setError(err?.message || "Could not pause exam");
    } finally {
      setExamBusy(false);
    }
  };

  const abandonExamAttempt = async () => {
    if (!activeAttempt) return;
    setExamBusy(true);
    setError(null);
    try {
      await apiRequest<ExamAttemptOut>(
        `/planner/exam-attempts/${activeAttempt.id}/abandon`,
        { method: "POST" }
      );
      setActiveAttempt(null);
      setExamAnswers({});
      setActionMsg("Exam abandoned. No result or email was sent.");
    } catch (err: any) {
      setError(err?.message || "Could not abandon exam");
    } finally {
      setExamBusy(false);
    }
  };

  const submitExamAttempt = async () => {
    if (!activeAttempt) return;
    setExamBusy(true);
    setError(null);
    setActionMsg(null);
    const answers = activeAttempt.questions.map((q) => ({
      question_id: q.id,
      selected_index: examAnswers[q.id] ?? null,
    }));
    const elapsedSec = Math.max(1, Math.round((Date.now() - examStartedAt) / 1000));
    try {
      const graded = await apiRequest<ExamAttemptResult>(
        `/planner/exam-attempts/${activeAttempt.id}/submit`,
        { method: "POST", body: { answers, time_taken_seconds: elapsedSec } }
      );
      setExamResult(graded);
      setActiveAttempt(null);
      setActionMsg(graded.parent_email_notification?.message || "Exam submitted successfully.");
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Failed to submit exam");
    } finally {
      setExamBusy(false);
    }
  };

  const resendExamEmail = async () => {
    if (!examResult) return;
    setResendingExam(true);
    setError(null);
    try {
      const updated = await apiRequest<ParentEmailNotification>(
        `/planner/exam-attempts/${examResult.id}/resend-email`,
        { method: "POST" }
      );
      setExamResult((prev) => (prev ? { ...prev, parent_email_notification: updated } : prev));
    } catch (err: any) {
      setError(err?.message || "Could not resend exam email");
    } finally {
      setResendingExam(false);
    }
  };

  const addTopic = async () => {
    if (!selectedSubjectId || !topicTitle.trim()) return;
    setError(null);
    try {
      await apiRequest("/student/topics", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: topicTitle.trim(),
          chapter_name: chapterName.trim(),
          estimated_minutes: Math.max(10, parseInt(topicMinutes, 10) || 45),
          difficulty: topicWeak ? 4 : 3,
          is_weak: topicWeak,
        },
      });
      setTopicTitle("");
      setChapterName("");
      setTopicWeak(false);
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Could not create topic");
    }
  };

  const addExam = async () => {
    if (!selectedSubjectId || !examTitle.trim() || !examDate.trim()) return;
    setError(null);
    try {
      await apiRequest("/planner/exams", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: examTitle.trim(),
          exam_date: examDate.trim(),
        },
      });
      setExamTitle("");
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Could not schedule exam");
    }
  };

  const generatePlan = async () => {
    setError(null);
    setActionMsg(null);
    try {
      const budgetMins = Math.min(600, Math.max(30, Math.round((Number(dailyHours) || 2) * 60)));
      const res = await apiRequest<{ generated_count: number }>("/planner/generate", {
        method: "POST",
        body: {
          horizon_days: 7,
          daily_budget_minutes: budgetMins,
          replace_pending: true,
          include_revision_slots: true,
        },
      });
      setActionMsg(`Generated ${res.generated_count} conflict-free study & revision slots.`);
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Could not generate study plan");
    }
  };

  const updateTaskStatus = async (task: StudyTask, status: TaskStatus) => {
    setError(null);
    try {
      const body: Record<string, any> = { status };
      if (status === "rescheduled") {
        body.scheduled_date = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
      }
      await apiRequest(`/student/tasks/${task.id}`, { method: "PATCH", body });
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Failed to update task");
    }
  };

  const rescheduleMissed = async () => {
    setError(null);
    setActionMsg(null);
    try {
      const res = await apiRequest<{ rescheduled_count: number }>("/planner/reschedule-missed", {
        method: "POST",
      });
      setActionMsg(`Rescheduled ${res.rescheduled_count} missed task(s).`);
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Could not reschedule missed tasks");
    }
  };

  const sendReminders = async () => {
    setError(null);
    setActionMsg(null);
    try {
      const res = await apiRequest<{ tasks_notified: number; fcm_status: string; detail: string }>(
        "/planner/send-reminders",
        { method: "POST" }
      );
      setActionMsg(`Reminders (${res.fcm_status}): ${res.tasks_notified} task(s). ${res.detail}`);
    } catch (err: any) {
      setError(err?.message || "Failed to send reminders");
    }
  };

  const tasks = dashboard?.timetable || [];

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
        <Text style={styles.heading}>ML Exam Planner &amp; Timetable</Text>
        <OfflineBanner />
        <ErrorBanner message={error} onRetry={loadData} />
        {actionMsg && (
          <View style={styles.infoBanner}>
            <Text style={styles.infoText}>{actionMsg}</Text>
          </View>
        )}

        {loading && subjects.length === 0 ? (
          <LoadingState label="Loading planner intelligence..." />
        ) : (
          <>
            <Card>
              <Text style={styles.sectionTitle}>Exam Readiness &amp; Model Status</Text>
              <Text style={styles.readinessNum}>
                {dashboard?.overall_readiness_score ?? 0}% Overall Readiness
              </Text>
              <Text style={styles.muted}>
                Weak: {dashboard && dashboard.weak_subjects.length > 0 ? dashboard.weak_subjects.join(", ") : "None"}
              </Text>
              <Text style={styles.muted}>
                Strong: {dashboard && dashboard.strong_subjects.length > 0 ? dashboard.strong_subjects.join(", ") : "None yet"}
              </Text>
              <Text style={styles.muted}>
                ML Status: {dashboard?.ml_status.model_status || "Rule-Based Fallback"} ({dashboard?.ml_status.dataset_samples ?? 0} samples)
              </Text>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Select Subject</Text>
              {subjects.length === 0 ? (
                <Text style={styles.muted}>Add subjects in Profile first.</Text>
              ) : (
                <View style={styles.chipRow}>
                  {subjects.map((s) => (
                    <TouchableOpacity
                      key={s.id}
                      onPress={() => setSelectedSubjectId(s.id)}
                      style={[
                        styles.chip,
                        selectedSubjectId === s.id && styles.chipActive,
                      ]}
                    >
                      <Text
                        style={[
                          styles.chipText,
                          selectedSubjectId === s.id && styles.chipTextActive,
                        ]}
                      >
                        {s.name}
                        {s.proficiency_label ? ` (${s.proficiency_label})` : s.is_weak ? " ★" : ""}
                      </Text>
                    </TouchableOpacity>
                  ))}
                </View>
              )}
            </Card>

            {dashboard && dashboard.subjects.length > 0 && (
              <Card>
                <Text style={styles.sectionTitle}>Predicted Marks &amp; Proficiency</Text>
                {dashboard.subjects.map((item) => (
                  <View key={item.subject_id} style={styles.listRow}>
                    <Text style={styles.rowTitle}>
                      {item.name} — {item.predicted_marks}% ({item.proficiency_label})
                    </Text>
                    <Text style={styles.muted}>
                      Syllabus {item.completed_syllabus_pct}% • Revisions {item.revisions_completed}/{item.revision_required_count}
                      {item.days_until_exam !== null ? ` • Exam in ${item.days_until_exam}d` : ""}
                    </Text>
                    <Text style={styles.muted}>{item.cluster_pattern}</Text>
                  </View>
                ))}
              </Card>
            )}

            <Card>
              <Text style={styles.sectionTitle}>Subject Inputs &amp; Confidence</Text>
              <LabeledInput
                label="Completed Syllabus %"
                value={completedPct}
                onChangeText={setCompletedPct}
                keyboardType="numeric"
              />
              <LabeledInput
                label="Previous Exam Marks % (optional)"
                value={prevMarks}
                onChangeText={setPrevMarks}
                keyboardType="numeric"
              />
              <LabeledInput
                label="Difficulty (1-5) & Confidence (1-5)"
                value={difficulty}
                onChangeText={setDifficulty}
                keyboardType="number-pad"
              />
              <LabeledInput
                label="Confidence Rating (1-5)"
                value={confidence}
                onChangeText={setConfidence}
                keyboardType="number-pad"
              />
              <LabeledInput
                label="Required Revisions"
                value={revisionsReq}
                onChangeText={setRevisionsReq}
                keyboardType="number-pad"
              />
              <PrimaryButton title="Save Subject Inputs" onPress={saveSubjectMetrics} />
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Log Mock Test (Adaptive Revision)</Text>
              <LabeledInput
                label="Mock Title"
                value={mockTitle}
                onChangeText={setMockTitle}
                placeholder="e.g., Practice Paper 2"
              />
              <LabeledInput
                label="Score Obtained"
                value={mockScore}
                onChangeText={setMockScore}
                keyboardType="numeric"
              />
              <LabeledInput
                label="Max Score"
                value={mockMax}
                onChangeText={setMockMax}
                keyboardType="numeric"
              />
              <PrimaryButton title="Save Mock & Adapt Schedule" variant="secondary" onPress={logMockTest} />
              {mockNotif ? (
                <View style={{ marginTop: 10 }}>
                  <ParentEmailStatusCard
                    submissionLabel="Exam"
                    notification={mockNotif}
                    resending={resendingMock}
                    onResend={resendMockEmail}
                    onOpenProfile={() => navigation.navigate("Profile")}
                  />
                </View>
              ) : null}
              {dashboard && dashboard.mock_tests.length > 0 && (
                dashboard.mock_tests.slice(-5).map((m) => (
                  <View key={m.id} style={styles.listRow}>
                    <Text style={styles.rowTitle}>{m.title}: {m.percentage}%</Text>
                    <Text style={styles.muted}>{m.taken_date}</Text>
                  </View>
                ))
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Take Interactive Exam (Auto Parent Email)</Text>
              {!activeAttempt ? (
                <>
                  <LabeledInput
                    label="Chapter / Topic Scope (optional)"
                    value={examChapter}
                    onChangeText={setExamChapter}
                    placeholder="e.g., Electrostatics"
                  />
                  <PrimaryButton
                    title="Start Practice Exam"
                    loading={examBusy}
                    onPress={startExamAttempt}
                  />
                </>
              ) : (
                <>
                  <Text style={styles.rowTitle}>
                    {activeAttempt.title} ({activeAttempt.status})
                  </Text>
                  <Text style={styles.muted}>Chapter: {activeAttempt.chapter_name}</Text>
                  {activeAttempt.questions.map((q) => (
                    <View key={q.id} style={styles.listRow}>
                      <Text style={styles.rowTitle}>
                        Q{q.question_index + 1}. {q.question_text}
                      </Text>
                      <Text style={styles.muted}>Topic: {q.topic_label}</Text>
                      {q.options.map((opt, idx) => {
                        const selected = examAnswers[q.id] === idx;
                        return (
                          <TouchableOpacity
                            key={idx}
                            onPress={() =>
                              setExamAnswers((prev) => ({ ...prev, [q.id]: idx }))
                            }
                            style={[styles.chip, { marginTop: 6 }, selected && styles.chipActive]}
                          >
                            <Text style={[styles.chipText, selected && styles.chipTextActive]}>
                              {String.fromCharCode(65 + idx)}. {opt}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  ))}
                  <View style={[styles.actionStack, { marginTop: 10 }]}>
                    <PrimaryButton
                      title="Submit & Complete Exam"
                      variant="secondary"
                      loading={examBusy}
                      onPress={submitExamAttempt}
                    />
                    <PrimaryButton
                      title="Pause Exam"
                      variant="outline"
                      onPress={pauseExamAttempt}
                    />
                    <PrimaryButton
                      title="Abandon Exam"
                      variant="danger"
                      onPress={abandonExamAttempt}
                    />
                  </View>
                </>
              )}

              {examResult ? (
                <View style={{ marginTop: 12 }}>
                  <Text style={styles.rowTitle}>
                    Score: {examResult.marks_obtained}/{examResult.total_marks} (
                    {Math.round(examResult.percentage)}%)
                  </Text>
                  <Text style={styles.muted}>
                    Correct: {examResult.correct_answers} • Incorrect: {examResult.incorrect_answers} •
                    Unanswered: {examResult.unanswered_questions} • Time: {examResult.time_taken_seconds}s
                  </Text>
                  <View style={{ marginTop: 8 }}>
                    <ParentEmailStatusCard
                      submissionLabel="Exam"
                      notification={examResult.parent_email_notification}
                      resending={resendingExam}
                      onResend={resendExamEmail}
                      onOpenProfile={() => navigation.navigate("Profile")}
                    />
                  </View>
                </View>
              ) : null}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Add Exam Schedule</Text>
              <LabeledInput
                label="Exam Title"
                value={examTitle}
                onChangeText={setExamTitle}
                placeholder="e.g., Physics Midterm"
              />
              <LabeledInput
                label="Exam Date (YYYY-MM-DD)"
                value={examDate}
                onChangeText={setExamDate}
              />
              <PrimaryButton title="Save Exam Date" onPress={addExam} />
              {exams.map((ex) => (
                <View key={ex.id} style={styles.listRow}>
                  <Text style={styles.rowTitle}>{ex.title}</Text>
                  <Text style={styles.muted}>{ex.exam_date}</Text>
                </View>
              ))}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Divide Subject into Topics</Text>
              <LabeledInput
                label="Topic Name"
                value={topicTitle}
                onChangeText={setTopicTitle}
                placeholder="e.g., Gauss's Law"
              />
              <LabeledInput
                label="Chapter"
                value={chapterName}
                onChangeText={setChapterName}
                placeholder="e.g., Electrostatics"
              />
              <LabeledInput
                label="Estimated Minutes"
                value={topicMinutes}
                onChangeText={setTopicMinutes}
                keyboardType="number-pad"
              />
              <View style={styles.switchRow}>
                <Text style={styles.muted}>Weak Topic (needs extra focus)</Text>
                <Switch value={topicWeak} onValueChange={setTopicWeak} />
              </View>
              <PrimaryButton title="Add Topic" variant="secondary" onPress={addTopic} />
              {topics.map((tp) => (
                <View key={tp.id} style={styles.listRow}>
                  <Text style={styles.rowTitle}>
                    {tp.title} {tp.is_weak ? "(Weak)" : ""}
                  </Text>
                  <Text style={styles.muted}>
                    {tp.chapter_name || "Core"} • {tp.estimated_minutes}m
                  </Text>
                </View>
              ))}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Smart Schedule Actions</Text>
              <LabeledInput
                label="Daily Available Study Hours"
                value={dailyHours}
                onChangeText={setDailyHours}
                keyboardType="numeric"
              />
              <View style={styles.actionStack}>
                <PrimaryButton title="Generate ML Timetable" onPress={generatePlan} />
                <PrimaryButton
                  title="Reschedule Missed Tasks"
                  variant="outline"
                  onPress={rescheduleMissed}
                />
                <PrimaryButton
                  title="Send Study Reminders (FCM)"
                  variant="secondary"
                  onPress={sendReminders}
                />
              </View>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Conflict-Free Timetable ({tasks.length})</Text>
              {tasks.map((t) => (
                <View key={t.id} style={styles.listRow}>
                  <Text style={styles.rowTitle}>{t.title}</Text>
                  <Text style={styles.muted}>
                    {t.scheduled_date} • {t.start_time_str || "16:00"}-{t.end_time_str || "16:45"} ({t.planned_duration_minutes}m) • {t.status}
                  </Text>
                  <View style={styles.taskActions}>
                    <TouchableOpacity
                      onPress={() => updateTaskStatus(t, "completed")}
                      style={styles.smallBtn}
                    >
                      <Text style={styles.smallBtnText}>Complete</Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      onPress={() => updateTaskStatus(t, "skipped")}
                      style={styles.smallBtn}
                    >
                      <Text style={styles.smallBtnText}>Skip</Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      onPress={() => updateTaskStatus(t, "rescheduled")}
                      style={styles.smallBtn}
                    >
                      <Text style={styles.smallBtnText}>+1 Day</Text>
                    </TouchableOpacity>
                  </View>
                </View>
              ))}
            </Card>
          </>
        )}
      </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    heading: { fontSize: 22, fontWeight: "800", color: colors.text, marginBottom: spacing.md },
    readinessNum: { fontSize: 24, fontWeight: "800", color: colors.primary, marginBottom: 4 },
    infoBanner: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
      borderWidth: 1,
      padding: spacing.sm,
      borderRadius: 10,
      marginBottom: spacing.md,
    },
    infoText: { color: colors.successText, fontSize: 13, fontWeight: "600" },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: spacing.sm },
    muted: { fontSize: 13, color: colors.textMuted, marginTop: 2, flexShrink: 1 },
    chipRow: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
    chip: {
      paddingHorizontal: 12,
      paddingVertical: 7,
      borderRadius: 16,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
    },
    chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    chipText: { fontSize: 13, fontWeight: "600", color: colors.text },
    chipTextActive: { color: "#FFFFFF" },
    switchRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 8,
      marginBottom: spacing.sm,
    },
    listRow: {
      paddingVertical: 8,
      borderTopWidth: 1,
      borderTopColor: colors.border,
      marginTop: 8,
    },
    rowTitle: { fontSize: 14, fontWeight: "600", color: colors.text },
    actionStack: { gap: 10 },
    taskActions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 6 },
    smallBtn: {
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: 8,
      paddingHorizontal: 10,
      paddingVertical: 6,
    },
    smallBtnText: { fontSize: 12, fontWeight: "600", color: colors.primary },
  });
