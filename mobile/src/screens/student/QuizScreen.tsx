import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { RouteProp, useFocusEffect, useNavigation, useRoute } from "@react-navigation/native";
import { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { ParentEmailStatusCard } from "@/components/ParentEmailStatusCard";
import { Card, ErrorBanner, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { StudentStackParamList } from "@/navigation/types";
import { spacing, ThemePalette } from "@/theme/tokens";
import {
  ParentEmailNotification,
  QuizOut,
  QuizQuestionPublic,
  QuizResult,
  QuizSummary,
  StudySession,
  Subject,
} from "@/types/api";

const HUB_CACHE_MS = 30_000;

interface QuestionCardProps {
  question: QuizQuestionPublic;
  selectedOption: number | undefined;
  onSelect: (questionId: string, optionIndex: number) => void;
  styles: ReturnType<typeof createStyles>;
}

const QuizQuestionCard = React.memo(function QuizQuestionCard({
  question,
  selectedOption,
  onSelect,
  styles,
}: QuestionCardProps) {
  return (
    <Card>
      <Text style={styles.qTitle}>
        Q{question.question_index + 1}. {question.question_text}
      </Text>
      <Text style={styles.topicTag}>Topic: {question.topic_label}</Text>
      {question.options.map((opt, idx) => {
        const selected = selectedOption === idx;
        return (
          <TouchableOpacity
            key={idx}
            activeOpacity={0.75}
            onPress={() => onSelect(question.id, idx)}
            style={[styles.optionBtn, selected && styles.optionSelected]}
          >
            <Text style={[styles.optionText, selected && styles.optionTextSelected]}>
              {String.fromCharCode(65 + idx)}. {opt}
            </Text>
          </TouchableOpacity>
        );
      })}
    </Card>
  );
});

interface ResultQuestionCardProps {
  question: QuizResult["questions"][number];
  styles: ReturnType<typeof createStyles>;
}

const QuizResultQuestionCard = React.memo(function QuizResultQuestionCard({
  question,
  styles,
}: ResultQuestionCardProps) {
  const chosen =
    question.student_answer_index !== null && question.student_answer_index !== undefined
      ? question.options[question.student_answer_index]
      : "Unanswered";
  return (
    <Card>
      <Text style={styles.qTitle}>
        Q{question.question_index + 1}. {question.question_text}
      </Text>
      <Text style={question.is_correct ? styles.correctText : styles.wrongText}>
        {question.is_correct ? "Correct" : "Needs Review"} • Topic: {question.topic_label}
      </Text>
      <Text style={styles.muted}>Your answer: {chosen}</Text>
      <Text style={styles.muted}>Correct answer: {question.options[question.correct_index]}</Text>
      {question.explanation ? <Text style={styles.explanation}>{question.explanation}</Text> : null}
    </Card>
  );
});

export function QuizScreen() {
  const route = useRoute<RouteProp<StudentStackParamList, "Quiz">>();
  const navigation = useNavigation<NativeStackNavigationProp<StudentStackParamList>>();
  const routeSession = route.params?.session;
  const routeSessionId = route.params?.session?.id ?? route.params?.sessionId ?? null;
  const routeQuizId = route.params?.quizId ?? null;

  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [sessions, setSessions] = useState<StudySession[]>([]);
  const [subjectsById, setSubjectsById] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<QuizSummary[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string>(routeSessionId || "");
  const [activeSession, setActiveSession] = useState<StudySession | null>(routeSession || null);

  const [quiz, setQuiz] = useState<QuizOut | null>(null);
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [result, setResult] = useState<QuizResult | null>(null);

  const [hubLoading, setHubLoading] = useState(!routeSessionId && !routeQuizId);
  const [refreshing, setRefreshing] = useState(false);
  const [quizLoading, setQuizLoading] = useState(Boolean(routeSessionId || routeQuizId));
  const [submitting, setSubmitting] = useState(false);
  const [resendingEmail, setResendingEmail] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const quizStartRef = useRef<number>(Date.now());
  const lastHubFetchRef = useRef<number>(0);

  const loadHub = useCallback(
    async (force = false, isPullRefresh = false) => {
      if (!force && lastHubFetchRef.current > 0 && Date.now() - lastHubFetchRef.current < HUB_CACHE_MS) {
        return;
      }
      if (isPullRefresh) setRefreshing(true);
      else if (lastHubFetchRef.current === 0) setHubLoading(true);
      setError(null);
      try {
        const [sessList, subjList, quizHist] = await Promise.all([
          apiRequest<StudySession[]>("/sessions"),
          apiRequest<Subject[]>("/student/subjects"),
          apiRequest<QuizSummary[]>("/quizzes"),
        ]);
        const subjMap: Record<string, string> = {};
        for (const s of subjList) subjMap[s.id] = s.name;
        setSubjectsById(subjMap);
        setSessions(sessList);
        setHistory(quizHist);
        lastHubFetchRef.current = Date.now();

        setSelectedSessionId((prev) => {
          if (prev && sessList.some((s) => s.id === prev)) return prev;
          if (routeSessionId && sessList.some((s) => s.id === routeSessionId)) return routeSessionId;
          const submittedSessionIds = new Set(
            quizHist.filter((q) => Boolean(q.submitted_at)).map((q) => q.session_id)
          );
          const unquizzedCompleted = sessList.find(
            (s) => s.status === "completed" && !submittedSessionIds.has(s.id)
          );
          return unquizzedCompleted?.id || sessList[0]?.id || "";
        });
      } catch (err: any) {
        setError(err?.message || "Failed to load sessions and quiz history");
      } finally {
        setHubLoading(false);
        setRefreshing(false);
      }
    },
    [routeSessionId]
  );

  const openSessionQuiz = useCallback(
    async (sid: string, sessionObj?: StudySession | null) => {
      if (!sid) return;
      setQuizLoading(true);
      setError(null);
      setResult(null);
      setAnswers({});
      if (sessionObj) {
        setActiveSession(sessionObj);
      } else {
        const found = sessions.find((s) => s.id === sid) || null;
        if (found) setActiveSession(found);
      }
      try {
        const q = await apiRequest<QuizOut>(`/sessions/${sid}/quiz/generate`, {
          method: "POST",
          timeoutMs: 185000,
        });
        setQuiz(q);
        if (q.submitted_at) {
          const res = await apiRequest<QuizResult>(`/quizzes/${q.id}/result`);
          setResult(res);
        } else {
          quizStartRef.current = Date.now();
        }
      } catch (err: any) {
        setError(err?.message || "Failed to load topic-based quiz");
      } finally {
        setQuizLoading(false);
      }
    },
    [sessions]
  );

  const openExistingQuiz = useCallback(
    async (item: Pick<QuizSummary, "id" | "session_id" | "submitted_at">) => {
      setQuizLoading(true);
      setError(null);
      setAnswers({});
      const matchedSession = sessions.find((s) => s.id === item.session_id) || null;
      setActiveSession(matchedSession);
      try {
        if (item.submitted_at) {
          const res = await apiRequest<QuizResult>(`/quizzes/${item.id}/result`);
          setQuiz(null);
          setResult(res);
        } else {
          const q = await apiRequest<QuizOut>(`/quizzes/${item.id}`);
          setResult(null);
          setQuiz(q);
          quizStartRef.current = Date.now();
        }
      } catch (err: any) {
        setError(err?.message || "Failed to open quiz");
      } finally {
        setQuizLoading(false);
      }
    },
    [sessions]
  );

  useEffect(() => {
    if (routeSessionId) {
      openSessionQuiz(routeSessionId, routeSession || null);
    } else if (routeQuizId) {
      openExistingQuiz({ id: routeQuizId, session_id: "", submitted_at: "check" }).catch(() => {});
    }
    // Only trigger automatic load when navigation explicitly passes target params
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeSessionId, routeQuizId]);

  useFocusEffect(
    useCallback(() => {
      if (!routeSessionId && !routeQuizId) {
        loadHub(false);
      }
    }, [loadHub, routeQuizId, routeSessionId])
  );

  const handleSelectOption = useCallback((questionId: string, optionIndex: number) => {
    setAnswers((prev) => ({ ...prev, [questionId]: optionIndex }));
  }, []);

  const submitQuiz = async () => {
    if (!quiz || submitting) return;
    const payload = quiz.questions.map((q) => ({
      question_id: q.id,
      selected_index: answers[q.id] ?? null,
    }));
    const elapsedSec = Math.max(1, Math.round((Date.now() - quizStartRef.current) / 1000));
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiRequest<QuizResult>(`/quizzes/${quiz.id}/submit`, {
        method: "POST",
        body: { answers: payload, completion_seconds: elapsedSec },
      });
      setResult(res);
      lastHubFetchRef.current = 0;
      loadHub(true).catch(() => {});
    } catch (err: any) {
      setError(err?.message || "Could not submit quiz");
    } finally {
      setSubmitting(false);
    }
  };

  const resendQuizEmail = async () => {
    if (!result || resendingEmail) return;
    setResendingEmail(true);
    setError(null);
    try {
      const updated = await apiRequest<ParentEmailNotification>(
        `/quizzes/${result.id}/resend-email`,
        { method: "POST" }
      );
      setResult((prev) => (prev ? { ...prev, parent_email_notification: updated } : prev));
    } catch (err: any) {
      setError(err?.message || "Could not resend email");
    } finally {
      setResendingEmail(false);
    }
  };

  const resetToHub = useCallback(() => {
    setQuiz(null);
    setResult(null);
    setActiveSession(null);
    setAnswers({});
    setError(null);
    loadHub(true);
  }, [loadHub]);

  const answeredCount = useMemo(() => {
    if (!quiz) return 0;
    return quiz.questions.reduce(
      (acc, q) => (answers[q.id] !== undefined ? acc + 1 : acc),
      0
    );
  }, [answers, quiz]);

  const selectedSession = useMemo(
    () => sessions.find((s) => s.id === selectedSessionId) || null,
    [selectedSessionId, sessions]
  );

  const displayedSession = activeSession || routeSession || selectedSession;
  const inQuizOrResultView = Boolean(quiz || result || quizLoading);

  return (
    <SafeAreaView style={styles.safe} edges={routeSessionId ? ["left", "right", "bottom"] : ["top", "left", "right"]}>
      <ScrollView
        contentContainerStyle={styles.scroll}
        showsVerticalScrollIndicator={false}
        refreshControl={
          !inQuizOrResultView ? (
            <RefreshControl
              refreshing={refreshing}
              onRefresh={() => loadHub(true, true)}
            />
          ) : undefined
        }
      >
        <View style={styles.headerRow}>
          <Text style={styles.heading}>
            {inQuizOrResultView ? "Topic Quiz" : "Topic Quizzes & Review"}
          </Text>
          {inQuizOrResultView && !quizLoading ? (
            <TouchableOpacity onPress={resetToHub} style={styles.hubBtn}>
              <Text style={styles.hubBtnText}>All Quizzes</Text>
            </TouchableOpacity>
          ) : null}
        </View>

        <OfflineBanner />
        <ErrorBanner
          message={error}
          onRetry={() => {
            if (activeSession?.id || routeSessionId) {
              openSessionQuiz(activeSession?.id || routeSessionId || "", activeSession);
            } else {
              loadHub(true);
            }
          }}
        />

        {displayedSession && inQuizOrResultView ? (
          <Card>
            <Text style={styles.sectionTitle}>Session Context</Text>
            <Text style={styles.muted}>
              {subjectsById[displayedSession.subject_id] ? `${subjectsById[displayedSession.subject_id]} • ` : ""}
              {displayedSession.chapter_name} • Duration:{" "}
              {Math.max(1, Math.round(displayedSession.actual_duration_seconds / 60))}m • Status:{" "}
              {displayedSession.status}
            </Text>
            <Text style={styles.muted}>
              Attention:{" "}
              {displayedSession.average_attention_score !== null
                ? `${Math.round(displayedSession.average_attention_score)}%`
                : "N/A"}{" "}
              • Distractions: {displayedSession.distraction_count}
            </Text>
          </Card>
        ) : null}

        {quizLoading ? (
          <LoadingState label="Loading topic quiz from backend..." />
        ) : result ? (
          <>
            <Card style={styles.resultHero}>
              <Text style={styles.scoreTitle}>
                Score: {result.score}/{result.max_score} ({Math.round(result.percentage)}%)
              </Text>
              <Text style={styles.scoreSub}>
                Correct: {result.correct_count ?? Math.round(result.score)} • Incorrect:{" "}
                {result.incorrect_count ?? Math.max(0, result.max_score - result.score)} • Unanswered:{" "}
                {result.unanswered_count ?? 0} • Time: {result.completion_seconds ?? 0}s
              </Text>
            </Card>

            <ParentEmailStatusCard
              submissionLabel="Quiz"
              notification={result.parent_email_notification}
              resending={resendingEmail}
              onResend={resendQuizEmail}
              onOpenProfile={() => navigation.navigate("StudentTabs" as any, { screen: "Profile" })}
            />

            <Card>
              <Text style={styles.sectionTitle}>Weak Topics Identified</Text>
              {result.weak_topics.length === 0 ? (
                <Text style={styles.muted}>Great work — no weak topics detected in this quiz!</Text>
              ) : (
                result.weak_topics.map((wt, i) => (
                  <Text key={i} style={styles.weakItem}>
                    • {wt.topic_label} ({wt.correct}/{wt.total} — {Math.round(wt.accuracy_percentage)}%)
                  </Text>
                ))
              )}
            </Card>

            {result.questions.map((q) => (
              <QuizResultQuestionCard key={q.id} question={q} styles={styles} />
            ))}

            <View style={styles.actions}>
              <PrimaryButton title="Browse All Quizzes" variant="secondary" onPress={resetToHub} />
              <PrimaryButton
                title="Back to Study Hub"
                variant="outline"
                onPress={() => navigation.navigate("StudentTabs" as any, { screen: "Home" })}
              />
            </View>
          </>
        ) : quiz ? (
          <>
            <View style={styles.progressBarRow}>
              <Text style={styles.subtitle}>
                {quiz.title} ({quiz.generator_model})
              </Text>
              <Text style={styles.answeredBadge}>
                {answeredCount}/{quiz.questions.length} Answered
              </Text>
            </View>
            {quiz.questions.map((q) => (
              <QuizQuestionCard
                key={q.id}
                question={q}
                selectedOption={answers[q.id]}
                onSelect={handleSelectOption}
                styles={styles}
              />
            ))}
            <PrimaryButton
              title={`Submit Quiz Answers (${answeredCount}/${quiz.questions.length})`}
              variant="secondary"
              loading={submitting}
              disabled={submitting}
              onPress={submitQuiz}
            />
          </>
        ) : hubLoading && sessions.length === 0 && history.length === 0 ? (
          <LoadingState label="Loading study sessions & quizzes..." />
        ) : (
          <>
            <Card>
              <Text style={styles.sectionTitle}>Generate Quiz From Study Session</Text>
              {sessions.length === 0 ? (
                <>
                  <Text style={styles.muted}>
                    Complete a study session first to unlock post-session topic quizzes tailored to what you studied.
                  </Text>
                  <View style={{ marginTop: spacing.sm }}>
                    <PrimaryButton
                      title="Start Study Session"
                      variant="secondary"
                      onPress={() => navigation.navigate("StudySetup")}
                    />
                  </View>
                </>
              ) : (
                <>
                  <Text style={styles.muted}>
                    Select any recorded study session to take or review its topic quiz:
                  </Text>
                  <ScrollView
                    horizontal
                    showsHorizontalScrollIndicator={false}
                    style={styles.sessionScroll}
                  >
                    {sessions.slice(0, 15).map((s) => {
                      const active = s.id === selectedSessionId;
                      const subjName = subjectsById[s.subject_id] || "Study";
                      return (
                        <TouchableOpacity
                          key={s.id}
                          onPress={() => setSelectedSessionId(s.id)}
                          style={[styles.sessionChip, active && styles.sessionChipActive]}
                        >
                          <Text
                            numberOfLines={1}
                            style={[styles.sessionChipTitle, active && styles.chipTextActive]}
                          >
                            {subjName}: {s.chapter_name}
                          </Text>
                          <Text style={[styles.sessionChipMeta, active && styles.chipTextActive]}>
                            {s.scheduled_date} • {Math.max(1, Math.round(s.actual_duration_seconds / 60))}m •{" "}
                            {s.average_attention_score !== null
                              ? `${Math.round(s.average_attention_score)}%`
                              : s.status}
                          </Text>
                        </TouchableOpacity>
                      );
                    })}
                  </ScrollView>
                  <PrimaryButton
                    title="Open / Generate Quiz for Session"
                    variant="secondary"
                    disabled={!selectedSessionId}
                    onPress={() => openSessionQuiz(selectedSessionId, selectedSession)}
                  />
                </>
              )}
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Recent Quizzes &amp; Results ({history.length})</Text>
              {history.length === 0 ? (
                <Text style={styles.muted}>
                  No quizzes generated yet. Pick a study session above to generate your first topic quiz.
                </Text>
              ) : (
                history.map((item) => {
                  const graded = Boolean(item.submitted_at);
                  return (
                    <TouchableOpacity
                      key={item.id}
                      activeOpacity={0.75}
                      onPress={() => openExistingQuiz(item)}
                      style={styles.historyRow}
                    >
                      <View style={{ flex: 1 }}>
                        <Text style={styles.historyTitle}>{item.title}</Text>
                        <Text style={styles.muted}>
                          {item.subject_name ? `${item.subject_name} • ` : ""}
                          {item.chapter_name} • {item.total_questions} Qs
                        </Text>
                        <Text style={styles.muted}>
                          {graded
                            ? `Correct: ${item.correct_count ?? 0}/${item.total_questions} • Model: ${item.generator_model}`
                            : `Pending submission • Model: ${item.generator_model}`}
                        </Text>
                      </View>
                      <View
                        style={[
                          styles.scorePill,
                          graded ? styles.scorePillDone : styles.scorePillPending,
                        ]}
                      >
                        <Text
                          style={[
                            styles.scorePillText,
                            graded ? styles.scorePillTextDone : styles.scorePillTextPending,
                          ]}
                        >
                          {graded && item.percentage !== null
                            ? `${Math.round(item.percentage)}%`
                            : "Take Quiz"}
                        </Text>
                      </View>
                    </TouchableOpacity>
                  );
                })
              )}
            </Card>
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    scroll: { padding: spacing.md, paddingBottom: spacing.xl },
    headerRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 10,
      marginBottom: spacing.sm,
    },
    heading: { flex: 1, fontSize: 22, fontWeight: "800", color: colors.text },
    hubBtn: {
      paddingHorizontal: 12,
      paddingVertical: 7,
      borderRadius: 12,
      borderWidth: 1,
      borderColor: colors.primary,
      backgroundColor: colors.surface,
    },
    hubBtnText: { fontSize: 12, fontWeight: "700", color: colors.primary },
    progressBarRow: {
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 8,
      marginBottom: spacing.md,
    },
    subtitle: { flex: 1, fontSize: 13, color: colors.textMuted },
    answeredBadge: {
      fontSize: 12,
      fontWeight: "700",
      color: colors.primary,
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: 10,
      paddingHorizontal: 10,
      paddingVertical: 4,
    },
    resultHero: { backgroundColor: colors.heroCardBg, borderColor: colors.heroCardBg },
    scoreTitle: { fontSize: 22, fontWeight: "800", color: "#FFFFFF" },
    scoreSub: { fontSize: 13, color: colors.heroCardSub, marginTop: 4 },
    sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: 6 },
    weakItem: { fontSize: 14, color: colors.warning, fontWeight: "600", marginVertical: 2 },
    muted: { fontSize: 13, color: colors.textMuted, lineHeight: 18 },
    qTitle: { fontSize: 15, fontWeight: "700", color: colors.text, marginBottom: 6 },
    topicTag: { fontSize: 12, color: colors.primary, fontWeight: "600", marginBottom: 8 },
    optionBtn: {
      padding: 12,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
      marginBottom: 8,
    },
    optionSelected: { backgroundColor: colors.primary, borderColor: colors.primary },
    optionText: { fontSize: 14, color: colors.text },
    optionTextSelected: { color: "#FFFFFF", fontWeight: "600" },
    correctText: { fontSize: 13, fontWeight: "700", color: colors.success, marginBottom: 4 },
    wrongText: { fontSize: 13, fontWeight: "700", color: colors.danger, marginBottom: 4 },
    explanation: { fontSize: 13, color: colors.text, marginTop: 6, lineHeight: 19 },
    sessionScroll: { marginTop: spacing.sm, marginBottom: spacing.md },
    sessionChip: {
      width: 210,
      padding: 10,
      borderRadius: 12,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.bg,
      marginRight: 10,
    },
    sessionChipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    sessionChipTitle: { fontSize: 13, fontWeight: "700", color: colors.text },
    sessionChipMeta: { fontSize: 11, color: colors.textMuted, marginTop: 3 },
    chipTextActive: { color: "#FFFFFF" },
    historyRow: {
      flexDirection: "row",
      alignItems: "center",
      gap: 10,
      paddingVertical: 10,
      borderTopWidth: 1,
      borderTopColor: colors.border,
    },
    historyTitle: { fontSize: 14, fontWeight: "700", color: colors.text },
    scorePill: {
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 10,
      borderWidth: 1,
    },
    scorePillDone: {
      backgroundColor: colors.successBg,
      borderColor: colors.successBorder,
    },
    scorePillPending: {
      backgroundColor: colors.primary,
      borderColor: colors.primary,
    },
    scorePillText: { fontSize: 12, fontWeight: "800" },
    scorePillTextDone: { color: colors.successText },
    scorePillTextPending: { color: "#FFFFFF" },
    actions: { gap: 10, marginTop: spacing.xs },
  });
