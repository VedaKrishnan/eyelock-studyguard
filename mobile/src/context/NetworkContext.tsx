import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { AppState } from "react-native";
import { pingBackendHealth, subscribeApiConnectivity } from "@/api/client";
import {
  getPendingSyncQueue,
  PendingSyncItem,
  syncPendingQueue,
} from "@/services/offlineSync";

interface NetworkContextValue {
  isOnline: boolean;
  pendingItems: PendingSyncItem[];
  syncing: boolean;
  lastSyncError: string | null;
  refreshPendingQueue: () => Promise<void>;
  syncNow: () => Promise<{ syncedCount: number; remainingCount: number }>;
  checkConnection: () => Promise<boolean>;
}

const NetworkContext = createContext<NetworkContextValue | undefined>(undefined);

export function NetworkProvider({ children }: { children: React.ReactNode }) {
  const [isOnline, setIsOnline] = useState(true);
  const [pendingItems, setPendingItems] = useState<PendingSyncItem[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [lastSyncError, setLastSyncError] = useState<string | null>(null);
  const [appActive, setAppActive] = useState(AppState.currentState === "active");
  const syncLockRef = useRef(false);
  const pendingCountRef = useRef(0);
  pendingCountRef.current = pendingItems.length;

  const refreshPendingQueue = useCallback(async () => {
    const items = await getPendingSyncQueue();
    setPendingItems(items);
  }, []);

  const syncNow = useCallback(async () => {
    if (syncLockRef.current) {
      return { syncedCount: 0, remainingCount: pendingCountRef.current };
    }
    syncLockRef.current = true;
    setSyncing(true);
    try {
      const result = await syncPendingQueue();
      setPendingItems(result.remaining);
      setLastSyncError(result.lastError);
      return {
        syncedCount: result.syncedCount,
        remainingCount: result.remaining.length,
      };
    } finally {
      syncLockRef.current = false;
      setSyncing(false);
    }
  }, []);

  const checkConnection = useCallback(async () => {
    const ok = await pingBackendHealth(4500);
    setIsOnline(ok);
    if (ok) {
      const current = await getPendingSyncQueue();
      if (current.length > 0) {
        await syncNow();
      }
    }
    return ok;
  }, [syncNow]);

  useEffect(() => {
    refreshPendingQueue();
    checkConnection();

    const unsub = subscribeApiConnectivity((online) => {
      setIsOnline(online);
      if (online) {
        getPendingSyncQueue()
          .then((items) => {
            if (items.length > 0) syncNow();
          })
          .catch(() => {});
      }
    });

    const appSub = AppState.addEventListener("change", (nextState) => {
      const active = nextState === "active";
      setAppActive(active);
      if (active) {
        checkConnection();
      }
    });

    return () => {
      unsub();
      appSub.remove();
    };
  }, [checkConnection, refreshPendingQueue, syncNow]);

  // Periodically check recovery when active and offline or waiting to sync
  useEffect(() => {
    if (!appActive || (isOnline && pendingItems.length === 0)) return;
    const timer = setInterval(() => {
      checkConnection();
    }, 15000);
    return () => clearInterval(timer);
  }, [appActive, checkConnection, isOnline, pendingItems.length]);

  const value = useMemo<NetworkContextValue>(
    () => ({
      isOnline,
      pendingItems,
      syncing,
      lastSyncError,
      refreshPendingQueue,
      syncNow,
      checkConnection,
    }),
    [isOnline, pendingItems, syncing, lastSyncError, refreshPendingQueue, syncNow, checkConnection]
  );

  return (
    <NetworkContext.Provider value={value}>
      {children}
    </NetworkContext.Provider>
  );
}

export function useNetwork(): NetworkContextValue {
  const ctx = useContext(NetworkContext);
  if (!ctx) {
    return {
      isOnline: true,
      pendingItems: [],
      syncing: false,
      lastSyncError: null,
      refreshPendingQueue: async () => {},
      syncNow: async () => ({ syncedCount: 0, remainingCount: 0 }),
      checkConnection: async () => true,
    };
  }
  return ctx;
}
