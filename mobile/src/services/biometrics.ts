import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { UserRole } from "@/types/api";

const BIO_ENABLED_KEY = "eyelock_biometric_enabled";
const BIO_ROLE_KEY = "eyelock_biometric_role";
const BIO_TOKEN_KEY = "eyelock_biometric_token";
const BIO_LABEL_KEY = "eyelock_biometric_label";

export interface BiometricAvailability {
  supported: boolean;
  enrolled: boolean;
  types: LocalAuthentication.AuthenticationType[];
  label: string;
}

export interface BiometricConfigState {
  enabled: boolean;
  role: UserRole | null;
  maskedEmail: string | null;
}

export async function getBiometricAvailability(): Promise<BiometricAvailability> {
  try {
    const supported = await LocalAuthentication.hasHardwareAsync();
    const enrolled = supported ? await LocalAuthentication.isEnrolledAsync() : false;
    const types = supported
      ? await LocalAuthentication.supportedAuthenticationTypesAsync()
      : [];
    const hasFace = types.includes(LocalAuthentication.AuthenticationType.FACIAL_RECOGNITION);
    const hasFinger = types.includes(LocalAuthentication.AuthenticationType.FINGERPRINT);
    const label =
      hasFace && hasFinger
        ? "Fingerprint / Face Unlock"
        : hasFace
        ? "Face Unlock"
        : "Fingerprint Unlock";
    return { supported, enrolled, types, label };
  } catch {
    return { supported: false, enrolled: false, types: [], label: "Biometric Unlock" };
  }
}

export async function getBiometricConfig(): Promise<BiometricConfigState> {
  try {
    const [enabledStr, roleStr, tok, masked] = await Promise.all([
      SecureStore.getItemAsync(BIO_ENABLED_KEY),
      SecureStore.getItemAsync(BIO_ROLE_KEY),
      SecureStore.getItemAsync(BIO_TOKEN_KEY),
      SecureStore.getItemAsync(BIO_LABEL_KEY),
    ]);
    const role = roleStr === "student" || roleStr === "parent" ? roleStr : null;
    return {
      enabled: enabledStr === "true" && Boolean(tok) && role !== null,
      role,
      maskedEmail: masked || null,
    };
  } catch {
    return { enabled: false, role: null, maskedEmail: null };
  }
}

function maskEmail(email: string): string {
  const clean = email.trim();
  const at = clean.indexOf("@");
  if (at <= 2) return clean;
  return `${clean.slice(0, 2)}***${clean.slice(at)}`;
}

export async function enableBiometricLogin(
  accessToken: string,
  role: UserRole,
  email: string
): Promise<void> {
  await Promise.all([
    SecureStore.setItemAsync(BIO_ENABLED_KEY, "true"),
    SecureStore.setItemAsync(BIO_ROLE_KEY, role),
    SecureStore.setItemAsync(BIO_TOKEN_KEY, accessToken),
    SecureStore.setItemAsync(BIO_LABEL_KEY, maskEmail(email)),
  ]);
}

export async function updateBiometricStoredToken(accessToken: string): Promise<void> {
  const cfg = await getBiometricConfig();
  if (!cfg.enabled) return;
  await SecureStore.setItemAsync(BIO_TOKEN_KEY, accessToken);
}

export async function clearBiometricLogin(): Promise<void> {
  await Promise.all([
    SecureStore.deleteItemAsync(BIO_ENABLED_KEY).catch(() => {}),
    SecureStore.deleteItemAsync(BIO_ROLE_KEY).catch(() => {}),
    SecureStore.deleteItemAsync(BIO_TOKEN_KEY).catch(() => {}),
    SecureStore.deleteItemAsync(BIO_LABEL_KEY).catch(() => {}),
  ]);
}

export async function authenticateWithBiometrics(
  expectedRole: UserRole
): Promise<{ token: string | null; error?: string }> {
  const availability = await getBiometricAvailability();
  if (!availability.supported || !availability.enrolled) {
    return {
      token: null,
      error: "No fingerprint or face biometric is enrolled on this device.",
    };
  }
  const cfg = await getBiometricConfig();
  if (!cfg.enabled || cfg.role !== expectedRole) {
    return {
      token: null,
      error: "Enable biometric login inside your profile after signing in with your password.",
    };
  }
  const res = await LocalAuthentication.authenticateAsync({
    promptMessage: `Sign in to EyeLock StudyGuard (${expectedRole})`,
    fallbackLabel: "Use Password",
    cancelLabel: "Cancel",
    disableDeviceFallback: false,
  });
  if (!res.success) {
    return {
      token: null,
      error: res.error === "user_cancel" ? undefined : "Biometric verification was not completed.",
    };
  }
  const token = await SecureStore.getItemAsync(BIO_TOKEN_KEY);
  if (!token) {
    return { token: null, error: "Saved biometric session expired. Please sign in with password." };
  }
  return { token };
}
