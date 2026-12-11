"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Eye,
  ShieldAlert,
  Target,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import { SessionSummaryOut } from "@/types/api";

const FOCUS_CATEGORY_NAMES: Record<string, string> = {
  tab_switch: "Tab Switches",
  window_blur: "Window Focus Lost",
  fullscreen_exit: "Full-Screen Exits",
  browser_minimized: "Browser Minimized",
  camera_interrupted: "Camera Interruptions",
};

export default function StudentSessionSummaryPage() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = params?.sessionId;
  const { checkingAuth } = useRequireRole("student");
  const [summary, setSummary] = useState<SessionSummaryOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<SessionSummaryOut>(`/sessions/${sessionId}/summary`);
      setSummary(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load session summary");
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => {
    if (!checkingAuth && sessionId) {
      void loadSummary();
    }
  }, [checkingAuth, loadSummary, sessionId]);

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading study session summary..." />
      </div>
    );
  }

  const durationMinutes = summary
    ? Math.max(0, Math.round((summary.actual_duration_seconds / 60) * 10) / 10)
    : 0;
  const focusCategories = summary ? Object.entries(summary.focus_violation_counts || {}) : [];
  const attentionReasons = summary ? Object.entries(summary.distraction_reason_counts || {}) : [];

  return (
    <AppShell
      role="student"
      title="Study Session Summary"
      subtitle="Verified session duration, visual attention metrics, focus-lock interruptions, and next steps."
    >
      <div className="mb-4">
        <Link href="/student/monitor" className="sg-btn-ghost text-xs">
          <ArrowLeft className="h-4 w-4" />
          Back to Camera Monitor
        </Link>
      </div>

      <StatusBanner error={error} onRetry={loadSummary} />

      {loading && !summary ? (
        <LoadingPanel label="Computing session summary from PostgreSQL..." />
      ) : summary ? (
        <div className="space-y-6">
          <section className="sg-card border-emerald-500/40 bg-emerald-500/5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-emerald-600 dark:text-emerald-300">
                  <CheckCircle2 className="h-4 w-4" />
                  Session {summary.session.status}
                </p>
                <h2 className="mt-1 text-2xl font-bold text-slate-900 dark:text-white">
                  {summary.subject_name} — {summary.session.chapter_name}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Started {new Date(summary.session.started_at).toLocaleString()}
                  {summary.session.ended_at
                    ? ` • Ended ${new Date(summary.session.ended_at).toLocaleTimeString()}`
                    : ""}
                </p>
              </div>
              <Link
                href={`/student/quiz?sessionId=${summary.session.id}`}
                className="sg-btn-primary"
              >
                <ClipboardCheck className="h-4 w-4" />
                Start / Review Topic Quiz
              </Link>
            </div>
          </section>

          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sg-card">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <Clock className="h-4 w-4 text-electric-500" />
                Valid Study Duration
              </p>
              <p className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">
                {durationMinutes} min
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {summary.actual_duration_seconds}s recorded (planned{" "}
                {summary.session.planned_duration_minutes}m)
              </p>
            </div>

            <div className="sg-card">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <Eye className="h-4 w-4 text-cyanbrand-500" />
                Average Attention
              </p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-600 dark:text-cyanbrand-400">
                {summary.attention_percentage !== null
                  ? `${Math.round(summary.attention_percentage)}%`
                  : "No face samples"}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {summary.valid_observations_count}/{summary.total_observations_count} valid observations
              </p>
            </div>

            <div className="sg-card">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <ShieldAlert className="h-4 w-4 text-amber-500" />
                Focus Lock Interruptions
              </p>
              <p className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">
                {summary.focus_violations_count}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Total distraction events logged: {summary.distraction_events_count}
              </p>
            </div>

            <div className="sg-card">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <Target className="h-4 w-4 text-emerald-500" />
                Daily Goal Progress
              </p>
              <p className="mt-2 text-2xl font-bold text-emerald-600 dark:text-emerald-400">
                {Math.round(summary.daily_goal_progress_pct)}%
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {summary.today_study_minutes} / {summary.daily_goal_minutes} min studied today
              </p>
            </div>
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            <section className="sg-card space-y-3">
              <h3 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
                <AlertTriangle className="h-4 w-4 text-amber-500" />
                Focus &amp; Attention Event Breakdown
              </h3>
              {focusCategories.length === 0 && attentionReasons.length === 0 ? (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Zero browser focus interruptions or attention warnings recorded in this session.
                </p>
              ) : (
                <div className="space-y-3 text-xs">
                  {focusCategories.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {focusCategories.map(([cat, count]) => (
                        <span
                          key={cat}
                          className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 font-semibold text-amber-600 dark:text-amber-300"
                        >
                          {FOCUS_CATEGORY_NAMES[cat] || cat}: {count}
                        </span>
                      ))}
                    </div>
                  )}
                  {attentionReasons.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {attentionReasons.map(([reason, count]) => (
                        <span
                          key={reason}
                          className="rounded-lg border border-slate-200 dark:border-slate-700 bg-navy-950/70 px-2.5 py-1"
                        >
                          {reason}: {count}x
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            <section className="sg-card space-y-3">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Study Coaching Suggestions
              </h3>
              <ul className="space-y-2 text-xs text-slate-600 dark:text-slate-300">
                {summary.suggestions.map((item, idx) => (
                  <li key={idx} className="flex items-start gap-2">
                    <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-cyanbrand-500" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-2 pt-2">
                <Link href="/student/performance" className="sg-btn-ghost text-xs">
                  <BarChart3 className="h-4 w-4" />
                  View Analytics
                </Link>
                <Link
                  href={`/student/quiz?sessionId=${summary.session.id}`}
                  className="sg-btn-secondary text-xs"
                >
                  <ClipboardCheck className="h-4 w-4" />
                  Generate Post-Session Quiz
                </Link>
              </div>
            </section>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
