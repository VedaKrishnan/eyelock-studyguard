export type UserRole = "student" | "parent";

export interface NotificationPreferences {
  push_enabled: boolean;
  study_reminders_enabled: boolean;
  exam_reminders_enabled: boolean;
  mock_reminders_enabled: boolean;
  parent_report_alerts_enabled: boolean;
  attention_alerts_enabled: boolean;
  firestore_sync_consent: boolean;
  goal_reminders_enabled?: boolean;
  missed_session_reminders_enabled?: boolean;
  quiet_hours_enabled?: boolean;
  quiet_hours_start?: number;
  quiet_hours_end?: number;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface FirebaseVerifyResponse {
  verified: boolean;
  firebase_uid: string;
  email: string | null;
  linked_user: User | null;
  access_token: string | null;
  token_type: string;
}

export interface StudentRegistrationResponse {
  pending_verification: boolean;
  message: string;
}

export interface StudentOtpPendingResponse {
  pending_verification: boolean;
  masked_email: string;
  expires_in_seconds: number;
  cooldown_seconds: number;
  message: string;
}

export interface LinkedAccount {
  link_id: string;
  user_id: string;
  full_name: string;
  email: string;
  relationship_label: string;
  receive_email_reports: boolean;
  created_at: string;
}

export interface StudentProfile {
  user: User;
  education_level: string;
  curriculum: string;
  course: string;
  bio: string;
  link_code: string;
  parent_email?: string | null;
  parent_email_verified?: boolean;
  parent_email_verified_at?: string | null;
  parent_email_status?: "not_set" | "pending_verification" | "verified" | "delivery_failed" | string;
  parent_email_last_sent_at?: string | null;
  last_email_status?: string | null;
  last_email_sent_at?: string | null;
  last_email_error?: string | null;
  last_email_log_id?: string | null;
  last_email_can_resend?: boolean;
  daily_study_goal_minutes: number;
  alert_sound_enabled?: boolean;
  alert_volume?: number;
  linked_parents: LinkedAccount[];
}

export interface ParentEmailVerificationResponse {
  sent: boolean;
  already_verified: boolean;
  parent_email_verified: boolean;
  parent_email_status: string;
  masked_recipient: string | null;
  delivery_status: string;
  message: string;
  failure_reason: string | null;
  sent_at: string | null;
}

export interface StudentCalibrationStatus {
  calibrated: boolean;
  calibration_version: number | null;
  baseline_gaze_x: number;
  baseline_gaze_y: number;
  left_gaze_x: number;
  right_gaze_x: number;
  up_gaze_y: number;
  down_gaze_y: number;
  baseline_yaw_deg: number;
  baseline_pitch_deg: number;
  yaw_threshold_deg: number;
  pitch_down_threshold_deg: number;
  pitch_up_threshold_deg: number;
  ear_open_baseline: number;
  ear_closed_threshold: number;
  lighting_note: string;
  sample_counts: Record<string, number>;
  updated_at: string | null;
}

export interface AttentionModelStatus {
  model_available: boolean;
  classifier_mode: string;
  model_status: string;
  selected_model_name: string | null;
  model_version: string | null;
  feature_schema_version: string;
  model_load_error: string | null;
  dataset_info?: {
    total_samples?: number;
    participants_count?: number;
  } | null;
}

export interface Subject {
  id: string;
  name: string;
  code: string;
  color_hex: string;
  is_weak: boolean;
  manual_priority: number;
  ml_weakness_score: number | null;
  total_syllabus_units?: number;
  completed_syllabus_pct?: number;
  previous_exam_marks?: number | null;
  confidence_rating?: number;
  revision_required_count?: number;
  revisions_completed?: number;
  predicted_marks?: number | null;
  proficiency_label?: string | null;
  cluster_pattern?: string | null;
  created_at: string;
}

export interface Topic {
  id: string;
  subject_id: string;
  title: string;
  chapter_name: string;
  estimated_minutes: number;
  difficulty: number;
  mastery_score: number | null;
  is_weak: boolean;
  is_completed: boolean;
  created_at: string;
}

export type TaskStatus = "pending" | "in_progress" | "completed" | "missed" | "rescheduled" | "skipped";

export interface StudyTask {
  id: string;
  subject_id: string | null;
  topic_id: string | null;
  exam_id: string | null;
  title: string;
  description: string;
  scheduled_date: string;
  start_time_str?: string;
  end_time_str?: string;
  task_kind?: string;
  planned_duration_minutes: number;
  priority_score: number;
  status: TaskStatus;
  is_todo: boolean;
  reminder_sent_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface HomeDashboard {
  today: string;
  daily_todos: StudyTask[];
  upcoming_tasks: StudyTask[];
  subjects: Subject[];
  upcoming_exams_count: number;
  completed_today_count: number;
  total_today_minutes_studied: number;
}

export interface ExamSchedule {
  id: string;
  subject_id: string;
  title: string;
  exam_date: string;
  target_score: number | null;
  notes: string;
  created_at: string;
}

export interface MockTestResult {
  id: string;
  subject_id: string;
  title: string;
  chapter_name?: string;
  score: number;
  max_score: number;
  percentage: number;
  total_questions?: number | null;
  correct_answers?: number | null;
  incorrect_answers?: number | null;
  unanswered_questions?: number | null;
  time_taken_seconds?: number | null;
  taken_date: string;
  notes: string;
  weak_topic_notes: string;
  created_at: string;
}

export interface ParentEmailNotification {
  status: "sent" | "pending" | "failed" | "skipped" | string;
  delivery_status: string;
  masked_recipient: string | null;
  recipient_configured: boolean;
  smtp_configured: boolean;
  email_log_id: string | null;
  exam_submission_id: string | null;
  can_resend: boolean;
  message: string;
  failure_reason: string | null;
  sent_at: string | null;
}

export interface ExamAttemptOut {
  id: string;
  subject_id: string;
  subject_name: string;
  exam_schedule_id: string | null;
  mock_test_id: string | null;
  title: string;
  chapter_name: string;
  status: "in_progress" | "paused" | "abandoned" | "completed" | string;
  generator_model: string;
  total_questions: number;
  correct_answers: number;
  incorrect_answers: number;
  unanswered_questions: number;
  total_marks: number;
  marks_obtained: number | null;
  percentage: number | null;
  time_taken_seconds: number | null;
  performance_summary: string;
  improvement_areas: string[];
  recommended_topics: string[];
  started_at: string;
  paused_at: string | null;
  completed_at: string | null;
  questions: QuizQuestionPublic[];
  parent_email_notification?: ParentEmailNotification | null;
}

export interface ExamAttemptResult {
  id: string;
  subject_id: string;
  subject_name: string;
  exam_schedule_id: string | null;
  mock_test_id: string | null;
  title: string;
  chapter_name: string;
  status: string;
  total_questions: number;
  correct_answers: number;
  incorrect_answers: number;
  unanswered_questions: number;
  total_marks: number;
  marks_obtained: number;
  percentage: number;
  time_taken_seconds: number;
  performance_summary: string;
  improvement_areas: string[];
  recommended_topics: string[];
  completed_at: string;
  questions: Array<{
    id: string;
    question_index: number;
    question_text: string;
    topic_label: string;
    options: string[];
    correct_index: number;
    student_answer_index: number | null;
    is_correct: boolean | null;
    explanation: string;
  }>;
  parent_email_notification?: ParentEmailNotification | null;
}

export interface PlannerSubjectAnalytics {
  subject_id: string;
  name: string;
  code: string;
  is_weak: boolean;
  difficulty: number;
  total_syllabus_units: number;
  completed_syllabus_pct: number;
  previous_exam_marks: number | null;
  confidence_rating: number;
  revision_required_count: number;
  revisions_completed: number;
  latest_mock_pct: number | null;
  avg_mock_pct: number | null;
  mock_count: number;
  days_until_exam: number | null;
  nearest_exam_date: string | null;
  predicted_marks: number;
  proficiency_label: string;
  cluster_pattern: string;
  readiness_score: number;
  ml_weakness_score: number;
  prediction_source: string;
  confidence_note: string;
}

export interface PlannerDashboard {
  overall_readiness_score: number;
  weak_subjects: string[];
  strong_subjects: string[];
  subjects: PlannerSubjectAnalytics[];
  mock_tests: MockTestResult[];
  timetable: StudyTask[];
  ml_status: {
    model_available: boolean;
    model_status: string;
    dataset_samples: number;
  };
}

export interface ChatMessage {
  id: string;
  subject_id: string | null;
  role: "user" | "assistant";
  content: string;
  model_name: string | null;
  sources_used?: string[];
  created_at: string;
}

export interface LearningMaterial {
  id: string;
  subject_id: string | null;
  topic_id: string | null;
  session_id: string | null;
  title: string;
  source_type: string;
  content_text: string;
  created_at: string;
}

export interface MissedContentRecovery {
  id: string;
  session_id: string;
  source_available: boolean;
  missed_segments_count: number;
  recovery_summary: string;
  missed_topics: Array<{
    segment_id?: string;
    title: string;
    start_offset_seconds?: number;
    end_offset_seconds?: number;
    average_attention_at_segment?: number | null;
  }>;
  generator_model: string | null;
  created_at: string;
}

export interface StudySession {
  id: string;
  subject_id: string;
  topic_id: string | null;
  chapter_name: string;
  scheduled_date: string;
  planned_duration_minutes: number;
  actual_duration_seconds: number;
  status: "active" | "completed" | "aborted";
  lock_mode_requested: string;
  lock_mode_actual: string;
  average_attention_score: number | null;
  distraction_count: number;
  warning_count: number;
  beep_count: number;
  analysis_ms?: number | null;
  started_at: string;
  ended_at: string | null;
}

export interface AttentionSampleResponse {
  id: string;
  session_id: string;
  recorded_at: string;
  attention_score: number;
  smoothed_score?: number | null;
  attention_band?: string;
  state_label: string;
  predicted_class?: string;
  prediction_confidence?: number | null;
  uncertain_prediction?: boolean;
  model_status?: string;
  model_version?: string | null;
  face_detected: boolean;
  face_count?: number;
  face_confidence?: number;
  eyes_detected: boolean;
  eye_aspect_ratio?: number | null;
  eye_status?: string;
  center_offset: number;
  audio_level_db: number | null;
  head_pose_status?: string;
  head_yaw_deg?: number;
  head_pitch_deg?: number;
  head_roll_deg?: number;
  gaze_direction?: string;
  look_away_seconds?: number;
  eye_closed_seconds?: number;
  cooldown_active?: boolean;
  classifier_mode?: string;
  disclaimer?: string;
  warning_level: number;
  beep_triggered: boolean;
  warning_message: string | null;
  distraction_count: number;
  warning_count: number;
  beep_count: number;
  calibration_version?: number | null;
  calibrated?: boolean;
  focused_seconds?: number;
  distracted_seconds?: number;
  analysis_ms?: number | null;
}

export interface QuizQuestionPublic {
  id: string;
  question_index: number;
  question_text: string;
  topic_label: string;
  options: string[];
}

export interface QuizOut {
  id: string;
  session_id: string;
  subject_id: string;
  topic_id: string | null;
  chapter_name: string;
  title: string;
  generator_model: string;
  total_questions: number;
  max_score: number;
  score: number | null;
  percentage: number | null;
  correct_count?: number | null;
  incorrect_count?: number | null;
  unanswered_count?: number | null;
  completion_seconds?: number | null;
  weak_topics: Array<{
    topic_label: string;
    correct: number;
    total: number;
    accuracy_percentage: number;
  }>;
  submitted_at: string | null;
  questions: QuizQuestionPublic[];
}

export interface QuizResult {
  id: string;
  session_id: string;
  title: string;
  score: number;
  max_score: number;
  percentage: number;
  correct_count?: number;
  incorrect_count?: number;
  unanswered_count?: number;
  completion_seconds?: number;
  weak_topics: Array<{
    topic_label: string;
    correct: number;
    total: number;
    accuracy_percentage: number;
  }>;
  submitted_at: string;
  questions: Array<{
    id: string;
    question_index: number;
    question_text: string;
    topic_label: string;
    options: string[];
    correct_index: number;
    student_answer_index: number | null;
    is_correct: boolean | null;
    explanation: string;
  }>;
  parent_email_notification?: ParentEmailNotification | null;
}

export interface QuizSummary {
  id: string;
  session_id: string;
  subject_id: string;
  subject_name?: string | null;
  chapter_name: string;
  title: string;
  generator_model: string;
  total_questions: number;
  score: number | null;
  max_score: number;
  percentage: number | null;
  correct_count: number | null;
  incorrect_count: number | null;
  unanswered_count?: number | null;
  completion_seconds: number | null;
  weak_topics: Array<{
    topic_label: string;
    correct: number;
    total: number;
    accuracy_percentage: number;
  }>;
  submitted_at: string | null;
  created_at: string;
}

export interface AnalyticsBucket {
  label: string;
  start_date: string;
  end_date: string;
  study_minutes: number;
  average_attention_score: number | null;
  average_quiz_percentage: number | null;
  completed_tasks: number;
}

export interface SubjectPerformance {
  subject_id: string;
  subject_name: string;
  study_minutes: number;
  session_count: number;
  average_attention_score: number | null;
  average_quiz_percentage: number | null;
  quizzes_taken: number;
  correct_answers: number;
  total_questions: number;
  distraction_count: number;
  status: string;
}

export interface TopicPerformance {
  topic_name: string;
  subject_name: string;
  mastery_score: number | null;
  quizzes_correct: number;
  quizzes_total: number;
  accuracy_percentage: number | null;
  is_weak: boolean;
}

export interface PerformanceAnalytics {
  period: "daily" | "weekly" | "monthly";
  buckets: AnalyticsBucket[];
  total_study_minutes: number;
  total_study_hours?: number;
  daily_study_minutes?: number;
  weekly_study_minutes?: number;
  overall_attention_score: number | null;
  overall_quiz_percentage: number | null;
  total_completed_tasks: number;
  total_sessions?: number;
  completed_sessions?: number;
  total_distractions?: number;
  total_warnings?: number;
  total_beeps?: number;
  total_quizzes?: number;
  total_correct_answers?: number;
  total_incorrect_answers?: number;
  quiz_accuracy_percentage?: number | null;
  learning_progress_delta_pct?: number | null;
  weak_topics: Array<{
    topic_id: string;
    title: string;
    chapter_name: string;
    mastery_score: number | null;
  }>;
  subject_performance?: SubjectPerformance[];
  topic_performance?: TopicPerformance[];
  strong_subjects?: string[];
  weak_subjects?: string[];
}

export interface ParentStudentOverview {
  student_id: string;
  full_name: string;
  email: string;
  education_level: string;
  curriculum: string;
  course: string;
  relationship_label: string;
  receive_email_reports: boolean;
  total_sessions: number;
  total_study_minutes: number;
  average_attention_score: number | null;
  average_quiz_percentage: number | null;
}

export interface EmailDeliveryLog {
  id: string;
  recipient_email: string;
  report_type: string;
  subject_line: string;
  status: string;
  retry_count: number;
  max_retries: number;
  last_error: string | null;
  sent_at: string | null;
  created_at: string;
}

export interface ParentalControlSettings {
  student_id: string;
  receive_email_reports: boolean;
  enforce_screen_pinning: boolean;
  max_daily_study_minutes: number;
  distraction_alert_threshold: number;
  notify_on_distraction_beep: boolean;
  allowed_study_start_hour: number;
  allowed_study_end_hour: number;
}

export interface EmailDeliveryDetail extends EmailDeliveryLog {
  body_html: string;
  body_text: string;
}

export interface ParentEmailPreferences {
  email: string;
  email_verified: boolean;
  email_frequency: string;
  daily_summary_enabled: boolean;
  weekly_summary_enabled: boolean;
  receive_email_reports_any_link: boolean;
}

export interface ParentStudentReport {
  overview: ParentStudentOverview;
  recent_sessions: StudySession[];
  recent_quizzes: Array<{
    id: string;
    title: string;
    chapter_name: string;
    score: number | null;
    max_score: number;
    percentage: number | null;
    correct_count?: number | null;
    incorrect_count?: number | null;
    completion_seconds?: number | null;
    weak_topics: Array<{ topic_label: string; accuracy_percentage: number }>;
    submitted_at: string | null;
  }>;
  weak_topics: PerformanceAnalytics["weak_topics"];
  analytics_daily?: PerformanceAnalytics;
  analytics_weekly: PerformanceAnalytics;
  subject_performance?: SubjectPerformance[];
  topic_performance?: TopicPerformance[];
  strong_subjects?: string[];
  weak_subjects?: string[];
  total_correct_answers?: number;
  total_incorrect_answers?: number;
  learning_improvement_pct?: number | null;
  parent_email_verified?: boolean;
  email_frequency?: string;
  recent_distractions?: Array<{
    id: string;
    session_id: string;
    chapter_name: string;
    reason: string;
    warning_level: number;
    beep_triggered: boolean;
    attention_score: number;
    occurred_at: string;
  }>;
  parental_controls?: ParentalControlSettings;
  email_logs: EmailDeliveryLog[];
}

export interface AchievementItem {
  key: string;
  title: string;
  description: string;
  unlocked: boolean;
  progress: number;
  target: number;
}

export interface StreakAndAchievements {
  current_streak_days: number;
  longest_streak_days: number;
  today_study_minutes: number;
  daily_goal_minutes: number;
  daily_goal_progress_pct: number;
  weekly_study_minutes: number;
  weekly_goal_minutes: number;
  weekly_goal_progress_pct: number;
  total_valid_sessions: number;
  total_study_hours: number;
  achievements: AchievementItem[];
}

export interface SessionSummary {
  session: StudySession;
  subject_name: string;
  topic_title: string | null;
  topics_covered: string[];
  actual_duration_seconds: number;
  attention_percentage: number | null;
  valid_observations_count: number;
  total_observations_count: number;
  distraction_events_count: number;
  distraction_reason_counts: Record<string, number>;
  distraction_events: Array<{
    id: string;
    occurred_at: string;
    reason: string;
    warning_level: number;
    beep_triggered: boolean;
    attention_score: number;
  }>;
  today_study_minutes: number;
  daily_goal_minutes: number;
  daily_goal_progress_pct: number;
  suggestions: string[];
}

export interface SmartReminderItem {
  id: string;
  category: string;
  title: string;
  body: string;
  dedup_key: string;
  enabled: boolean;
  already_dispatched_today?: boolean;
  dispatch_status?: string;
}

export interface SmartRemindersResponse {
  date: string;
  quiet_hours_active: boolean;
  quiet_hours_enabled: boolean;
  quiet_hours_start: number;
  quiet_hours_end: number;
  studied_today_minutes: number;
  daily_goal_minutes: number;
  dispatched_count: number;
  reminders: SmartReminderItem[];
}

export interface PrivacyOverview {
  raw_camera_video_stored: boolean;
  raw_microphone_audio_stored: boolean;
  study_sessions_count: number;
  attention_samples_count: number;
  distraction_events_count: number;
  quizzes_count: number;
  chat_messages_count: number;
  learning_materials_count: number;
  email_logs_count: number;
  camera_usage_note: string;
  microphone_usage_note: string;
  stored_data_notes: string[];
}

export interface PrivacyPurgeResult {
  deleted_chat_messages: number;
  deleted_attention_samples: number;
  deleted_learning_materials: number;
  message: string;
}
