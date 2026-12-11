"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, MailCheck, ShieldCheck } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import {
  AttentionScoreChart,
  CorrectVsIncorrectChart,
  QuizMarksChart,
  QuizScoreTrendChart,
  StudyHoursChart,
  SubjectPerformanceBarChart,
} from "@/components/PerformanceCharts";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  EmailDeliveryLog,
  ParentalControlSettings,
  ParentStudentReport,
} from "@/types/api";

export default function ParentStudentReportPage() {
  const params = useParams<{ studentId: string }>();
  const studentId = params?.studentId;
  const { checkingAuth } = useRequireRole("parent");
  const [report, setReport] = useState<ParentStudentReport | null>(null);
  const [graphPeriod, setGraphPeriod] = useState<"daily" | "weekly">("weekly");
  const [controls, setControls] = useState<ParentalControlSettings | null>(null);
  const [savingControls, setSavingControls] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sendingType, setSendingType] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadReport = useCallback(async () => {
    if (!studentId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<ParentStudentReport>(
        `/parent/students/${studentId}/report`
      );
      setReport(res);
      if (res.parental_controls) {
        setControls(res.parental_controls);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load student report");
    } finally {
      setLoading(false);
    }
  }, [studentId]);

  useEffect(() => {
    if (!checkingAuth && studentId) {
      loadReport();
    }
  }, [checkingAuth, loadReport, studentId]);

  const saveControls = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!studentId || !controls) return;
    setSavingControls(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<ParentalControlSettings>(
        `/parent/students/${studentId}/controls`,
        {
          method: "PATCH",
          body: {
            receive_email_reports: controls.receive_email_reports,
            enforce_screen_pinning: controls.enforce_screen_pinning,
            max_daily_study_minutes: controls.max_daily_study_minutes,
            distraction_alert_threshold: controls.distraction_alert_threshold,
            notify_on_distraction_beep: controls.notify_on_distraction_beep,
            allowed_study_start_hour: controls.allowed_study_start_hour,
            allowed_study_end_hour: controls.allowed_study_end_hour,
          },
        }
      );
      setControls(updated);
      setSuccess("Parental control settings saved to PostgreSQL.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save parental controls");
    } finally {
      setSavingControls(false);
    }
  };

  const triggerSummary = async (
    reportType: "daily_summary" | "weekly_summary" | "monthly_summary"
  ) => {
    if (!studentId) return;
    setSendingType(reportType);
    setError(null);
    setSuccess(null);
    try {
      const logs = await apiRequest<EmailDeliveryLog[]>(
        `/parent/students/${studentId}/send-summary`,
        {
          method: "POST",
          body: { report_type: reportType },
        }
      );
      setSuccess(`Summary (${reportType}) status: ${logs[0]?.status || "queued"}`);
      await loadReport();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send summary email");
    } finally {
      setSendingType(null);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading parent report..." />
      </div>
    );
  }

  const chartAnalytics =
    graphPeriod === "daily" && report?.analytics_daily
      ? report.analytics_daily
      : report?.analytics_weekly;

  return (
    <AppShell
      role="parent"
      title={report ? `${report.overview.full_name} — Progress Report` : "Student Report"}
      subtitle="Daily & weekly graphs, distraction history, parental controls, and email delivery status."
    >
      <div className="mb-4">
        <Link
          href="/parent"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-cyanbrand-400 hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Parent Dashboard
        </Link>
      </div>

      <StatusBanner error={error} success={success} onRetry={loadReport} />

      {loading && !report ? (
        <LoadingPanel label="Loading detailed student report..." />
      ) : report ? (
        <div className="space-y-6">
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Total Study Hours</p>
              <p className="mt-2 text-2xl font-bold text-white">
                {(report.overview.total_study_minutes / 60).toFixed(1)} hrs
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Sessions</p>
              <p className="mt-2 text-2xl font-bold text-white">
                {report.overview.total_sessions}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Avg Attention</p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-400">
                {report.overview.average_attention_score !== null
                  ? `${Math.round(report.overview.average_attention_score)}%`
                  : "No data"}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Avg Quiz Score</p>
              <p className="mt-2 text-2xl font-bold text-electric-500">
                {report.overview.average_quiz_percentage !== null
                  ? `${Math.round(report.overview.average_quiz_percentage)}%`
                  : "No data"}
              </p>
            </div>
          </section>

          <div className="flex gap-2">
            {(["daily", "weekly"] as const).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setGraphPeriod(p)}
                className={`rounded-xl px-4 py-2 text-xs font-semibold capitalize transition ${
                  graphPeriod === p
                    ? "bg-gradient-to-r from-electric-600 to-cyanbrand-500 text-white"
                    : "border border-slate-700 bg-navy-900 text-slate-300"
                }`}
              >
                {p} Performance Graphs
              </button>
            ))}
          </div>

          {chartAnalytics && (
            <section className="grid gap-6 lg:grid-cols-2">
              <StudyHoursChart buckets={chartAnalytics.buckets} />
              <AttentionScoreChart buckets={chartAnalytics.buckets} />
              <QuizScoreTrendChart buckets={chartAnalytics.buckets} title="Quiz Score Trend" />
              <SubjectPerformanceBarChart subjects={report.subject_performance ?? []} />
              <QuizMarksChart buckets={chartAnalytics.buckets} />
              <CorrectVsIncorrectChart
                correct={report.total_correct_answers ?? 0}
                incorrect={report.total_incorrect_answers ?? 0}
              />
            </section>
          )}

          <section className="grid gap-4 sm:grid-cols-3">
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Learning Improvement</p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-400">
                {report.learning_improvement_pct !== null && report.learning_improvement_pct !== undefined
                  ? `${report.learning_improvement_pct >= 0 ? "+" : ""}${report.learning_improvement_pct}%`
                  : "Baseline"}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Strong Subjects</p>
              <p className="mt-2 text-sm font-semibold text-emerald-300">
                {(report.strong_subjects ?? []).join(", ") || "None highlighted yet"}
              </p>
            </div>
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase text-slate-400">Weak Subjects</p>
              <p className="mt-2 text-sm font-semibold text-amber-300">
                {(report.weak_subjects ?? []).join(", ") || "None flagged"}
              </p>
            </div>
          </section>

          {/* Parental Controls */}
          {controls && (
            <section className="sg-card">
              <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-white">
                <ShieldCheck className="h-5 w-5 text-cyanbrand-400" />
                Parental Control Settings
              </h2>
              <form onSubmit={saveControls} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <label className="flex items-center gap-2 text-sm text-slate-200">
                  <input
                    type="checkbox"
                    checked={controls.enforce_screen_pinning}
                    onChange={(e) =>
                      setControls({ ...controls, enforce_screen_pinning: e.target.checked })
                    }
                  />
                  Enforce Screen Pinning in Sessions
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-200">
                  <input
                    type="checkbox"
                    checked={controls.notify_on_distraction_beep}
                    onChange={(e) =>
                      setControls({ ...controls, notify_on_distraction_beep: e.target.checked })
                    }
                  />
                  Enable Audible Beep on Repeated Warnings
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-200">
                  <input
                    type="checkbox"
                    checked={controls.receive_email_reports}
                    onChange={(e) =>
                      setControls({ ...controls, receive_email_reports: e.target.checked })
                    }
                  />
                  Receive Automated Email Reports
                </label>
                <div>
                  <label className="block text-xs text-slate-400">Daily Max Study Minutes</label>
                  <input
                    type="number"
                    min={15}
                    max={720}
                    className="sg-input mt-1"
                    value={controls.max_daily_study_minutes}
                    onChange={(e) =>
                      setControls({
                        ...controls,
                        max_daily_study_minutes: parseInt(e.target.value, 10) || 180,
                      })
                    }
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400">Warnings Before Beep (1–5)</label>
                  <input
                    type="number"
                    min={1}
                    max={5}
                    className="sg-input mt-1"
                    value={controls.distraction_alert_threshold}
                    onChange={(e) =>
                      setControls({
                        ...controls,
                        distraction_alert_threshold: Math.min(5, Math.max(1, parseInt(e.target.value, 10) || 3)),
                      })
                    }
                  />
                </div>
                <div className="flex items-end">
                  <button type="submit" disabled={savingControls} className="sg-btn-primary w-full">
                    {savingControls ? "Saving..." : "Save Parental Controls"}
                  </button>
                </div>
              </form>
            </section>
          )}

          {/* Distraction History */}
          <section className="sg-card">
            <h2 className="mb-3 text-lg font-bold text-white">Recent Distraction History</h2>
            {!report.recent_distractions || report.recent_distractions.length === 0 ? (
              <p className="text-sm text-slate-400">No distraction events recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                      <th className="py-2 pr-4">Session</th>
                      <th className="py-2 pr-4">Reason</th>
                      <th className="py-2 pr-4">Warning</th>
                      <th className="py-2 pr-4">Score</th>
                      <th className="py-2">Beep</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {report.recent_distractions.map((d) => (
                      <tr key={d.id}>
                        <td className="py-2 pr-4 font-medium text-white">{d.chapter_name}</td>
                        <td className="py-2 pr-4 text-slate-300">{d.reason}</td>
                        <td className="py-2 pr-4 text-amber-300">Level {d.warning_level}</td>
                        <td className="py-2 pr-4 text-cyanbrand-400">{Math.round(d.attention_score)}%</td>
                        <td className="py-2 text-slate-300">{d.beep_triggered ? "Yes" : "No"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Session History */}
          <section className="sg-card">
            <h2 className="mb-3 text-lg font-bold text-white">Study Session History</h2>
            {report.recent_sessions.length === 0 ? (
              <p className="text-sm text-slate-400">No study sessions recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                      <th className="py-2 pr-4">Chapter</th>
                      <th className="py-2 pr-4">Date</th>
                      <th className="py-2 pr-4">Duration</th>
                      <th className="py-2 pr-4">Attention</th>
                      <th className="py-2 pr-4">Distractions</th>
                      <th className="py-2">Warnings / Beeps</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {report.recent_sessions.map((s) => (
                      <tr key={s.id}>
                        <td className="py-2.5 pr-4 font-medium text-white">{s.chapter_name}</td>
                        <td className="py-2.5 pr-4 text-slate-300">{s.scheduled_date}</td>
                        <td className="py-2.5 pr-4 text-slate-300">
                          {Math.round(s.actual_duration_seconds / 60)} min
                        </td>
                        <td className="py-2.5 pr-4 text-cyanbrand-400">
                          {s.average_attention_score !== null
                            ? `${Math.round(s.average_attention_score)}%`
                            : "N/A"}
                        </td>
                        <td className="py-2.5 pr-4 text-slate-300">{s.distraction_count}</td>
                        <td className="py-2.5 text-slate-300">
                          {s.warning_count} / {s.beep_count}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Quiz History */}
          <section className="sg-card">
            <h2 className="mb-3 text-lg font-bold text-white">Quiz History</h2>
            {report.recent_quizzes.length === 0 ? (
              <p className="text-sm text-slate-400">No quizzes submitted yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                      <th className="py-2 pr-4">Quiz</th>
                      <th className="py-2 pr-4">Score</th>
                      <th className="py-2 pr-4">Percentage</th>
                      <th className="py-2">Weak Topics</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {report.recent_quizzes.map((q) => (
                      <tr key={q.id}>
                        <td className="py-2.5 pr-4 font-medium text-white">{q.title}</td>
                        <td className="py-2.5 pr-4 text-slate-300">
                          {q.score ?? 0}/{q.max_score}
                        </td>
                        <td className="py-2.5 pr-4 text-cyanbrand-400">
                          {q.percentage !== null ? `${Math.round(q.percentage)}%` : "Pending"}
                        </td>
                        <td className="py-2.5 text-amber-300">
                          {q.weak_topics.length > 0
                            ? q.weak_topics.map((w) => w.topic_label).join(", ")
                            : "None"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Email Reporting Triggers & Delivery Logs */}
          <section className="sg-card">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h2 className="flex items-center gap-2 text-lg font-bold text-white">
                <MailCheck className="h-5 w-5 text-cyanbrand-400" />
                Email Reporting &amp; Delivery Status
              </h2>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={sendingType !== null}
                  onClick={() => triggerSummary("daily_summary")}
                  className="sg-btn-primary"
                >
                  {sendingType === "daily_summary" ? "Sending..." : "Send Daily Summary"}
                </button>
                <button
                  type="button"
                  disabled={sendingType !== null}
                  onClick={() => triggerSummary("weekly_summary")}
                  className="sg-btn-secondary"
                >
                  {sendingType === "weekly_summary" ? "Sending..." : "Send Weekly Summary"}
                </button>
                <button
                  type="button"
                  disabled={sendingType !== null}
                  onClick={() => triggerSummary("monthly_summary")}
                  className="sg-btn-ghost"
                >
                  {sendingType === "monthly_summary" ? "Sending..." : "Send Monthly Summary"}
                </button>
              </div>
            </div>

            {report.email_logs.length === 0 ? (
              <p className="text-sm text-slate-400">No email delivery logs recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                      <th className="py-2 pr-4">Report Type</th>
                      <th className="py-2 pr-4">Recipient</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2 pr-4">Retries</th>
                      <th className="py-2">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {report.email_logs.map((log) => (
                      <tr key={log.id}>
                        <td className="py-2.5 pr-4 font-medium text-white">{log.report_type}</td>
                        <td className="py-2.5 pr-4 text-slate-300">{log.recipient_email}</td>
                        <td className="py-2.5 pr-4">
                          <span className="rounded-full bg-navy-800 px-2.5 py-0.5 text-xs font-semibold uppercase text-cyanbrand-400">
                            {log.status}
                          </span>
                        </td>
                        <td className="py-2.5 pr-4 text-slate-300">
                          {log.retry_count}/{log.max_retries}
                        </td>
                        <td className="py-2.5 text-xs text-slate-400">
                          {log.last_error || (log.sent_at ? `Sent at ${log.sent_at}` : "Queued")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : null}
    </AppShell>
  );
}
