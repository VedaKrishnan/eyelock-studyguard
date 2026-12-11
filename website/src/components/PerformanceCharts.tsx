"use client";

import React from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AnalyticsBucket, SubjectPerformance } from "@/types/api";

interface ChartDatum {
  label: string;
  studyHours: number;
  attentionScore: number | null;
  quizPercentage: number | null;
  completedTasks: number;
}

function toChartData(buckets: AnalyticsBucket[]): ChartDatum[] {
  return buckets.map((b) => ({
    label: b.label,
    studyHours: Number((b.study_minutes / 60).toFixed(2)),
    attentionScore: b.average_attention_score,
    quizPercentage: b.average_quiz_percentage,
    completedTasks: b.completed_tasks,
  }));
}

function EmptyChartState({ message }: { message: string }) {
  return (
    <div className="flex h-56 items-center justify-center rounded-xl border border-dashed border-slate-300 dark:border-slate-700/80 bg-navy-950/60 px-6 text-center text-sm text-slate-500 dark:text-slate-400">
      {message}
    </div>
  );
}

const TOOLTIP_STYLE = {
  backgroundColor: "var(--sg-tooltip-bg)",
  borderColor: "var(--sg-tooltip-border)",
  borderRadius: "10px",
  color: "var(--sg-tooltip-text)",
  fontSize: "12px",
};

const AXIS_TICK = { fill: "var(--sg-chart-tick)", fontSize: 11 };

export function StudyHoursChart({ buckets }: { buckets: AnalyticsBucket[] }) {
  const data = toChartData(buckets);
  const hasData = data.some((d) => d.studyHours > 0);

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Study Hours</h3>
        <span className="text-xs font-medium text-cyanbrand-600 dark:text-cyanbrand-400">Hours</span>
      </div>
      {!hasData ? (
        <EmptyChartState message="No completed study sessions recorded in this period yet." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar dataKey="studyHours" name="Study Hours" fill="#3B82F6" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function AttentionScoreChart({ buckets }: { buckets: AnalyticsBucket[] }) {
  const data = toChartData(buckets);
  const hasData = data.some((d) => d.attentionScore !== null);

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Attention Score</h3>
        <span className="text-xs font-medium text-cyanbrand-600 dark:text-cyanbrand-400">% Focus</span>
      </div>
      {!hasData ? (
        <EmptyChartState message="No camera attention samples recorded in this period yet." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data}>
              <defs>
                <linearGradient id="attFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#06B6D4" stopOpacity={0.45} />
                  <stop offset="95%" stopColor="#06B6D4" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Area
                type="monotone"
                dataKey="attentionScore"
                name="Attention (%)"
                stroke="#06B6D4"
                strokeWidth={2.5}
                fill="url(#attFill)"
                connectNulls
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function QuizMarksChart({ buckets }: { buckets: AnalyticsBucket[] }) {
  const data = toChartData(buckets);
  const hasData = data.some((d) => d.quizPercentage !== null);

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Quiz Marks</h3>
        <span className="text-xs font-medium text-electric-500">% Score</span>
      </div>
      {!hasData ? (
        <EmptyChartState message="No submitted post-session quizzes recorded in this period yet." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar
                dataKey="quizPercentage"
                name="Quiz Score (%)"
                fill="#06B6D4"
                radius={[6, 6, 0, 0]}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function CompletedTasksChart({ buckets }: { buckets: AnalyticsBucket[] }) {
  const data = toChartData(buckets);
  const hasData = data.some((d) => d.completedTasks > 0);

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Completed Tasks</h3>
        <span className="text-xs font-medium text-emerald-500 dark:text-emerald-400">Tasks</span>
      </div>
      {!hasData ? (
        <EmptyChartState message="No completed planner tasks recorded in this period yet." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis allowDecimals={false} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar
                dataKey="completedTasks"
                name="Completed Tasks"
                fill="#10B981"
                radius={[6, 6, 0, 0]}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function QuizScoreTrendChart({
  buckets,
  title = "Quiz Score Trend",
}: {
  buckets: AnalyticsBucket[];
  title?: string;
}) {
  const data = toChartData(buckets);
  const hasData = data.some((d) => d.quizPercentage !== null);

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">{title}</h3>
        <span className="text-xs font-medium text-cyanbrand-600 dark:text-cyanbrand-400">Accuracy %</span>
      </div>
      {!hasData ? (
        <EmptyChartState message="Complete post-session quizzes to chart score progression." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Line
                type="monotone"
                dataKey="quizPercentage"
                name="Quiz Score (%)"
                stroke="#0EA5E9"
                strokeWidth={2.5}
                dot={{ r: 4, fill: "#22D3EE" }}
                connectNulls
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function SubjectPerformanceBarChart({
  subjects,
}: {
  subjects: SubjectPerformance[];
}) {
  const chartData = subjects.map((s) => ({
    name: s.subject_name.length > 14 ? `${s.subject_name.slice(0, 12)}…` : s.subject_name,
    quizPct: s.average_quiz_percentage ?? 0,
    attentionPct: s.average_attention_score ?? 0,
  }));

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Subject-Wise Performance</h3>
        <span className="text-xs font-medium text-electric-500">Quiz % vs Attention %</span>
      </div>
      {chartData.length === 0 ? (
        <EmptyChartState message="No subject study sessions or quizzes recorded yet." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="name" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis domain={[0, 100]} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar dataKey="quizPct" name="Quiz (%)" fill="#3B82F6" radius={[5, 5, 0, 0]} />
              <Bar dataKey="attentionPct" name="Attention (%)" fill="#06B6D4" radius={[5, 5, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function CorrectVsIncorrectChart({
  correct,
  incorrect,
}: {
  correct: number;
  incorrect: number;
}) {
  const total = correct + incorrect;
  const chartData = [
    { label: "Correct Answers", count: correct, fill: "#10B981" },
    { label: "Incorrect Answers", count: incorrect, fill: "#EF4444" },
  ];

  return (
    <div className="sg-card">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">Correct vs Incorrect Answers</h3>
        <span className="text-xs font-medium text-emerald-500 dark:text-emerald-400">
          {total > 0 ? `${Math.round((correct / total) * 100)}% Accuracy` : "No quizzes yet"}
        </span>
      </div>
      {total === 0 ? (
        <EmptyChartState message="Submit at least one topic quiz to track answer accuracy." />
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sg-chart-grid)" />
              <XAxis dataKey="label" stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <YAxis allowDecimals={false} stroke="var(--sg-chart-tick)" tick={AXIS_TICK} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar dataKey="count" name="Questions" radius={[6, 6, 0, 0]}>
                {chartData.map((entry) => (
                  <Cell key={entry.label} fill={entry.fill} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
