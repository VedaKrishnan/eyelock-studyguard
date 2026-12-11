"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Link2, Mail, UserPlus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import { EmailDeliveryLog, ParentStudentOverview } from "@/types/api";

export default function ParentDashboardPage() {
  const { checkingAuth } = useRequireRole("parent");
  const [students, setStudents] = useState<ParentStudentOverview[]>([]);
  const [emailLogs, setEmailLogs] = useState<EmailDeliveryLog[]>([]);
  const [linkCode, setLinkCode] = useState("");
  const [relationship, setRelationship] = useState("Parent");
  const [loading, setLoading] = useState(true);
  const [linking, setLinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, logs] = await Promise.all([
        apiRequest<ParentStudentOverview[]>("/parent/students"),
        apiRequest<EmailDeliveryLog[]>("/parent/email-logs"),
      ]);
      setStudents(list);
      setEmailLogs(logs);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load parent dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadDashboard();
  }, [checkingAuth, loadDashboard]);

  const handleLinkStudent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!linkCode.trim()) return;
    setLinking(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest("/parent/link-student", {
        method: "POST",
        body: {
          student_link_code: linkCode.trim().toUpperCase(),
          relationship_label: relationship.trim() || "Parent",
          receive_email_reports: true,
        },
      });
      setLinkCode("");
      setSuccess("Student account linked successfully.");
      await loadDashboard();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not link student account");
    } finally {
      setLinking(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Verifying parent session..." />
      </div>
    );
  }

  return (
    <AppShell
      role="parent"
      title="Parent Dashboard"
      subtitle="Monitor linked students' study hours, attention scores, quiz marks, and automated email reports."
    >
      <StatusBanner error={error} success={success} onRetry={loadDashboard} />

      <div className="space-y-6">
        {/* Link Student Card */}
        <section className="sg-card">
          <h2 className="mb-3 flex items-center gap-2 text-base font-bold text-white">
            <Link2 className="h-4 w-4 text-cyanbrand-400" />
            Link a Student Account
          </h2>
          <form onSubmit={handleLinkStudent} className="flex flex-wrap gap-3">
            <input
              required
              className="sg-input min-w-[210px] flex-1 uppercase"
              value={linkCode}
              onChange={(e) => setLinkCode(e.target.value)}
              placeholder="Student Link Code (e.g., EL-A1B2C3)"
            />
            <input
              className="sg-input w-full sm:w-44"
              value={relationship}
              onChange={(e) => setRelationship(e.target.value)}
              placeholder="Relationship"
            />
            <button type="submit" disabled={linking} className="sg-btn-primary">
              <UserPlus className="h-4 w-4" />
              {linking ? "Linking..." : "Link Student"}
            </button>
          </form>
        </section>

        {/* Linked Students */}
        {loading && students.length === 0 ? (
          <LoadingPanel label="Loading linked student reports..." />
        ) : students.length === 0 ? (
          <section className="sg-card text-center">
            <p className="text-sm text-slate-400">
              No students linked yet. Ask your student for the Parent Link Code on their Profile page.
            </p>
          </section>
        ) : (
          <section className="grid gap-5 md:grid-cols-2">
            {students.map((st) => (
              <div key={st.student_id} className="sg-card flex flex-col justify-between">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-lg font-bold text-white">{st.full_name}</h3>
                      <p className="text-xs text-slate-400">
                        {st.education_level || "Student"} • {st.curriculum || "General"} •{" "}
                        {st.course || "Course"}
                      </p>
                    </div>
                    <span className="rounded-full bg-cyanbrand-500/15 px-2.5 py-0.5 text-xs font-semibold text-cyanbrand-400">
                      {st.relationship_label}
                    </span>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-xl bg-navy-950/70 p-2.5">
                      <p className="text-[11px] text-slate-400">Study Hours</p>
                      <p className="text-base font-bold text-white">
                        {(st.total_study_minutes / 60).toFixed(1)}h
                      </p>
                    </div>
                    <div className="rounded-xl bg-navy-950/70 p-2.5">
                      <p className="text-[11px] text-slate-400">Sessions</p>
                      <p className="text-base font-bold text-white">{st.total_sessions}</p>
                    </div>
                    <div className="rounded-xl bg-navy-950/70 p-2.5">
                      <p className="text-[11px] text-slate-400">Attention</p>
                      <p className="text-base font-bold text-cyanbrand-400">
                        {st.average_attention_score !== null
                          ? `${Math.round(st.average_attention_score)}%`
                          : "—"}
                      </p>
                    </div>
                    <div className="rounded-xl bg-navy-950/70 p-2.5">
                      <p className="text-[11px] text-slate-400">Quiz Avg</p>
                      <p className="text-base font-bold text-electric-500">
                        {st.average_quiz_percentage !== null
                          ? `${Math.round(st.average_quiz_percentage)}%`
                          : "—"}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-4">
                  <span className="text-xs text-slate-400">
                    Email reports: {st.receive_email_reports ? "Enabled" : "Paused"}
                  </span>
                  <Link
                    href={`/parent/reports/${st.student_id}`}
                    className="sg-btn-secondary"
                  >
                    View Full Report
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                </div>
              </div>
            ))}
          </section>
        )}

        {/* Recent Email Delivery Status */}
        <section className="sg-card">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-base font-bold text-white">
              <Mail className="h-4 w-4 text-cyanbrand-400" />
              Recent Email Delivery Status
            </h2>
            <Link href="/parent/emails" className="text-xs font-semibold text-cyanbrand-400 hover:underline">
              View All Logs →
            </Link>
          </div>
          {emailLogs.length === 0 ? (
            <p className="text-sm text-slate-400">
              No email reports dispatched yet. Reports are queued automatically when sessions or quizzes complete.
            </p>
          ) : (
            <ul className="divide-y divide-slate-800/80">
              {emailLogs.slice(0, 5).map((log) => (
                <li key={log.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div>
                    <p className="text-sm font-medium text-white">{log.subject_line}</p>
                    <p className="text-xs text-slate-400">
                      To: {log.recipient_email} • Retries: {log.retry_count}/{log.max_retries}
                    </p>
                  </div>
                  <span className="rounded-full bg-navy-800 px-2.5 py-0.5 text-xs font-semibold uppercase text-cyanbrand-400">
                    {log.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </AppShell>
  );
}
