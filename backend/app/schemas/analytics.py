from pydantic import BaseModel


class AnalyticsBucketOut(BaseModel):
    label: str
    start_date: str
    end_date: str
    study_minutes: float
    average_attention_score: float | None
    average_quiz_percentage: float | None
    completed_tasks: int


class SubjectPerformanceOut(BaseModel):
    subject_id: str
    subject_name: str
    study_minutes: float
    session_count: int
    average_attention_score: float | None = None
    average_quiz_percentage: float | None = None
    quizzes_taken: int = 0
    correct_answers: int = 0
    total_questions: int = 0
    distraction_count: int = 0
    status: str = "Average"


class TopicPerformanceOut(BaseModel):
    topic_name: str
    subject_name: str = ""
    mastery_score: float | None = None
    quizzes_correct: int = 0
    quizzes_total: int = 0
    accuracy_percentage: float | None = None
    is_weak: bool = False


class PerformanceAnalyticsOut(BaseModel):
    period: str
    buckets: list[AnalyticsBucketOut]
    total_study_minutes: float
    total_study_hours: float = 0.0
    daily_study_minutes: float = 0.0
    weekly_study_minutes: float = 0.0
    overall_attention_score: float | None
    overall_quiz_percentage: float | None
    total_completed_tasks: int
    total_sessions: int = 0
    completed_sessions: int = 0
    total_distractions: int = 0
    total_warnings: int = 0
    total_beeps: int = 0
    total_quizzes: int = 0
    total_correct_answers: int = 0
    total_incorrect_answers: int = 0
    quiz_accuracy_percentage: float | None = None
    learning_progress_delta_pct: float | None = None
    weak_topics: list[dict]
    subject_performance: list[SubjectPerformanceOut] = []
    topic_performance: list[TopicPerformanceOut] = []
    strong_subjects: list[str] = []
    weak_subjects: list[str] = []


class AchievementOut(BaseModel):
    key: str
    title: str
    description: str
    unlocked: bool
    progress: int
    target: int


class StreakAndAchievementsOut(BaseModel):
    current_streak_days: int
    longest_streak_days: int
    today_study_minutes: float
    daily_goal_minutes: int
    daily_goal_progress_pct: float
    weekly_study_minutes: float
    weekly_goal_minutes: int
    weekly_goal_progress_pct: float
    total_valid_sessions: int
    total_study_hours: float
    achievements: list[AchievementOut]
