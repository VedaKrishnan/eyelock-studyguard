import AsyncStorage from "@react-native-async-storage/async-storage";
import { ApiError, apiRequest } from "@/api/client";
import { StudySession, TaskStatus } from "@/types/api";

const ACTIVE_SESSION_CHECKPOINT_KEY = "@eyelock_active_session_checkpoint";
const PENDING_SYNC_QUEUE_KEY = "@eyelock_pending_sync_queue";

export interface ActiveSessionCheckpoint {
  session: StudySession;
  elapsedSeconds: number;
  distractionCount: number;
  lastAttentionScore: number | null;
  updatedAt: string;
}

export type PendingSyncItem =
  | {
      id: string;
      kind: "session_end";
      sessionId: string;
      chapterName: string;
      actualDurationSeconds: number;
      aborted: boolean;
      createdAt: string;
    }
  | {
      id: string;
      kind: "task_status";
      taskId: string;
      title: string;
      status: TaskStatus;
      createdAt: string;
    };

export async function saveActiveSessionCheckpoint(
  checkpoint: ActiveSessionCheckpoint
): Promise<void> {
  try {
    await AsyncStorage.setItem(ACTIVE_SESSION_CHECKPOINT_KEY, JSON.stringify(checkpoint));
  } catch {
    // Ignore storage write error
  }
}

export async function getActiveSessionCheckpoint(): Promise<ActiveSessionCheckpoint | null> {
  try {
    const raw = await AsyncStorage.getItem(ACTIVE_SESSION_CHECKPOINT_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as ActiveSessionCheckpoint;
  } catch {
    return null;
  }
}

export async function clearActiveSessionCheckpoint(): Promise<void> {
  try {
    await AsyncStorage.removeItem(ACTIVE_SESSION_CHECKPOINT_KEY);
  } catch {
    // Ignore
  }
}

export async function getPendingSyncQueue(): Promise<PendingSyncItem[]> {
  try {
    const raw = await AsyncStorage.getItem(PENDING_SYNC_QUEUE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

async function writePendingSyncQueue(items: PendingSyncItem[]): Promise<void> {
  await AsyncStorage.setItem(PENDING_SYNC_QUEUE_KEY, JSON.stringify(items));
}

export async function enqueueSessionEndSync(input: {
  sessionId: string;
  chapterName: string;
  actualDurationSeconds: number;
  aborted: boolean;
}): Promise<PendingSyncItem[]> {
  const queue = await getPendingSyncQueue();
  const dedupId = `session_end:${input.sessionId}`;
  const filtered = queue.filter((item) => item.id !== dedupId);
  filtered.push({
    id: dedupId,
    kind: "session_end",
    sessionId: input.sessionId,
    chapterName: input.chapterName,
    actualDurationSeconds: input.actualDurationSeconds,
    aborted: input.aborted,
    createdAt: new Date().toISOString(),
  });
  await writePendingSyncQueue(filtered);
  return filtered;
}

export async function enqueueTaskStatusSync(input: {
  taskId: string;
  title: string;
  status: TaskStatus;
}): Promise<PendingSyncItem[]> {
  const queue = await getPendingSyncQueue();
  const dedupId = `task_status:${input.taskId}`;
  const filtered = queue.filter((item) => item.id !== dedupId);
  filtered.push({
    id: dedupId,
    kind: "task_status",
    taskId: input.taskId,
    title: input.title,
    status: input.status,
    createdAt: new Date().toISOString(),
  });
  await writePendingSyncQueue(filtered);
  return filtered;
}

export async function syncPendingQueue(): Promise<{
  syncedCount: number;
  remaining: PendingSyncItem[];
  lastError: string | null;
}> {
  const queue = await getPendingSyncQueue();
  if (queue.length === 0) {
    return { syncedCount: 0, remaining: [], lastError: null };
  }

  const remaining: PendingSyncItem[] = [];
  let syncedCount = 0;
  let lastError: string | null = null;

  for (const item of queue) {
    try {
      if (item.kind === "session_end") {
        await apiRequest(`/sessions/${item.sessionId}/end`, {
          method: "POST",
          body: {
            actual_duration_seconds: item.actualDurationSeconds,
            aborted: item.aborted,
            lock_mode_released: true,
          },
          timeoutMs: 8000,
        });
        syncedCount += 1;
      } else if (item.kind === "task_status") {
        await apiRequest(`/student/tasks/${item.taskId}`, {
          method: "PATCH",
          body: { status: item.status },
          timeoutMs: 8000,
        });
        syncedCount += 1;
      }
    } catch (err: any) {
      // Permanent 404/409 should drop stale item rather than blocking future syncs forever
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        continue;
      }
      lastError = err?.message || "Sync failed while offline";
      remaining.push(item);
    }
  }

  await writePendingSyncQueue(remaining);
  return { syncedCount, remaining, lastError };
}
