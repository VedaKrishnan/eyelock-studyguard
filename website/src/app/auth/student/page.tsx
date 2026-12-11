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

export default function StudentAuthPage() {
  const router = useRouter();
  const {
    loginStudent,
    requestStudentRegistrationOtp,
    resendStudentRegistrationOtp,
    verifyStudentRegistrationOtp,
    loginWithPasskey,
  } = useAuth();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [otpPending, setOtpPending] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const [maskedEmail, setMaskedEmail] = useState("");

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
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    setPasskeySupported(isWebAuthnSupported());
  }, []);

  useEffect(() => {
    if (cooldownSeconds <= 0) return;
    const t = setInterval(() => setCooldownSeconds((c) => Math.max(0, c - 1)), 1000);
    return () => clearInterval(t);
  }, [cooldownSeconds]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (mode === "register" && otpPending) {
      if (otpCode.trim().length !== 6) {
        setError("Enter the 6-digit verification OTP sent to your email.");
        return;
      }
      setLoading(true);
      try {
        await verifyStudentRegistrationOtp(email.trim(), otpCode.trim());
        router.push("/student");
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Invalid or expired OTP");
      } finally {
        setLoading(false);
      }
      return;
    }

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
        const res = await requestStudentRegistrationOtp({
          email: email.trim(),
          password,
          full_name: fullName.trim(),
          education_level: educationLevel.trim(),
          curriculum: curriculum.trim(),
          course: course.trim(),
        });
        setMaskedEmail(res.masked_email);
        setCooldownSeconds(res.cooldown_seconds || 60);
        setOtpPending(true);
        setSuccess(res.message);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  const handleResendOtp = async () => {
    if (cooldownSeconds > 0 || loading) return;
    setLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await resendStudentRegistrationOtp(email.trim());
      setCooldownSeconds(res.cooldown_seconds || 60);
      setSuccess(res.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend OTP");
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
                Student {mode === "login" ? "Sign In" : otpPending ? "Email Verification" : "Registration"}
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Separate student workspace authentication
              </p>
            </div>
          </div>

          <div className="mb-5 grid grid-cols-2 gap-2 rounded-xl bg-navy-950 p-1 border border-slate-200 dark:border-slate-800">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setOtpPending(false);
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

          <StatusBanner error={error} success={success} />

          {mode === "register" && otpPending ? (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="rounded-xl border border-cyanbrand-500/30 bg-cyanbrand-500/10 p-3 text-xs text-slate-700 dark:text-slate-200">
                <p className="flex items-center gap-1.5 font-semibold text-cyanbrand-600 dark:text-cyanbrand-400">
                  <MailCheck className="h-4 w-4" />
                  Verify Your Student Email
                </p>
                <p className="mt-1">
                  Enter the 6-digit OTP sent to <strong>{maskedEmail || email}</strong> (expires in 5 minutes).
                </p>
              </div>

              <div>
                <label htmlFor="s-otp" className="mb-1 block text-xs font-semibold text-slate-300">
                  6-Digit Verification OTP
                </label>
                <input
                  id="s-otp"
                  required
                  maxLength={6}
                  inputMode="numeric"
                  className="sg-input text-center text-lg font-bold tracking-[0.35em]"
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value.replace(/[^0-9]/g, ""))}
                  placeholder="000000"
                />
              </div>

              <button type="submit" disabled={loading} className="sg-btn-primary w-full">
                {loading ? "Verifying OTP..." : "Verify Email & Activate Account"}
              </button>

              <div className="flex items-center justify-between gap-2 text-xs">
                <button
                  type="button"
                  disabled={cooldownSeconds > 0 || loading}
                  onClick={handleResendOtp}
                  className="font-semibold text-cyanbrand-600 dark:text-cyanbrand-400 hover:underline disabled:opacity-50"
                >
                  {cooldownSeconds > 0 ? `Resend OTP in ${cooldownSeconds}s` : "Resend 6-Digit OTP"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setOtpPending(false);
                    setOtpCode("");
                  }}
                  className="text-slate-500 dark:text-slate-400 hover:underline"
                >
                  Edit Registration Details
                </button>
              </div>
            </form>
          ) : (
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
                  <span className="text-slate-500 dark:text-slate-400">OTP verified</span>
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
                    : "Sending Verification OTP..."
                  : mode === "login"
                  ? "Sign In to Student Portal"
                  : "Send Registration OTP"}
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
