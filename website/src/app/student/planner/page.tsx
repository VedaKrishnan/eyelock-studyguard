"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  BellRing,
  BookOpenCheck,
  CalendarPlus,
  CheckCircle2,
  ClipboardCheck,
  Cpu,
  RefreshCw,
  RotateCcw,
  SkipForward,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AppShell } from "@/components/AppShell";
import { ParentEmailStatusCard } from "@/components/ParentEmailStatusCard";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { ApiError, apiRequest } from "@/lib/api";
import { enqueuePendingSync } from "@/lib/offlineSync";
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

export default function StudentPlannerPage() {
  const { checkingAuth } = useRequireRole("student");
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [exams, setExams] = useState<ExamSchedule[]>([]);
  const [dashboard, setDashboard] = useState<PlannerDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Subject selector & academic inputs
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const [unitsInput, setUnitsInput] = useState("10");
  const [completedPctInput, setCompletedPctInput] = useState("0");
  const [prevMarksInput, setPrevMarksInput] = useState("");
  const [difficultyInput, setDifficultyInput] = useState("3");
  const [confidenceInput, setConfidenceInput] = useState("3");
  const [revReqInput, setRevReqInput] = useState("2");

  // Timetable preferences
  const [dailyHours, setDailyHours] = useState("2.5");
  const [startHour, setStartHour] = useState("16");
  const [sleepHour, setSleepHour] = useState("22");
  const [breakMins, setBreakMins] = useState("10");

  // Exam & Topic inputs
  const [examTitle, setExamTitle] = useState("");
  const [examDate, setExamDate] = useState(
    new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10)
  );
  const [targetScore, setTargetScore] = useState("85");
  const [editingExamId, setEditingExamId] = useState<string | null>(null);
  const [editExamDate, setEditExamDate] = useState("");

  const [topicTitle, setTopicTitle] = useState("");
  const [chapterName, setChapterName] = useState("");
  const [estimatedMinutes, setEstimatedMinutes] = useState("45");
  const [topicDifficulty, setTopicDifficulty] = useState("3");
  const [topicWeak, setTopicWeak] = useState(false);

  // Mock test input
  const [mockTitle, setMockTitle] = useState("");
  const [mockScore, setMockScore] = useState("");
  const [mockMax, setMockMax] = useState("100");
  const [mockWeakNotes, setMockWeakNotes] = useState("");
  const [mockNotif, setMockNotif] = useState<ParentEmailNotification | null>(null);
  const [lastMockId, setLastMockId] = useState<string | null>(null);
  const [resendingMock, setResendingMock] = useState(false);

  // Interactive Exam Runner state
  const [examChapterInput, setExamChapterInput] = useState("");
  const [examSchedulePickId, setExamSchedulePickId] = useState("");
  const [activeAttempt, setActiveAttempt] = useState<ExamAttemptOut | null>(null);
  const [examAnswers, setExamAnswers] = useState<Record<string, number>>({});
  const [examResult, setExamResult] = useState<ExamAttemptResult | null>(null);
  const [examStartedMs, setExamStartedMs] = useState<number>(Date.now());
  const [resendingExam, setResendingExam] = useState(false);

  // Anonymized contribution
  const [finalOutcomeMarks, setFinalOutcomeMarks] = useState("");
  const [mlConsent, setMlConsent] = useState(false);

  const loadPlanner = useCallback(async () => {
    setLoading(true);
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
      if (subjs.length > 0 && !selectedSubjectId) {
        setSelectedSubjectId(subjs[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load ML Exam Planner");
    } finally {
      setLoading(false);
    }
  }, [selectedSubjectId]);

  useEffect(() => {
    if (!checkingAuth) loadPlanner();
  }, [checkingAuth, loadPlanner]);

  // Sync subject academic form fields when selected subject changes
  useEffect(() => {
    const subj = subjects.find((s) => s.id === selectedSubjectId);
    if (!subj) return;
    setUnitsInput(String(subj.total_syllabus_units ?? 10));
    setCompletedPctInput(String(subj.completed_syllabus_pct ?? 0));
    setPrevMarksInput(
      subj.previous_exam_marks !== null && subj.previous_exam_marks !== undefined
        ? String(subj.previous_exam_marks)
        : ""
    );
    setDifficultyInput(String(subj.manual_priority ?? 3));
    setConfidenceInput(String(subj.confidence_rating ?? 3));
    setRevReqInput(String(subj.revision_required_count ?? 2));
  }, [selectedSubjectId, subjects]);

  const subjectMap = new Map(subjects.map((s) => [s.id, s.name]));

  const saveSubjectMetrics = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSubjectId) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest(`/student/subjects/${selectedSubjectId}`, {
        method: "PATCH",
        body: {
          total_syllabus_units: Math.max(1, parseInt(unitsInput, 10) || 10),
          completed_syllabus_pct: Math.min(100, Math.max(0, Number(completedPctInput) || 0)),
          previous_exam_marks: prevMarksInput.trim() ? Number(prevMarksInput) : null,
          manual_priority: Math.min(5, Math.max(1, parseInt(difficultyInput, 10) || 3)),
          confidence_rating: Math.min(5, Math.max(1, parseInt(confidenceInput, 10) || 3)),
          revision_required_count: Math.max(0, parseInt(revReqInput, 10) || 2),
        },
      });
      setSuccess("Updated subject preparation metrics and recalculated predictions.");
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save subject inputs");
    } finally {
      setBusy(false);
    }
  };

  const logMockTest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSubjectId || !mockTitle.trim() || !mockScore.trim()) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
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
          weak_topic_notes: mockWeakNotes.trim(),
          auto_regenerate_timetable: true,
        },
      });
      setMockTitle("");
      setMockScore("");
      setMockWeakNotes("");
      setLastMockId(res.mock_test?.id || null);
      setMockNotif(res.parent_email_notification || null);
      setSuccess(
        `Mock test saved! Readiness is now ${res.overall_readiness_score}% and timetable adapted (${res.regenerated_tasks_count} task slots).`
      );
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save mock test");
    } finally {
      setBusy(false);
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
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend mock test email");
    } finally {
      setResendingMock(false);
    }
  };

  const startInteractiveExam = async () => {
    if (!selectedSubjectId) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    setExamResult(null);
    setExamAnswers({});
    const sched = exams.find((x) => x.id === examSchedulePickId);
    const subjName = subjectMap.get(selectedSubjectId) || "Subject";
    try {
      const started = await apiRequest<ExamAttemptOut>("/planner/exam-attempts/start", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          exam_schedule_id: sched ? sched.id : null,
          title: sched ? sched.title : `${subjName} Practice Exam`,
          chapter_name: examChapterInput.trim() || "Core Syllabus",
          num_questions: 5,
        },
      });
      setActiveAttempt(started);
      setExamStartedMs(Date.now());
      setSuccess("Exam started. Parent email will only be sent once you submit and complete the exam.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not start exam");
    } finally {
      setBusy(false);
    }
  };

  const pauseActiveExam = async () => {
    if (!activeAttempt) return;
    setBusy(true);
    setError(null);
    try {
      const paused = await apiRequest<ExamAttemptOut>(
        `/planner/exam-attempts/${activeAttempt.id}/pause`,
        { method: "POST" }
      );
      setActiveAttempt(paused);
      setSuccess("Exam paused. No parent email is sent while paused.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not pause exam");
    } finally {
      setBusy(false);
    }
  };

  const abandonActiveExam = async () => {
    if (!activeAttempt) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest<ExamAttemptOut>(
        `/planner/exam-attempts/${activeAttempt.id}/abandon`,
        { method: "POST" }
      );
      setActiveAttempt(null);
      setExamAnswers({});
      setSuccess("Exam abandoned cleanly. No result report or email was sent.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not abandon exam");
    } finally {
      setBusy(false);
    }
  };

  const submitActiveExam = async () => {
    if (!activeAttempt) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    const answersPayload = activeAttempt.questions.map((q) => ({
      question_id: q.id,
      selected_index: examAnswers[q.id] ?? null,
    }));
    const timeTaken = Math.max(1, Math.round((Date.now() - examStartedMs) / 1000));
    try {
      const graded = await apiRequest<ExamAttemptResult>(
        `/planner/exam-attempts/${activeAttempt.id}/submit`,
        {
          method: "POST",
          body: { answers: answersPayload, time_taken_seconds: timeTaken },
        }
      );
      setExamResult(graded);
      setActiveAttempt(null);
      setSuccess(graded.parent_email_notification?.message || "Exam submitted and evaluated.");
      await loadPlanner();
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.status === 0 || err.status === 408)) {
        enqueuePendingSync({
          idempotencyKey: `exam_submit:${activeAttempt.id}`,
          label: `Submit exam: ${activeAttempt.title}`,
          path: `/planner/exam-attempts/${activeAttempt.id}/submit`,
          method: "POST",
          body: { answers: answersPayload, time_taken_seconds: timeTaken },
        });
        setError(
          "Connection lost while submitting exam. Your answers were queued safely (deduplicated) and will auto-submit on reconnect."
        );
      } else {
        setError(err instanceof Error ? err.message : "Failed to submit exam");
      }
    } finally {
      setBusy(false);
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
      setExamResult((prev) =>
        prev ? { ...prev, parent_email_notification: updated } : prev
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend exam email");
    } finally {
      setResendingExam(false);
    }
  };

  const createExam = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSubjectId || !examTitle.trim()) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/planner/exams", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: examTitle.trim(),
          exam_date: examDate,
          target_score: targetScore ? Number(targetScore) : null,
        },
      });
      setExamTitle("");
      setSuccess("Exam scheduled.");
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not schedule exam");
    } finally {
      setBusy(false);
    }
  };

  const saveExamDateEdit = async (examId: string) => {
    if (!editExamDate) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/planner/exams/${examId}`, {
        method: "PATCH",
        body: { exam_date: editExamDate },
      });
      setEditingExamId(null);
      setSuccess("Exam date updated. Click 'Generate ML Timetable' to adapt slots.");
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update exam date");
    } finally {
      setBusy(false);
    }
  };

  const deleteExam = async (id: string) => {
    try {
      await apiRequest(`/planner/exams/${id}`, { method: "DELETE" });
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not delete exam");
    }
  };

  const createTopic = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSubjectId || !topicTitle.trim()) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/student/topics", {
        method: "POST",
        body: {
          subject_id: selectedSubjectId,
          title: topicTitle.trim(),
          chapter_name: chapterName.trim(),
          estimated_minutes: Math.max(10, parseInt(estimatedMinutes, 10) || 45),
          difficulty: Math.min(5, Math.max(1, parseInt(topicDifficulty, 10) || 3)),
          is_weak: topicWeak,
        },
      });
      setTopicTitle("");
      setChapterName("");
      setTopicWeak(false);
      setSuccess("Topic added to subject.");
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not create topic");
    } finally {
      setBusy(false);
    }
  };

  const generatePlan = async () => {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const budgetMins = Math.min(600, Math.max(30, Math.round((Number(dailyHours) || 2) * 60)));
      const res = await apiRequest<{ generated_count: number }>("/planner/generate", {
        method: "POST",
        body: {
          horizon_days: 7,
          daily_budget_minutes: budgetMins,
          preferred_start_hour: Math.min(21, Math.max(6, parseInt(startHour, 10) || 16)),
          sleep_start_hour: Math.min(23, Math.max(20, parseInt(sleepHour, 10) || 22)),
          break_minutes: Math.min(30, Math.max(5, parseInt(breakMins, 10) || 10)),
          replace_pending: true,
          include_revision_slots: true,
        },
      });
      setSuccess(`Generated ${res.generated_count} conflict-free study & revision slots.`);
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not generate plan");
    } finally {
      setBusy(false);
    }
  };

  const updateTaskStatus = async (task: StudyTask, nextStatus: TaskStatus) => {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = { status: nextStatus };
      if (nextStatus === "rescheduled") {
        const nextDay = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
        body.scheduled_date = nextDay;
      }
      await apiRequest(`/student/tasks/${task.id}`, {
        method: "PATCH",
        body,
      });
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update task status");
    } finally {
      setBusy(false);
    }
  };

  const rescheduleMissed = async () => {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ rescheduled_count: number }>("/planner/reschedule-missed", {
        method: "POST",
      });
      setSuccess(`Rescheduled ${res.rescheduled_count} missed task(s) into free slots.`);
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reschedule missed tasks");
    } finally {
      setBusy(false);
    }
  };

  const sendReminders = async () => {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ tasks_notified: number; fcm_status: string; detail: string }>(
        "/planner/send-reminders",
        { method: "POST" }
      );
      setSuccess(`Reminders (${res.fcm_status}): ${res.tasks_notified} task(s). ${res.detail}`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send reminders");
    } finally {
      setBusy(false);
    }
  };

  const contributeTrainingRecord = async () => {
    if (!selectedSubjectId || !mlConsent || !finalOutcomeMarks.trim()) {
      setError("Check consent and enter actual obtained exam marks (0-100) to contribute.");
      return;
    }
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{
        participant_id: string;
        total_dataset_rows: number;
      }>("/planner/ml/contribute", {
        method: "POST",
        body: {
          consent_given: mlConsent,
          subject_id: selectedSubjectId,
          final_exam_marks: Number(finalOutcomeMarks),
        },
      });
      setFinalOutcomeMarks("");
      setSuccess(
        `Saved anonymized snapshot (${res.participant_id}). Dataset now has ${res.total_dataset_rows} records.`
      );
      await loadPlanner();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save anonymized ML record");
    } finally {
      setBusy(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading ML Exam Planner..." />
      </div>
    );
  }

  const tasks = dashboard?.timetable || [];
  const subjectStats = dashboard?.subjects || [];
  const mockChartData = (dashboard?.mock_tests || []).map((m) => ({
    date: m.taken_date,
    name: `${subjectMap.get(m.subject_id) || "Sub"}: ${m.title}`,
    percentage: m.percentage,
  }));

  return (
    <AppShell
      role="student"
      title="Intelligent ML Exam Planner & Timetable"
      subtitle="Random Forest & K-Means readiness predictions, mock-test adaptation, and conflict-free scheduling."
    >
      <StatusBanner error={error} success={success} onRetry={loadPlanner} />

      {loading && subjects.length === 0 ? (
        <LoadingPanel label="Loading planner intelligence..." />
      ) : (
        <div className="space-y-6">
          {/* Top Readiness + Model Status Summary */}
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sg-card">
              <p className="text-xs uppercase text-slate-400">Exam Readiness Score</p>
              <p className="mt-1 text-3xl font-extrabold text-cyanbrand-400">
                {dashboard?.overall_readiness_score ?? 0}%
              </p>
              <p className="mt-1 text-[11px] text-slate-400">
                Combines predicted marks, syllabus %, and completed revisions
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs uppercase text-slate-400">Weak Subjects</p>
              <p className="mt-1 text-sm font-bold text-rose-300">
                {dashboard && dashboard.weak_subjects.length > 0
                  ? dashboard.weak_subjects.join(", ")
                  : "None flagged"}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Receives higher timetable allocation</p>
            </div>
            <div className="sg-card">
              <p className="text-xs uppercase text-slate-400">Strong Subjects</p>
              <p className="mt-1 text-sm font-bold text-emerald-300">
                {dashboard && dashboard.strong_subjects.length > 0
                  ? dashboard.strong_subjects.join(", ")
                  : "None yet"}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Maintained via spaced revision slots</p>
            </div>
            <div className="sg-card">
              <p className="text-xs uppercase text-slate-400">Planner ML Engine</p>
              <p className="mt-1 flex items-center gap-1.5 text-xs font-bold text-cyanbrand-300">
                <Cpu className="h-4 w-4 shrink-0" />
                {dashboard?.ml_status.model_available ? "Trained RF + K-Means" : "Rule-Based Fallback"}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">
                Real dataset rows: {dashboard?.ml_status.dataset_samples ?? 0}
              </p>
            </div>
          </section>

          {/* Timetable Controls + Preferences */}
          <section className="sg-card space-y-4">
            <div className="grid gap-3 sm:grid-cols-5">
              <div className="sm:col-span-2">
                <label htmlFor="planner-subj" className="mb-1 block text-xs font-semibold text-slate-300">
                  Active Subject
                </label>
                <select
                  id="planner-subj"
                  className="sg-input"
                  value={selectedSubjectId}
                  onChange={(e) => setSelectedSubjectId(e.target.value)}
                >
                  {subjects.length === 0 ? (
                    <option value="">No subjects yet — add one in Profile</option>
                  ) : (
                    subjects.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.proficiency_label || (s.is_weak ? "Weak" : "Pending")})
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Daily Hours</label>
                <input
                  type="number"
                  step="0.5"
                  min={0.5}
                  max={10}
                  className="sg-input"
                  value={dailyHours}
                  onChange={(e) => setDailyHours(e.target.value)}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Start / Sleep Hr</label>
                <div className="flex gap-1.5">
                  <input
                    type="number"
                    min={6}
                    max={21}
                    className="sg-input"
                    value={startHour}
                    onChange={(e) => setStartHour(e.target.value)}
                  />
                  <input
                    type="number"
                    min={20}
                    max={23}
                    className="sg-input"
                    value={sleepHour}
                    onChange={(e) => setSleepHour(e.target.value)}
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Break (mins)</label>
                <input
                  type="number"
                  min={5}
                  max={30}
                  className="sg-input"
                  value={breakMins}
                  onChange={(e) => setBreakMins(e.target.value)}
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-2.5">
              <button type="button" disabled={busy} onClick={generatePlan} className="sg-btn-primary">
                <Sparkles className="h-4 w-4" />
                Generate ML Timetable
              </button>
              <button type="button" disabled={busy} onClick={rescheduleMissed} className="sg-btn-secondary">
                <RefreshCw className="h-4 w-4" />
                Reschedule Missed
              </button>
              <button type="button" disabled={busy} onClick={sendReminders} className="sg-btn-ghost">
                <BellRing className="h-4 w-4 text-cyanbrand-400" />
                Send Reminders
              </button>
            </div>
          </section>

          {/* Predicted Subject Marks, Proficiency & Syllabus Progress */}
          <section className="sg-card">
            <h2 className="mb-3 flex items-center gap-2 text-base font-bold text-white">
              <BookOpenCheck className="h-4 w-4 text-cyanbrand-400" />
              Predicted Subject Marks, Proficiency &amp; Revision Progress
            </h2>
            {subjectStats.length === 0 ? (
              <p className="text-sm text-slate-400">Add subjects in Profile to see predictions.</p>
            ) : (
              <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
                {subjectStats.map((item) => (
                  <div
                    key={item.subject_id}
                    className="space-y-1.5 rounded-xl border border-slate-800 bg-navy-950/75 p-3.5 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-bold text-white">{item.name}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${
                          item.proficiency_label === "Weak"
                            ? "bg-rose-500/20 text-rose-300"
                            : item.proficiency_label === "Strong"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : "bg-amber-500/20 text-amber-300"
                        }`}
                      >
                        {item.proficiency_label}
                      </span>
                    </div>
                    <p className="text-slate-300">
                      Predicted Marks: <strong className="text-cyanbrand-400">{item.predicted_marks}%</strong> •{" "}
                      Readiness: <strong className="text-white">{item.readiness_score}%</strong>
                    </p>
                    <p className="text-slate-400">
                      Syllabus: {item.completed_syllabus_pct}% ({item.total_syllabus_units} units) • Revisions:{" "}
                      {item.revisions_completed}/{item.revision_required_count}
                    </p>
                    <p className="text-slate-400">
                      Latest Mock: {item.latest_mock_pct !== null ? `${item.latest_mock_pct}%` : "None"} • Exam:{" "}
                      {item.nearest_exam_date ? `${item.nearest_exam_date} (${item.days_until_exam}d)` : "Unscheduled"}
                    </p>
                    <p className="text-[11px] text-slate-500">{item.cluster_pattern}</p>
                  </div>
                ))}
              </div>
            )}
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Subject Preparation Inputs */}
            <section className="sg-card">
              <h2 className="mb-3 text-lg font-bold text-white">Subject Preparation Inputs</h2>
              <form onSubmit={saveSubjectMetrics} className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="mb-1 block text-slate-400">Total Syllabus Units</label>
                  <input
                    type="number"
                    min={1}
                    max={200}
                    className="sg-input"
                    value={unitsInput}
                    onChange={(e) => setUnitsInput(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Completed Syllabus %</label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="sg-input"
                    value={completedPctInput}
                    onChange={(e) => setCompletedPctInput(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Previous Exam Marks %</label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="sg-input"
                    value={prevMarksInput}
                    onChange={(e) => setPrevMarksInput(e.target.value)}
                    placeholder="Optional"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Required Revisions</label>
                  <input
                    type="number"
                    min={0}
                    max={20}
                    className="sg-input"
                    value={revReqInput}
                    onChange={(e) => setRevReqInput(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Difficulty (1 Easy - 5 Hard)</label>
                  <select
                    className="sg-input"
                    value={difficultyInput}
                    onChange={(e) => setDifficultyInput(e.target.value)}
                  >
                    <option value="1">1 - Very Easy</option>
                    <option value="2">2 - Easy</option>
                    <option value="3">3 - Moderate</option>
                    <option value="4">4 - Hard</option>
                    <option value="5">5 - Very Hard</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Confidence (1 Low - 5 High)</label>
                  <select
                    className="sg-input"
                    value={confidenceInput}
                    onChange={(e) => setConfidenceInput(e.target.value)}
                  >
                    <option value="1">1 - Very Low</option>
                    <option value="2">2 - Low</option>
                    <option value="3">3 - Medium</option>
                    <option value="4">4 - High</option>
                    <option value="5">5 - Very High</option>
                  </select>
                </div>
                <button
                  type="submit"
                  disabled={busy || !selectedSubjectId}
                  className="sg-btn-primary col-span-2"
                >
                  Save Subject Inputs &amp; Recalculate
                </button>
              </form>
            </section>

            {/* Log Mock Test + Adaptive Recalculation */}
            <section className="sg-card">
              <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-white">
                <ClipboardCheck className="h-5 w-5 text-cyanbrand-400" />
                Log Mock Test (Adaptive Recalculation)
              </h2>
              <form onSubmit={logMockTest} className="space-y-3 text-xs">
                <input
                  required
                  className="sg-input"
                  value={mockTitle}
                  onChange={(e) => setMockTitle(e.target.value)}
                  placeholder="Mock test title (e.g., Unit 3 Practice Exam)"
                />
                <div className="grid grid-cols-2 gap-3">
                  <input
                    required
                    type="number"
                    min={0}
                    max={1000}
                    step="0.5"
                    className="sg-input"
                    value={mockScore}
                    onChange={(e) => setMockScore(e.target.value)}
                    placeholder="Score obtained"
                  />
                  <input
                    required
                    type="number"
                    min={1}
                    max={1000}
                    className="sg-input"
                    value={mockMax}
                    onChange={(e) => setMockMax(e.target.value)}
                    placeholder="Max score (e.g., 100)"
                  />
                </div>
                <input
                  className="sg-input"
                  value={mockWeakNotes}
                  onChange={(e) => setMockWeakNotes(e.target.value)}
                  placeholder="Weak areas noted during mock (optional)"
                />
                <button
                  type="submit"
                  disabled={busy || !selectedSubjectId}
                  className="sg-btn-secondary w-full"
                >
                  Save Mock Score &amp; Adapt Timetable
                </button>
              </form>
              {mockNotif && (
                <div className="mt-4">
                  <ParentEmailStatusCard
                    submissionLabel="Exam"
                    notification={mockNotif}
                    resending={resendingMock}
                    onResend={resendMockEmail}
                  />
                </div>
              )}
            </section>
          </div>

          {/* Interactive Practice / Scheduled Exam Submission + Parent Email */}
          <section className="sg-card space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-white">Take Interactive Subject Exam</h2>
                <p className="text-xs text-slate-400">
                  Evaluates answers, calculates marks &amp; unanswered questions, saves report to PostgreSQL, and emails your parent automatically on completion.
                </p>
              </div>
              {!activeAttempt && (
                <button
                  type="button"
                  disabled={busy || !selectedSubjectId}
                  onClick={startInteractiveExam}
                  className="sg-btn-primary text-xs disabled:opacity-60"
                >
                  Start Exam
                </button>
              )}
            </div>

            {!activeAttempt && (
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Linked Exam Schedule (optional)</label>
                  <select
                    className="sg-input text-xs"
                    value={examSchedulePickId}
                    onChange={(e) => setExamSchedulePickId(e.target.value)}
                  >
                    <option value="">General Subject Practice Exam</option>
                    {exams
                      .filter((ex) => ex.subject_id === selectedSubjectId)
                      .map((ex) => (
                        <option key={ex.id} value={ex.id}>
                          {ex.title} ({ex.exam_date})
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Chapter / Unit Scope</label>
                  <input
                    className="sg-input text-xs"
                    value={examChapterInput}
                    onChange={(e) => setExamChapterInput(e.target.value)}
                    placeholder="e.g., Electrostatics & Capacitance"
                  />
                </div>
              </div>
            )}

            {activeAttempt && (
              <div className="space-y-4 rounded-xl border border-slate-700 bg-navy-950/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-bold text-white">{activeAttempt.title}</p>
                    <p className="text-xs text-slate-400">
                      Status: <span className="text-cyanbrand-400">{activeAttempt.status}</span> • Chapter:{" "}
                      {activeAttempt.chapter_name}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={pauseActiveExam}
                      className="rounded-lg border border-amber-500/40 px-3 py-1.5 text-xs font-semibold text-amber-300"
                    >
                      Pause
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={abandonActiveExam}
                      className="rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-semibold text-rose-300"
                    >
                      Abandon
                    </button>
                  </div>
                </div>

                <div className="space-y-3">
                  {activeAttempt.questions.map((q) => (
                    <div key={q.id} className="rounded-lg border border-slate-800 bg-navy-900 p-3">
                      <p className="text-xs font-semibold text-cyanbrand-400">
                        Q{q.question_index + 1} • {q.topic_label}
                      </p>
                      <p className="mt-1 text-sm font-medium text-white">{q.question_text}</p>
                      <div className="mt-2 grid gap-2 sm:grid-cols-2">
                        {q.options.map((opt, idx) => {
                          const picked = examAnswers[q.id] === idx;
                          return (
                            <button
                              key={idx}
                              type="button"
                              onClick={() =>
                                setExamAnswers((prev) => ({ ...prev, [q.id]: idx }))
                              }
                              className={`rounded-lg border px-3 py-2 text-left text-xs ${
                                picked
                                  ? "border-cyanbrand-400 bg-cyanbrand-500/20 text-white"
                                  : "border-slate-700 bg-navy-950 text-slate-300"
                              }`}
                            >
                              {String.fromCharCode(65 + idx)}. {opt}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>

                <button
                  type="button"
                  disabled={busy}
                  onClick={submitActiveExam}
                  className="sg-btn-primary w-full text-sm"
                >
                  Submit &amp; Complete Exam
                </button>
              </div>
            )}

            {examResult && (
              <div className="space-y-4 rounded-xl border border-cyanbrand-500/30 bg-navy-950/80 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase text-cyanbrand-400">Exam Result Saved</p>
                    <h3 className="text-lg font-bold text-white">
                      {examResult.title} — {examResult.marks_obtained}/{examResult.total_marks} (
                      {examResult.percentage.toFixed(1)}%)
                    </h3>
                    <p className="text-xs text-slate-300">{examResult.performance_summary}</p>
                  </div>
                  <div className="grid grid-cols-4 gap-2 text-center text-xs">
                    <div className="rounded-lg bg-emerald-500/10 px-2.5 py-1.5 text-emerald-300">
                      Correct: {examResult.correct_answers}
                    </div>
                    <div className="rounded-lg bg-rose-500/10 px-2.5 py-1.5 text-rose-300">
                      Wrong: {examResult.incorrect_answers}
                    </div>
                    <div className="rounded-lg bg-amber-500/10 px-2.5 py-1.5 text-amber-300">
                      Skipped: {examResult.unanswered_questions}
                    </div>
                    <div className="rounded-lg bg-slate-800 px-2.5 py-1.5 text-cyanbrand-300">
                      Time: {examResult.time_taken_seconds}s
                    </div>
                  </div>
                </div>

                <ParentEmailStatusCard
                  submissionLabel="Exam"
                  notification={examResult.parent_email_notification}
                  resending={resendingExam}
                  onResend={resendExamEmail}
                />
              </div>
            )}
          </section>

          {/* Mock Test Performance Graph */}
          <section className="sg-card">
            <h2 className="mb-3 text-base font-bold text-white">Mock Test Performance Trend</h2>
            {mockChartData.length === 0 ? (
              <p className="text-xs text-slate-400">
                Log real mock tests above to track score trajectory and automatically re-rank study priorities.
              </p>
            ) : (
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={mockChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
                    <XAxis dataKey="date" stroke="var(--sg-chart-tick)" fontSize={11} />
                    <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" fontSize={11} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "var(--sg-tooltip-bg)",
                        borderColor: "var(--sg-tooltip-border)",
                        color: "var(--sg-tooltip-text)",
                        borderRadius: "10px",
                      }}
                    />
                    <Line
                      type="monotone"
                      dataKey="percentage"
                      stroke="#22d3ee"
                      strokeWidth={2.5}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Exam Schedules + Edit Date */}
            <section className="sg-card">
              <h2 className="mb-4 text-lg font-bold text-white">Exam Schedules</h2>
              <form onSubmit={createExam} className="mb-5 space-y-3">
                <input
                  required
                  className="sg-input"
                  value={examTitle}
                  onChange={(e) => setExamTitle(e.target.value)}
                  placeholder="Exam title (e.g., Physics Midterm)"
                />
                <div className="grid grid-cols-2 gap-3">
                  <input
                    required
                    type="date"
                    className="sg-input"
                    value={examDate}
                    onChange={(e) => setExamDate(e.target.value)}
                  />
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="sg-input"
                    value={targetScore}
                    onChange={(e) => setTargetScore(e.target.value)}
                    placeholder="Target %"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy || !selectedSubjectId}
                  className="sg-btn-primary w-full"
                >
                  <CalendarPlus className="h-4 w-4" />
                  Add Exam Schedule
                </button>
              </form>

              {exams.length === 0 ? (
                <p className="text-sm text-slate-400">No exams scheduled yet.</p>
              ) : (
                <ul className="divide-y divide-slate-800/80">
                  {exams.map((ex) => (
                    <li key={ex.id} className="py-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <p className="text-sm font-semibold text-white">{ex.title}</p>
                          <p className="text-xs text-slate-400">
                            {subjectMap.get(ex.subject_id) || "Subject"} • {ex.exam_date}
                            {ex.target_score !== null ? ` • Target ${ex.target_score}%` : ""}
                          </p>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingExamId(ex.id);
                              setEditExamDate(ex.exam_date);
                            }}
                            className="rounded px-2 py-1 text-[11px] text-cyanbrand-400 hover:bg-navy-800"
                          >
                            Reschedule
                          </button>
                          <button
                            type="button"
                            onClick={() => deleteExam(ex.id)}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-400"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </div>
                      {editingExamId === ex.id && (
                        <div className="mt-2 flex items-center gap-2">
                          <input
                            type="date"
                            className="sg-input text-xs"
                            value={editExamDate}
                            onChange={(e) => setEditExamDate(e.target.value)}
                          />
                          <button
                            type="button"
                            onClick={() => saveExamDateEdit(ex.id)}
                            className="sg-btn-primary text-xs"
                          >
                            Save
                          </button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Subject Topics */}
            <section className="sg-card">
              <h2 className="mb-4 text-lg font-bold text-white">Subject Topics</h2>
              <form onSubmit={createTopic} className="mb-5 space-y-3">
                <input
                  required
                  className="sg-input"
                  value={topicTitle}
                  onChange={(e) => setTopicTitle(e.target.value)}
                  placeholder="Topic title (e.g., Gauss's Law)"
                />
                <input
                  className="sg-input"
                  value={chapterName}
                  onChange={(e) => setChapterName(e.target.value)}
                  placeholder="Chapter name (e.g., Electrostatics)"
                />
                <div className="grid grid-cols-2 gap-3">
                  <input
                    type="number"
                    min={10}
                    max={480}
                    className="sg-input"
                    value={estimatedMinutes}
                    onChange={(e) => setEstimatedMinutes(e.target.value)}
                    placeholder="Minutes"
                  />
                  <select
                    className="sg-input"
                    value={topicDifficulty}
                    onChange={(e) => setTopicDifficulty(e.target.value)}
                  >
                    <option value="1">Difficulty 1 (Easy)</option>
                    <option value="2">Difficulty 2</option>
                    <option value="3">Difficulty 3 (Medium)</option>
                    <option value="4">Difficulty 4</option>
                    <option value="5">Difficulty 5 (Hard)</option>
                  </select>
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={topicWeak}
                    onChange={(e) => setTopicWeak(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-600 bg-navy-950 text-cyanbrand-500"
                  />
                  Flag as weak topic (prioritized earlier)
                </label>
                <button
                  type="submit"
                  disabled={busy || !selectedSubjectId}
                  className="sg-btn-secondary w-full"
                >
                  Add Topic
                </button>
              </form>

              {topics.length === 0 ? (
                <p className="text-sm text-slate-400">No topics divided yet.</p>
              ) : (
                <ul className="max-h-56 divide-y divide-slate-800/80 overflow-y-auto">
                  {topics.map((tp) => (
                    <li key={tp.id} className="flex items-center justify-between py-2.5">
                      <div>
                        <p className="text-sm font-medium text-white">
                          {tp.title}{" "}
                          {tp.is_weak && (
                            <span className="ml-1.5 rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                              Weak
                            </span>
                          )}
                        </p>
                        <p className="text-xs text-slate-400">
                          {subjectMap.get(tp.subject_id) || "Subject"} • {tp.chapter_name || "Core"} •{" "}
                          {tp.estimated_minutes}m
                        </p>
                      </div>
                      <span className="text-xs text-slate-400">Diff {tp.difficulty}/5</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {/* Non-Overlapping Daily Timetable + Task Actions */}
          <section className="sg-card">
            <h2 className="mb-3 text-lg font-bold text-white">
              Conflict-Free Daily Timetable ({tasks.length})
            </h2>
            {tasks.length === 0 ? (
              <p className="text-sm text-slate-400">
                No study slots generated yet. Click &quot;Generate ML Timetable&quot; above.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                      <th className="py-2 pr-3">Date &amp; Slot</th>
                      <th className="py-2 pr-3">Task</th>
                      <th className="py-2 pr-3">Type</th>
                      <th className="py-2 pr-3">Priority</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {tasks.map((t) => (
                      <tr key={t.id}>
                        <td className="whitespace-nowrap py-2.5 pr-3 text-xs text-slate-300">
                          <div>{t.scheduled_date}</div>
                          <div className="text-cyanbrand-400">
                            {t.start_time_str || "16:00"} – {t.end_time_str || "16:45"} ({t.planned_duration_minutes}m)
                          </div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <div className="font-medium text-white">{t.title}</div>
                          <div className="text-xs text-slate-400">{t.description}</div>
                        </td>
                        <td className="py-2.5 pr-3 text-xs capitalize text-slate-300">
                          {t.task_kind || "study"}
                        </td>
                        <td className="py-2.5 pr-3 text-cyanbrand-400">
                          {Math.round(t.priority_score)}
                        </td>
                        <td className="py-2.5 pr-3">
                          <span className="rounded-full bg-navy-800 px-2.5 py-0.5 text-xs font-semibold capitalize text-slate-200">
                            {t.status}
                          </span>
                        </td>
                        <td className="whitespace-nowrap py-2.5">
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              title="Mark Completed"
                              onClick={() => updateTaskStatus(t, "completed")}
                              className="rounded border border-emerald-500/30 p-1 text-emerald-300 hover:bg-emerald-500/15"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              title="Skip Task"
                              onClick={() => updateTaskStatus(t, "skipped")}
                              className="rounded border border-slate-700 p-1 text-slate-300 hover:bg-navy-800"
                            >
                              <SkipForward className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              title="Reschedule +1 Day"
                              onClick={() => updateTaskStatus(t, "rescheduled")}
                              className="rounded border border-amber-500/30 p-1 text-amber-300 hover:bg-amber-500/15"
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Honest ML Status + Consent-Gated Contribution */}
          <section className="sg-card space-y-3 text-xs">
            <h2 className="flex items-center gap-2 text-base font-bold text-white">
              <Cpu className="h-4 w-4 text-cyanbrand-400" />
              Exam Planner ML Model Status &amp; Anonymized Outcome Collection
            </h2>
            <p className="text-slate-300">
              Current Engine: <strong className="text-cyanbrand-400">{dashboard?.ml_status.model_status}</strong> •
              Schema v{dashboard?.ml_status.schema_version} • Dataset Samples: {dashboard?.ml_status.dataset_samples ?? 0}
            </p>
            {dashboard?.ml_status.model_available && dashboard.ml_status.validation_metrics ? (
              <pre className="max-h-48 overflow-auto rounded-xl border border-slate-800 bg-navy-950 p-3 text-[11px] text-slate-300">
                {JSON.stringify(dashboard.ml_status.validation_metrics, null, 2)}
              </pre>
            ) : (
              <p className="text-slate-400">
                No fabricated metrics are shown. Contribute anonymized post-exam outcomes below with consent (minimum 30 records across 3 participants needed to train RF Regressor, RF Classifier, and K-Means via <code className="text-slate-200">backend/ml/train_planner_models.py</code>).
              </p>
            )}

            <div className="flex flex-wrap items-center gap-3 border-t border-slate-800 pt-3">
              <label className="flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={mlConsent}
                  onChange={(e) => setMlConsent(e.target.checked)}
                  className="h-4 w-4 accent-cyanbrand-400"
                />
                Consent to store anonymized subject outcome
              </label>
              <input
                type="number"
                min={0}
                max={100}
                className="sg-input w-44"
                value={finalOutcomeMarks}
                onChange={(e) => setFinalOutcomeMarks(e.target.value)}
                placeholder="Actual exam marks %"
              />
              <button type="button" onClick={contributeTrainingRecord} disabled={busy} className="sg-btn-ghost">
                Contribute Anonymized Record
              </button>
            </div>
          </section>
        </div>
      )}
    </AppShell>
  );
}
