"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Eye, RefreshCw } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import {
  AttentionScoreChart,
  CompletedTasksChart,
  CorrectVsIncorrectChart,
  QuizMarksChart,
  QuizScoreTrendChart,
  StudyHoursChart,
  SubjectPerformanceBarChart,
} from "@/components/PerformanceCharts";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { StreakAchievementsCard } from "@/components/StreakAchievementsCard";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  MissedContentRecovery,
  PerformanceAnalytics,
  SessionAttentionReport,
  StreakAndAchievementsOut,
  StudySession,
} from "@/types/api";

const PERIODS = [
  { key: "daily", label: "Daily (7 Days)" },
  { key: "weekly", label: "Weekly (4 Weeks)" },
  { key: "monthly", label: "Monthly (6 Months)" },
] as const;

export default function StudentPerformancePage() {
  const { checkingAuth } = useRequireRole("student");
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly">("daily");
  const [data, setData] = useState<PerformanceAnalytics | null>(null);
  const [weeklyData, setWeeklyData] = useState<PerformanceAnalytics | null>(null);
  const [streaks, setStreaks] = useState<StreakAndAchievementsOut | null>(null);
  const [sessions, setSessions] = useState<StudySession[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");
  const [attReport, setAttReport] = useState<SessionAttentionReport | null>(null);
  const [recovery, setRecovery] = useState<MissedContentRecovery | null>(null);
  const [segTitle, setSegTitle] = useState("");
  const [segText, setSegText] = useState("");
  const [segStart, setSegStart] = useState("0");
  const [segEnd, setSegEnd] = useState("120");
  const [recovering, setRecovering] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadAnalytics = useCallback(async (selected: "daily" | "weekly" | "monthly") => {
    setLoading(true);
    setError(null);
    try {
      const [res, wkRes, sessList, strk] = await Promise.all([
        apiRequest<PerformanceAnalytics>(`/analytics/performance?period=${selected}`),
        selected === "weekly"
          ? Promise.resolve(null)
          : apiRequest<PerformanceAnalytics>("/analytics/performance?period=weekly"),
        apiRequest<StudySession[]>("/sessions"),
        apiRequest<StreakAndAchievementsOut>("/analytics/streaks").catch(() => null),
      ]);
      setData(res);
      setWeeklyData(selected === "weekly" ? res : wkRes);
      setSessions(sessList);
      setStreaks(strk);
      if (sessList.length > 0 && !selectedSessionId) {
        setSelectedSessionId(sessList[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load performance analytics");
    } finally {
      setLoading(false);
    }
  }, [selectedSessionId]);

  const loadSessionDetails = useCallback(async (sid: string) => {
    if (!sid) return;
    try {
      const rep = await apiRequest<SessionAttentionReport>(`/sessions/${sid}/attention-report`);
      setAttReport(rep);
    } catch {
      setAttReport(null);
    }
    try {
      const rec = await apiRequest<MissedContentRecovery>(`/sessions/${sid}/recovery`);
      setRecovery(rec);
    } catch {
      setRecovery(null);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadAnalytics(period);
  }, [checkingAuth, loadAnalytics, period]);

  useEffect(() => {
    if (!checkingAuth && selectedSessionId) {
      loadSessionDetails(selectedSessionId);
    }
  }, [checkingAuth, loadSessionDetails, selectedSessionId]);

  const attachSegment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSessionId || !segTitle.trim() || segText.trim().length < 5) {
      setError("Enter a segment title and at least 5 characters of session notes.");
      return;
    }
    setError(null);
    setSuccess(null);
    try {
      await apiRequest(`/sessions/${selectedSessionId}/segments`, {
        method: "POST",
        body: {
          segments: [
            {
              title: segTitle.trim(),
              content_text: segText.trim(),
              start_offset_seconds: Math.max(0, parseInt(segStart, 10) || 0),
              end_offset_seconds: Math.max(1, parseInt(segEnd, 10) || 60),
            },
          ],
        },
      });
      setSegTitle("");
      setSegText("");
      setSuccess("Captured session segment stored and correlated with attention logs.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not attach session segment");
    }
  };

  const runRecovery = async () => {
    if (!selectedSessionId) return;
    setRecovering(true);
    setError(null);
    setSuccess(null);
    try {
      const rec = await apiRequest<MissedContentRecovery>(
        `/sessions/${selectedSessionId}/recover`,
        { method: "POST", timeoutMs: 185000 }
      );
      setRecovery(rec);
      setSuccess(
        rec.source_available
          ? "Missed-content recovery summary generated from captured content."
          : "Checked session: no captured content found."
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to run missed content recovery");
    } finally {
      setRecovering(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading performance dashboard..." />
      </div>
    );
  }

  return (
    <AppShell
      role="student"
      title="Performance & Recovery"
      subtitle="Real daily, weekly, and monthly metrics plus session gaze/head-pose reports and missed-content recovery."
    >
      <div className="mb-6 flex flex-wrap gap-2">
        {PERIODS.map((p) => (
          <button
            key={p.key}
            type="button"
            onClick={() => setPeriod(p.key)}
            className={`rounded-xl px-4 py-2 text-xs font-semibold transition ${
              period === p.key
                ? "bg-gradient-to-r from-electric-600 to-cyanbrand-500 text-white"
                : "border border-slate-700 bg-navy-900 text-slate-300 hover:text-white"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>

      <StatusBanner error={error} success={success} onRetry={() => loadAnalytics(period)} />

      {loading && !data ? (
        <LoadingPanel label="Aggregating study metrics..." />
      ) : data ? (
        <div className="space-y-6">
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Total Study Hours</p>
              <p className="mt-2 text-2xl font-bold text-white">
                {(data.total_study_hours ?? data.total_study_minutes / 60).toFixed(2)} hrs
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Today: {Math.round(data.daily_study_minutes ?? 0)}m • Week:{" "}
                {Math.round(data.weekly_study_minutes ?? 0)}m
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Average Attention</p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-400">
                {data.overall_attention_score !== null
                  ? `${Math.round(data.overall_attention_score)}%`
                  : "No data"}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Distractions: {data.total_distractions ?? 0} • Sessions: {data.total_sessions ?? 0}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Quiz Accuracy</p>
              <p className="mt-2 text-2xl font-bold text-electric-500">
                {data.overall_quiz_percentage !== null
                  ? `${Math.round(data.overall_quiz_percentage)}%`
                  : "No data"}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Correct: {data.total_correct_answers ?? 0} /{" "}
                {(data.total_correct_answers ?? 0) + (data.total_incorrect_answers ?? 0)}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Completed Tasks</p>
              <p className="mt-2 text-2xl font-bold text-emerald-400">
                {data.total_completed_tasks}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Quizzes taken: {data.total_quizzes ?? 0}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Learning Progress</p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-400">
                {data.learning_progress_delta_pct !== null && data.learning_progress_delta_pct !== undefined
                  ? `${data.learning_progress_delta_pct >= 0 ? "+" : ""}${data.learning_progress_delta_pct}%`
                  : "Baseline"}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Strong: {(data.strong_subjects ?? []).length} • Weak: {(data.weak_subjects ?? []).length}
              </p>
            </div>
          </section>

          <StreakAchievementsCard data={streaks} />

          <section className="grid gap-6 lg:grid-cols-2">
            <StudyHoursChart buckets={data.buckets} />
            <StudyHoursChart buckets={(weeklyData || data).buckets} />
            <QuizScoreTrendChart buckets={data.buckets} title="Quiz Score Trend" />
            <SubjectPerformanceBarChart subjects={data.subject_performance ?? []} />
            <AttentionScoreChart buckets={data.buckets} />
            <CorrectVsIncorrectChart
              correct={data.total_correct_answers ?? 0}
              incorrect={data.total_incorrect_answers ?? 0}
            />
            <QuizMarksChart buckets={data.buckets} />
            <CompletedTasksChart buckets={data.buckets} />
          </section>

          <section className="grid gap-6 lg:grid-cols-2">
            <div className="sg-card">
              <h2 className="mb-3 text-lg font-bold text-white">Strong &amp; Weak Subjects</h2>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5">
                  <p className="text-xs font-semibold uppercase text-emerald-300">Strong Subjects</p>
                  {(data.strong_subjects ?? []).length === 0 ? (
                    <p className="mt-1 text-xs text-slate-400">Keep logging sessions &amp; quizzes.</p>
                  ) : (
                    <ul className="mt-1 space-y-1 text-sm font-medium text-emerald-200">
                      {(data.strong_subjects ?? []).map((s) => (
                        <li key={s}>• {s}</li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
                  <p className="text-xs font-semibold uppercase text-amber-300">Weak Subjects</p>
                  {(data.weak_subjects ?? []).length === 0 ? (
                    <p className="mt-1 text-xs text-slate-400">No weak subjects flagged right now.</p>
                  ) : (
                    <ul className="mt-1 space-y-1 text-sm font-medium text-amber-200">
                      {(data.weak_subjects ?? []).map((s) => (
                        <li key={s}>• {s}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>

            <div className="sg-card">
              <h2 className="mb-3 text-lg font-bold text-white">Topic-Wise Performance</h2>
              {(data.topic_performance ?? []).length === 0 ? (
                <p className="text-sm text-slate-400">No topic quiz or mastery metrics recorded yet.</p>
              ) : (
                <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                  {(data.topic_performance ?? []).map((tp, i) => (
                    <div
                      key={`${tp.topic_name}-${i}`}
                      className="flex items-center justify-between rounded-xl border border-slate-800 bg-navy-950/70 px-3 py-2 text-xs"
                    >
                      <div>
                        <p className="font-semibold text-white">{tp.topic_name}</p>
                        <p className="text-slate-400">
                          {tp.subject_name || "Subject"} • {tp.quizzes_correct}/{tp.quizzes_total} Qs
                        </p>
                      </div>
                      <span
                        className={`rounded-full px-2.5 py-0.5 font-semibold ${
                          tp.is_weak
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-emerald-500/20 text-emerald-300"
                        }`}
                      >
                        {tp.accuracy_percentage !== null
                          ? `${Math.round(tp.accuracy_percentage)}%`
                          : "Pending"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          <section className="sg-card">
            <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-white">
              <AlertTriangle className="h-5 w-5 text-amber-400" />
              Identified Weak Topics
            </h2>
            {data.weak_topics.length === 0 ? (
              <p className="text-sm text-slate-400">
                No weak topics flagged yet. Weak topics appear automatically after quizzes or planner flags.
              </p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {data.weak_topics.map((wt) => (
                  <div
                    key={wt.topic_id}
                    className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5"
                  >
                    <p className="text-sm font-semibold text-amber-200">{wt.title}</p>
                    <p className="mt-1 text-xs text-amber-300/80">
                      {wt.chapter_name || "Core"} • Mastery:{" "}
                      {wt.mastery_score !== null ? `${Math.round(wt.mastery_score)}%` : "Pending"}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Session Attention Report & Missed Content Recovery */}
          <section className="sg-card space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="flex items-center gap-2 text-lg font-bold text-white">
                <Eye className="h-5 w-5 text-cyanbrand-400" />
                Session Attention Report &amp; Missed Content Recovery
              </h2>
              {sessions.length > 0 && (
                <select
                  aria-label="Select study session"
                  className="sg-input w-full sm:w-72"
                  value={selectedSessionId}
                  onChange={(e) => setSelectedSessionId(e.target.value)}
                >
                  {sessions.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.scheduled_date} — {s.chapter_name}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {sessions.length === 0 ? (
              <p className="text-sm text-slate-400">
                No study sessions recorded yet. Complete a monitored study session on mobile to inspect attention and recover missed content.
              </p>
            ) : (
              <>
                {attReport && (
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                      <p className="text-xs text-slate-400">Samples (Focused / Distracted)</p>
                      <p className="mt-1 text-sm font-semibold text-white">
                        {attReport.total_samples} ({attReport.focused_samples} / {attReport.distracted_samples})
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                      <p className="text-xs text-slate-400">Eye Gaze Breakdown</p>
                      <p className="mt-1 text-xs text-cyanbrand-300">
                        {Object.entries(attReport.gaze_breakdown)
                          .map(([k, v]) => `${k}: ${v}`)
                          .join(" • ") || "No samples"}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-navy-950/70 p-3">
                      <p className="text-xs text-slate-400">Head Pose Breakdown</p>
                      <p className="mt-1 text-xs text-slate-200">
                        {Object.entries(attReport.head_pose_breakdown)
                          .map(([k, v]) => `${k}: ${v}`)
                          .join(" • ") || "No samples"}
                      </p>
                    </div>
                  </div>
                )}

                <form onSubmit={attachSegment} className="space-y-3 rounded-xl border border-slate-800 bg-navy-950/60 p-4">
                  <p className="text-xs font-semibold uppercase text-slate-300">
                    Attach Captured Session Notes / Transcript Section
                  </p>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <input
                      className="sg-input sm:col-span-1"
                      value={segTitle}
                      onChange={(e) => setSegTitle(e.target.value)}
                      placeholder="Section title"
                    />
                    <input
                      className="sg-input"
                      type="number"
                      min={0}
                      value={segStart}
                      onChange={(e) => setSegStart(e.target.value)}
                      placeholder="Start sec (0)"
                    />
                    <input
                      className="sg-input"
                      type="number"
                      min={1}
                      value={segEnd}
                      onChange={(e) => setSegEnd(e.target.value)}
                      placeholder="End sec (120)"
                    />
                  </div>
                  <textarea
                    rows={2}
                    className="sg-input"
                    value={segText}
                    onChange={(e) => setSegText(e.target.value)}
                    placeholder="Paste permitted lecture notes or transcript text covered in this time window..."
                  />
                  <div className="flex flex-wrap gap-2">
                    <button type="submit" className="sg-btn-secondary">
                      Save Session Section
                    </button>
                    <button
                      type="button"
                      disabled={recovering}
                      onClick={runRecovery}
                      className="sg-btn-primary"
                    >
                      <RefreshCw className="h-4 w-4" />
                      {recovering ? "Recovering..." : "Recover Missed Content"}
                    </button>
                  </div>
                </form>

                {recovery && (
                  <div className="rounded-xl border border-cyanbrand-500/30 bg-navy-950/90 p-4">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-bold uppercase text-cyanbrand-400">
                        {recovery.source_available
                          ? `Missed Sections Found: ${recovery.missed_segments_count}`
                          : "Source Content Unavailable"}
                      </span>
                      {recovery.generator_model && (
                        <span className="text-[11px] text-slate-400">
                          Generator: {recovery.generator_model}
                        </span>
                      )}
                    </div>
                    <p className="whitespace-pre-wrap text-sm text-slate-200">
                      {recovery.recovery_summary}
                    </p>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      ) : null}
    </AppShell>
  );
}
