"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Fingerprint, KeyRound, Users } from "lucide-react";
import { ForgotPasswordModal } from "@/components/ForgotPasswordModal";
import { PasswordInput } from "@/components/PasswordInput";
import { StatusBanner } from "@/components/StatusBanner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useAuth } from "@/context/AuthContext";
import { isWebAuthnSupported } from "@/lib/webauthn";

export default function ParentAuthPage() {
  const router = useRouter();
  const { loginParent, registerParent, loginWithPasskey } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [studentLinkCode, setStudentLinkCode] = useState("");
  const [relationshipLabel, setRelationshipLabel] = useState("Parent");
  const [loading, setLoading] = useState(false);
  const [passkeyBusy, setPasskeyBusy] = useState(false);
  const [passkeySupported, setPasskeySupported] = useState(false);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    setPasskeySupported(isWebAuthnSupported());
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (mode === "register" && password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    setLoading(true);
    try {
      if (mode === "login") {
        await loginParent(email.trim(), password);
      } else {
        await registerParent({
          email: email.trim(),
          password,
          full_name: fullName.trim(),
          student_link_code: studentLinkCode.trim() || undefined,
          relationship_label: relationshipLabel.trim() || "Parent",
        });
      }
      router.push("/parent");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  const handlePasskeySignIn = async () => {
    setError(null);
    setSuccess(null);
    setPasskeyBusy(true);
    try {
      await loginWithPasskey("parent", email.trim() || undefined);
      router.push("/parent");
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : "Passkey authentication failed. Use your password below."
      );
    } finally {
      setPasskeyBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-navy-950 px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center justify-between">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-cyanbrand-500"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to EyeLock StudyGuard
          </Link>
          <ThemeToggle compact />
        </div>

        <div className="sg-card">
          <div className="mb-5 flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-cyanbrand-500/15 text-cyanbrand-600 dark:text-cyanbrand-400">
              <Users className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                Parent {mode === "login" ? "Sign In" : "Registration"}
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Linked student monitoring &amp; email reports
              </p>
            </div>
          </div>

          <div className="mb-5 grid grid-cols-2 gap-2 rounded-xl bg-navy-950 p-1 border border-slate-200 dark:border-slate-800">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError(null);
              }}
              className={`rounded-lg py-2 text-xs font-semibold transition ${
                mode === "login"
                  ? "bg-cyanbrand-500 text-white"
                  : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
              }`}
            >
              Login
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("register");
                setError(null);
              }}
              className={`rounded-lg py-2 text-xs font-semibold transition ${
                mode === "register"
                  ? "bg-cyanbrand-500 text-white"
                  : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
              }`}
            >
              Create Account
            </button>
          </div>

          <StatusBanner error={error} success={success} />

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "register" && (
              <div>
                <label htmlFor="p-name" className="mb-1 block text-xs font-semibold text-slate-300">
                  Full Name
                </label>
                <input
                  id="p-name"
                  required
                  className="sg-input"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Priya Patel"
                />
              </div>
            )}

            <div>
              <label htmlFor="p-email" className="mb-1 block text-xs font-semibold text-slate-300">
                Parent Email (receives automated reports)
              </label>
              <input
                id="p-email"
                required
                type="email"
                autoComplete="email"
                className="sg-input"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="parent@example.com"
              />
            </div>

            <PasswordInput
              id="p-pass"
              label="Password"
              required
              minLength={8}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
            />

            {mode === "login" && (
              <div className="flex items-center justify-between text-xs">
                <button
                  type="button"
                  onClick={() => setForgotOpen(true)}
                  className="inline-flex items-center gap-1 font-semibold text-cyanbrand-600 dark:text-cyanbrand-400 hover:underline"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Forgot password?
                </button>
              </div>
            )}

            {mode === "register" && (
              <>
                <div>
                  <label htmlFor="p-code" className="mb-1 block text-xs font-semibold text-slate-300">
                    Student Link Code (optional — can link after login)
                  </label>
                  <input
                    id="p-code"
                    className="sg-input uppercase"
                    value={studentLinkCode}
                    onChange={(e) => setStudentLinkCode(e.target.value)}
                    placeholder="EL-A1B2C3"
                  />
                </div>
                <div>
                  <label htmlFor="p-rel" className="mb-1 block text-xs font-semibold text-slate-300">
                    Relationship
                  </label>
                  <input
                    id="p-rel"
                    className="sg-input"
                    value={relationshipLabel}
                    onChange={(e) => setRelationshipLabel(e.target.value)}
                    placeholder="Parent / Guardian"
                  />
                </div>
              </>
            )}

            <button type="submit" disabled={loading || passkeyBusy} className="sg-btn-primary w-full">
              {loading
                ? "Authenticating..."
                : mode === "login"
                ? "Sign In to Parent Portal"
                : "Register Parent Account"}
            </button>

            {mode === "login" && passkeySupported && (
              <button
                type="button"
                disabled={loading || passkeyBusy}
                onClick={handlePasskeySignIn}
                className="sg-btn-secondary w-full"
              >
                <Fingerprint className="h-4 w-4" />
                {passkeyBusy ? "Waiting for Passkey..." : "Sign In with Passkey / Biometrics"}
              </button>
            )}
          </form>

          <p className="mt-4 text-center text-xs text-slate-500 dark:text-slate-400">
            Are you a student?{" "}
            <Link href="/auth/student" className="font-semibold text-electric-500 hover:underline">
              Use Student Login
            </Link>
          </p>
        </div>
      </div>

      <ForgotPasswordModal
        open={forgotOpen}
        defaultEmail={email}
        onClose={() => setForgotOpen(false)}
        onResetSuccess={(updatedEmail) => {
          setEmail(updatedEmail);
          setSuccess("Password reset complete. Sign in with your new password.");
        }}
      />
    </div>
  );
}
