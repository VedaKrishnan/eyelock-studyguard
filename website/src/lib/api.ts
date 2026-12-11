const TOKEN_STORAGE_KEY = "eyelock_web_token";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export const BACKEND_ROOT_URL = API_BASE_URL.replace(/\/api\/v1\/?$/, "");

const connectivityListeners = new Set<(reachable: boolean) => void>();

export function subscribeBackendReachability(
  listener: (reachable: boolean) => void
): () => void {
  connectivityListeners.add(listener);
  return () => {
    connectivityListeners.delete(listener);
  };
}

function notifyReachability(reachable: boolean) {
  connectivityListeners.forEach((cb) => cb(reachable));
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function pingBackendHealth(timeoutMs = 5000): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    notifyReachability(false);
    return false;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${BACKEND_ROOT_URL}/health`, {
      method: "GET",
      signal: controller.signal,
    });
    const ok = res.ok;
    notifyReachability(ok);
    return ok;
  } catch {
    notifyReachability(false);
    return false;
  } finally {
    clearTimeout(timer);
  }
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    auth?: boolean;
    timeoutMs?: number;
  } = {}
): Promise<T> {
  const { method = "GET", body, auth = true, timeoutMs = 30000 } = options;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  if (auth) {
    const token = getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (err: unknown) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new ApiError(
        408,
        `Request timed out after ${Math.round(timeoutMs / 1000)}s. Please check your connection or retry.`
      );
    }
    notifyReachability(false);
    throw new ApiError(
      0,
      `Unable to reach EyeLock backend at ${API_BASE_URL}. Make sure FastAPI is running and you are online.`
    );
  } finally {
    clearTimeout(timer);
  }

  notifyReachability(true);

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = null;
  }

  if (!res.ok) {
    if (res.status === 401 && auth) {
      setToken(null);
    }
    let detail = `Request failed (${res.status})`;
    if (parsed && typeof parsed === "object" && "detail" in parsed) {
      const rawDetail = (parsed as { detail?: unknown }).detail;
      if (typeof rawDetail === "string") {
        detail = rawDetail;
      } else if (Array.isArray(rawDetail) && rawDetail.length > 0) {
        const formatted = rawDetail
          .map((item) => {
            if (!item || typeof item !== "object") return "";
            const loc = (item as { loc?: unknown }).loc;
            const msg = (item as { msg?: unknown }).msg;
            const field = Array.isArray(loc) ? loc[loc.length - 1] : null;
            return field && typeof msg === "string"
              ? `${String(field)}: ${msg}`
              : typeof msg === "string"
                ? msg
                : "";
          })
          .filter(Boolean)
          .join("; ");
        if (formatted) detail = formatted;
      }
    }
    throw new ApiError(res.status, detail);
  }

  return parsed as T;
}
