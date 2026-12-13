import pytest

from app.services.quiz_bank_service import generate_fallback_topic_quiz


@pytest.mark.asyncio
async def test_exam_fills_partial_generated_questions(client, monkeypatch):
    registration = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": "partial_exam@example.com",
            "password": "Password123!",
            "full_name": "Partial Exam",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics",
        },
    )
    assert registration.status_code == 201
    headers = {"Authorization": f"Bearer {registration.json()['access_token']}"}
    subject = client.post(
        "/api/v1/student/subjects",
        headers=headers,
        json={"name": "Physics"},
    ).json()

    async def partial_generator(**kwargs):
        return (
            [
                {
                    "question_text": "What is a valid test question?",
                    "topic_label": "Test topic",
                    "options": ["A", "B", "C", "D"],
                    "correct_index": 0,
                    "explanation": "A is correct.",
                }
            ],
            "test-model",
        )

    monkeypatch.setattr("app.api.v1.planner.generate_topic_quiz", partial_generator)
    started = client.post(
        "/api/v1/planner/exam-attempts/start",
        headers=headers,
        json={
            "subject_id": subject["id"],
            "title": "Partial generation test",
            "chapter_name": "Electrostatics",
            "num_questions": 4,
        },
    )
    assert started.status_code == 201
    attempt = started.json()
    assert len(attempt["questions"]) == 4

    submitted = client.post(
        f"/api/v1/planner/exam-attempts/{attempt['id']}/submit",
        headers=headers,
        json={"answers": []},
    )
    assert submitted.status_code == 200
    assert submitted.json()["total_questions"] == 4
    assert submitted.json()["unanswered_questions"] == 4


@pytest.mark.parametrize("subject", ["General Studies", "Mathematics"])
def test_fallback_quiz_supports_maximum_question_count(subject):
    questions, _ = generate_fallback_topic_quiz(
        subject_name=subject,
        chapter_name="Study Skills",
        num_questions=20,
    )

    assert len(questions) == 20
