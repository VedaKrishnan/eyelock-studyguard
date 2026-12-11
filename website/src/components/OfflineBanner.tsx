"use client";

import React from "react";
import { CloudOff, RefreshCw, Wifi } from "lucide-react";
import { useNetwork } from "@/context/NetworkContext";

export function OfflineBanner() {
  const {
    browserOnline,
    backendReachable,
    isConnected,
    pendingCount,
    syncing,
    lastSyncMessage,
    retrySync,
  } = useNetwork();

  if (isConnected && pendingCount === 0 && !lastSyncMessage) {
    return null;
  }

  return (
    <div
      role="status"
      className={`mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs sm:text-sm ${
        !isConnected
          ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
          : pendingCount > 0
          ? "border-cyanbrand-500/40 bg-cyanbrand-500/10 text-cyanbrand-400"
          : "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
      }`}
    >
      <div className="flex items-center gap-2.5">
        {!isConnected ? (
          <CloudOff className="h-4 w-4 shrink-0" />
        ) : (
          <Wifi className="h-4 w-4 shrink-0" />
        )}
        <div>
          <p className="font-semibold">
            {!browserOnline
              ? "Offline Mode — Browser has no internet connection."
              : !backendReachable
              ? "Backend Unreachable — Changes cannot sync until FastAPI reconnects."
              : pendingCount > 0
              ? `${pendingCount} unsynchronized submission(s) saved locally.`
              : "Online & Synchronized"}
          </p>
          {(pendingCount > 0 || lastSyncMessage) && (
            <p className="text-xs opacity-90">
              {lastSyncMessage ||
                "Local session progress is preserved safely and will NOT be falsely marked synced until saved to PostgreSQL."}
            </p>
          )}
        </div>
      </div>
      {(!isConnected || pendingCount > 0) && (
        <button
          type="button"
          disabled={syncing}
          onClick={() => void retrySync()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-current/30 px-3 py-1.5 text-xs font-semibold transition hover:opacity-85 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
          {syncing ? "Retrying..." : "Retry Sync"}
        </button>
      )}
    </div>
  );
}
