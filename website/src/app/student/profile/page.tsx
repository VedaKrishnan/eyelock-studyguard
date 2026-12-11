"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Bell, CheckCircle2, Copy, LockKeyhole, Mail, Plus, RefreshCw, Save, ShieldAlert, ShieldCheck, SunMoon, Trash2 } from "lucide-react";
import Link from "next/link";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  browserNotificationsSupported,
  getBrowserNotificationPermission,
  requestBrowserNotificationPermission,
} from "@/lib/notifications";
import {
  NotificationPreferencesOut,
  ParentEmailVerificationResponse,
  StudentProfile,
  Subject,
} from "@/types/api";

export default function StudentProfilePage() {
  const { checkingAuth } = useRequireRole("student");
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [fullName, setFullName] = useState("");
  const [educationLevel, setEducationLevel] = useState("");
  const [curriculum, setCurriculum] = useState("");
  const [course, setCourse] = useState("");
  const [dailyGoal, setDailyGoal] = useState("120");
  const [parentEmail, setParentEmail] = useState("");
  const [editingParentEmail, setEditingParentEmail] = useState(false);
  const [savingParentEmail, setSavingParentEmail] = useState(false);
  const [sendingVerification, setSendingVerification] = useState(false);
  const [verificationCode, setVerificationCode] = useState("");
  const [verifyingCode, setVerifyingCode] = useState(false);
  const [bio, setBio] = useState("");

  const [newSubjName, setNewSubjName] = useState("");
  const [newSubjCode, setNewSubjCode] = useState("");
  const [newSubjWeak, setNewSubjWeak] = useState(false);

  const [notifPrefs, setNotifPrefs] = useState<NotificationPreferencesOut | null>(null);
  const [savingNotifs, setSavingNotifs] = useState(false);
  const [browserPerm, setBrowserPerm] = useState("default");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    setBrowserPerm(getBrowserNotificationPermission());
    try {
      const [prof, subjs, np] = await Promise.all([
        apiRequest<StudentProfile>("/student/profile"),
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<NotificationPreferencesOut>("/auth/notification-preferences").catch(() => null),
      ]);
      setProfile(prof);
      setSubjects(subjs);
      setNotifPrefs(np);
      setFullName(prof.user.full_name);
      setEducationLevel(prof.education_level);
      setCurriculum(prof.curriculum);
      setCourse(prof.course);
      setDailyGoal(String(prof.daily_study_goal_minutes));
      setParentEmail(prof.parent_email || "");
      setBio(prof.bio);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load profile");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadAll();
  }, [checkingAuth, loadAll]);

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/student/profile", {
        method: "PATCH",
        body: {
          full_name: fullName.trim(),
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
          bio: bio.trim(),
          daily_study_goal_minutes: Math.max(15, parseInt(dailyGoal, 10) || 120),
        },
      });
      setSuccess("Student profile saved.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update profile");
    } finally {
      setSaving(false);
    }
  };

  const saveParentEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = parentEmail.trim().toLowerCase();
    if (!trimmed || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      setError("Please enter a valid parent email address.");
      return;
    }
    setSavingParentEmail(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<StudentProfile>("/student/profile", {
        method: "PATCH",
        body: { parent_email: trimmed },
      });
      setProfile(updated);
      setParentEmail(updated.parent_email || "");
      setEditingParentEmail(false);
      setSuccess(
        updated.parent_email_verified
          ? "Parent email saved and verified."
          : "Parent email saved. Send a verification email and enter the 6-digit code (or click the link) to enable automatic exam reports."
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save parent email");
    } finally {
      setSavingParentEmail(false);
    }
  };

  const sendParentVerification = async () => {
    setSendingVerification(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<ParentEmailVerificationResponse>(
        "/student/parent-email/send-verification",
        { method: "POST" }
      );
      if (res.sent || res.already_verified) {
        setSuccess(res.message);
      } else {
        setError(res.failure_reason ? `${res.message} (${res.failure_reason})` : res.message);
      }
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to send verification email");
    } finally {
      setSendingVerification(false);
    }
  };

  const confirmVerificationCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!verificationCode.trim()) return;
    setVerifyingCode(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<StudentProfile>("/student/parent-email/verify", {
        method: "POST",
        body: { code: verificationCode.trim() },
      });
      setProfile(updated);
      setVerificationCode("");
      setSuccess("Parent email verified successfully. Automatic exam completion reports are now active.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Invalid or expired verification code");
    } finally {
      setVerifyingCode(false);
    }
  };

  const addSubject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSubjName.trim()) return;
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/student/subjects", {
        method: "POST",
        body: {
          name: newSubjName.trim(),
          code: newSubjCode.trim(),
          is_weak: newSubjWeak,
          manual_priority: newSubjWeak ? 5 : 3,
        },
      });
      setNewSubjName("");
      setNewSubjCode("");
      setNewSubjWeak(false);
      setSuccess("Subject added.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not add subject");
    }
  };

  const toggleWeak = async (subj: Subject) => {
    try {
      await apiRequest(`/student/subjects/${subj.id}`, {
        method: "PATCH",
        body: { is_weak: !subj.is_weak },
      });
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update subject");
    }
  };

  const deleteSubject = async (id: string) => {
    try {
      await apiRequest(`/student/subjects/${id}`, { method: "DELETE" });
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete subject");
    }
  };

  const saveNotifPrefs = async (patch: Partial<NotificationPreferencesOut>) => {
    if (!notifPrefs) return;
    const optimistic = { ...notifPrefs, ...patch };
    setNotifPrefs(optimistic);
    setSavingNotifs(true);
    setError(null);
    try {
      const saved = await apiRequest<NotificationPreferencesOut>("/auth/notification-preferences", {
        method: "PUT",
        body: patch,
      });
      setNotifPrefs(saved);
      setSuccess("Smart reminder preferences updated.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save notification preferences");
    } finally {
      setSavingNotifs(false);
    }
  };

  const copyLinkCode = async () => {
    if (!profile?.link_code || typeof navigator === "undefined") return;
    await navigator.clipboard.writeText(profile.link_code);
    setSuccess(`Copied Parent Link Code: ${profile.link_code}`);
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading profile..." />
      </div>
    );
  }

  return (
    <AppShell
      role="student"
      title="Student Profile"
      subtitle="Education level, curriculum, course, subjects, and parent linking code."
    >
      <StatusBanner error={error} success={success} onRetry={loadAll} />

      {loading && !profile ? (
        <LoadingPanel label="Fetching student profile..." />
      ) : profile ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-6">
            <section className="sg-card border-cyanbrand-500/30 bg-gradient-to-br from-navy-900 to-navy-850">
              <p className="text-xs font-semibold uppercase tracking-wider text-cyanbrand-400">
                Parent Link Code
              </p>
              <div className="mt-2 flex items-center justify-between gap-3">
                <span className="text-3xl font-extrabold tracking-wide text-white">
                  {profile.link_code}
                </span>
                <button type="button" onClick={copyLinkCode} className="sg-btn-secondary">
                  <Copy className="h-4 w-4" />
                  Copy Code
                </button>
              </div>
              <p className="mt-2 text-xs text-slate-400">
                Share this code with your parent so they can link their Parent Dashboard account.
              </p>
              {profile.linked_parents.length > 0 && (
                <p className="mt-3 text-xs font-semibold text-emerald-400">
                  Linked Parents:{" "}
                  {profile.linked_parents.map((p) => `${p.full_name} (${p.email})`).join(", ")}
                </p>
              )}
            </section>

            <section className="sg-card space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-bold text-white">Parent Email &amp; Status</h2>
                  {profile.parent_email_status === "verified" ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Verified
                    </span>
                  ) : profile.parent_email_status === "delivery_failed" ? (
                    <span className="rounded-full border border-rose-500/40 bg-rose-500/15 px-2.5 py-0.5 text-xs font-semibold text-rose-300">
                      Delivery Failed
                    </span>
                  ) : profile.parent_email ? (
                    <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-300">
                      Pending Verification
                    </span>
                  ) : (
                    <span className="rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-xs font-semibold text-slate-400">
                      Not Configured
                    </span>
                  )}
                </div>
                {!editingParentEmail && profile.parent_email && (
                  <button
                    type="button"
                    onClick={() => {
                      setParentEmail(profile.parent_email || "");
                      setEditingParentEmail(true);
                    }}
                    className="sg-btn-ghost text-xs"
                  >
                    Edit Email
                  </button>
                )}
              </div>

              {!editingParentEmail && profile.parent_email ? (
                <div className="space-y-3">
                  <div className="flex items-center gap-2 rounded-xl border border-slate-700 bg-navy-950/70 px-4 py-3 text-sm font-semibold text-cyanbrand-400">
                    <Mail className="h-4 w-4 shrink-0" />
                    <span>{profile.parent_email}</span>
                  </div>

                  {!profile.parent_email_verified && (
                    <div className="space-y-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100">
                      <p>
                        Verify this parent email before sensitive exam completion reports can be delivered.
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={sendingVerification}
                          onClick={sendParentVerification}
                          className="sg-btn-secondary inline-flex items-center gap-1.5 text-xs"
                        >
                          <RefreshCw className={`h-3.5 w-3.5 ${sendingVerification ? "animate-spin" : ""}`} />
                          {sendingVerification
                            ? "Sending..."
                            : profile.parent_email_last_sent_at
                            ? "Resend Verification"
                            : "Send Verification Email"}
                        </button>
                      </div>
                      <form onSubmit={confirmVerificationCode} className="flex flex-wrap gap-2">
                        <input
                          type="text"
                          inputMode="numeric"
                          maxLength={8}
                          className="sg-input max-w-[180px] text-xs"
                          value={verificationCode}
                          onChange={(e) => setVerificationCode(e.target.value)}
                          placeholder="Enter 6-digit code"
                        />
                        <button
                          type="submit"
                          disabled={verifyingCode || !verificationCode.trim()}
                          className="sg-btn-primary inline-flex items-center gap-1.5 text-xs disabled:opacity-50"
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          {verifyingCode ? "Verifying..." : "Verify Code"}
                        </button>
                      </form>
                    </div>
                  )}

                  <div className="rounded-xl border border-slate-800 bg-navy-950/60 p-3 text-xs text-slate-300 space-y-1">
                    <p>
                      <span className="text-slate-400">Verification Status:</span>{" "}
                      {profile.parent_email_verified
                        ? `Verified${
                            profile.parent_email_verified_at
                              ? ` on ${new Date(profile.parent_email_verified_at).toLocaleString()}`
                              : ""
                          }`
                        : "Pending parent verification"}
                    </p>
                    <p>
                      <span className="text-slate-400">Last Email Delivery:</span>{" "}
                      {profile.last_email_status ? profile.last_email_status.toUpperCase() : "None yet"}
                      {profile.last_email_sent_at
                        ? ` • ${new Date(profile.last_email_sent_at).toLocaleString()}`
                        : ""}
                    </p>
                    {profile.last_email_error && (
                      <p className="text-rose-300">Note: {profile.last_email_error}</p>
                    )}
                  </div>
                </div>
              ) : (
                <form onSubmit={saveParentEmail} className="space-y-3">
                  {!profile.parent_email && (
                    <p className="text-xs text-amber-300">
                      Enter a valid parent email address to receive verification and automatic exam completion PDF reports.
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <input
                      type="email"
                      className="sg-input flex-1"
                      value={parentEmail}
                      onChange={(e) => setParentEmail(e.target.value)}
                      placeholder="parent@example.com"
                    />
                    <button
                      type="submit"
                      disabled={savingParentEmail}
                      className="sg-btn-primary"
                    >
                      <Save className="h-4 w-4" />
                      {savingParentEmail ? "Saving..." : "Save Parent Email"}
                    </button>
                    {profile.parent_email && (
                      <button
                        type="button"
                        onClick={() => {
                          setParentEmail(profile.parent_email || "");
                          setEditingParentEmail(false);
                        }}
                        className="sg-btn-ghost"
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                </form>
              )}
            </section>

            <form onSubmit={saveProfile} className="sg-card space-y-4">
              <h2 className="text-lg font-bold text-white">Academic Details</h2>
              <div>
                <label htmlFor="prof-name" className="mb-1 block text-xs font-semibold text-slate-300">
                  Full Name
                </label>
                <input
                  id="prof-name"
                  className="sg-input"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="prof-edu" className="mb-1 block text-xs font-semibold text-slate-300">
                    Education Level
                  </label>
                  <input
                    id="prof-edu"
                    className="sg-input"
                    value={educationLevel}
                    onChange={(e) => setEducationLevel(e.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor="prof-curr" className="mb-1 block text-xs font-semibold text-slate-300">
                    Curriculum
                  </label>
                  <input
                    id="prof-curr"
                    className="sg-input"
                    value={curriculum}
                    onChange={(e) => setCurriculum(e.target.value)}
                  />
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="prof-course" className="mb-1 block text-xs font-semibold text-slate-300">
                    Course / Program
                  </label>
                  <input
                    id="prof-course"
                    className="sg-input"
                    value={course}
                    onChange={(e) => setCourse(e.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor="prof-goal" className="mb-1 block text-xs font-semibold text-slate-300">
                    Daily Study Goal (min)
                  </label>
                  <input
                    id="prof-goal"
                    type="number"
                    min={15}
                    max={720}
                    className="sg-input"
                    value={dailyGoal}
                    onChange={(e) => setDailyGoal(e.target.value)}
                  />
                </div>
              </div>
              <div>
                <label htmlFor="prof-bio" className="mb-1 block text-xs font-semibold text-slate-300">
                  Study Notes / Bio
                </label>
                <textarea
                  id="prof-bio"
                  rows={3}
                  className="sg-input"
                  value={bio}
                  onChange={(e) => setBio(e.target.value)}
                />
              </div>
              <button type="submit" disabled={saving} className="sg-btn-primary">
                <Save className="h-4 w-4" />
                {saving ? "Saving..." : "Save Profile"}
              </button>
            </form>

            {/* Theme, Smart Reminders & Security Links */}
            <section className="sg-card space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <SunMoon className="h-5 w-5 text-cyanbrand-500" />
                  <div>
                    <h2 className="text-base font-bold text-slate-900 dark:text-white">
                      Appearance &amp; Synced Theme
                    </h2>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Light, Dark, or System preference saved to this browser and your account.
                    </p>
                  </div>
                </div>
                <ThemeToggle />
              </div>

              {notifPrefs && (
                <div className="border-t border-slate-200 dark:border-slate-800 pt-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Bell className="h-4 w-4 text-electric-500" />
                      <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                        Smart Study Reminders &amp; Quiet Hours
                      </h3>
                    </div>
                    {browserNotificationsSupported() && browserPerm !== "granted" && (
                      <button
                        type="button"
                        onClick={async () => {
                          const p = await requestBrowserNotificationPermission();
                          setBrowserPerm(p);
                        }}
                        className="sg-btn-secondary py-1 text-xs"
                      >
                        Allow Browser Popups
                      </button>
                    )}
                  </div>

                  <div className="grid gap-2 sm:grid-cols-2 text-xs">
                    {[
                      { key: "study_reminders_enabled", label: "Study Task Reminders" },
                      { key: "exam_reminders_enabled", label: "Upcoming Exam Alerts" },
                      { key: "goal_reminders_enabled", label: "Daily Study Goal Reminders" },
                      { key: "missed_session_reminders_enabled", label: "Missed Session Follow-Ups" },
                      { key: "quiet_hours_enabled", label: "Enable Quiet Hours (No Alerts)" },
                    ].map((opt) => (
                      <label key={opt.key} className="flex items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-navy-950/60 px-3 py-2">
                        <input
                          type="checkbox"
                          disabled={savingNotifs}
                          checked={Boolean(notifPrefs[opt.key as keyof NotificationPreferencesOut])}
                          onChange={(e) =>
                            void saveNotifPrefs({ [opt.key]: e.target.checked })
                          }
                          className="h-4 w-4 rounded"
                        />
                        <span>{opt.label}</span>
                      </label>
                    ))}
                  </div>

                  {notifPrefs.quiet_hours_enabled && (
                    <div className="grid grid-cols-2 gap-3 text-xs">
                      <div>
                        <label className="mb-1 block font-semibold">Quiet Start Hour (0–23)</label>
                        <input
                          type="number"
                          min={0}
                          max={23}
                          className="sg-input"
                          value={notifPrefs.quiet_hours_start}
                          onChange={(e) =>
                            void saveNotifPrefs({ quiet_hours_start: Math.min(23, Math.max(0, Number(e.target.value) || 0)) })
                          }
                        />
                      </div>
                      <div>
                        <label className="mb-1 block font-semibold">Quiet End Hour (0–23)</label>
                        <input
                          type="number"
                          min={0}
                          max={23}
                          className="sg-input"
                          value={notifPrefs.quiet_hours_end}
                          onChange={(e) =>
                            void saveNotifPrefs({ quiet_hours_end: Math.min(23, Math.max(0, Number(e.target.value) || 0)) })
                          }
                        />
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="flex flex-wrap gap-2 border-t border-slate-200 dark:border-slate-800 pt-4">
                <Link href="/student/security" className="sg-btn-ghost text-xs">
                  <LockKeyhole className="h-4 w-4 text-cyanbrand-500" />
                  Account Security &amp; Passkeys
                </Link>
                <Link href="/student/privacy" className="sg-btn-ghost text-xs">
                  <ShieldAlert className="h-4 w-4 text-emerald-500" />
                  Privacy Dashboard
                </Link>
              </div>
            </section>
          </div>

          <section className="sg-card">
            <h2 className="mb-4 text-lg font-bold text-white">Subjects ({subjects.length})</h2>
            <form onSubmit={addSubject} className="mb-5 space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <input
                  required
                  className="sg-input"
                  value={newSubjName}
                  onChange={(e) => setNewSubjName(e.target.value)}
                  placeholder="Subject name (e.g., Calculus)"
                />
                <input
                  className="sg-input"
                  value={newSubjCode}
                  onChange={(e) => setNewSubjCode(e.target.value)}
                  placeholder="Code (optional, e.g., MATH101)"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={newSubjWeak}
                  onChange={(e) => setNewSubjWeak(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-navy-950"
                />
                Mark as weak subject (prioritized by Exam Planner)
              </label>
              <button type="submit" className="sg-btn-secondary">
                <Plus className="h-4 w-4" />
                Add Subject
              </button>
            </form>

            {subjects.length === 0 ? (
              <p className="text-sm text-slate-400">No subjects added yet.</p>
            ) : (
              <ul className="divide-y divide-slate-800/80">
                {subjects.map((s) => (
                  <li key={s.id} className="flex items-center justify-between gap-3 py-3">
                    <div>
                      <p className="text-sm font-semibold text-white">
                        {s.name}{" "}
                        {s.code && <span className="text-xs text-slate-400">({s.code})</span>}
                      </p>
                      <p className="text-xs text-slate-400">
                        {s.is_weak ? "Weak Subject (Prioritized)" : "Standard Priority"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => toggleWeak(s)}
                        className={`rounded-lg px-2.5 py-1 text-xs font-semibold ${
                          s.is_weak
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-navy-800 text-slate-300 hover:text-white"
                        }`}
                      >
                        {s.is_weak ? "Weak" : "Mark Weak"}
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteSubject(s.id)}
                        className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-400"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : null}
    </AppShell>
  );
}
