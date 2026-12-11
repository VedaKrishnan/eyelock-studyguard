"use client";

import React, { useState } from "react";
import { KeyRound, X } from "lucide-react";
import { PasswordInput } from "@/components/PasswordInput";
import { StatusBanner } from "@/components/StatusBanner";
import { useAuth } from "@/context/AuthContext";

export function ForgotPasswordModal({
  open,
  defaultEmail = "",
  onClose,
  onResetSuccess,
}: {
  open: boolean;
  defaultEmail?: string;
  onClose: () => void;
  onResetSuccess?: (email: string) => void;
}) {
  const { forgotPasswordRequestOtp, forgotPasswordReset } = useAuth();
  const [step, setStep] = useState<"email" | "verify">("email");
  const [email, setEmail] = useState(defaultEmail);
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  if (!open) return null;

  const handleRequestOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setBusy(true);
    try {
      const res = await forgotPasswordRequestOtp(email.trim());
      setInfo(res.message);
      setStep("verify");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send password reset code");
    } finally {
      setBusy(false);
    }
  };

  const handleReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setInfo(null);
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    setBusy(true);
    try {
      const res = await forgotPasswordReset(email.trim(), code.trim(), newPassword);
      setInfo(res.message || "Password updated. You can now sign in.");
      onResetSuccess?.(email.trim());
      setTimeout(() => {
        setStep("email");
        setCode("");
        setNewPassword("");
        setConfirmPassword("");
        onClose();
      }, 900);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reset password");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="forgot-pwd-title"
    >
      <div className="sg-card w-full max-w-md">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-cyanbrand-400" />
            <h2 id="forgot-pwd-title" className="text-lg font-bold">
              Reset Password
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close password reset dialog"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-navy-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <StatusBanner error={error} success={info} />

        {step === "email" ? (
          <form onSubmit={handleRequestOtp} className="space-y-4">
            <p className="text-xs text-slate-400">
              Enter your account email. We will send a 6-digit OTP (valid for 5 minutes) via Gmail SMTP.
            </p>
            <div>
              <label htmlFor="fp-email" className="mb-1 block text-xs font-semibold text-slate-300">
                Account Email
              </label>
              <input
                id="fp-email"
                type="email"
                required
                className="sg-input"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className="sg-btn-primary flex-1">
                {busy ? "Sending Code..." : "Send 6-Digit Reset OTP"}
              </button>
              <button type="button" onClick={onClose} className="sg-btn-ghost">
                Cancel
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleReset} className="space-y-3.5">
            <div>
              <label htmlFor="fp-code" className="mb-1 block text-xs font-semibold text-slate-300">
                6-Digit Email OTP
              </label>
              <input
                id="fp-code"
                required
                maxLength={6}
                inputMode="numeric"
                className="sg-input text-center tracking-widest font-semibold"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/[^0-9]/g, ""))}
                placeholder="123456"
              />
            </div>
            <PasswordInput
              id="fp-new-pass"
              label="New Password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Minimum 8 characters"
            />
            <PasswordInput
              id="fp-confirm-pass"
              label="Confirm New Password"
              required
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
            />
            <div className="flex flex-wrap gap-2 pt-1">
              <button type="submit" disabled={busy} className="sg-btn-primary flex-1">
                {busy ? "Updating..." : "Reset Password"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setStep("email")}
                className="sg-btn-ghost"
              >
                Back
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
