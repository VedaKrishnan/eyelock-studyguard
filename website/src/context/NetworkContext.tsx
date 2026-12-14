"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiRequest, pingBackendHealth, subscribeBackendReachability } from "@/lib/api";
import {
  flushPendingSyncQueue,
  getPendingSyncQueue,
  PendingSyncItem,
  subscribePendingSync,
} from "@/lib/offlineSync";

interface NetworkContextValue {
  browserOnline: boolean;
  backendReachable: boolean;
  isConnected: boolean;
  pendingCount: number;
  pendingItems: PendingSyncItem[];
  syncing: boolean;
  lastSyncMessage: string | null;
  retrySync: () => Promise<void>;
}

const NetworkContext = createContext<NetworkContextValue | undefined>(undefined);

export function NetworkProvider({ children }: { children: React.ReactNode }) {
  const [browserOnline, setBrowserOnline] = useState(true);
  const [backendReachable, setBackendReachable] = useState(true);
  const [pendingItems, setPendingItems] = useState<PendingSyncItem[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [lastSyncMessage, setLastSyncMessage] = useState<string | null>(null);

  const refreshQueue = useCallback(() => {
    setPendingItems(getPendingSyncQueue());
  }, []);

  const retrySync = useCallback(async () => {
    setSyncing(true);
    setLastSyncMessage(null);
    try {
      const ok = await pingBackendHealth();
      if (!ok) {
        setLastSyncMessage("Still offline or backend unreachable. Unsynced items remain saved locally.");
        return;
      }
      const res = await flushPendingSyncQueue(async (item) => {
        await apiRequest(item.path, {
          method: item.method,
          body: item.body,
        });
      });
      refreshQueue();
      if (res.flushed > 0 && res.remaining === 0) {
        setLastSyncMessage(`Synced ${res.flushed} pending update(s) with PostgreSQL.`);
      } else if (res.remaining > 0) {
        setLastSyncMessage(
          `${res.remaining} pending item(s) still waiting to sync (${res.lastError || "connection issue"}).`
        );
      } else {
        setLastSyncMessage("Connection restored. All local data is synced.");
      }
    } finally {
      setSyncing(false);
    }
  }, [refreshQueue]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    setBrowserOnline(navigator.onLine);
    refreshQueue();

    const onOnline = () => {
      setBrowserOnline(true);
      void retrySync();
    };
    const onOffline = () => {
      setBrowserOnline(false);
      setBackendReachable(false);
    };
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    const unsubReach = subscribeBackendReachability((ok) => setBackendReachable(ok));
    const unsubQueue = subscribePendingSync(refreshQueue);

    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      unsubReach();
      unsubQueue();
    };
  }, [refreshQueue, retrySync]);

  useEffect(() => {
    if (backendReachable || !browserOnline) return;

    const probe = () => {
      if (document.visibilityState === "visible") void pingBackendHealth();
    };
    probe();
    const timer = window.setInterval(probe, 30000);
    return () => window.clearInterval(timer);
  }, [backendReachable, browserOnline]);

  const isConnected = browserOnline && backendReachable;

  return (
    <NetworkContext.Provider
      value={{
        browserOnline,
        backendReachable,
        isConnected,
        pendingCount: pendingItems.length,
        pendingItems,
        syncing,
        lastSyncMessage,
        retrySync,
      }}
    >
      {children}
    </NetworkContext.Provider>
  );
}

export function useNetwork(): NetworkContextValue {
  const ctx = useContext(NetworkContext);
  if (!ctx) throw new Error("useNetwork must be used inside NetworkProvider");
  return ctx;
}
