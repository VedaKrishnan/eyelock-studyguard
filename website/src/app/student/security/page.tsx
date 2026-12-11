"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Fingerprint,
  KeyRound,
  LogOut,
  Plus,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { PasswordInput } from "@/components/PasswordInput";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useAuth, useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import {
  isPlatformAuthenticatorAvailable,
  isWebAuthnSupported,
  registerBrowserPasskey,
} from "@/lib/webauthn";
import { PasskeyCredentialOut } from "@/types/api";

export default function StudentSecurityPage() {
  const router = useRouter();
  const { checkingAuth } = useRequireRole("student");
  const { changePassword, logoutAllDevices, deleteAccount } = useAuth();

  const [passkeys, setPasskeys] = useState<PasskeyCredentialOut[]>([]);
  const [webAuthnReady, setWebAuthnReady] = useState(false);
  const [platformAuthReady, setPlatformAuthReady] = useState(false);
  const [deviceName, setDeviceName] = useState("Laptop Browser Passkey");
  const [registeringPasskey, setRegisteringPasskey] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [changingPwd, setChangingPwd] = useState(false);

  const [revokingAll, setRevokingAll] = useState(false);

  const [deletePassword, setDeletePassword] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [deletingAccount, setDeletingAccount] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadPasskeys = useCallback(async () => {
    setLoading(true);
    try {
      const list = await apiRequest<PasskeyCredentialOut[]>("/auth/webauthn/credentials");
      setPasskeys(list);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load registered passkeys");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setWebAuthnReady(isWebAuthnSupported());
    void isPlatformAuthenticatorAvailable().then(setPlatformAuthReady);
  }, []);

  useEffect(() => {
    if (!checkingAuth) {
      void loadPasskeys();
    }
  }, [checkingAuth, loadPasskeys]);

  const handleRegisterPasskey = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setRegisteringPasskey(true);
    try {
      await registerBrowserPasskey(deviceName);
      setSuccess("Passkey registered cleanly with server challenge verification.");
      await loadPasskeys();
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : "Passkey registration cancelled or failed. Password login remains active."
      );
    } finally {
      setRegisteringPasskey(false);
    }
  };

  const handleDeletePasskey = async (id: string) => {
    setError(null);
    setSuccess(null);
    try {
      await apiRequest(`/auth/webauthn/credentials/${id}`, { method: "DELETE" });
      setSuccess("Passkey removed from your account.");
      await loadPasskeys();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not remove passkey");
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters long.");
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    setChangingPwd(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmNewPassword("");
      setSuccess("Password changed and all older sessions were revoked.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to change password");
    } finally {
      setChangingPwd(false);
    }
  };

  const handleLogoutAll = async () => {
    setError(null);
    setSuccess(null);
    setRevokingAll(true);
    try {
      await logoutAllDevices();
      router.replace("/auth/student");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not revoke all sessions");
      setRevokingAll(false);
    }
  };

  const handleDeleteAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (deleteConfirm.trim().toUpperCase() !== "DELETE") {
      setError("Type DELETE exactly to confirm permanent account deletion.");
      return;
    }
    setDeletingAccount(true);
    try {
      await deleteAccount(deletePassword, "DELETE");
      router.replace("/");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not delete account");
      setDeletingAccount(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading account security..." />
      </div>
    );
  }

  return (
    <AppShell
      role="student"
      title="Account Security"
      subtitle="Manage WebAuthn Passkeys, change password, revoke all active devices, or delete your account."
    >
      <StatusBanner error={error} success={success} onRetry={loadPasskeys} />

      <div className="grid gap-6 lg:grid-cols-2">
        {/* WebAuthn / Passkey Management */}
        <section className="sg-card space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Fingerprint className="h-5 w-5 text-cyanbrand-500" />
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                WebAuthn Passkeys / Biometrics
              </h2>
            </div>
            <span className="rounded-full bg-cyanbrand-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-cyanbrand-600 dark:text-cyanbrand-400">
              {webAuthnReady
                ? platformAuthReady
                  ? "Platform Authenticator Ready"
                  : "WebAuthn Supported"
                : "Unavailable"}
            </span>
          </div>

          <p className="text-xs text-slate-600 dark:text-slate-400">
            Biometric verification runs securely through your browser&apos;s WebAuthn authenticator (Windows Hello, Touch ID, or Security Key). Only a public cryptographic key is saved on the server; password sign-in remains your fallback.
          </p>

          {webAuthnReady && (
            <form onSubmit={handleRegisterPasskey} className="flex flex-wrap gap-2">
              <input
                className="sg-input min-w-[180px] flex-1"
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
                placeholder="Passkey label (e.g., Chrome Windows Hello)"
              />
              <button type="submit" disabled={registeringPasskey} className="sg-btn-primary">
                <Plus className="h-4 w-4" />
                {registeringPasskey ? "Waiting..." : "Register Passkey"}
              </button>
            </form>
          )}

          {loading ? (
            <p className="text-xs text-slate-400">Checking registered passkeys...</p>
          ) : passkeys.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-4 text-xs text-slate-500 dark:text-slate-400">
              No passkeys registered yet. Register one above while signed in to enable passwordless WebAuthn login on Student Auth.
            </p>
          ) : (
            <ul className="divide-y divide-slate-200 dark:divide-slate-800">
              {passkeys.map((pk) => (
                <li key={pk.id} className="flex items-center justify-between gap-3 py-3 text-xs">
                  <div>
                    <p className="font-semibold text-slate-900 dark:text-white">{pk.device_name}</p>
                    <p className="text-slate-500 dark:text-slate-400">
                      Added {new Date(pk.created_at).toLocaleDateString()} • Counter {pk.sign_count}
                      {pk.last_used_at ? ` • Last used ${new Date(pk.last_used_at).toLocaleDateString()}` : ""}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeletePasskey(pk.id)}
                    aria-label={`Remove ${pk.device_name}`}
                    className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-500"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Change Password */}
        <section className="sg-card space-y-4">
          <div className="flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-electric-500" />
            <h2 className="text-lg font-bold text-slate-900 dark:text-white">Change Password</h2>
          </div>

          <form onSubmit={handleChangePassword} className="space-y-3.5">
            <PasswordInput
              id="sec-curr-pass"
              label="Current Password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
            <PasswordInput
              id="sec-new-pass"
              label="New Password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Minimum 8 characters"
            />
            <PasswordInput
              id="sec-conf-pass"
              label="Confirm New Password"
              required
              minLength={8}
              value={confirmNewPassword}
              onChange={(e) => setConfirmNewPassword(e.target.value)}
            />
            <button type="submit" disabled={changingPwd} className="sg-btn-primary w-full">
              {changingPwd ? "Updating Password..." : "Update Password"}
            </button>
          </form>
        </section>

        {/* Session Revocation */}
        <section className="sg-card space-y-3">
          <div className="flex items-center gap-2">
            <LogOut className="h-5 w-5 text-amber-500" />
            <h2 className="text-lg font-bold text-slate-900 dark:text-white">
              Log Out All Devices
            </h2>
          </div>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Increments your account token version and removes all registered push tokens so every active mobile and web session must authenticate again.
          </p>
          <button
            type="button"
            disabled={revokingAll}
            onClick={handleLogoutAll}
            className="sg-btn-secondary"
          >
            <LogOut className="h-4 w-4" />
            {revokingAll ? "Revoking Sessions..." : "Sign Out From All Devices"}
          </button>
        </section>

        {/* Permanent Account Deletion */}
        <section className="sg-card space-y-4 border-rose-500/40">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-5 w-5 text-rose-500" />
            <h2 className="text-lg font-bold text-rose-600 dark:text-rose-400">
              Delete Account Permanently
            </h2>
          </div>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            This permanently removes your student account, subjects, sessions, quizzes, and linked parent associations. This action cannot be undone.
          </p>
          <form onSubmit={handleDeleteAccount} className="space-y-3">
            <PasswordInput
              id="del-pass"
              label="Current Password"
              required
              value={deletePassword}
              onChange={(e) => setDeletePassword(e.target.value)}
            />
            <div>
              <label htmlFor="del-confirm" className="mb-1 block text-xs font-semibold text-slate-300">
                Type DELETE to confirm
              </label>
              <input
                id="del-confirm"
                required
                className="sg-input uppercase"
                value={deleteConfirm}
                onChange={(e) => setDeleteConfirm(e.target.value)}
                placeholder="DELETE"
              />
            </div>
            <button type="submit" disabled={deletingAccount} className="sg-btn-danger w-full">
              {deletingAccount ? "Deleting Account..." : "Permanently Delete My Account"}
            </button>
          </form>
        </section>
      </div>
    </AppShell>
  );
}
