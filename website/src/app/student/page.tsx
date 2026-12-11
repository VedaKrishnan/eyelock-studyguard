"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Bell, BellRing, Calendar, CheckCircle2, Circle, Clock, Plus, Sparkles, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StreakAchievementsCard } from "@/components/StreakAchievementsCard";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  browserNotificationsSupported,
  checkAndNotifySmartReminders,
  getBrowserNotificationPermission,
  requestBrowserNotificationPermission,
} from "@/lib/notifications";
import { getSessionCheckpoint, saveSessionCheckpoint, StudySessionCheckpoint } from "@/lib/offlineSync";
import {
  HomeDashboard,
  NotificationPreferencesOut,
  SmartRemindersOut,
  StreakAndAchievementsOut,
  StudentProfile,
  StudySession,
  StudyTask,
} from "@/types/api";

export default function StudentHomePage() {
  const { checkingAuth } = useRequireRole("student");
  const [home, setHome] = useState<HomeDashboard | null>(null);
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [sessions, setSessions] = useState<StudySession[]>([]);
  const [streaks, setStreaks] = useState<StreakAndAchievementsOut | null>(null);
  const [reminders, setReminders] = useState<SmartRemindersOut | null>(null);
  const [checkpoint, setCheckpoint] = useState<StudySessionCheckpoint | null>(null);
  const [notifPermission, setNotifPermission] = useState<string>("default");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskMinutes, setNewTaskMinutes] = useState("30");
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setCheckpoint(getSessionCheckpoint());
    setNotifPermission(getBrowserNotificationPermission());
    try {
      const [h, prof, sess, strk, notifPrefs] = await Promise.all([
        apiRequest<HomeDashboard>("/student/home"),
        apiRequest<StudentProfile>("/student/profile"),
        apiRequest<StudySession[]>("/sessions"),
        apiRequest<StreakAndAchievementsOut>("/analytics/streaks").catch(() => null),
        apiRequest<NotificationPreferencesOut>("/auth/notification-preferences").catch(() => null),
      ]);
      setHome(h);
      setProfile(prof);
      setSessions(sess);
      setStreaks(strk);
      const rem = await checkAndNotifySmartReminders(notifPrefs);
      if (rem) setReminders(rem);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load student dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) {
      loadData();
    }
  }, [checkingAuth, loadData]);

  const handleAddTodo = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTaskTitle.trim() || !home) return;
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/student/tasks", {
        method: "POST",
        body: {
          title: newTaskTitle.trim(),
          scheduled_date: home.today,
          planned_duration_minutes: Math.max(5, parseInt(newTaskMinutes, 10) || 30),
          is_todo: true,
        },
      });
      setNewTaskTitle("");
      setSuccess("Task added to today's list.");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to add task");
    } finally {
      setSubmitting(false);
    }
  };

  const toggleTask = async (task: StudyTask) => {
    setError(null);
    try {
      await apiRequest(`/student/tasks/${task.id}`, {
        method: "PATCH",
        body: { status: task.status === "completed" ? "pending" : "completed" },
      });
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not update task");
    }
  };

  const deleteTask = async (taskId: string) => {
    setError(null);
    try {
      await apiRequest(`/student/tasks/${taskId}`, { method: "DELETE" });
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not delete task");
    }
  };

  const handleEnableBrowserNotifications = async () => {
    const res = await requestBrowserNotificationPermission();
    setNotifPermission(res);
    if (res === "granted") {
      setSuccess("Browser reminder notifications enabled.");
      const rem = await checkAndNotifySmartReminders(null);
      if (rem) setReminders(rem);
    } else if (res === "denied") {
      setError("Browser notifications are blocked in site settings. Enable them from your browser address bar to receive study alerts.");
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Verifying student session..." />
      </div>
    );
  }

  const goalMinutes = profile?.daily_study_goal_minutes ?? 120;
  const studiedMinutes = home?.total_today_minutes_studied ?? 0;
  const progressPct = Math.min(100, Math.round((studiedMinutes / Math.max(goalMinutes, 1)) * 100));

  return (
    <AppShell
      role="student"
      title="Student Home"
      subtitle="Today's study tasks, upcoming schedule, and real-time study progress."
    >
      <StatusBanner error={error} success={success} onRetry={loadData} />

      {loading && !home ? (
        <LoadingPanel label="Loading your study hub..." />
      ) : home ? (
        <div className="space-y-6">
          {checkpoint && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs sm:text-sm">
              <div>
                <p className="font-bold text-amber-600 dark:text-amber-300">
                  Saved Unfinished Study Session Checkpoint
                </p>
                <p className="text-slate-600 dark:text-slate-300">
                  {checkpoint.subjectName}: {checkpoint.chapterName} ({Math.round(checkpoint.elapsedSeconds / 60)} min elapsed).
                </p>
              </div>
              <div className="flex gap-2">
                <Link href="/student/monitor" className="sg-btn-primary text-xs">
                  Resume / Finalize Session
                </Link>
                <button
                  type="button"
                  onClick={() => {
                    saveSessionCheckpoint(null);
                    setCheckpoint(null);
                  }}
                  className="sg-btn-ghost text-xs"
                >
                  Dismiss
                </button>
              </div>
            </div>
          )}

          {/* Progress Overview */}
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sg-card">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Studied Today
              </p>
              <p className="mt-2 text-2xl font-bold text-white">{studiedMinutes} min</p>
              <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-navy-950">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-electric-600 to-cyanbrand-400"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
              <p className="mt-1.5 text-xs text-slate-400">
                {progressPct}% of {goalMinutes} min daily goal
              </p>
            </div>

            <div className="sg-card">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Today&apos;s Tasks
              </p>
              <p className="mt-2 text-2xl font-bold text-cyanbrand-400">
                {home.completed_today_count}/{home.daily_todos.length}
              </p>
              <p className="mt-1 text-xs text-slate-400">Completed on {home.today}</p>
            </div>

            <div className="sg-card">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Upcoming Exams
              </p>
              <p className="mt-2 text-2xl font-bold text-white">{home.upcoming_exams_count}</p>
              <Link
                href="/student/planner"
                className="mt-1 inline-block text-xs font-semibold text-cyanbrand-400 hover:underline"
              >
                Open Exam Planner →
              </Link>
            </div>

            <div className="sg-card">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Subjects Tracked
              </p>
              <p className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">{home.subjects.length}</p>
              <Link
                href="/student/chat"
                className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-electric-500 hover:underline"
              >
                <Sparkles className="h-3.5 w-3.5" /> Ask AI Tutor
              </Link>
            </div>
          </section>

          <StreakAchievementsCard data={streaks} compact />

          {reminders && (
            <section className="sg-card space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <BellRing className="h-5 w-5 text-cyanbrand-500" />
                  <h2 className="text-base font-bold text-slate-900 dark:text-white">
                    Smart Study Reminders ({reminders.total_pending})
                  </h2>
                </div>
                {browserNotificationsSupported() && notifPermission !== "granted" && (
                  <button
                    type="button"
                    onClick={handleEnableBrowserNotifications}
                    className="sg-btn-secondary py-1.5 text-xs"
                  >
                    <Bell className="h-3.5 w-3.5" />
                    Enable Browser Alerts
                  </button>
                )}
              </div>
              {reminders.quiet_hours_active && (
                <p className="text-xs text-amber-600 dark:text-amber-300">
                  Quiet Hours are currently active — browser popup alerts are muted until your quiet window ends.
                </p>
              )}
              {reminders.reminders.length === 0 ? (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  No urgent reminders right now. You are on track with upcoming exams and today&apos;s goal.
                </p>
              ) : (
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {reminders.reminders.slice(0, 4).map((r) => (
                    <div
                      key={r.dedup_key}
                      className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3 text-xs"
                    >
                      <p className="font-semibold text-slate-900 dark:text-white">{r.title}</p>
                      <p className="mt-0.5 text-slate-600 dark:text-slate-400">{r.body}</p>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Today's Tasks */}
            <section className="sg-card">
              <h2 className="mb-4 text-lg font-bold text-white">Today&apos;s To-Do List</h2>
              <form onSubmit={handleAddTodo} className="mb-4 flex flex-wrap gap-2">
                <input
                  className="sg-input min-w-[180px] flex-1"
                  value={newTaskTitle}
                  onChange={(e) => setNewTaskTitle(e.target.value)}
                  placeholder="Add a study task for today..."
                />
                <input
                  type="number"
                  min={5}
                  max={480}
                  className="sg-input w-24"
                  value={newTaskMinutes}
                  onChange={(e) => setNewTaskMinutes(e.target.value)}
                  aria-label="Duration in minutes"
                />
                <button type="submit" disabled={submitting} className="sg-btn-primary">
                  <Plus className="h-4 w-4" />
                  Add
                </button>
              </form>

              {home.daily_todos.length === 0 ? (
                <p className="rounded-xl border border-dashed border-slate-700 p-6 text-center text-sm text-slate-400">
                  No tasks scheduled for today yet. Add one above or generate a daily plan in Exam Planner.
                </p>
              ) : (
                <ul className="divide-y divide-slate-800/80">
                  {home.daily_todos.map((task) => {
                    const done = task.status === "completed";
                    return (
                      <li key={task.id} className="flex items-center justify-between gap-3 py-3">
                        <button
                          type="button"
                          onClick={() => toggleTask(task)}
                          className="flex flex-1 items-center gap-3 text-left"
                        >
                          {done ? (
                            <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" />
                          ) : (
                            <Circle className="h-5 w-5 shrink-0 text-slate-500 hover:text-cyanbrand-400" />
                          )}
                          <div>
                            <p
                              className={`text-sm font-medium ${
                                done ? "text-slate-500 line-through" : "text-slate-100"
                              }`}
                            >
                              {task.title}
                            </p>
                            <p className="text-xs text-slate-400">
                              {task.planned_duration_minutes} min • {task.status}
                            </p>
                          </div>
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteTask(task.id)}
                          aria-label={`Delete ${task.title}`}
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-400"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* Upcoming Study Tasks & Study Sessions */}
            <div className="space-y-6">
              <section className="sg-card">
                <h2 className="mb-3 text-lg font-bold text-white">Upcoming Study Tasks</h2>
                {home.upcoming_tasks.length === 0 ? (
                  <p className="text-sm text-slate-400">
                    No upcoming tasks queued. Visit Exam Planner to divide subjects into topics and generate a schedule.
                  </p>
                ) : (
                  <ul className="divide-y divide-slate-800/80">
                    {home.upcoming_tasks.slice(0, 6).map((t) => (
                      <li key={t.id} className="flex items-center justify-between gap-2 py-2.5">
                        <div>
                          <p className="text-sm font-medium text-slate-100">{t.title}</p>
                          <p className="flex items-center gap-2 text-xs text-slate-400">
                            <Calendar className="h-3.5 w-3.5 text-cyanbrand-400" />
                            {t.scheduled_date} • {t.planned_duration_minutes} min
                          </p>
                        </div>
                        <span className="rounded-full bg-navy-800 px-2.5 py-0.5 text-xs font-semibold text-cyanbrand-400">
                          P{Math.round(t.priority_score)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="sg-card">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h2 className="text-lg font-bold text-white">Recent Monitored Sessions</h2>
                  <Link
                    href="/student/monitor"
                    className="text-xs font-semibold text-cyanbrand-400 hover:underline"
                  >
                    Launch Camera Monitor →
                  </Link>
                </div>
                {sessions.length === 0 ? (
                  <p className="text-sm text-slate-400">
                    No monitored study sessions recorded yet. Start a camera-monitored session in Camera Monitor or on the Android app.
                  </p>
                ) : (
                  <ul className="divide-y divide-slate-800/80">
                    {sessions.slice(0, 5).map((s) => (
                      <li key={s.id} className="flex items-center justify-between gap-3 py-2.5">
                        <div>
                          <p className="text-sm font-semibold text-white">{s.chapter_name}</p>
                          <p className="flex items-center gap-2 text-xs text-slate-400">
                            <Clock className="h-3.5 w-3.5 text-electric-500" />
                            {s.scheduled_date} • {Math.round(s.actual_duration_seconds / 60)} min •{" "}
                            {s.status}
                          </p>
                        </div>
                        <div className="flex items-center gap-3">
                          <span className="text-xs font-semibold text-cyanbrand-600 dark:text-cyanbrand-400">
                            {s.average_attention_score !== null
                              ? `${Math.round(s.average_attention_score)}% focus`
                              : "No samples"}
                          </span>
                          <Link
                            href={`/student/sessions/${s.id}/summary`}
                            className="text-xs font-semibold text-electric-500 hover:underline"
                          >
                            Summary →
                          </Link>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
