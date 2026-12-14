import json
from typing import Any

import httpx

from app.core.config import get_settings


class OllamaUnavailableError(Exception):
    """Raised when Ollama cannot be reached or returns an invalid response."""


async def _resolve_ollama_model_tag(
    client: httpx.AsyncClient,
    base_url: str,
    configured_model: str,
) -> str | None:
    """Resolve bare model names (e.g. 'llama3.2') to an installed Ollama tag (e.g. 'llama3.2:3b')."""
    try:
        tags_resp = await client.get(f"{base_url}/api/tags")
        if tags_resp.status_code >= 400:
            return None
        models = (tags_resp.json() or {}).get("models") or []
        names = [str(m.get("name", "")) for m in models if m.get("name")]
        if configured_model in names:
            return configured_model
        prefix = f"{configured_model.split(':', 1)[0]}:"
        for name in names:
            if name.startswith(prefix):
                return name
    except Exception:
        return None
    return None


async def call_ollama_chat(
    messages: list[dict[str, str]],
    expect_json: bool = False,
    num_predict: int | None = None,
) -> tuple[str, str]:
    """Send a chat request to Ollama with Llama and return (content, model_name)."""
    settings = get_settings()
    base_url = settings.OLLAMA_BASE_URL.rstrip("/")
    url = f"{base_url}/api/chat"
    payload: dict[str, Any] = {
        "model": settings.OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "keep_alive": "15m",
        "options": {
            "num_predict": num_predict if num_predict is not None else (900 if expect_json else 450)
        },
    }
    if expect_json:
        payload["format"] = "json"

    timeout = httpx.Timeout(
        timeout=float(settings.OLLAMA_TIMEOUT_SECONDS),
        connect=10.0,
    )
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(url, json=payload)
            if response.status_code == 404:
                resolved = await _resolve_ollama_model_tag(
                    client, base_url, settings.OLLAMA_MODEL
                )
                if resolved and resolved != settings.OLLAMA_MODEL:
                    payload["model"] = resolved
                    response = await client.post(url, json=payload)
    except httpx.TimeoutException as exc:
        raise OllamaUnavailableError(
            f"Ollama timed out after {settings.OLLAMA_TIMEOUT_SECONDS}s using model "
            f"'{payload['model']}'. Try a shorter prompt or retry once the model finishes loading."
        ) from exc
    except httpx.RequestError as exc:
        raise OllamaUnavailableError(
            f"Could not connect to Ollama at {settings.OLLAMA_BASE_URL}. "
            f"Ensure Ollama is running and model '{settings.OLLAMA_MODEL}' is pulled."
        ) from exc

    if response.status_code >= 400:
        raise OllamaUnavailableError(
            f"Ollama returned HTTP {response.status_code}: {response.text[:300]}"
        )

    data = response.json()
    content = (data.get("message") or {}).get("content", "").strip()
    if not content:
        raise OllamaUnavailableError("Ollama returned an empty response")
    return content, str(data.get("model") or payload["model"])


async def generate_tutor_reply(
    student_message: str,
    mode: str,
    education_level: str,
    curriculum: str,
    course: str,
    subject_name: str | None,
    recent_history: list[dict[str, str]],
    rag_chunks: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """Generate a tailored AI tutor response using Ollama + Llama, optionally grounded in RAG chunks."""
    mode_instructions = {
        "tutor": "Teach step-by-step clearly and ask a quick check-for-understanding question.",
        "explain": "Provide a clear, structured concept explanation from fundamentals to intuition.",
        "examples": "Provide 2-3 worked, step-by-step examples illustrating the concept.",
        "revision": "Provide concise high-yield revision bullet points, formulas, and common pitfalls.",
    }

    context_parts = [
        f"Education level: {education_level or 'Not specified'}",
        f"Curriculum: {curriculum or 'Not specified'}",
        f"Course: {course or 'Not specified'}",
    ]
    if subject_name:
        context_parts.append(f"Subject: {subject_name}")

    rag_section = ""
    if rag_chunks:
        snippets = "\n\n".join(f"[{chunk['title']}]\n{chunk['text']}" for chunk in rag_chunks)
        rag_section = (
            "\n\nStudent study materials retrieved for RAG grounding (cite these titles when relevant; "
            "do not claim sources you were not given):\n" + snippets
        )

    system_prompt = (
        "You are EyeLock StudyGuard AI Tutor, an encouraging, rigorous academic tutor. "
        + " ".join(context_parts)
        + f" Tutoring mode: {mode}. "
        + mode_instructions.get(mode, mode_instructions["tutor"])
        + rag_section
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    messages.extend(recent_history[-8:])
    messages.append({"role": "user", "content": student_message})
    return await call_ollama_chat(messages, expect_json=False)


async def generate_topic_quiz(
    subject_name: str,
    chapter_name: str,
    topic_title: str | None,
    education_level: str,
    curriculum: str,
    num_questions: int = 10,
    study_context: str = "",
) -> tuple[list[dict[str, Any]], str]:
    """Generate a topic-based multiple-choice quiz via Ollama Llama and validate schema."""
    focus_topic = topic_title or chapter_name
    easy_count = num_questions // 3
    difficult_count = num_questions // 3
    medium_count = num_questions - easy_count - difficult_count
    source_context = (
        "\n\nStudent study materials and captured session content:\n"
        f"{study_context.strip()}\n"
        if study_context.strip()
        else "\n\nNo uploaded study material or captured session content was available."
    )
    prompt = (
        f"Generate exactly {num_questions} multiple-choice questions for a student studying:\n"
        f"- Subject: {subject_name}\n"
        f"- Chapter: {chapter_name}\n"
        f"- Topic focus: {focus_topic}\n"
        f"- Education level: {education_level or 'High School / Undergraduate'}\n"
        f"- Curriculum: {curriculum or 'General'}\n"
        f"{source_context}\n"
        "Ground questions in the selected subject, topic, and any supplied source content. "
        "When source content is supplied, use its facts rather than inventing details. "
        "Include a balanced mix of easy, medium, and difficult questions with at least "
        f"{easy_count} easy, {medium_count} medium, and {difficult_count} difficult questions.\n"
        "Every question must have exactly four distinct, meaningful answer choices, one "
        "correct_index from 0 to 3, and no blank or label-only options. Use difficulty values "
        '"easy", "medium", or "difficult".\n\n'
        "Return strict JSON matching this schema:\n"
        "{\n"
        '  "questions": [\n'
        "    {\n"
        '      "question_text": "string",\n'
        '      "topic_label": "specific sub-topic name",\n'
        '      "options": ["distinct substantive choice one", "distinct substantive choice two", '
        '"distinct substantive choice three", "distinct substantive choice four"],\n'
        '      "correct_index": 0,\n'
        '      "difficulty": "easy",\n'
        '      "explanation": "brief explanation of why the answer is correct"\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    raw_json, model_name = await call_ollama_chat(
        [
            {
                "role": "system",
                "content": "You are an academic assessment generator. Output valid JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        expect_json=True,
        num_predict=max(1800, num_questions * 180),
    )

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise OllamaUnavailableError("Ollama did not return valid JSON for the quiz") from exc

    questions = parsed.get("questions") if isinstance(parsed, dict) else None
    if not isinstance(questions, list) or len(questions) == 0:
        raise OllamaUnavailableError("Ollama returned an empty or malformed quiz payload")

    validated: list[dict[str, Any]] = []
    for item in questions[:num_questions]:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question_text", "")).strip()
        options = item.get("options")
        correct_index = item.get("correct_index")
        if (
            not q_text
            or not isinstance(options, list)
            or len(options) != 4
            or any(not isinstance(option, str) for option in options)
            or type(correct_index) is not int
            or correct_index not in (0, 1, 2, 3)
        ):
            continue
        difficulty = str(item.get("difficulty") or "medium").strip().lower()
        if difficulty == "hard":
            difficulty = "difficult"
        validated.append(
            {
                "question_text": q_text,
                "topic_label": str(item.get("topic_label") or focus_topic).strip()[:160],
                "options": [str(opt).strip() for opt in options],
                "correct_index": correct_index,
                "explanation": str(item.get("explanation", "")).strip(),
                "difficulty": difficulty,
            }
        )

    if not validated:
        raise OllamaUnavailableError("Ollama quiz output failed question validation")

    return validated, model_name
