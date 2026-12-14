"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, ClipboardCheck, Clock, Sparkles, XCircle } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ParentEmailStatusCard } from "@/components/ParentEmailStatusCard";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { ApiError, apiRequest } from "@/lib/api";
import { enqueuePendingSync } from "@/lib/offlineSync";
import {
  ParentEmailNotification,
  QuizOut,
  QuizResult,
  QuizSummary,
  StudySession,
  Subject,
} from "@/types/api";

function validateQuizQuestionSet(
  questions: Array<{
    question_text: string;
    options: string[];
    difficulty?: string;
    correct_index?: number;
  }>,
  expectedCount: number
) {
  const isPlaceholder = (option: string) =>
    /^(?:(?:option|answer)\s*)?[A-D]\.?$/i.test(option.trim());
  if (
    !Array.isArray(questions) ||
    questions.length < 10 ||
    questions.length !== expectedCount ||
    questions.some((question) => {
      if (
        !question ||
        typeof question.question_text !== "string" ||
        !Array.isArray(question.options) ||
        !["easy", "medium", "difficult"].includes(question.difficulty ?? "")
      ) {
        return true;
      }
      const options: unknown[] = question.options;
      return (
        !question.question_text.trim() ||
        options.length !== 4 ||
        options.some(
          (option) =>
            typeof option !== "string" ||
            !option.trim() ||
            isPlaceholder(option)
        ) ||
        new Set(
          options.map((option) =>
            typeof option === "string" ? option.trim().toLowerCase() : ""
          )
        ).size !== 4 ||
        (question.correct_index !== undefined &&
          (!Number.isInteger(question.correct_index) ||
            question.correct_index < 0 ||
            question.correct_index > 3))
      );
    })
  ) {
    throw new Error(
      "The quiz response is incomplete or invalid. No partial quiz was displayed; please retry."
    );
  }
}

function StudentQuizWorkspace() {
  const { checkingAuth } = useRequireRole("student");
  const searchParams = useSearchParams();
  const initialSessionId = searchParams.get("sessionId") || "";

  const [sessions, setSessions] = useState<StudySession[]>([]);
  const [subjects, setSubjects] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<QuizSummary[]>([]);
  const [questionCount, setQuestionCount] = useState<10 | 15 | 20>(10);
  const [selectedSessionId, setSelectedSessionId] = useState<string>(initialSessionId);
  const [quiz, setQuiz] = useState<QuizOut | null>(null);
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [result, setResult] = useState<QuizResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [resendingEmail, setResendingEmail] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const quizStartedAtRef = useRef<number | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sessList, subjList, quizHist] = await Promise.all([
        apiRequest<StudySession[]>("/sessions"),
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<QuizSummary[]>("/quizzes"),
      ]);
      const subjMap: Record<string, string> = {};
      for (const s of subjList) subjMap[s.id] = s.name;
      setSubjects(subjMap);
      setSessions(sessList);
      setHistory(quizHist);
      if (!selectedSessionId && sessList.length > 0) {
        setSelectedSessionId(sessList[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load sessions and quiz history");
    } finally {
      setLoading(false);
    }
  }, [selectedSessionId]);

  useEffect(() => {
    if (!checkingAuth) loadData();
  }, [checkingAuth, loadData]);

  useEffect(() => {
    if (!quiz || result) return;
    const timer = setInterval(() => {
      if (quizStartedAtRef.current) {
        setElapsedSeconds(Math.max(1, Math.round((Date.now() - quizStartedAtRef.current) / 1000)));
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [quiz, result]);

  const startOrLoadQuiz = useCallback(async (sid: string) => {
    if (!sid) return;
    setGenerating(true);
    setError(null);
    setSuccess(null);
    setQuiz(null);
    setResult(null);
    setAnswers({});
    try {
      const generated = await apiRequest<QuizOut>(`/sessions/${sid}/quiz/generate`, {
        method: "POST",
        body: { question_count: questionCount },
        timeoutMs: 185000,
      });
      validateQuizQuestionSet(generated.questions, generated.total_questions);
      if (generated.submitted_at) {
        const res = await apiRequest<QuizResult>(`/quizzes/${generated.id}/result`);
        validateQuizQuestionSet(res.questions, res.max_score);
        setQuiz(generated);
        setResult(res);
      } else {
        setQuiz(generated);
        quizStartedAtRef.current = Date.now();
        setElapsedSeconds(0);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not load topic quiz");
    } finally {
      setGenerating(false);
    }
  }, [questionCount]);

  useEffect(() => {
    if (!checkingAuth && initialSessionId) {
      void startOrLoadQuiz(initialSessionId);
    }
  }, [checkingAuth, initialSessionId, startOrLoadQuiz]);

  const openExistingQuiz = async (item: QuizSummary) => {
    setSelectedSessionId(item.session_id);
    setGenerating(true);
    setError(null);
    setQuiz(null);
    setResult(null);
    setAnswers({});
    try {
      const savedQuiz = await apiRequest<QuizOut>(`/quizzes/${item.id}`);
      validateQuizQuestionSet(savedQuiz.questions, savedQuiz.total_questions);
      if (savedQuiz.submitted_at) {
        const savedResult = await apiRequest<QuizResult>(
          `/quizzes/${savedQuiz.id}/result`
        );
        validateQuizQuestionSet(savedResult.questions, savedResult.max_score);
        setQuiz(savedQuiz);
        setResult(savedResult);
      } else {
        setQuiz(savedQuiz);
        quizStartedAtRef.current = Date.now();
        setElapsedSeconds(0);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not open saved quiz");
    } finally {
      setGenerating(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quiz) return;
    const payloadAnswers = quiz.questions.map((q) => ({
      question_id: q.id,
      selected_index: answers[q.id] ?? null,
    }));
    const completionSec = quizStartedAtRef.current
      ? Math.max(1, Math.round((Date.now() - quizStartedAtRef.current) / 1000))
      : elapsedSeconds || 1;

    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const graded = await apiRequest<QuizResult>(`/quizzes/${quiz.id}/submit`, {
        method: "POST",
        body: { answers: payloadAnswers, completion_seconds: completionSec },
      });
      validateQuizQuestionSet(graded.questions, graded.max_score);
      setResult(graded);
      setSuccess(
        graded.parent_email_notification?.message ||
          "Quiz graded and saved to PostgreSQL."
      );
      const updatedHist = await apiRequest<QuizSummary[]>("/quizzes");
      setHistory(updatedHist);
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.status === 0 || err.status === 408)) {
        enqueuePendingSync({
          idempotencyKey: `quiz_submit:${quiz.id}`,
          label: `Submit quiz: ${quiz.title}`,
          path: `/quizzes/${quiz.id}/submit`,
          method: "POST",
          body: { answers: payloadAnswers, completion_seconds: completionSec },
        });
        setError(
          "You appear offline. Quiz answers were queued safely (duplicate submissions prevented) and will sync automatically when online."
        );
      } else {
        setError(err instanceof Error ? err.message : "Could not submit quiz answers");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleResendEmail = async () => {
    if (!result) return;
    setResendingEmail(true);
    setError(null);
    try {
      const updatedNotif = await apiRequest<ParentEmailNotification>(
        `/quizzes/${result.id}/resend-email`,
        { method: "POST" }
      );
      setResult((prev) =>
        prev ? { ...prev, parent_email_notification: updatedNotif } : prev
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not resend parent email");
    } finally {
      setResendingEmail(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading quiz workspace..." />
      </div>
    );
  }

  const activeSess = sessions.find((s) => s.id === selectedSessionId) || null;

  return (
    <AppShell
      role="student"
      title="Post-Session Quizzes & Results"
      subtitle="Topic-based MCQ assessment automatically evaluated and saved to PostgreSQL."
    >
      <StatusBanner error={error} success={success} onRetry={loadData} />

      <div className="sg-card mb-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-[240px] flex-1">
            <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-400">
              Select Study Session
            </label>
            <select
              className="sg-input"
              value={selectedSessionId}
              onChange={(e) => setSelectedSessionId(e.target.value)}
            >
              {sessions.length === 0 ? (
                <option value="">No recorded study sessions yet</option>
              ) : (
                sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {subjects[s.subject_id] || "Subject"} — {s.chapter_name} ({s.scheduled_date},{" "}
                    {Math.round(s.actual_duration_seconds / 60)}m)
                  </option>
                ))
              )}
            </select>
          </div>
          <div className="w-full sm:w-40">
            <label
              htmlFor="quiz-question-count"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-400"
            >
              Question Count
            </label>
            <select
              id="quiz-question-count"
              className="sg-input"
              value={questionCount}
              onChange={(e) =>
                setQuestionCount(Number(e.target.value) as 10 | 15 | 20)
              }
            >
              <option value={10}>10 questions</option>
              <option value={15}>15 questions</option>
              <option value={20}>20 questions</option>
            </select>
          </div>
          <button
            type="button"
            disabled={!selectedSessionId || generating}
            onClick={() => startOrLoadQuiz(selectedSessionId)}
            className="sg-btn-primary inline-flex items-center gap-2 disabled:opacity-60"
          >
            <Sparkles className="h-4 w-4" />
            {generating ? "Preparing Quiz..." : "Generate / Open Quiz"}
          </button>
        </div>

        {activeSess && (
          <div className="mt-4 grid gap-3 rounded-xl border border-slate-800 bg-navy-950/70 p-4 sm:grid-cols-4">
            <div>
              <p className="text-xs text-slate-400">Subject & Topic</p>
              <p className="text-sm font-semibold text-white">
                {subjects[activeSess.subject_id] || "Subject"} • {activeSess.chapter_name}
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Duration</p>
              <p className="text-sm font-semibold text-cyanbrand-400">
                {Math.round(activeSess.actual_duration_seconds / 60)} min
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Attention Score</p>
              <p className="text-sm font-semibold text-white">
                {activeSess.average_attention_score !== null
                  ? `${Math.round(activeSess.average_attention_score)}%`
                  : "N/A"}
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Distractions / Status</p>
              <p className="text-sm font-semibold text-white">
                {activeSess.distraction_count} • {activeSess.status}
              </p>
            </div>
          </div>
        )}
      </div>

      {loading ? (
        <LoadingPanel label="Loading study sessions..." />
      ) : generating ? (
        <LoadingPanel label={`Preparing ${questionCount} validated MCQ questions...`} />
      ) : result ? (
        <div className="space-y-6">
          <div className="sg-card border-cyanbrand-500/40 bg-gradient-to-br from-navy-900 to-navy-950">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-cyanbrand-400">
                  Quiz Evaluation Complete
                </p>
                <h2 className="mt-1 text-2xl font-extrabold text-white">{result.title}</h2>
                <p className="mt-1 text-sm text-slate-300">
                  Marks: {result.score} / {result.max_score} ({result.percentage.toFixed(1)}% accuracy)
                </p>
              </div>
              <div className="grid grid-cols-4 gap-3 text-center">
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2">
                  <p className="text-xs text-emerald-300">Correct</p>
                  <p className="text-xl font-bold text-emerald-400">{result.correct_count}</p>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2">
                  <p className="text-xs text-rose-300">Incorrect</p>
                  <p className="text-xl font-bold text-rose-400">{result.incorrect_count}</p>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2">
                  <p className="text-xs text-amber-300">Unanswered</p>
                  <p className="text-xl font-bold text-amber-300">{result.unanswered_count ?? 0}</p>
                </div>
                <div className="rounded-xl border border-slate-700 bg-navy-900 px-3 py-2">
                  <p className="text-xs text-slate-400">Time</p>
                  <p className="text-xl font-bold text-cyanbrand-400">{result.completion_seconds}s</p>
                </div>
              </div>
            </div>

            <div className="mt-4">
              <ParentEmailStatusCard
                submissionLabel="Quiz"
                notification={result.parent_email_notification}
                resending={resendingEmail}
                onResend={handleResendEmail}
              />
            </div>

            {result.weak_topics.length > 0 && (
              <div className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
                <p className="text-xs font-semibold uppercase text-amber-300">
                  Weak Topics Flagged for Revision
                </p>
                <div className="mt-1 flex flex-wrap gap-2">
                  {result.weak_topics.map((wt, idx) => (
                    <span
                      key={idx}
                      className="rounded-full bg-amber-500/20 px-3 py-1 text-xs font-medium text-amber-200"
                    >
                      {wt.topic_label} ({wt.accuracy_percentage}%)
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="space-y-4">
            {result.questions.map((q) => (
              <div key={q.id} className="sg-card">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <span className="text-xs font-semibold text-cyanbrand-400">
                      Q{q.question_index + 1} • {q.topic_label}
                    </span>
                    <h3 className="mt-1 text-base font-semibold text-white">{q.question_text}</h3>
                  </div>
                  {q.is_correct ? (
                    <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" />
                  ) : (
                    <XCircle className="h-5 w-5 shrink-0 text-rose-400" />
                  )}
                </div>

                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {q.options.map((opt, idx) => {
                    const isRight = idx === q.correct_index;
                    const isPicked = idx === q.student_answer_index;
                    return (
                      <div
                        key={idx}
                        className={`rounded-lg border px-3 py-2 text-sm ${
                          isRight
                            ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-200"
                            : isPicked
                            ? "border-rose-500/60 bg-rose-500/15 text-rose-200"
                            : "border-slate-800 bg-navy-950/60 text-slate-300"
                        }`}
                      >
                        <span className="mr-2 font-bold">{String.fromCharCode(65 + idx)}.</span>
                        {opt}
                      </div>
                    );
                  })}
                </div>

                {q.explanation && (
                  <p className="mt-3 rounded-lg bg-navy-950/70 p-2.5 text-xs text-slate-300">
                    <span className="font-semibold text-cyanbrand-400">Explanation: </span>
                    {q.explanation}
                  </p>
                )}
              </div>
            ))}
          </div>

          <div className="flex gap-3">
            <Link href="/student/performance" className="sg-btn-primary">
              View Performance Dashboard
            </Link>
            <Link href="/student/monitor" className="sg-btn-secondary">
              Start Another Study Session
            </Link>
          </div>
        </div>
      ) : quiz ? (
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="sg-card flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-white">{quiz.title}</h2>
              <p className="text-xs text-slate-400">
                Generator: {quiz.generator_model} • {quiz.total_questions} MCQ questions
              </p>
            </div>
            <div className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs font-semibold text-cyanbrand-400">
              <Clock className="h-3.5 w-3.5" /> Elapsed: {elapsedSeconds}s
            </div>
          </div>

          <nav
            aria-label="Quiz question navigation"
            className="sg-card flex flex-wrap items-center gap-2"
          >
            <span className="mr-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Jump to
            </span>
            {quiz.questions.map((q, idx) => (
              <button
                key={q.id}
                type="button"
                aria-label={`Go to question ${idx + 1}${
                  answers[q.id] !== undefined ? ", answered" : ", unanswered"
                }`}
                onClick={() =>
                  document
                    .getElementById(`quiz-question-${idx}`)
                    ?.scrollIntoView({ behavior: "smooth", block: "center" })
                }
                className={`h-9 w-9 rounded-lg border text-sm font-bold ${
                  answers[q.id] !== undefined
                    ? "border-cyanbrand-400 bg-cyanbrand-500/15 text-cyanbrand-300"
                    : "border-slate-700 bg-navy-950 text-slate-300"
                }`}
              >
                {idx + 1}
              </button>
            ))}
          </nav>

          {quiz.questions.map((q, idx) => (
            <div key={q.id} id={`quiz-question-${idx}`} className="sg-card scroll-mt-24">
              <p className="text-xs font-semibold text-cyanbrand-400">
                Question {q.question_index + 1} • {q.topic_label} •{" "}
                {q.difficulty.charAt(0).toUpperCase() + q.difficulty.slice(1)}
              </p>
              <p className="mt-1 text-base font-semibold text-white">{q.question_text}</p>
              <div className="mt-3 space-y-2">
                {q.options.map((opt, idx) => {
                  const chosen = answers[q.id] === idx;
                  return (
                    <button
                      type="button"
                      key={idx}
                      onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: idx }))}
                      className={`w-full rounded-xl border px-4 py-2.5 text-left text-sm transition ${
                        chosen
                          ? "border-cyanbrand-400 bg-electric-600/20 text-white"
                          : "border-slate-800 bg-navy-950/70 text-slate-300 hover:border-slate-700"
                      }`}
                    >
                      <span className="mr-2 font-bold text-cyanbrand-400">
                        {String.fromCharCode(65 + idx)}.
                      </span>
                      {opt}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}

          <button
            type="submit"
            disabled={submitting}
            className="sg-btn-primary inline-flex items-center gap-2 disabled:opacity-60"
          >
            <ClipboardCheck className="h-4 w-4" />
            {submitting ? "Evaluating Answers..." : "Submit Quiz"}
          </button>
        </form>
      ) : (
        <div className="sg-card text-center text-sm text-slate-400">
          Select a study session above and click &ldquo;Generate / Open Session Quiz&rdquo;.
        </div>
      )}

      {history.length > 0 && (
        <div className="sg-card mt-8 overflow-x-auto">
          <h3 className="mb-3 text-base font-semibold text-white">Recent Quiz History</h3>
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <th className="py-2 pr-4">Quiz</th>
                <th className="py-2 pr-4">Subject</th>
                <th className="py-2 pr-4">Score</th>
                <th className="py-2 pr-4">Correct / Total</th>
                <th className="py-2 pr-4">Time</th>
                <th className="py-2">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {history.map((h) => (
                <tr key={h.id}>
                  <td className="py-2.5 pr-4 font-medium text-white">{h.chapter_name}</td>
                  <td className="py-2.5 pr-4 text-slate-300">{h.subject_name || "Subject"}</td>
                  <td className="py-2.5 pr-4 text-cyanbrand-400">
                    {h.percentage !== null ? `${h.percentage.toFixed(1)}%` : "Pending"}
                  </td>
                  <td className="py-2.5 pr-4 text-slate-300">
                    {h.correct_count ?? "-"}/{h.total_questions}
                  </td>
                  <td className="py-2.5 pr-4 text-slate-400">
                    {h.completion_seconds !== null ? `${h.completion_seconds}s` : "—"}
                  </td>
                  <td className="py-2.5">
                    <button
                      type="button"
                      onClick={() => void openExistingQuiz(h)}
                      className="text-xs font-semibold text-cyanbrand-400 hover:underline"
                    >
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </AppShell>
  );
}

export default function StudentQuizPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-navy-950 p-8">
          <LoadingPanel label="Loading quiz page..." />
        </div>
      }
    >
      <StudentQuizWorkspace />
    </Suspense>
  );
}
