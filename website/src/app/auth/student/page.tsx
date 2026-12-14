"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Fingerprint, GraduationCap, KeyRound, MailCheck } from "lucide-react";
import { ForgotPasswordModal } from "@/components/ForgotPasswordModal";
import { PasswordInput } from "@/components/PasswordInput";
import { StatusBanner } from "@/components/StatusBanner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useAuth } from "@/context/AuthContext";
import { isWebAuthnSupported } from "@/lib/webauthn";
import { StudentOtpPendingResponse } from "@/types/api";

function formatCountdown(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export default function StudentAuthPage() {
  const router = useRouter();
  const {
    loginStudent,
    registerStudent,
    verifyStudentRegistrationOtp,
    resendStudentVerification,
    loginWithPasskey,
  } = useAuth();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [educationLevel, setEducationLevel] = useState("");
  const [curriculum, setCurriculum] = useState("");
  const [course, setCourse] = useState("");

  const [loading, setLoading] = useState(false);
  const [passkeyBusy, setPasskeyBusy] = useState(false);
  const [passkeySupported, setPasskeySupported] = useState(false);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [verificationPending, setVerificationPending] = useState(false);
  const [otpStep, setOtpStep] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [maskedEmail, setMaskedEmail] = useState("");
  const [otpExpiresAt, setOtpExpiresAt] = useState<number | null>(null);
  const [resendAvailableAt, setResendAvailableAt] = useState<number | null>(null);
  const [clockNow, setClockNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const expirySeconds =
    otpExpiresAt === null ? 0 : Math.max(0, Math.ceil((otpExpiresAt - clockNow) / 1000));
  const resendSeconds =
    resendAvailableAt === null
      ? 0
      : Math.max(0, Math.ceil((resendAvailableAt - clockNow) / 1000));

  useEffect(() => {
    setPasskeySupported(isWebAuthnSupported());
  }, []);

  useEffect(() => {
    if (!otpStep) return;
    const timer = window.setInterval(() => setClockNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [otpStep]);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("verified") === "1") {
      setMode("login");
      setVerificationPending(false);
      setSuccess("Email verified. You can now sign in.");
    }
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (password.length < 8 && mode === "register") {
      setError("Password must be at least 8 characters long.");
      return;
    }

    setLoading(true);
    try {
      if (mode === "login") {
        await loginStudent(email.trim(), password);
        router.push("/student");
      } else {
        const response = await registerStudent({
          email: email.trim(),
          password,
          full_name: fullName.trim(),
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
        });
        beginOtpStep(response);
        setSuccess(response.message);
      }
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Authentication failed";
      setError(message);
      if (
        message.toLowerCase().includes("verify your email") ||
        message.toLowerCase().includes("verification pending")
      ) {
        setVerificationPending(true);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleResendVerification = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const response = await resendStudentVerification(email.trim());
      beginOtpStep(response);
      setSuccess(response.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend the verification code.");
    } finally {
      setLoading(false);
    }
  };

  const beginOtpStep = (response: StudentOtpPendingResponse) => {
    const now = Date.now();
    setMaskedEmail(response.masked_email);
    setOtpCode("");
    setOtpExpiresAt(now + response.expires_in_seconds * 1000);
    setResendAvailableAt(now + response.cooldown_seconds * 1000);
    setClockNow(now);
    setVerificationPending(false);
    setOtpStep(true);
  };

  const handleVerifyOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (expirySeconds <= 0) {
      setError("This verification code has expired. Request a new code to continue.");
      return;
    }

    setLoading(true);
    try {
      await verifyStudentRegistrationOtp(email.trim(), otpCode, password);
      setOtpStep(false);
      setMode("login");
      setVerificationPending(false);
      setOtpCode("");
      setSuccess("Email verified. You can now sign in with your password.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not verify the code.");
    } finally {
      setLoading(false);
    }
  };

  const handleResendOtp = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const response = await resendStudentVerification(email.trim());
      beginOtpStep(response);
      setSuccess(response.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend the verification code.");
    } finally {
      setLoading(false);
    }
  };

  const handlePasskeySignIn = async () => {
    setError(null);
    setSuccess(null);
    setPasskeyBusy(true);
    try {
      await loginWithPasskey("student", email.trim() || undefined);
      router.push("/student");
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : "Passkey authentication failed. Use your email and password below."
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
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-electric-600 to-cyanbrand-500 sg-preserve-white">
              <GraduationCap className="h-5 w-5 text-white" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                {otpStep
                  ? "Verify Student Email"
                  : `Student ${mode === "login" ? "Sign In" : "Registration"}`}
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Separate student workspace authentication
              </p>
            </div>
          </div>

          {!otpStep && (
            <div className="mb-5 grid grid-cols-2 gap-2 rounded-xl bg-navy-950 p-1 border border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => {
                  setMode("login");
                  setOtpStep(false);
                  setVerificationPending(false);
                  setError(null);
                  setSuccess(null);
                }}
                className={`rounded-lg py-2 text-xs font-semibold transition ${
                  mode === "login"
                    ? "bg-electric-600 text-white"
                    : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                }`}
              >
                Login
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("register");
                  setOtpStep(false);
                  setVerificationPending(false);
                  setError(null);
                  setSuccess(null);
                }}
                className={`rounded-lg py-2 text-xs font-semibold transition ${
                  mode === "register"
                    ? "bg-electric-600 text-white"
                    : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                }`}
              >
                Create Account
              </button>
            </div>
          )}

          <StatusBanner error={error} success={success} />

          {verificationPending && mode === "login" && !otpStep && (
            <div className="mb-4 rounded-xl border border-cyanbrand-500/30 bg-cyanbrand-500/10 p-3 text-xs text-slate-700 dark:text-slate-200">
              <p className="flex items-center gap-1.5 font-semibold text-cyanbrand-600 dark:text-cyanbrand-400">
                <MailCheck className="h-4 w-4" />
                Email verification is pending. Request a six-digit code to continue.
              </p>
              <button
                type="button"
                disabled={loading || !email.trim()}
                onClick={handleResendVerification}
                className="mt-2 font-semibold text-cyanbrand-600 dark:text-cyanbrand-400 hover:underline disabled:opacity-50"
              >
                Send verification code
              </button>
            </div>
          )}

          {otpStep && (
            <form onSubmit={handleVerifyOtp} className="space-y-4">
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Enter the six-digit code sent to{" "}
                <span className="font-semibold">{maskedEmail || email}</span>.
              </p>

              <div>
                <label htmlFor="s-otp" className="mb-1 block text-xs font-semibold text-slate-300">
                  Email verification code
                </label>
                <input
                  id="s-otp"
                  required
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  className="sg-input text-center text-lg tracking-[0.35em]"
                  value={otpCode}
                  onChange={(event) =>
                    setOtpCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                  }
                  placeholder="000000"
                  aria-describedby="s-otp-timing"
                />
              </div>

              <p id="s-otp-timing" aria-live="polite" className="text-xs text-slate-500 dark:text-slate-400">
                {expirySeconds > 0
                  ? `Code expires in ${formatCountdown(expirySeconds)}.`
                  : "Code expired. Request a new code to continue."}
                {resendSeconds > 0 &&
                  ` You can resend in ${formatCountdown(resendSeconds)}.`}
              </p>

              <button
                type="submit"
                disabled={loading || otpCode.length !== 6 || expirySeconds <= 0}
                className="sg-btn-primary w-full"
              >
                {loading ? "Verifying..." : "Verify Code"}
              </button>

              <button
                type="button"
                disabled={loading || resendSeconds > 0}
                onClick={handleResendOtp}
                className="sg-btn-secondary w-full disabled:opacity-50"
              >
                {loading
                  ? "Sending..."
                  : resendSeconds > 0
                    ? `Resend code in ${formatCountdown(resendSeconds)}`
                    : "Resend Code"}
              </button>

              <button
                type="button"
                disabled={loading}
                onClick={() => {
                  setOtpStep(false);
                  setMode("register");
                  setError(null);
                  setSuccess(null);
                }}
                className="w-full text-xs font-semibold text-cyanbrand-600 hover:underline dark:text-cyanbrand-400"
              >
                Back to registration details
              </button>
            </form>
          )}

          {!otpStep && (
            <form onSubmit={handleSubmit} className="space-y-4">
              {mode === "register" && (
                <div>
                  <label htmlFor="s-name" className="mb-1 block text-xs font-semibold text-slate-300">
                    Full Name
                  </label>
                  <input
                    id="s-name"
                    required
                    className="sg-input"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Maya Patel"
                  />
                </div>
              )}

              <div>
                <label htmlFor="s-email" className="mb-1 block text-xs font-semibold text-slate-300">
                  Student Email
                </label>
                <input
                  id="s-email"
                  required
                  type="email"
                  autoComplete="email"
                  className="sg-input"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="student@school.edu"
                />
              </div>

              <PasswordInput
                id="s-pass"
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
                  <span className="text-slate-500 dark:text-slate-400">Email verification required</span>
                </div>
              )}

              {mode === "register" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="s-edu" className="mb-1 block text-xs font-semibold text-slate-300">
                      Education Level
                    </label>
                    <input
                      id="s-edu"
                      className="sg-input"
                      value={educationLevel}
                      onChange={(e) => setEducationLevel(e.target.value)}
                      placeholder="Grade 12 / BSc"
                    />
                  </div>
                  <div>
                    <label htmlFor="s-curr" className="mb-1 block text-xs font-semibold text-slate-300">
                      Curriculum
                    </label>
                    <input
                      id="s-curr"
                      className="sg-input"
                      value={curriculum}
                      onChange={(e) => setCurriculum(e.target.value)}
                      placeholder="CBSE / IB"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="s-course" className="mb-1 block text-xs font-semibold text-slate-300">
                      Course / Stream
                    </label>
                    <input
                      id="s-course"
                      className="sg-input"
                      value={course}
                      onChange={(e) => setCourse(e.target.value)}
                      placeholder="Computer Science"
                    />
                  </div>
                </div>
              )}

              <button type="submit" disabled={loading || passkeyBusy} className="sg-btn-primary w-full">
                {loading
                  ? mode === "login"
                    ? "Signing In..."
                    : "Creating Account..."
                  : mode === "login"
                  ? "Sign In to Student Portal"
                  : "Create Account & Send Code"}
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
          )}

          <p className="mt-4 text-center text-xs text-slate-500 dark:text-slate-400">
            Are you a parent?{" "}
            <Link href="/auth/parent" className="font-semibold text-cyanbrand-600 dark:text-cyanbrand-400 hover:underline">
              Use Parent Login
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
