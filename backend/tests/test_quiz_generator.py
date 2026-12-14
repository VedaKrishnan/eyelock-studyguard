from datetime import date
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.learning import LearningMaterial, SessionContentSegment
from app.models.quiz import Quiz, QuizQuestion
from app.services.quiz_bank_service import (
    generate_fallback_topic_quiz,
    validate_generated_quiz,
)
from conftest import register_verified_student


def _quiz_items(count: int) -> list[dict]:
    easy_count = count // 3
    difficult_count = count // 3
    medium_count = count - easy_count - difficult_count
    items = []
    for index in range(count):
        if index < easy_count:
            difficulty = "easy"
        elif index < easy_count + medium_count:
            difficulty = "medium"
        else:
            difficulty = "difficult"
        items.append(
            {
                "question_text": f"How does the selected study concept apply in scenario {index + 1}?",
                "topic_label": "Conservation of Energy",
                "options": [
                    f"Apply the energy principle to the first case {index + 1}.",
                    f"Apply the energy principle to the second case {index + 1}.",
                    f"Apply the energy principle to the third case {index + 1}.",
                    f"Apply the energy principle to the fourth case {index + 1}.",
                ],
                "correct_index": index % 4,
                "difficulty": difficulty,
                "explanation": "The answer follows the stated principle and conditions.",
            }
        )
    return items


def _create_study_session(client):
    registration = register_verified_student(
        client,
        {
            "email": "quiz_generator_student@example.com",
            "password": "Password123!",
            "full_name": "Quiz Generator Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics",
        },
    )
    headers = {"Authorization": f"Bearer {registration['access_token']}"}
    subject = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "Physics"},
    ).json()
    topic = client.post(
        "/api/v1/student/topics",
        headers=headers,
        json={
            "subject_id": subject["id"],
            "title": "Conservation of Energy",
            "chapter_name": "Work and Energy",
        },
    ).json()
    session = client.post(
        "/api/v1/sessions/start",
        headers=headers,
        json={
            "subject_id": subject["id"],
            "topic_id": topic["id"],
            "chapter_name": "Work and Energy",
            "scheduled_date": date.today().isoformat(),
            "planned_duration_minutes": 30,
        },
    ).json()
    return headers, subject, topic, session, UUID(registration["user"]["id"])


@pytest.mark.parametrize("question_count", [15, 20])
def test_session_quiz_uses_study_context_and_persists_requested_count(
    client, db_session, question_count
):
    headers, subject, topic, session, student_id = _create_study_session(client)
    session_id = UUID(session["id"])
    db_session.add_all(
        [
            LearningMaterial(
                student_id=student_id,
                subject_id=UUID(subject["id"]),
                topic_id=UUID(topic["id"]),
                title="Energy Notes",
                source_type="study_material",
                content_text=(
                    "Conservation of energy states that the total energy of an isolated "
                    "system remains constant during a process."
                ),
            ),
            SessionContentSegment(
                session_id=session_id,
                student_id=student_id,
                segment_index=0,
                title="Session explanation",
                content_text=(
                    "Work transfers energy when a force acts through a displacement. "
                    "Kinetic energy depends on mass and the square of velocity."
                ),
                start_offset_seconds=0,
                end_offset_seconds=60,
            ),
        ]
    )
    db_session.commit()

    generator = AsyncMock(return_value=(_quiz_items(question_count), "test-model"))
    with patch("app.api.v1.quizzes.generate_topic_quiz", new=generator):
        response = client.post(
            f"/api/v1/sessions/{session_id}/quiz/generate",
            headers=headers,
            json={"question_count": question_count},
        )

    assert response.status_code == 200
    quiz_data = response.json()
    assert quiz_data["total_questions"] == question_count
    assert len(quiz_data["questions"]) == question_count
    assert all(len(question["options"]) == 4 for question in quiz_data["questions"])
    assert {question["difficulty"] for question in quiz_data["questions"]} == {
        "easy",
        "medium",
        "difficult",
    }

    study_context = generator.await_args.kwargs["study_context"]
    assert "Energy Notes" in study_context
    assert "isolated system remains constant" in study_context
    assert "Session explanation" in study_context
    assert "force acts through a displacement" in study_context

    saved_quiz = db_session.scalar(select(Quiz).where(Quiz.id == UUID(quiz_data["id"])))
    assert saved_quiz is not None
    saved_questions = list(
        db_session.scalars(
            select(QuizQuestion)
            .where(QuizQuestion.quiz_id == saved_quiz.id)
            .order_by(QuizQuestion.question_index)
        ).all()
    )
    assert len(saved_questions) == question_count
    assert all(len(question.options_json) == 4 for question in saved_questions)

    reopened = client.post(
        f"/api/v1/sessions/{session_id}/quiz/generate",
        headers=headers,
        json={"question_count": question_count},
    )
    assert reopened.status_code == 200
    assert reopened.json()["id"] == quiz_data["id"]
    assert generator.await_count == 1

    submitted = client.post(
        f"/api/v1/quizzes/{quiz_data['id']}/submit",
        headers=headers,
        json={
            "answers": [
                {"question_id": str(question.id), "selected_index": question.correct_index}
                for question in saved_questions
            ],
            "completion_seconds": 60,
        },
    )
    assert submitted.status_code == 200
    result = submitted.json()
    assert result["score"] == float(question_count)
    assert result["percentage"] == 100.0
    assert result["correct_count"] == question_count
    assert result["incorrect_count"] == 0
    assert result["unanswered_count"] == 0

    reopened_result = client.post(
        f"/api/v1/sessions/{session_id}/quiz/generate",
        headers=headers,
        json={"question_count": question_count},
    )
    assert reopened_result.status_code == 200
    assert reopened_result.json()["submitted_at"] is not None
    assert reopened_result.json()["id"] == quiz_data["id"]


def test_quiz_validation_rejects_incomplete_or_placeholder_questions():
    items = _quiz_items(10)

    with pytest.raises(ValueError, match="Expected 10 questions"):
        validate_generated_quiz(items[:9], 10)

    items[0]["options"][2] = "C"
    with pytest.raises(ValueError, match="placeholder"):
        validate_generated_quiz(items, 10)


def test_partial_model_quiz_is_replaced_with_complete_fallback(client):
    headers, _, _, session, _ = _create_study_session(client)
    partial_generator = AsyncMock(return_value=(_quiz_items(10)[:9], "partial-model"))
    with patch("app.api.v1.quizzes.generate_topic_quiz", new=partial_generator):
        response = client.post(
            f"/api/v1/sessions/{session['id']}/quiz/generate",
            headers=headers,
        )

    assert response.status_code == 200
    quiz = response.json()
    assert quiz["generator_model"] == "fallback_question_bank"
    assert quiz["total_questions"] == 10
    assert len(quiz["questions"]) == 10
    assert all(
        len(question["options"]) == 4
        and all(option.strip() for option in question["options"])
        for question in quiz["questions"]
    )


def test_fallback_quiz_includes_captured_session_content():
    context = (
        "[Session content: Energy lesson]\n"
        "Work transfers energy when a force acts through a displacement. "
        "Kinetic energy depends on mass and the square of velocity."
    )
    questions, model = generate_fallback_topic_quiz(
        subject_name="Physics",
        chapter_name="Work and Energy",
        topic_title="Conservation of Energy",
        num_questions=10,
        study_context=context,
    )

    validated = validate_generated_quiz(questions, 10)
    assert model == "fallback_question_bank"
    assert len(validated) == 10
    assert any(
        "Work transfers energy when a force acts through a displacement" in option
        for question in validated
        for option in question["options"]
    )
