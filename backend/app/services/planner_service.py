from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.academic import ExamSchedule, MockTestResult, StudyTask, Subject, TaskStatus, Topic
from app.models.quiz import Quiz
from app.models.session import StudySession
from app.services.ml_service import weakness_scorer
from app.services.planner_ml_service import compute_mock_summary, planner_ml_service


def _hhmm_to_minutes(hhmm: str, default: int = 16 * 60) -> int:
    try:
        parts = hhmm.strip().split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return default


def _minutes_to_hhmm(total_min: int) -> str:
    h = (total_min // 60) % 24
    m = total_min % 60
    return f"{h:02d}:{m:02d}"


def _allocate_non_overlapping_slot(
    existing_intervals: list[tuple[int, int]],
    preferred_start_min: int,
    sleep_limit_min: int,
    duration_min: int,
    break_min: int,
) -> tuple[int, int] | None:
    """Find earliest non-overlapping [start, end] respecting breaks and sleep limit."""
    sorted_iv = sorted(existing_intervals, key=lambda pair: pair[0])
    cand = preferred_start_min
    for iv_start, iv_end in sorted_iv:
        if cand + duration_min + break_min <= iv_start:
            if cand + duration_min <= sleep_limit_min:
                return cand, cand + duration_min
            return None
        if cand < iv_end + break_min:
            cand = iv_end + break_min
    if cand + duration_min <= sleep_limit_min:
        return cand, cand + duration_min
    return None


def compute_subject_priorities(db: Session, student_id: UUID, today: date) -> list[dict]:
    """Compute ML/rule predictions, proficiency classification, cluster pattern, and scheduling priority."""
    subjects = list(db.scalars(select(Subject).where(Subject.student_id == student_id)).all())
    exams = list(db.scalars(select(ExamSchedule).where(ExamSchedule.student_id == student_id)).all())
    quizzes = list(
        db.scalars(
            select(Quiz).where(Quiz.student_id == student_id, Quiz.percentage.is_not(None))
        ).all()
    )
    mocks = list(
        db.scalars(
            select(MockTestResult)
            .where(MockTestResult.student_id == student_id)
            .order_by(MockTestResult.taken_date.asc(), MockTestResult.created_at.asc())
        ).all()
    )
    sessions = list(
        db.scalars(
            select(StudySession).where(
                StudySession.student_id == student_id,
                StudySession.average_attention_score.is_not(None),
            )
        ).all()
    )

    ranked: list[dict] = []
    for subj in subjects:
        subj_quizzes = [q.percentage for q in quizzes if q.subject_id == subj.id and q.percentage is not None]
        avg_quiz = sum(subj_quizzes) / len(subj_quizzes) if subj_quizzes else None

        subj_mock_pcts = [m.percentage for m in mocks if m.subject_id == subj.id]
        latest_mock, avg_mock, mock_trend = compute_mock_summary(subj_mock_pcts)

        subj_att = [
            s.average_attention_score
            for s in sessions
            if s.subject_id == subj.id and s.average_attention_score is not None
        ]
        avg_att = sum(subj_att) / len(subj_att) if subj_att else None

        upcoming_exams = sorted(e.exam_date for e in exams if e.subject_id == subj.id and e.exam_date >= today)
        nearest_exam = upcoming_exams[0] if upcoming_exams else None
        days_until_exam = (nearest_exam - today).days if nearest_exam else None

        # Use latest mock or quiz signal for adaptive priority scoring
        effective_score = latest_mock if latest_mock is not None else avg_quiz
        ml_pred = planner_ml_service.predict_subject(
            completed_syllabus_pct=subj.completed_syllabus_pct,
            total_syllabus_units=subj.total_syllabus_units,
            previous_exam_marks=subj.previous_exam_marks,
            latest_mock_pct=latest_mock,
            avg_mock_pct=avg_mock,
            mock_trend=mock_trend,
            difficulty=subj.manual_priority,
            confidence_rating=subj.confidence_rating,
            avg_attention_score=avg_att,
            is_weak_flag=subj.is_weak,
            revisions_completed=subj.revisions_completed,
            revision_required_count=subj.revision_required_count,
        )

        weak_score = weakness_scorer.score_weakness(
            avg_quiz_percentage=effective_score,
            avg_attention_score=avg_att,
            manual_weak=subj.is_weak or (ml_pred.proficiency_label == "Weak"),
            days_until_exam=days_until_exam,
            difficulty=subj.manual_priority,
        )
        # Boost weakness priority further for low syllabus completion & unmet revision quota
        syllabus_gap = max(0.0, (100.0 - subj.completed_syllabus_pct) / 100.0)
        rev_gap = (
            max(0.0, (subj.revision_required_count - subj.revisions_completed) / max(1, subj.revision_required_count))
            if subj.revision_required_count > 0
            else 0.0
        )
        combined_priority = round(min(1.0, 0.72 * weak_score + 0.18 * syllabus_gap + 0.10 * rev_gap), 4)

        subj.ml_weakness_score = combined_priority
        subj.predicted_marks = ml_pred.predicted_marks
        subj.proficiency_label = ml_pred.proficiency_label
        subj.cluster_pattern = ml_pred.cluster_pattern

        ranked.append(
            {
                "subject_id": str(subj.id),
                "name": subj.name,
                "code": subj.code,
                "is_weak": subj.is_weak,
                "difficulty": subj.manual_priority,
                "total_syllabus_units": subj.total_syllabus_units,
                "completed_syllabus_pct": round(subj.completed_syllabus_pct, 1),
                "previous_exam_marks": subj.previous_exam_marks,
                "confidence_rating": subj.confidence_rating,
                "revision_required_count": subj.revision_required_count,
                "revisions_completed": subj.revisions_completed,
                "latest_mock_pct": latest_mock,
                "avg_mock_pct": avg_mock,
                "mock_count": len(subj_mock_pcts),
                "avg_quiz_percentage": round(avg_quiz, 2) if avg_quiz is not None else None,
                "avg_attention_score": round(avg_att, 2) if avg_att is not None else None,
                "days_until_exam": days_until_exam,
                "nearest_exam_date": nearest_exam.isoformat() if nearest_exam else None,
                "predicted_marks": ml_pred.predicted_marks,
                "proficiency_label": ml_pred.proficiency_label,
                "cluster_pattern": ml_pred.cluster_pattern,
                "readiness_score": ml_pred.readiness_score,
                "ml_weakness_score": combined_priority,
                "prediction_source": ml_pred.prediction_source,
                "confidence_note": ml_pred.confidence_note,
            }
        )

    db.flush()
    ranked.sort(key=lambda item: item["ml_weakness_score"], reverse=True)
    return ranked


def generate_daily_study_plan(
    db: Session,
    student_id: UUID,
    start_date: date,
    horizon_days: int,
    daily_budget_minutes: int,
    *,
    preferred_start_hour: int = 16,
    sleep_start_hour: int = 22,
    break_minutes: int = 10,
    replace_pending: bool = True,
    include_revision_slots: bool = False,
) -> tuple[list[StudyTask], list[dict]]:
    """Generate non-overlapping daily study & revision timetable respecting exams, breaks, and sleep."""
    if replace_pending:
        stale_tasks = list(
            db.scalars(
                select(StudyTask).where(
                    StudyTask.student_id == student_id,
                    StudyTask.scheduled_date >= start_date,
                    StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.RESCHEDULED]),
                    StudyTask.task_kind.in_(["study", "revision"]),
                )
            ).all()
        )
        for st in stale_tasks:
            if st.topic_id is not None or st.task_kind == "revision" or st.title.startswith("Syllabus Practice:"):
                db.delete(st)
        db.flush()

    ranked_subjects = compute_subject_priorities(db, student_id, start_date)
    subject_info_map = {item["subject_id"]: item for item in ranked_subjects}

    exams = list(
        db.scalars(
            select(ExamSchedule).where(
                ExamSchedule.student_id == student_id, ExamSchedule.exam_date >= start_date
            )
        ).all()
    )
    nearest_exam_by_subject: dict[UUID, ExamSchedule] = {}
    for exam in sorted(exams, key=lambda e: e.exam_date):
        nearest_exam_by_subject.setdefault(exam.subject_id, exam)

    pending_topics = list(
        db.scalars(
            select(Topic).where(Topic.student_id == student_id, Topic.is_completed.is_(False))
        ).all()
    )

    existing_active_topic_ids = set(
        db.scalars(
            select(StudyTask.topic_id).where(
                StudyTask.student_id == student_id,
                StudyTask.topic_id.is_not(None),
                StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.RESCHEDULED]),
            )
        ).all()
    )

    # Build work queue items: (priority, subject_id, topic_id, exam_id, title, description, duration, task_kind)
    work_items: list[tuple[float, UUID, UUID | None, UUID | None, str, str, int, str]] = []

    for t in pending_topics:
        if t.id in existing_active_topic_ids:
            continue
        info = subject_info_map.get(str(t.subject_id), {})
        subj_score = float(info.get("ml_weakness_score", 0.4))
        linked_exam = nearest_exam_by_subject.get(t.subject_id)
        priority = round(subj_score * 100.0 + (15.0 if t.is_weak else 0.0) + t.difficulty * 3.0, 2)
        work_items.append(
            (
                priority,
                t.subject_id,
                t.id,
                linked_exam.id if linked_exam else None,
                f"Study: {t.title}",
                f"Chapter: {t.chapter_name or 'Core'} | Difficulty {t.difficulty}/5 | Predicted {info.get('predicted_marks', 'n/a')}%",
                t.estimated_minutes,
                "study",
            )
        )

    if include_revision_slots:
        for info in ranked_subjects:
            sid = UUID(info["subject_id"])
            linked_exam = nearest_exam_by_subject.get(sid)
            has_pending_topic = any(t.subject_id == sid and t.id not in existing_active_topic_ids for t in pending_topics)

            # Allocate core syllabus blocks if exam/subject needs progress and has no pending topics
            if not has_pending_topic and (linked_exam is not None or info["completed_syllabus_pct"] < 100.0):
                dur = 60 if info["proficiency_label"] == "Weak" else 45
                work_items.append(
                    (
                        round(info["ml_weakness_score"] * 100.0 + 10.0, 2),
                        sid,
                        None,
                        linked_exam.id if linked_exam else None,
                        f"Syllabus Practice: {info['name']}",
                        f"Syllabus {info['completed_syllabus_pct']}% | Predicted {info['predicted_marks']}% ({info['proficiency_label']})",
                        dur,
                        "study",
                    )
                )

            # Guarantee revision sessions for every exam subject or unmet revision deficit
            revs_needed = max(0, int(info["revision_required_count"]) - int(info["revisions_completed"]))
            if linked_exam is not None and revs_needed == 0 and info["days_until_exam"] is not None and info["days_until_exam"] <= 14:
                revs_needed = 1
            for r_idx in range(min(revs_needed, 2)):
                rev_dur = 40 if info["proficiency_label"] == "Weak" else 30
                work_items.append(
                    (
                        round(info["ml_weakness_score"] * 95.0 - r_idx * 4.0, 2),
                        sid,
                        None,
                        linked_exam.id if linked_exam else None,
                        f"Revision #{r_idx + 1}: {info['name']}",
                        f"Spaced revision | Target exam: {info['nearest_exam_date'] or 'Ongoing'}",
                        rev_dur,
                        "revision",
                    )
                )

    work_items.sort(key=lambda x: x[0], reverse=True)

    preferred_start_min = preferred_start_hour * 60
    sleep_limit_min = max(preferred_start_min + 60, sleep_start_hour * 60)

    # Track daily scheduled minutes & intervals so tasks never overlap
    day_load: dict[date, int] = {}
    day_intervals: dict[date, list[tuple[int, int]]] = {}
    for offset in range(horizon_days):
        day = start_date + timedelta(days=offset)
        existing_day_tasks = list(
            db.scalars(
                select(StudyTask).where(
                    StudyTask.student_id == student_id,
                    StudyTask.scheduled_date == day,
                    StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.RESCHEDULED]),
                )
            ).all()
        )
        day_load[day] = sum(t.planned_duration_minutes for t in existing_day_tasks)
        day_intervals[day] = [
            (_hhmm_to_minutes(t.start_time_str, preferred_start_min), _hhmm_to_minutes(t.end_time_str, preferred_start_min + t.planned_duration_minutes))
            for t in existing_day_tasks
        ]

    created_tasks: list[StudyTask] = []
    for priority, sid, tid, eid, title, desc, duration, tkind in work_items:
        linked_exam = nearest_exam_by_subject.get(sid)
        max_date = (
            linked_exam.exam_date - timedelta(days=1)
            if linked_exam and linked_exam.exam_date > start_date
            else start_date + timedelta(days=horizon_days - 1)
        )

        chosen_day: date | None = None
        chosen_slot: tuple[int, int] | None = None

        for offset in range(horizon_days):
            day = start_date + timedelta(days=offset)
            if day > max_date and offset > 0:
                continue
            if day_load[day] + duration > daily_budget_minutes:
                continue
            slot = _allocate_non_overlapping_slot(
                day_intervals[day], preferred_start_min, sleep_limit_min, duration, break_minutes
            )
            if slot is not None:
                chosen_day = day
                chosen_slot = slot
                break

        # Fallback: least-loaded valid day with any non-overlapping slot before sleep
        if chosen_day is None or chosen_slot is None:
            for day in sorted(day_load.keys(), key=lambda d: day_load[d]):
                slot = _allocate_non_overlapping_slot(
                    day_intervals[day], preferred_start_min, sleep_limit_min, duration, break_minutes
                )
                if slot is not None:
                    chosen_day = day
                    chosen_slot = slot
                    break

        if chosen_day is None or chosen_slot is None:
            chosen_day = min(day_load.keys(), key=lambda d: day_load[d])
            last_end = max((iv[1] for iv in day_intervals[chosen_day]), default=preferred_start_min - break_minutes)
            s_min = max(preferred_start_min, last_end + break_minutes)
            chosen_slot = (s_min, s_min + duration)

        task = StudyTask(
            student_id=student_id,
            subject_id=sid,
            topic_id=tid,
            exam_id=eid,
            title=title[:220],
            description=desc,
            scheduled_date=chosen_day,
            start_time_str=_minutes_to_hhmm(chosen_slot[0]),
            end_time_str=_minutes_to_hhmm(chosen_slot[1]),
            task_kind=tkind,
            planned_duration_minutes=duration,
            priority_score=priority,
            status=TaskStatus.PENDING,
            is_todo=True,
        )
        db.add(task)
        day_load[chosen_day] += duration
        day_intervals[chosen_day].append(chosen_slot)
        created_tasks.append(task)

    db.commit()
    for task in created_tasks:
        db.refresh(task)
    return created_tasks, ranked_subjects


def record_mock_test_and_adapt(
    db: Session,
    student_id: UUID,
    *,
    subject_id: UUID,
    title: str,
    score: float,
    max_score: float,
    taken_date: date,
    notes: str = "",
    weak_topic_notes: str = "",
    auto_regenerate: bool = True,
) -> tuple[MockTestResult, dict, int]:
    """Store a mock test, recalculate weak status & predictions, and revise future timetable."""
    pct = round(float(min(100.0, max(0.0, (score / max(max_score, 1e-6)) * 100.0))), 2)
    mock = MockTestResult(
        student_id=student_id,
        subject_id=subject_id,
        title=title.strip(),
        score=score,
        max_score=max_score,
        percentage=pct,
        taken_date=taken_date,
        notes=notes.strip(),
        weak_topic_notes=weak_topic_notes.strip(),
    )
    db.add(mock)
    db.flush()

    subj = db.get(Subject, subject_id)
    if subj is not None:
        if pct < 55.0:
            subj.is_weak = True
        elif pct >= 80.0 and subj.is_weak:
            # Lift weak flag only if recent performance is clearly strong
            subj.is_weak = False
    db.flush()

    ranked = compute_subject_priorities(db, student_id, date.today())
    updated_info = next((r for r in ranked if r["subject_id"] == str(subject_id)), ranked[0])

    regen_count = 0
    if auto_regenerate:
        created, _ = generate_daily_study_plan(
            db=db,
            student_id=student_id,
            start_date=date.today(),
            horizon_days=7,
            daily_budget_minutes=150,
            replace_pending=True,
            include_revision_slots=True,
        )
        regen_count = len(created)
    else:
        db.commit()

    db.refresh(mock)
    return mock, updated_info, regen_count


def reschedule_missed_tasks(db: Session, student_id: UUID, today: date) -> list[StudyTask]:
    """Reschedule overdue incomplete tasks onto upcoming days with non-overlapping time slots."""
    overdue = list(
        db.scalars(
            select(StudyTask)
            .where(
                StudyTask.student_id == student_id,
                StudyTask.scheduled_date < today,
                StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.MISSED]),
            )
            .order_by(StudyTask.priority_score.desc(), StudyTask.scheduled_date.asc())
        ).all()
    )
    if not overdue:
        return []

    day_intervals: dict[date, list[tuple[int, int]]] = {}
    day_minutes: dict[date, int] = {}
    for offset in range(7):
        day = today + timedelta(days=offset)
        existing = list(
            db.scalars(
                select(StudyTask).where(
                    StudyTask.student_id == student_id,
                    StudyTask.scheduled_date == day,
                    StudyTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.RESCHEDULED]),
                )
            ).all()
        )
        day_minutes[day] = sum(t.planned_duration_minutes for t in existing)
        day_intervals[day] = [
            (_hhmm_to_minutes(t.start_time_str), _hhmm_to_minutes(t.end_time_str)) for t in existing
        ]

    for task in overdue:
        target_day = min(day_minutes.keys(), key=lambda d: day_minutes[d])
        slot = _allocate_non_overlapping_slot(
            day_intervals[target_day], 16 * 60, 22 * 60, task.planned_duration_minutes, 10
        )
        if slot is None:
            last_end = max((iv[1] for iv in day_intervals[target_day]), default=16 * 60 - 10)
            slot = (last_end + 10, last_end + 10 + task.planned_duration_minutes)

        task.scheduled_date = target_day
        task.start_time_str = _minutes_to_hhmm(slot[0])
        task.end_time_str = _minutes_to_hhmm(slot[1])
        task.status = TaskStatus.RESCHEDULED
        day_minutes[target_day] += task.planned_duration_minutes
        day_intervals[target_day].append(slot)

    db.commit()
    for task in overdue:
        db.refresh(task)
    return overdue
