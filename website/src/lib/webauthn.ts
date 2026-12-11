import { apiRequest } from "@/lib/api";
import { AuthTokenResponse, PasskeyCredentialOut, UserRole } from "@/types/api";

function bufferToBase64Url(buf: ArrayBuffer | Uint8Array): string {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    bin += String.fromCharCode(bytes[i]);
  }
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function base64UrlToBuffer(value: string): ArrayBuffer {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((value.length + 3) % 4);
  const bin = atob(padded);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes.buffer;
}

export function isWebAuthnSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.PublicKeyCredential !== "undefined" &&
    typeof navigator !== "undefined" &&
    Boolean(navigator.credentials?.create) &&
    Boolean(navigator.credentials?.get)
  );
}

export async function isPlatformAuthenticatorAvailable(): Promise<boolean> {
  if (!isWebAuthnSupported()) return false;
  try {
    return await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
  } catch {
    return false;
  }
}

interface RegisterOptionsPayload {
  challenge: string;
  rp: { name: string; id: string };
  user: { id: string; name: string; displayName: string };
  pubKeyCredParams: PublicKeyCredentialParameters[];
  timeout?: number;
  attestation?: AttestationConveyancePreference;
  authenticatorSelection?: AuthenticatorSelectionCriteria;
  excludeCredentials?: Array<{ id: string; type: "public-key"; transports?: AuthenticatorTransport[] }>;
}

interface LoginOptionsPayload {
  challenge: string;
  rpId: string;
  timeout?: number;
  userVerification?: UserVerificationRequirement;
  allowCredentials?: Array<{ id: string; type: "public-key"; transports?: AuthenticatorTransport[] }>;
}

export async function registerBrowserPasskey(
  deviceName = "Browser Passkey"
): Promise<PasskeyCredentialOut> {
  if (!isWebAuthnSupported()) {
    throw new Error("WebAuthn Passkeys are not supported in this browser.");
  }

  const rpId = window.location.hostname || "localhost";
  const opts = await apiRequest<RegisterOptionsPayload>("/auth/webauthn/register/options", {
    method: "POST",
    body: { rp_id: rpId },
  });

  const publicKey: PublicKeyCredentialCreationOptions = {
    challenge: base64UrlToBuffer(opts.challenge),
    rp: opts.rp,
    user: {
      id: base64UrlToBuffer(opts.user.id),
      name: opts.user.name,
      displayName: opts.user.displayName,
    },
    pubKeyCredParams: opts.pubKeyCredParams,
    timeout: opts.timeout ?? 60000,
    attestation: opts.attestation ?? "none",
    authenticatorSelection: opts.authenticatorSelection ?? {
      residentKey: "preferred",
      userVerification: "preferred",
    },
    excludeCredentials: (opts.excludeCredentials || []).map((c) => ({
      id: base64UrlToBuffer(c.id),
      type: "public-key",
      transports: c.transports,
    })),
  };

  const credential = (await navigator.credentials.create({
    publicKey,
  })) as PublicKeyCredential | null;

  if (!credential) {
    throw new Error("Passkey creation was cancelled.");
  }

  const response = credential.response as AuthenticatorAttestationResponse;
  const transports =
    typeof response.getTransports === "function" ? response.getTransports() : [];

  return apiRequest<PasskeyCredentialOut>("/auth/webauthn/register/verify", {
    method: "POST",
    body: {
      raw_id: bufferToBase64Url(credential.rawId),
      client_data_json: bufferToBase64Url(response.clientDataJSON),
      attestation_object: bufferToBase64Url(response.attestationObject),
      device_name: deviceName.trim() || "Browser Passkey",
      transports,
    },
  });
}

export async function signInWithBrowserPasskey(params: {
  email?: string;
  role: UserRole;
}): Promise<AuthTokenResponse> {
  if (!isWebAuthnSupported()) {
    throw new Error("WebAuthn Passkeys are not supported in this browser.");
  }

  const rpId = window.location.hostname || "localhost";
  const opts = await apiRequest<LoginOptionsPayload>("/auth/webauthn/login/options", {
    method: "POST",
    auth: false,
    body: {
      email: params.email?.trim() || null,
      role: params.role,
      rp_id: rpId,
    },
  });

  const publicKey: PublicKeyCredentialRequestOptions = {
    challenge: base64UrlToBuffer(opts.challenge),
    rpId: opts.rpId,
    timeout: opts.timeout ?? 60000,
    userVerification: opts.userVerification ?? "preferred",
    allowCredentials: (opts.allowCredentials || []).map((c) => ({
      id: base64UrlToBuffer(c.id),
      type: "public-key",
      transports: c.transports,
    })),
  };

  const assertion = (await navigator.credentials.get({
    publicKey,
  })) as PublicKeyCredential | null;

  if (!assertion) {
    throw new Error("Passkey sign-in was cancelled.");
  }

  const response = assertion.response as AuthenticatorAssertionResponse;
  return apiRequest<AuthTokenResponse>("/auth/webauthn/login/verify", {
    method: "POST",
    auth: false,
    body: {
      raw_id: bufferToBase64Url(assertion.rawId),
      client_data_json: bufferToBase64Url(response.clientDataJSON),
      authenticator_data: bufferToBase64Url(response.authenticatorData),
      signature: bufferToBase64Url(response.signature),
      role: params.role,
    },
  });
}
