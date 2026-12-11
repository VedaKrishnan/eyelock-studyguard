"use client";

import React from "react";
import Link from "next/link";
import {
  ArrowRight,
  BarChart3,
  Bot,
  CalendarClock,
  Eye,
  GraduationCap,
  MailCheck,
  ShieldCheck,
  Users,
} from "lucide-react";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useAuth } from "@/context/AuthContext";

const FEATURES = [
  {
    icon: CalendarClock,
    title: "Adaptive Exam Planner",
    desc: "Divide subjects into topics, prioritize weak areas with Scikit-learn scoring, generate daily plans, and reschedule missed tasks.",
  },
  {
    icon: Bot,
    title: "Ollama Llama AI Tutor",
    desc: "Curriculum-aware explanations, worked examples, and high-yield revision help directly backed by your local Llama model.",
  },
  {
    icon: BarChart3,
    title: "Verified Performance Graphs",
    desc: "Daily, weekly, and monthly Recharts analytics for study hours, camera attention scores, quiz marks, and completed tasks.",
  },
  {
    icon: MailCheck,
    title: "Automated Parent Reporting",
    desc: "Linked parent dashboard with session/quiz history, weak topic alerts, and SMTP email delivery tracking with retries.",
  },
];

export default function LandingPage() {
  const { user } = useAuth();

  return (
    <div className="relative min-h-screen overflow-hidden bg-navy-950 text-slate-900 dark:text-slate-100">
      <div className="pointer-events-none absolute -top-40 left-1/2 h-[420px] w-[720px] -translate-x-1/2 rounded-full bg-gradient-to-r from-electric-600/20 via-cyanbrand-500/15 to-transparent blur-3xl" />

      <header className="relative mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-6 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-electric-600 to-cyanbrand-500 shadow-lg shadow-electric-600/30 sg-preserve-white">
            <Eye className="h-5 w-5 text-white" />
          </div>
          <div>
            <span className="text-lg font-bold tracking-tight text-slate-900 dark:text-white">
              EyeLock StudyGuard
            </span>
            <p className="text-xs text-cyanbrand-600 dark:text-cyanbrand-400">
              AI Study &amp; Focus Platform
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <ThemeToggle compact />
          {user ? (
            <Link
              href={user.role === "student" ? "/student" : "/parent"}
              className="sg-btn-primary"
            >
              Open {user.role === "student" ? "Student" : "Parent"} Dashboard
              <ArrowRight className="h-4 w-4" />
            </Link>
          ) : (
            <>
              <Link href="/auth/student" className="sg-btn-ghost">
                Student Login
              </Link>
              <Link href="/auth/parent" className="sg-btn-secondary">
                Parent Login
              </Link>
            </>
          )}
        </div>
      </header>

      <main className="relative mx-auto max-w-6xl px-4 pb-20 pt-8 sm:px-6 lg:pt-14">
        <section className="mb-14 max-w-3xl">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-cyanbrand-500/30 bg-cyanbrand-500/10 px-3.5 py-1 text-xs font-semibold text-cyanbrand-600 dark:text-cyanbrand-400">
            <ShieldCheck className="h-3.5 w-3.5" />
            Real-Time Focus Monitoring + Adaptive Learning
          </div>
          <h1 className="text-4xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-5xl">
            Focused Study Sessions,{" "}
            <span className="bg-gradient-to-r from-electric-500 to-cyanbrand-400 bg-clip-text text-transparent">
              Measurable Mastery.
            </span>
          </h1>
          <p className="mt-4 text-base leading-relaxed text-slate-600 dark:text-slate-300 sm:text-lg">
            EyeLock StudyGuard connects your Android and web study focus monitors, adaptive exam planner, Ollama Llama AI tutor, and verified parent progress reporting into one unified platform.
          </p>

          <div className="mt-8 grid gap-4 sm:grid-cols-2">
            <div className="sg-card border-electric-500/30 transition hover:border-electric-500/60">
              <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-electric-600/15 text-electric-600 dark:text-electric-400">
                <GraduationCap className="h-5 w-5" />
              </div>
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">Student Portal</h2>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                Manage daily tasks, exam schedules, AI tutoring chat, real performance graphs, and academic subjects.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Link href="/auth/student" className="sg-btn-primary">
                  Student Login / Register
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>

            <div className="sg-card border-cyanbrand-500/30 transition hover:border-cyanbrand-500/60">
              <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-cyanbrand-500/15 text-cyanbrand-600 dark:text-cyanbrand-400">
                <Users className="h-5 w-5" />
              </div>
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">Parent Portal</h2>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                Link your student securely, inspect session &amp; quiz histories, and track automated email report delivery.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Link href="/auth/parent" className="sg-btn-secondary">
                  Parent Login / Register
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>
          </div>
        </section>

        <section>
          <h2 className="mb-5 text-xl font-bold text-slate-900 dark:text-white">Platform Capabilities</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((f) => {
              const Icon = f.icon;
              return (
                <div key={f.title} className="sg-card">
                  <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-navy-800 text-cyanbrand-600 dark:text-cyanbrand-400">
                    <Icon className="h-5 w-5" />
                  </div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">{f.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-400">{f.desc}</p>
                </div>
              );
            })}
          </div>
        </section>
      </main>
    </div>
  );
}
