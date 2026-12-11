import { apiRequest } from "@/lib/api";
import { NotificationPreferencesOut, SmartRemindersOut } from "@/types/api";

const NOTIF_DEDUP_KEY = "eyelock_web_notified_keys_v1";

export function browserNotificationsSupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

export function getBrowserNotificationPermission(): NotificationPermission | "unsupported" {
  if (!browserNotificationsSupported()) return "unsupported";
  return window.Notification.permission;
}

export async function requestBrowserNotificationPermission(): Promise<
  NotificationPermission | "unsupported"
> {
  if (!browserNotificationsSupported()) return "unsupported";
  if (window.Notification.permission === "granted") return "granted";
  try {
    return await window.Notification.requestPermission();
  } catch {
    return window.Notification.permission;
  }
}

export function isWithinQuietHours(prefs: NotificationPreferencesOut | null): boolean {
  if (!prefs || !prefs.quiet_hours_enabled) return false;
  const hour = new Date().getHours();
  const start = prefs.quiet_hours_start;
  const end = prefs.quiet_hours_end;
  if (start === end) return false;
  if (start < end) {
    return hour >= start && hour < end;
  }
  return hour >= start || hour < end;
}

function getNotifiedSet(): Set<string> {
  if (typeof window === "undefined") return new Set();
  try {
    const raw = window.localStorage.getItem(NOTIF_DEDUP_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(parsed) ? parsed : []);
  } catch {
    return new Set();
  }
}

function saveNotifiedSet(keys: Set<string>): void {
  if (typeof window === "undefined") return;
  try {
    const arr = Array.from(keys).slice(-120);
    window.localStorage.setItem(NOTIF_DEDUP_KEY, JSON.stringify(arr));
  } catch {
    // Ignore storage quota issues
  }
}

export async function checkAndNotifySmartReminders(
  prefs?: NotificationPreferencesOut | null
): Promise<SmartRemindersOut | null> {
  try {
    const data = await apiRequest<SmartRemindersOut>("/student/smart-reminders");
    if (
      data.quiet_hours_active ||
      isWithinQuietHours(prefs || null) ||
      !browserNotificationsSupported() ||
      window.Notification.permission !== "granted"
    ) {
      return data;
    }

    const notified = getNotifiedSet();
    let changed = false;
    for (const item of data.reminders) {
      if (item.suppressed_by_preference || notified.has(item.dedup_key)) continue;
      new window.Notification(item.title, {
        body: item.body,
        tag: item.dedup_key,
      });
      notified.add(item.dedup_key);
      changed = true;
    }
    if (changed) {
      saveNotifiedSet(notified);
    }
    return data;
  } catch {
    return null;
  }
}
