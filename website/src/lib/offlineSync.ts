export type SyncMutationMethod = "POST" | "PUT" | "PATCH";

export interface PendingSyncItem {
  id: string;
  idempotencyKey: string;
  label: string;
  path: string;
  method: SyncMutationMethod;
  body: unknown;
  createdAt: string;
  attempts: number;
  lastError?: string | null;
}

export interface StudySessionCheckpoint {
  sessionId: string;
  subjectId: string;
  subjectName: string;
  chapterName: string;
  plannedMinutes: number;
  startedAt: string;
  elapsedSeconds: number;
  lastUpdatedAt: string;
  pendingEnd?: boolean;
}

const QUEUE_KEY = "eyelock_web_pending_sync_queue_v1";
const CHECKPOINT_KEY = "eyelock_web_active_session_checkpoint_v1";
const SYNC_EVENT_NAME = "eyelock-sync-queue-updated";

function emitQueueChange() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(SYNC_EVENT_NAME));
  }
}

export function subscribePendingSync(listener: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  window.addEventListener(SYNC_EVENT_NAME, listener);
  return () => window.removeEventListener(SYNC_EVENT_NAME, listener);
}

export function getPendingSyncQueue(): PendingSyncItem[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(QUEUE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function savePendingSyncQueue(items: PendingSyncItem[]): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(QUEUE_KEY, JSON.stringify(items));
    emitQueueChange();
  } catch {
    // Ignore storage quota errors cleanly
  }
}

export function enqueuePendingSync(item: {
  idempotencyKey: string;
  label: string;
  path: string;
  method: SyncMutationMethod;
  body: unknown;
}): PendingSyncItem[] {
  const existing = getPendingSyncQueue();
  // Prevent duplicate queued submissions for the same entity (exam/quiz/session end)
  const filtered = existing.filter((x) => x.idempotencyKey !== item.idempotencyKey);
  const next: PendingSyncItem[] = [
    ...filtered,
    {
      id: `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      idempotencyKey: item.idempotencyKey,
      label: item.label,
      path: item.path,
      method: item.method,
      body: item.body,
      createdAt: new Date().toISOString(),
      attempts: 0,
      lastError: null,
    },
  ];
  savePendingSyncQueue(next);
  return next;
}

export function removePendingSyncByKey(idempotencyKey: string): void {
  const next = getPendingSyncQueue().filter((x) => x.idempotencyKey !== idempotencyKey);
  savePendingSyncQueue(next);
}

export async function flushPendingSyncQueue(
  executor: (item: PendingSyncItem) => Promise<void>
): Promise<{ flushed: number; remaining: number; lastError: string | null }> {
  const items = getPendingSyncQueue();
  if (items.length === 0) {
    return { flushed: 0, remaining: 0, lastError: null };
  }

  let flushed = 0;
  let lastError: string | null = null;
  const remaining: PendingSyncItem[] = [];

  for (const item of items) {
    try {
      await executor(item);
      flushed += 1;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Sync failed";
      const status =
        err && typeof err === "object" && "status" in err
          ? Number((err as { status?: number }).status || 0)
          : 0;
      // Treat terminal 409/400 already-submitted conflict as resolved rather than looping forever
      if (status === 409) {
        flushed += 1;
        continue;
      }
      lastError = msg;
      remaining.push({
        ...item,
        attempts: item.attempts + 1,
        lastError: msg,
      });
    }
  }

  savePendingSyncQueue(remaining);
  return { flushed, remaining: remaining.length, lastError };
}

export function saveSessionCheckpoint(checkpoint: StudySessionCheckpoint | null): void {
  if (typeof window === "undefined") return;
  try {
    if (!checkpoint) {
      window.localStorage.removeItem(CHECKPOINT_KEY);
    } else {
      window.localStorage.setItem(CHECKPOINT_KEY, JSON.stringify(checkpoint));
    }
  } catch {
    // Ignore storage quota errors
  }
}

export function getSessionCheckpoint(): StudySessionCheckpoint | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(CHECKPOINT_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as StudySessionCheckpoint;
  } catch {
    return null;
  }
}
