import * as SecureStore from "expo-secure-store";

const TOKEN_KEY = "eyelock_access_token";
const SERVER_URL_KEY = "eyelock_https_api_url";

const BUILD_ENV_API_URL = (process.env.EXPO_PUBLIC_API_URL || "")
  .trim()
  .replace(/\/+$/, "");

let runtimeApiBaseUrl = BUILD_ENV_API_URL;
let hydratedFromStorage = false;

function isPrivateOrLocalHostname(host: string): boolean {
  const lower = host.trim().toLowerCase();
  if (!lower) return true;
  if (lower === "localhost" || lower === "127.0.0.1" || lower === "::1" || lower === "10.0.2.2") {
    return true;
  }
  if (/^10\./.test(lower) || /^192\.168\./.test(lower) || /^127\./.test(lower)) {
    return true;
  }
  const m172 = /^172\.(\d+)\./.exec(lower);
  if (m172) {
    const second = Number(m172[1]);
    if (second >= 16 && second <= 31) return true;
  }
  return false;
}

export function validatePublicHttpsApiUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new Error("Enter your deployed public HTTPS backend URL (for example https://api.example.com/api/v1).");
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("Invalid URL format. Include https:// and a valid domain name.");
  }
  if (parsed.protocol !== "https:") {
    throw new Error("Production builds require HTTPS (https://...). Plain HTTP URLs are not allowed.");
  }
  if (isPrivateOrLocalHostname(parsed.hostname)) {
    throw new Error(
      "Localhost, 127.0.0.1, 10.0.2.2, and private LAN IPs cannot be used as the standalone production backend URL."
    );
  }
  const normalizedPath =
    parsed.pathname === "/" || parsed.pathname === ""
      ? "/api/v1"
      : parsed.pathname.replace(/\/+$/, "");
  return `${parsed.origin}${normalizedPath}`;
}

export async function hydrateApiBaseUrl(): Promise<string> {
  if (hydratedFromStorage && runtimeApiBaseUrl) return runtimeApiBaseUrl;
  if (BUILD_ENV_API_URL) {
    runtimeApiBaseUrl = BUILD_ENV_API_URL;
    hydratedFromStorage = true;
    return runtimeApiBaseUrl;
  }
  try {
    const saved = await SecureStore.getItemAsync(SERVER_URL_KEY);
    if (saved) {
      runtimeApiBaseUrl = validatePublicHttpsApiUrl(saved);
    }
  } catch {
    runtimeApiBaseUrl = "";
  } finally {
    hydratedFromStorage = true;
  }
  return runtimeApiBaseUrl;
}

export async function setConfiguredHttpsApiUrl(rawUrl: string): Promise<string> {
  const normalized = validatePublicHttpsApiUrl(rawUrl);
  await SecureStore.setItemAsync(SERVER_URL_KEY, normalized);
  runtimeApiBaseUrl = normalized;
  hydratedFromStorage = true;
  return normalized;
}

export async function clearConfiguredHttpsApiUrl(): Promise<void> {
  await SecureStore.deleteItemAsync(SERVER_URL_KEY).catch(() => {});
  runtimeApiBaseUrl = BUILD_ENV_API_URL;
}

export function getApiBaseUrl(): string {
  return runtimeApiBaseUrl;
}

export function isBuildTimeHttpsConfigured(): boolean {
  return BUILD_ENV_API_URL.startsWith("https://");
}

export function isProductionHttpsApiUrl(): boolean {
  return runtimeApiBaseUrl.startsWith("https://");
}

export function getBackendHealthUrl(baseUrl = runtimeApiBaseUrl): string {
  if (!baseUrl) return "";
  return `${baseUrl.replace(/\/api\/v1\/?$/, "")}/health`;
}

type ConnectivityListener = (online: boolean) => void;
const connectivityListeners = new Set<ConnectivityListener>();

export function subscribeApiConnectivity(listener: ConnectivityListener): () => void {
  connectivityListeners.add(listener);
  return () => {
    connectivityListeners.delete(listener);
  };
}

function notifyConnectivity(online: boolean): void {
  connectivityListeners.forEach((fn) => {
    try {
      fn(online);
    } catch {
      // Ignore listener errors
    }
  });
}

export async function pingBackendHealth(timeoutMs = 5000, candidateUrl?: string): Promise<boolean> {
  await hydrateApiBaseUrl();
  const healthUrl = getBackendHealthUrl(candidateUrl ?? runtimeApiBaseUrl);
  if (!healthUrl) {
    notifyConnectivity(false);
    return false;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(healthUrl, { method: "GET", signal: controller.signal });
    const ok = res.ok;
    notifyConnectivity(ok);
    return ok;
  } catch {
    notifyConnectivity(false);
    return false;
  } finally {
    clearTimeout(timer);
  }
}

let memoryToken: string | null = null;

export async function setStoredToken(token: string | null): Promise<void> {
  memoryToken = token;
  if (token) {
    await SecureStore.setItemAsync(TOKEN_KEY, token);
  } else {
    await SecureStore.deleteItemAsync(TOKEN_KEY);
  }
}

export async function getStoredToken(): Promise<string | null> {
  if (memoryToken) return memoryToken;
  const saved = await SecureStore.getItemAsync(TOKEN_KEY);
  memoryToken = saved;
  return saved;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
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
  await hydrateApiBaseUrl();

  if (!runtimeApiBaseUrl) {
    throw new ApiError(
      0,
      "Public HTTPS backend URL is not configured yet. Configure your deployed https:// backend URL on the welcome screen or rebuild with EXPO_PUBLIC_API_URL."
    );
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  if (auth) {
    const token = await getStoredToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(`${runtimeApiBaseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    notifyConnectivity(true);
  } catch (err: any) {
    if (err?.name === "AbortError") {
      throw new ApiError(
        408,
        `Request timed out after ${Math.round(timeoutMs / 1000)}s connecting to ${runtimeApiBaseUrl}${path}. If using Ollama AI, the model may still be warming up.`
      );
    }
    notifyConnectivity(false);
    const reason = err?.message ? ` (${err.message})` : "";
    throw new ApiError(
      0,
      `Unable to reach EyeLock backend at ${runtimeApiBaseUrl}${path}${reason}. Check your internet connection and verify the server is online.`
    );
  } finally {
    clearTimeout(timer);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let parsed: any = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = null;
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    if (parsed && typeof parsed.detail === "string") {
      detail = parsed.detail;
    } else if (parsed && Array.isArray(parsed.detail) && parsed.detail.length > 0) {
      detail = parsed.detail
        .map((item: any) => {
          const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : null;
          return field && item?.msg ? `${field}: ${item.msg}` : item?.msg || "";
        })
        .filter(Boolean)
        .join("; ");
    }
    throw new ApiError(response.status, detail);
  }

  return parsed as T;
}
