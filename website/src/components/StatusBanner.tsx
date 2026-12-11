"use client";

import React from "react";
import { AlertCircle, CheckCircle2, Loader2, RefreshCw } from "lucide-react";

export function StatusBanner({
  error,
  success,
  onRetry,
}: {
  error?: string | null;
  success?: string | null;
  onRetry?: () => void;
}) {
  return (
    <>
      {error && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          <div className="flex items-center gap-2.5">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            <span>{error}</span>
          </div>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-500/20 px-3 py-1 text-xs font-semibold text-rose-100 hover:bg-rose-500/30"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry
            </button>
          )}
        </div>
      )}
      {success && (
        <div
          role="status"
          className="mb-5 flex items-center gap-2.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
          <span>{success}</span>
        </div>
      )}
    </>
  );
}

export function LoadingPanel({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="sg-card flex flex-col items-center justify-center py-12 text-center">
      <Loader2 className="h-8 w-8 animate-spin text-cyanbrand-400" />
      <p className="mt-3 text-sm text-slate-400">{label}</p>
    </div>
  );
}
