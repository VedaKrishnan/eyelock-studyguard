from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.academic import StudyTask, Subject, TaskStatus, Topic
from app.models.quiz import Quiz
from app.models.session import SessionStatus, StudySession
from app.models.user import StudentProfile
from app.schemas.analytics import (
    AchievementOut,
    AnalyticsBucketOut,
    PerformanceAnalyticsOut,
    StreakAndAchievementsOut,
    SubjectPerformanceOut,
    TopicPerformanceOut,
)


def _safe_avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def get_student_performance(
    db: Session,
    student_id: UUID,
    period: str = "daily",
    today: date | None = None,
) -> PerformanceAnalyticsOut:
    """Aggregate real daily (7d), weekly (4w), or monthly (6m) student metrics from PostgreSQL."""
    ref = today or date.today()

    if period == "weekly":
        ranges: list[tuple[str, date, date]] = []
        current_week_start = ref - timedelta(days=ref.weekday())
        for idx in range(3, -1, -1):
            start = current_week_start - timedelta(weeks=idx)
            end = start + timedelta(days=6)
            ranges.append((f"Wk {start.strftime('%m/%d')}", start, end))
    elif period == "monthly":
        ranges = []
        year, month = ref.year, ref.month
        months_list: list[tuple[int, int]] = []
        for _ in range(6):
            months_list.append((year, month))
            month -= 1
            if month == 0:
                month = 12
                year -= 1
        months_list.reverse()
        for y, m in months_list:
            start = date(y, m, 1)
            if m == 12:
                end = date(y + 1, 1, 1) - timedelta(days=1)
            else:
                end = date(y, m + 1, 1) - timedelta(days=1)
            ranges.append((start.strftime("%b"), start, end))
    else:
        period = "daily"
        ranges = []
        for offset in range(6, -1, -1):
            d = ref - timedelta(days=offset)
            ranges.append((d.strftime("%a %d"), d, d))

    window_start = ranges[0][1]
    window_end = ranges[-1][2]

    sessions = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student_id,
                StudySession.scheduled_date >= window_start,
                StudySession.scheduled_date <= window_end,
            )
        ).all()
    )
    all_submitted_quizzes = list(
        db.scalars(
            select(Quiz)
            .where(
                Quiz.student_id == student_id,
                Quiz.submitted_at.is_not(None),
            )
            .order_by(Quiz.submitted_at.asc())
        ).all()
    )
    quizzes = [
        q
        for q in all_submitted_quizzes
        if q.submitted_at is not None and window_start <= q.submitted_at.date() <= window_end
    ]
    tasks = list(
        db.scalars(
            select(StudyTask).where(
                StudyTask.student_id == student_id,
                StudyTask.status == TaskStatus.COMPLETED,
                StudyTask.scheduled_date >= window_start,
                StudyTask.scheduled_date <= window_end,
            )
        ).all()
    )

    subjects = {
        s.id: s
        for s in db.scalars(select(Subject).where(Subject.student_id == student_id)).all()
    }
    topics_rows = list(db.scalars(select(Topic).where(Topic.student_id == student_id)).all())

    buckets: list[AnalyticsBucketOut] = []
    all_att: list[float] = []
    all_quiz: list[float] = []
    total_minutes = 0.0
    total_completed = 0

    for label, b_start, b_end in ranges:
        b_sessions = [s for s in sessions if b_start <= s.scheduled_date <= b_end]
        b_minutes = round(sum(s.actual_duration_seconds for s in b_sessions) / 60.0, 2)
        b_att = [
            s.average_attention_score
            for s in b_sessions
            if s.average_attention_score is not None
        ]
        b_quizzes = [
            q.percentage
            for q in quizzes
            if q.percentage is not None
            and q.submitted_at is not None
            and b_start <= q.submitted_at.date() <= b_end
        ]
        b_tasks = [t for t in tasks if b_start <= t.scheduled_date <= b_end]

        total_minutes += b_minutes
        total_completed += len(b_tasks)
        all_att.extend(b_att)
        all_quiz.extend(b_quizzes)

        buckets.append(
            AnalyticsBucketOut(
                label=label,
                start_date=b_start.isoformat(),
                end_date=b_end.isoformat(),
                study_minutes=b_minutes,
                average_attention_score=_safe_avg(b_att),
                average_quiz_percentage=_safe_avg(b_quizzes),
                completed_tasks=len(b_tasks),
            )
        )

    daily_study_minutes = round(
        sum(s.actual_duration_seconds for s in sessions if s.scheduled_date == ref) / 60.0,
        2,
    )
    week_start_7d = ref - timedelta(days=6)
    weekly_study_minutes = round(
        sum(
            s.actual_duration_seconds
            for s in sessions
            if week_start_7d <= s.scheduled_date <= ref
        )
        / 60.0,
        2,
    )

    total_distractions = sum(s.distraction_count for s in sessions)
    total_warnings = sum(s.warning_count for s in sessions)
    total_beeps = sum(s.beep_count for s in sessions)
    completed_sessions = sum(1 for s in sessions if s.status.value == "completed")

    total_correct = 0
    total_incorrect = 0
    for q in quizzes:
        q_corr = q.correct_count if q.correct_count is not None else int(round(q.score or 0))
        q_inc = (
            q.incorrect_count
            if q.incorrect_count is not None
            else max(0, q.total_questions - q_corr)
        )
        total_correct += q_corr
        total_incorrect += q_inc

    total_ans = total_correct + total_incorrect
    quiz_accuracy = round((total_correct / total_ans) * 100.0, 2) if total_ans > 0 else None

    # Progress delta across chronological submitted quizzes in window
    learning_delta: float | None = None
    quiz_pcts = [q.percentage for q in quizzes if q.percentage is not None]
    if len(quiz_pcts) >= 2:
        mid = len(quiz_pcts) // 2
        early_avg = sum(quiz_pcts[:mid]) / max(len(quiz_pcts[:mid]), 1)
        recent_avg = sum(quiz_pcts[mid:]) / max(len(quiz_pcts[mid:]), 1)
        learning_delta = round(recent_avg - early_avg, 2)
    elif len(all_att) >= 2:
        mid = len(all_att) // 2
        early_att = sum(all_att[:mid]) / max(len(all_att[:mid]), 1)
        recent_att = sum(all_att[mid:]) / max(len(all_att[mid:]), 1)
        learning_delta = round(recent_att - early_att, 2)

    # Subject-wise aggregation
    subj_perf_list: list[SubjectPerformanceOut] = []
    strong_subjects: list[str] = []
    weak_subjects: list[str] = []

    involved_subject_ids = set(subjects.keys()) | {s.subject_id for s in sessions} | {q.subject_id for q in quizzes}
    for sid in involved_subject_ids:
        subj_obj = subjects.get(sid)
        s_name = subj_obj.name if subj_obj else "Subject"
        s_sessions = [s for s in sessions if s.subject_id == sid]
        s_quizzes = [q for q in quizzes if q.subject_id == sid]
        if not s_sessions and not s_quizzes and subj_obj is None:
            continue

        s_mins = round(sum(s.actual_duration_seconds for s in s_sessions) / 60.0, 2)
        s_att = _safe_avg([s.average_attention_score for s in s_sessions if s.average_attention_score is not None])
        s_quiz = _safe_avg([q.percentage for q in s_quizzes if q.percentage is not None])
        s_corr = sum(
            q.correct_count if q.correct_count is not None else int(round(q.score or 0))
            for q in s_quizzes
        )
        s_total_q = sum(q.total_questions for q in s_quizzes)
        s_dist = sum(s.distraction_count for s in s_sessions)

        if (s_quiz is not None and s_quiz < 65.0) or (subj_obj and subj_obj.is_weak and (s_quiz is None or s_quiz < 75.0)):
            status_label = "Weak"
            weak_subjects.append(s_name)
        elif s_quiz is not None and s_quiz >= 80.0 and (s_att is None or s_att >= 75.0):
            status_label = "Strong"
            strong_subjects.append(s_name)
        else:
            status_label = "Average"
            if s_att is not None and s_att >= 85.0 and len(s_sessions) > 0:
                status_label = "Strong"
                strong_subjects.append(s_name)

        subj_perf_list.append(
            SubjectPerformanceOut(
                subject_id=str(sid),
                subject_name=s_name,
                study_minutes=s_mins,
                session_count=len(s_sessions),
                average_attention_score=s_att,
                average_quiz_percentage=s_quiz,
                quizzes_taken=len(s_quizzes),
                correct_answers=s_corr,
                total_questions=s_total_q,
                distraction_count=s_dist,
                status=status_label,
            )
        )

    subj_perf_list.sort(key=lambda x: x.study_minutes, reverse=True)

    # Topic-wise aggregation from Topic mastery rows + QuizQuestion outcomes
    topic_q_stats: dict[str, dict] = {}
    for q in quizzes:
        subj_obj = subjects.get(q.subject_id)
        subj_name = subj_obj.name if subj_obj else ""
        for item in q.questions:
            entry = topic_q_stats.setdefault(
                item.topic_label,
                {"subject_name": subj_name, "correct": 0, "total": 0},
            )
            entry["total"] += 1
            if item.is_correct:
                entry["correct"] += 1

    topic_perf_list: list[TopicPerformanceOut] = []
    seen_topics: set[str] = set()
    for t in topics_rows:
        seen_topics.add(t.title)
        q_stat = topic_q_stats.get(t.title)
        q_corr = q_stat["correct"] if q_stat else 0
        q_tot = q_stat["total"] if q_stat else 0
        acc = round((q_corr / q_tot) * 100.0, 2) if q_tot > 0 else t.mastery_score
        subj_obj = subjects.get(t.subject_id)
        topic_perf_list.append(
            TopicPerformanceOut(
                topic_name=t.title,
                subject_name=subj_obj.name if subj_obj else "",
                mastery_score=t.mastery_score,
                quizzes_correct=q_corr,
                quizzes_total=q_tot,
                accuracy_percentage=acc,
                is_weak=bool(t.is_weak or (acc is not None and acc < 70.0)),
            )
        )
    for t_label, q_stat in topic_q_stats.items():
        if t_label in seen_topics:
            continue
        acc = round((q_stat["correct"] / max(q_stat["total"], 1)) * 100.0, 2)
        topic_perf_list.append(
            TopicPerformanceOut(
                topic_name=t_label,
                subject_name=q_stat["subject_name"],
                mastery_score=acc,
                quizzes_correct=q_stat["correct"],
                quizzes_total=q_stat["total"],
                accuracy_percentage=acc,
                is_weak=acc < 70.0,
            )
        )

    weak_topics_rows = [t for t in topics_rows if t.is_weak]
    weak_topics = [
        {
            "topic_id": str(t.id),
            "title": t.title,
            "chapter_name": t.chapter_name,
            "mastery_score": t.mastery_score,
        }
        for t in weak_topics_rows
    ]

    return PerformanceAnalyticsOut(
        period=period,
        buckets=buckets,
        total_study_minutes=round(total_minutes, 2),
        total_study_hours=round(total_minutes / 60.0, 2),
        daily_study_minutes=daily_study_minutes,
        weekly_study_minutes=weekly_study_minutes,
        overall_attention_score=_safe_avg(all_att),
        overall_quiz_percentage=_safe_avg(all_quiz),
        total_completed_tasks=total_completed,
        total_sessions=len(sessions),
        completed_sessions=completed_sessions,
        total_distractions=total_distractions,
        total_warnings=total_warnings,
        total_beeps=total_beeps,
        total_quizzes=len(quizzes),
        total_correct_answers=total_correct,
        total_incorrect_answers=total_incorrect,
        quiz_accuracy_percentage=quiz_accuracy,
        learning_progress_delta_pct=learning_delta,
        weak_topics=weak_topics,
        subject_performance=subj_perf_list,
        topic_performance=topic_perf_list,
        strong_subjects=sorted(set(strong_subjects)),
        weak_subjects=sorted(set(weak_subjects)),
    )


MIN_VALID_STREAK_SESSION_SECONDS = 60


def get_student_streaks_and_achievements(
    db: Session,
    student_id: UUID,
    today: date | None = None,
) -> StreakAndAchievementsOut:
    """Compute streaks, daily/weekly goals, and milestones strictly from valid completed sessions."""
    ref = today or date.today()
    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == student_id))
    daily_goal_minutes = int(profile.daily_study_goal_minutes) if profile else 120
    daily_goal_minutes = max(15, daily_goal_minutes)
    weekly_goal_minutes = daily_goal_minutes * 7

    valid_sessions = list(
        db.scalars(
            select(StudySession)
            .where(
                StudySession.student_id == student_id,
                StudySession.status == SessionStatus.COMPLETED,
                StudySession.actual_duration_seconds >= MIN_VALID_STREAK_SESSION_SECONDS,
            )
            .order_by(StudySession.scheduled_date.asc(), StudySession.started_at.asc())
        ).all()
    )

    minutes_by_day: dict[date, float] = {}
    for sess in valid_sessions:
        s_day = sess.ended_at.astimezone().date() if sess.ended_at else sess.scheduled_date
        minutes_by_day[s_day] = minutes_by_day.get(s_day, 0.0) + (sess.actual_duration_seconds / 60.0)

    active_days = sorted(minutes_by_day.keys())
    active_day_set = set(active_days)

    # Current consecutive streak ending today (or yesterday if student hasn't studied today yet)
    current_streak = 0
    cursor = ref if ref in active_day_set else (ref - timedelta(days=1))
    while cursor in active_day_set:
        current_streak += 1
        cursor = cursor - timedelta(days=1)

    # Longest historical consecutive streak across valid study days
    longest_streak = 0
    run = 0
    prev_day: date | None = None
    for d in active_days:
        if prev_day is not None and d == prev_day + timedelta(days=1):
            run += 1
        else:
            run = 1
        longest_streak = max(longest_streak, run)
        prev_day = d

    today_minutes = round(minutes_by_day.get(ref, 0.0), 1)
    week_start = ref - timedelta(days=ref.weekday())
    weekly_minutes = round(
        sum(mins for d, mins in minutes_by_day.items() if week_start <= d <= ref),
        1,
    )
    total_minutes = sum(minutes_by_day.values())
    total_hours = round(total_minutes / 60.0, 2)

    daily_pct = round(min(100.0, (today_minutes / daily_goal_minutes) * 100.0), 1)
    weekly_pct = round(min(100.0, (weekly_minutes / weekly_goal_minutes) * 100.0), 1)

    any_goal_day_met = any(mins >= daily_goal_minutes for mins in minutes_by_day.values())
    deep_focus_sessions = sum(
        1
        for s in valid_sessions
        if s.actual_duration_seconds >= 600
        and s.average_attention_score is not None
        and s.average_attention_score >= 80.0
    )

    achievements = [
        AchievementOut(
            key="first_session",
            title="First Focus Session",
            description="Complete at least 1 valid monitored study session (>=1 min).",
            unlocked=len(valid_sessions) >= 1,
            progress=min(len(valid_sessions), 1),
            target=1,
        ),
        AchievementOut(
            key="streak_3",
            title="3-Day Consistency",
            description="Maintain a study streak for 3 consecutive days.",
            unlocked=longest_streak >= 3,
            progress=min(longest_streak, 3),
            target=3,
        ),
        AchievementOut(
            key="streak_7",
            title="7-Day Scholar Streak",
            description="Complete valid study sessions 7 days in a row.",
            unlocked=longest_streak >= 7,
            progress=min(longest_streak, 7),
            target=7,
        ),
        AchievementOut(
            key="daily_goal_hit",
            title="Daily Goal Achiever",
            description=f"Reach your {daily_goal_minutes}-minute daily study goal.",
            unlocked=any_goal_day_met,
            progress=min(int(round(max(minutes_by_day.values(), default=0.0))), daily_goal_minutes),
            target=daily_goal_minutes,
        ),
        AchievementOut(
            key="focus_master",
            title="Deep Focus Master",
            description="Finish a 10+ minute session with >=80% valid attention score.",
            unlocked=deep_focus_sessions >= 1,
            progress=min(deep_focus_sessions, 1),
            target=1,
        ),
        AchievementOut(
            key="hours_10",
            title="10-Hour Milestone",
            description="Accumulate 600 valid study minutes (10 hours).",
            unlocked=total_minutes >= 600,
            progress=min(int(round(total_minutes)), 600),
            target=600,
        ),
    ]

    return StreakAndAchievementsOut(
        current_streak_days=current_streak,
        longest_streak_days=longest_streak,
        today_study_minutes=today_minutes,
        daily_goal_minutes=daily_goal_minutes,
        daily_goal_progress_pct=daily_pct,
        weekly_study_minutes=weekly_minutes,
        weekly_goal_minutes=weekly_goal_minutes,
        weekly_goal_progress_pct=weekly_pct,
        total_valid_sessions=len(valid_sessions),
        total_study_hours=total_hours,
        achievements=achievements,
    )
