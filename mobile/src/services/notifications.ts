import AsyncStorage from "@react-native-async-storage/async-storage";
import { Platform } from "react-native";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";
import { apiRequest } from "@/api/client";
import { SmartRemindersResponse } from "@/types/api";

const LAST_FCM_TOKEN_KEY = "eyelock_last_fcm_token";
const ANDROID_CHANNEL_ID = "eyelock-studyguard-reminders";
const LOCAL_REMINDER_DEDUP_KEY = "@eyelock_local_reminder_dedup";

// Ensure foreground alerts render cleanly without blocking active focus sessions
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowAlert: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

export interface PushRegistrationOutcome {
  status: "registered" | "permission_denied" | "emulator_unsupported" | "unavailable";
  token: string | null;
  detail: string;
}

export async function ensureAndroidNotificationChannel(): Promise<void> {
  if (Platform.OS !== "android") return;
  await Notifications.setNotificationChannelAsync(ANDROID_CHANNEL_ID, {
    name: "EyeLock StudyGuard Reminders",
    importance: Notifications.AndroidImportance.HIGH,
    vibrationPattern: [0, 250, 200, 250],
    lightColor: "#22D3EE",
  });
}

export async function getStoredPushToken(): Promise<string | null> {
  try {
    return await SecureStore.getItemAsync(LAST_FCM_TOKEN_KEY);
  } catch {
    return null;
  }
}

export async function registerMobilePushToken(
  requestPrompt = true
): Promise<PushRegistrationOutcome> {
  try {
    await ensureAndroidNotificationChannel();

    if (!Device.isDevice) {
      return {
        status: "emulator_unsupported",
        token: null,
        detail: "FCM device tokens require a physical Android device.",
      };
    }

    const permBefore = await Notifications.getPermissionsAsync();
    let finalStatus = permBefore.status;
    if (finalStatus !== "granted" && requestPrompt) {
      const asked = await Notifications.requestPermissionsAsync();
      finalStatus = asked.status;
    }

    if (finalStatus !== "granted") {
      return {
        status: "permission_denied",
        token: null,
        detail: "Notification permission was denied on this device.",
      };
    }

    const devicePush = await Notifications.getDevicePushTokenAsync();
    const tokenStr = typeof devicePush.data === "string" ? devicePush.data : String(devicePush.data || "");
    if (!tokenStr || tokenStr.length < 10) {
      return {
        status: "unavailable",
        token: null,
        detail: "FCM token unavailable — verify google-services.json is bundled in the Android build.",
      };
    }

    await apiRequest("/auth/device-token", {
      method: "POST",
      body: {
        fcm_token: tokenStr,
        platform: Platform.OS === "android" ? "android" : Platform.OS,
      },
    });
    await SecureStore.setItemAsync(LAST_FCM_TOKEN_KEY, tokenStr);

    return {
      status: "registered",
      token: tokenStr,
      detail: "Android FCM device token registered for EyeLock reminders.",
    };
  } catch (err: any) {
    return {
      status: "unavailable",
      token: null,
      detail: err?.message || "Could not obtain Android FCM token.",
    };
  }
}

export function subscribeToPushTokenRefresh(): () => void {
  try {
    const sub = Notifications.addPushTokenListener(async (tokenEvent) => {
      const newToken =
        typeof tokenEvent.data === "string" ? tokenEvent.data : String(tokenEvent.data || "");
      if (!newToken || newToken.length < 10) return;
      try {
        await apiRequest("/auth/device-token", {
          method: "POST",
          body: {
            fcm_token: newToken,
            platform: Platform.OS === "android" ? "android" : Platform.OS,
          },
        });
        await SecureStore.setItemAsync(LAST_FCM_TOKEN_KEY, newToken);
      } catch {
        // Ignore refresh failure when signed out or offline
      }
    });
    return () => sub.remove();
  } catch {
    return () => {};
  }
}

export async function unregisterMobilePushToken(): Promise<void> {
  try {
    const saved = await SecureStore.getItemAsync(LAST_FCM_TOKEN_KEY);
    const query = saved ? `?fcm_token=${encodeURIComponent(saved)}` : "";
    await apiRequest(`/auth/device-token${query}`, { method: "DELETE" });
    await SecureStore.deleteItemAsync(LAST_FCM_TOKEN_KEY);
  } catch {
    // Do not block user logout on token cleanup network failures
  }
}

export async function syncLocalSmartStudyReminders(): Promise<{
  scheduled: number;
  skippedQuietHours: boolean;
}> {
  try {
    await ensureAndroidNotificationChannel();
    const perm = await Notifications.getPermissionsAsync();
    if (perm.status !== "granted") {
      return { scheduled: 0, skippedQuietHours: false };
    }

    const resp = await apiRequest<SmartRemindersResponse>("/student/smart-reminders");
    if (resp.quiet_hours_active) {
      return { scheduled: 0, skippedQuietHours: true };
    }

    const raw = await AsyncStorage.getItem(LOCAL_REMINDER_DEDUP_KEY);
    const seenMap: Record<string, string> = raw ? JSON.parse(raw) : {};
    const today = resp.date;

    let scheduled = 0;
    for (const item of resp.reminders) {
      if (!item.enabled || seenMap[item.dedup_key] === today) {
        continue;
      }
      await Notifications.scheduleNotificationAsync({
        content: {
          title: item.title,
          body: item.body,
          data: { category: item.category },
        },
        trigger: {
          type: Notifications.SchedulableTriggerInputTypes.TIME_INTERVAL,
          seconds: Math.max(5, 5 + scheduled * 3),
        },
      });
      seenMap[item.dedup_key] = today;
      scheduled += 1;
    }

    // Keep map small (only today's entries)
    const pruned: Record<string, string> = {};
    Object.entries(seenMap).forEach(([k, v]) => {
      if (v === today) pruned[k] = v;
    });
    await AsyncStorage.setItem(LOCAL_REMINDER_DEDUP_KEY, JSON.stringify(pruned));
    return { scheduled, skippedQuietHours: false };
  } catch {
    return { scheduled: 0, skippedQuietHours: false };
  }
}
