"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Download, Eye, Mail, Settings2, X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { API_BASE_URL, apiRequest, getToken } from "@/lib/api";
import {
  EmailDeliveryDetail,
  EmailDeliveryLog,
  ParentEmailPreferences,
  StudentOtpPendingResponse,
} from "@/types/api";

const FREQUENCY_OPTIONS = [
  { value: "immediate_and_daily", label: "Session + Quiz Immediate + Daily & Weekly Summaries" },
  { value: "daily", label: "Daily Summary Digest Only" },
  { value: "weekly", label: "Weekly Progress Summary Only" },
  { value: "unsubscribed", label: "Unsubscribed (Pause Automated Emails)" },
];

export default function ParentEmailsPage() {
  const { checkingAuth } = useRequireRole("parent");
  const [logs, setLogs] = useState<EmailDeliveryLog[]>([]);
  const [prefs, setPrefs] = useState<ParentEmailPreferences | null>(null);
  const [preview, setPreview] = useState<EmailDeliveryDetail | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [verifyingEmail, setVerifyingEmail] = useState(false);
  const [otpPending, setOtpPending] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [otpExpiresAt, setOtpExpiresAt] = useState<number | null>(null);
  const [otpCooldownUntil, setOtpCooldownUntil] = useState<number | null>(null);
  const [clockNow, setClockNow] = useState(Date.now());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const otpExpiresIn =
    otpExpiresAt === null ? 0 : Math.max(0, Math.ceil((otpExpiresAt - clockNow) / 1000));
  const resendCooldown =
    otpCooldownUntil === null ? 0 : Math.max(0, Math.ceil((otpCooldownUntil - clockNow) / 1000));

  useEffect(() => {
    if (!otpPending) return;
    const timer = setInterval(() => setClockNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [otpPending]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [logRes, prefRes] = await Promise.all([
        apiRequest<EmailDeliveryLog[]>("/parent/email-logs"),
        apiRequest<ParentEmailPreferences>("/parent/email-preferences"),
      ]);
      setLogs(logRes);
      setPrefs(prefRes);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load email reports & preferences");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadData();
  }, [checkingAuth, loadData]);

  const openPreview = async (logId: string) => {
    setLoadingPreview(true);
    setError(null);
    try {
      const detail = await apiRequest<EmailDeliveryDetail>(`/parent/email-logs/${logId}`);
      setPreview(detail);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not load email report preview");
    } finally {
      setLoadingPreview(false);
    }
  };

  const downloadPdf = async (logId: string) => {
    setError(null);
    try {
      const token = getToken();
      const res = await fetch(`${API_BASE_URL}/parent/email-logs/${logId}/pdf`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error(`PDF download failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `EyeLock_Report_${logId.slice(0, 8)}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not download PDF report");
    }
  };

  const updatePreferences = async (patch: Partial<ParentEmailPreferences> & { receive_email_reports_all_links?: boolean }) => {
    setSavingPrefs(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<ParentEmailPreferences>("/parent/email-preferences", {
        method: "PUT",
        body: patch,
      });
      setPrefs(updated);
      setSuccess("Parent email frequency and subscription preferences updated.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not update preferences");
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleVerifyEmail = async () => {
    setVerifyingEmail(true);
    setError(null);
    setSuccess(null);
    try {
      const response = await apiRequest<StudentOtpPendingResponse>("/parent/verify-email", {
        method: "POST",
      });
      setOtpCode("");
      setOtpPending(true);
      setOtpExpiresAt(Date.now() + response.expires_in_seconds * 1000);
      setOtpCooldownUntil(Date.now() + response.cooldown_seconds * 1000);
      setSuccess(response.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send parent verification code");
    } finally {
      setVerifyingEmail(false);
    }
  };

  const confirmEmailOtp = async () => {
    if (!/^\d{6}$/.test(otpCode)) {
      setError("Enter the six-digit verification code.");
      return;
    }
    setVerifyingEmail(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiRequest<ParentEmailPreferences>(
        "/parent/verify-email/confirm",
        {
          method: "POST",
          body: { code: otpCode },
        }
      );
      setPrefs(updated);
      setOtpPending(false);
      setOtpCode("");
      setSuccess("Parent email verified for automated study reports.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not verify parent email code");
    } finally {
      setVerifyingEmail(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading email delivery logs..." />
      </div>
    );
  }

  return (
    <AppShell
      role="parent"
      title="Email Reporting & Preview Center"
      subtitle="Delivery status, retry tracking, PDF report downloads, and report frequency controls."
    >
      <StatusBanner error={error} success={success} onRetry={loadData} />

      {prefs && (
        <section className="sg-card mb-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-lg font-bold text-white">
                <Settings2 className="h-5 w-5 text-cyanbrand-400" />
                Parent Email Preferences &amp; Verification
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Registered parent address: <span className="text-slate-200">{prefs.email}</span>
              </p>
            </div>
            <div className="flex items-center gap-2">
              {prefs.email_verified ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Email Verified
                </span>
              ) : otpPending ? (
                <div className="flex flex-wrap items-end gap-2">
                  <label className="text-xs text-slate-400">
                    Code sent to {prefs.email}
                    <input
                      aria-label="Parent email verification code"
                      className="sg-input mt-1"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      maxLength={6}
                      value={otpCode}
                      onChange={(event) =>
                        setOtpCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                      }
                      placeholder="6-digit code"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={verifyingEmail || otpCode.length !== 6 || otpExpiresIn <= 0}
                    onClick={confirmEmailOtp}
                    className="sg-btn-primary text-xs"
                  >
                    {verifyingEmail ? "Verifying..." : "Verify Code"}
                  </button>
                  <button
                    type="button"
                    disabled={verifyingEmail || resendCooldown > 0}
                    onClick={handleVerifyEmail}
                    className="sg-btn-secondary text-xs"
                  >
                    {resendCooldown > 0 ? `Resend (${resendCooldown}s)` : "Resend Code"}
                  </button>
                  <p className="w-full text-xs text-slate-400" aria-live="polite">
                    {otpExpiresIn > 0
                      ? `Code expires in ${Math.floor(otpExpiresIn / 60)}:${String(
                          otpExpiresIn % 60
                        ).padStart(2, "0")}.`
                      : "Code expired. Request a new code."}
                  </p>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={verifyingEmail}
                  onClick={handleVerifyEmail}
                  className="sg-btn-secondary text-xs"
                >
                  {verifyingEmail ? "Sending..." : "Send Verification Code"}
                </button>
              )}
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase text-slate-400">
                Report Frequency
              </label>
              <select
                className="sg-input"
                disabled={savingPrefs}
                value={prefs.email_frequency}
                onChange={(e) =>
                  updatePreferences({
                    email_frequency: e.target.value,
                    receive_email_reports_all_links: e.target.value !== "unsubscribed",
                  })
                }
              >
                {FREQUENCY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap items-end gap-4 text-sm text-slate-200">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  disabled={savingPrefs}
                  checked={prefs.daily_summary_enabled}
                  onChange={(e) => updatePreferences({ daily_summary_enabled: e.target.checked })}
                />
                Daily Summary Reports
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  disabled={savingPrefs}
                  checked={prefs.weekly_summary_enabled}
                  onChange={(e) => updatePreferences({ weekly_summary_enabled: e.target.checked })}
                />
                Weekly Progress Reports
              </label>
            </div>
          </div>
        </section>
      )}

      {loading ? (
        <LoadingPanel label="Fetching delivery logs..." />
      ) : logs.length === 0 ? (
        <div className="sg-card text-center">
          <Mail className="mx-auto mb-2 h-8 w-8 text-slate-500" />
          <p className="text-sm text-slate-400">
            No email delivery records yet. Session reports, quiz results, and triggered summaries will appear here.
          </p>
        </div>
      ) : (
        <div className="sg-card overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <th className="py-2 pr-4">Subject</th>
                <th className="py-2 pr-4">Type</th>
                <th className="py-2 pr-4">Recipient</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Retries</th>
                <th className="py-2 pr-4">Error / Timestamp</th>
                <th className="py-2">Report Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {logs.map((log) => (
                <tr key={log.id}>
                  <td className="py-2.5 pr-4 font-medium text-white">{log.subject_line}</td>
                  <td className="py-2.5 pr-4 text-slate-300">{log.report_type}</td>
                  <td className="py-2.5 pr-4 text-slate-300">{log.recipient_email}</td>
                  <td className="py-2.5 pr-4">
                    <span className="rounded-full bg-navy-800 px-2.5 py-0.5 text-xs font-semibold uppercase text-cyanbrand-400">
                      {log.status}
                    </span>
                  </td>
                  <td className="py-2.5 pr-4 text-slate-300">
                    {log.retry_count}/{log.max_retries}
                  </td>
                  <td className="py-2.5 pr-4 text-xs text-slate-400">
                    {log.last_error || log.sent_at || log.created_at}
                  </td>
                  <td className="py-2.5">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => openPreview(log.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-semibold text-cyanbrand-400 hover:border-cyanbrand-400"
                      >
                        <Eye className="h-3.5 w-3.5" /> Preview
                      </button>
                      <button
                        type="button"
                        onClick={() => downloadPdf(log.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-semibold text-slate-200 hover:border-electric-500"
                      >
                        <Download className="h-3.5 w-3.5" /> PDF
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(preview || loadingPreview) && (
        <div className="sg-card mt-6">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <p className="text-xs font-semibold uppercase text-cyanbrand-400">
                HTML Email Report Preview
              </p>
              <h3 className="text-base font-bold text-white">
                {preview ? preview.subject_line : "Loading report..."}
              </h3>
            </div>
            <div className="flex items-center gap-2">
              {preview && (
                <button
                  type="button"
                  onClick={() => downloadPdf(preview.id)}
                  className="sg-btn-secondary inline-flex items-center gap-1.5 text-xs"
                >
                  <Download className="h-3.5 w-3.5" /> Download PDF Report
                </button>
              )}
              <button
                type="button"
                onClick={() => setPreview(null)}
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
                aria-label="Close email preview"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          {loadingPreview ? (
            <LoadingPanel label="Rendering email report preview..." />
          ) : preview ? (
            <iframe
              title="Parent Email Report Preview"
              sandbox=""
              srcDoc={preview.body_html}
              className="h-[540px] w-full rounded-xl border border-slate-700 bg-white"
            />
          ) : null}
        </div>
      )}
    </AppShell>
  );
}
