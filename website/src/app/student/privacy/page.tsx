"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Camera, Database, MailCheck, ShieldCheck, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import { PrivacyOverviewOut, PrivacyPurgeResponse } from "@/types/api";

export default function StudentPrivacyPage() {
  const { checkingAuth } = useRequireRole("student");
  const [overview, setOverview] = useState<PrivacyOverviewOut | null>(null);
  const [cameraPerm, setCameraPerm] = useState<string>("unknown");
  const [loading, setLoading] = useState(true);
  const [purging, setPurging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadPrivacy = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<PrivacyOverviewOut>("/student/privacy-overview");
      setOverview(data);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load privacy dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) {
      void loadPrivacy();
    }
    if (typeof navigator !== "undefined" && "permissions" in navigator) {
      navigator.permissions
        .query({ name: "camera" as PermissionName })
        .then((res) => setCameraPerm(res.state))
        .catch(() => setCameraPerm("prompt"));
    }
  }, [checkingAuth, loadPrivacy]);

  const handlePurgeTelemetry = async () => {
    setPurging(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<PrivacyPurgeResponse>("/student/privacy/purge-data", {
        method: "POST",
        body: {
          purge_attention_samples: true,
          purge_chat_history: true,
        },
      });
      setSuccess(
        `${res.message} Removed ${res.purged_attention_samples} attention samples, ${res.purged_distraction_events} distraction events, and ${res.purged_chat_messages} chat messages.`
      );
      await loadPrivacy();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not purge telemetry records");
    } finally {
      setPurging(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading privacy controls..." />
      </div>
    );
  }

  return (
    <AppShell
      role="student"
      title="Privacy & Data Controls"
      subtitle="Transparent summary of local camera processing, stored metrics, and parent sharing."
    >
      <StatusBanner error={error} success={success} onRetry={loadPrivacy} />

      {loading && !overview ? (
        <LoadingPanel label="Fetching privacy summary..." />
      ) : overview ? (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="sg-card space-y-3 border-emerald-500/30">
              <div className="flex items-center gap-2">
                <Camera className="h-5 w-5 text-emerald-500" />
                <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                  Camera &amp; Biometric Privacy
                </h2>
              </div>
              <p className="text-sm font-semibold text-emerald-600 dark:text-emerald-300">
                Raw camera frames stored: {overview.camera_frames_stored ? "Yes" : "No (Never Recorded)"}
              </p>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Processing Mode: <strong>{overview.camera_processing_mode}</strong>
              </p>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Browser Camera Permission State:{" "}
                <strong className="uppercase">{cameraPerm}</strong> — You can revoke camera access at any time from your browser site settings padlock icon.
              </p>
              <div className="pt-2">
                <p className="text-xs font-semibold text-slate-900 dark:text-white">
                  Derived numerical metrics saved when monitoring:
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {overview.derived_metrics_stored.map((m) => (
                    <span
                      key={m}
                      className="rounded-lg border border-slate-200 dark:border-slate-700 bg-navy-950/70 px-2.5 py-1 text-[11px] font-medium"
                    >
                      {m}
                    </span>
                  ))}
                </div>
              </div>
            </section>

            <section className="sg-card space-y-3">
              <div className="flex items-center gap-2">
                <MailCheck className="h-5 w-5 text-cyanbrand-500" />
                <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                  Parent Email Sharing
                </h2>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Reports are sent only to an explicitly verified parent address configured in your Student Profile.
              </p>
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3 text-xs space-y-1">
                <p>
                  Configured:{" "}
                  <strong>{overview.parent_email_configured ? overview.masked_parent_email : "Not set"}</strong>
                </p>
                <p>
                  Verification Status:{" "}
                  <strong className={overview.parent_email_verified ? "text-emerald-500" : "text-amber-500"}>
                    {overview.parent_email_verified ? "Verified" : "Pending / Unverified"}
                  </strong>
                </p>
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 pt-1">
                <ShieldCheck className="h-4 w-4 text-cyanbrand-500 shrink-0" />
                <span>Unverified emails never receive exam scores or study reports.</span>
              </div>
            </section>
          </div>

          <section className="sg-card space-y-4">
            <div className="flex items-center gap-2">
              <Database className="h-5 w-5 text-electric-500" />
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                Stored Study &amp; Telemetry Records
              </h2>
            </div>
            <div className="grid gap-3 sm:grid-cols-4 text-xs">
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-500 dark:text-slate-400">Attention Samples</p>
                <p className="mt-1 text-xl font-bold">{overview.attention_samples_count}</p>
              </div>
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-500 dark:text-slate-400">Study Sessions</p>
                <p className="mt-1 text-xl font-bold">{overview.study_sessions_count}</p>
              </div>
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-500 dark:text-slate-400">AI Chat Messages</p>
                <p className="mt-1 text-xl font-bold">{overview.chat_messages_count}</p>
              </div>
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
                <p className="text-slate-500 dark:text-slate-400">Notification Logs</p>
                <p className="mt-1 text-xl font-bold">{overview.notification_logs_count}</p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 dark:border-slate-800 pt-4">
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Clear optional granular attention samples, distraction event logs, and AI chat history without deleting your subjects or exam schedule.
              </p>
              <button
                type="button"
                disabled={purging}
                onClick={handlePurgeTelemetry}
                className="sg-btn-danger"
              >
                <Trash2 className="h-4 w-4" />
                {purging ? "Purging..." : "Purge Telemetry & AI Chat Logs"}
              </button>
            </div>
          </section>
        </div>
      ) : null}
    </AppShell>
  );
}
