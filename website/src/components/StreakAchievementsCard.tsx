"use client";

import React from "react";
import { Award, CheckCircle2, Flame, Trophy } from "lucide-react";
import { StreakAndAchievementsOut } from "@/types/api";

export function StreakAchievementsCard({
  data,
  compact = false,
}: {
  data: StreakAndAchievementsOut | null;
  compact?: boolean;
}) {
  if (!data) return null;

  const progressPct =
    data.daily_goal_minutes > 0
      ? Math.min(100, Math.round((data.today_minutes_studied / data.daily_goal_minutes) * 100))
      : 0;

  return (
    <section className="sg-card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-500/15 text-amber-500">
            <Flame className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Study Streaks &amp; Achievements
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Counted strictly from completed sessions of 60+ seconds
            </p>
          </div>
        </div>
        <span
          className={`rounded-full px-3 py-1 text-xs font-semibold ${
            data.goal_met_today
              ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
              : "bg-cyanbrand-500/15 text-cyanbrand-600 dark:text-cyanbrand-400"
          }`}
        >
          {data.goal_met_today
            ? "Daily Goal Completed"
            : `${data.today_minutes_studied}/${data.daily_goal_minutes} min today (${progressPct}%)`}
        </span>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Current Streak
          </p>
          <p className="mt-1 text-xl font-bold text-amber-500">
            {data.current_streak_days} {data.current_streak_days === 1 ? "day" : "days"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Longest Streak
          </p>
          <p className="mt-1 text-xl font-bold text-slate-900 dark:text-white">
            {data.longest_streak_days} {data.longest_streak_days === 1 ? "day" : "days"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Valid Sessions
          </p>
          <p className="mt-1 text-xl font-bold text-cyanbrand-600 dark:text-cyanbrand-400">
            {data.total_valid_sessions}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Total Focused Time
          </p>
          <p className="mt-1 text-xl font-bold text-emerald-600 dark:text-emerald-400">
            {data.total_valid_study_minutes} min
          </p>
        </div>
      </div>

      {!compact && data.achievements.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data.achievements.map((ach) => {
            const pct = ach.target > 0 ? Math.min(100, Math.round((ach.progress / ach.target) * 100)) : 0;
            return (
              <div
                key={ach.key}
                className={`rounded-xl border p-3.5 transition ${
                  ach.unlocked
                    ? "border-emerald-500/40 bg-emerald-500/10"
                    : "border-slate-200 dark:border-slate-800 bg-navy-950/60"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {ach.unlocked ? (
                      <Trophy className="h-4 w-4 text-emerald-500 shrink-0" />
                    ) : (
                      <Award className="h-4 w-4 text-slate-400 shrink-0" />
                    )}
                    <p className="text-sm font-semibold text-slate-900 dark:text-white">
                      {ach.title}
                    </p>
                  </div>
                  {ach.unlocked && (
                    <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                  {ach.description}
                </p>
                <div className="mt-2.5 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
                  <span>
                    Progress: {ach.progress} / {ach.target}
                  </span>
                  <span>{pct}%</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
