"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, Mail, RefreshCw } from "lucide-react";
import { ParentEmailNotification } from "@/types/api";

interface Props {
  submissionLabel?: string;
  notification: ParentEmailNotification | null | undefined;
  resending?: boolean;
  onResend?: () => void;
}

export function ParentEmailStatusCard({
  submissionLabel = "Exam",
  notification,
  resending = false,
  onResend,
}: Props) {
  if (!notification) return null;

  const isSent = notification.status === "sent";
  const isMissingEmail = !notification.recipient_configured;
  const isFailed = notification.status === "failed" || notification.status === "skipped";

  return (
    <div
      className={`rounded-xl border p-4 text-sm ${
        isSent
          ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-100"
          : isMissingEmail
          ? "border-amber-500/40 bg-amber-500/10 text-amber-100"
          : "border-rose-500/40 bg-rose-500/10 text-rose-100"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 font-semibold">
            {isSent ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0 text-amber-300" />
            )}
            <span>Delivery Status Summary</span>
          </div>

          <ul className="space-y-1 text-xs">
            <li className="flex items-center gap-2">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              <span>{submissionLabel} submitted successfully.</span>
            </li>
            <li className="flex items-center gap-2">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              <span>Result generated successfully.</span>
            </li>
            <li className="flex items-center gap-2">
              <Mail className="h-3.5 w-3.5 shrink-0" />
              <span>
                {notification.message}
                {notification.masked_recipient ? ` (${notification.masked_recipient})` : ""}
              </span>
            </li>
          </ul>

          {notification.failure_reason && !isSent && (
            <p className="text-xs text-slate-300">Details: {notification.failure_reason}</p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isMissingEmail && (
            <Link
              href="/student/profile"
              className="rounded-lg border border-amber-400/50 bg-amber-400/20 px-3 py-1.5 text-xs font-semibold text-amber-100 hover:bg-amber-400/30"
            >
              Add Parent Email in Profile
            </Link>
          )}
          {!isSent && notification.can_resend && onResend && (
            <button
              type="button"
              disabled={resending}
              onClick={onResend}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyanbrand-400/50 bg-cyanbrand-500/20 px-3 py-1.5 text-xs font-semibold text-cyanbrand-200 hover:bg-cyanbrand-500/30 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${resending ? "animate-spin" : ""}`} />
              {resending ? "Resending..." : "Resend Parent Email"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
