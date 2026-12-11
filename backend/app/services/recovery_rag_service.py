from datetime import timezone
import re
from uuid import UUID

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.learning import LearningMaterial, MissedContentRecovery, SessionContentSegment
from app.models.session import AttentionSample, DistractionEvent, StudySession
from app.schemas.recovery import SessionSegmentCreateItem
from app.services.ollama_service import OllamaUnavailableError, call_ollama_chat


def _utc(dt):
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def capture_session_segments(
    db: Session,
    student_id: UUID,
    session: StudySession,
    items: list[SessionSegmentCreateItem],
) -> list[SessionContentSegment]:
    """Persist permitted session notes/transcript segments and score them against real attention samples."""
    started_at = _utc(session.started_at)
    samples = list(
        db.scalars(select(AttentionSample).where(AttentionSample.session_id == session.id)).all()
    )
    events = list(
        db.scalars(select(DistractionEvent).where(DistractionEvent.session_id == session.id)).all()
    )

    sample_offsets = [
        (max(0, int((_utc(s.recorded_at) - started_at).total_seconds())), s.attention_score)
        for s in samples
    ]
    event_offsets = [
        max(0, int((_utc(e.occurred_at) - started_at).total_seconds()))
        for e in events
    ]

    existing_count = len(
        list(
            db.scalars(
                select(SessionContentSegment.id).where(SessionContentSegment.session_id == session.id)
            ).all()
        )
    )

    created: list[SessionContentSegment] = []
    for idx, item in enumerate(items):
        start_s = item.start_offset_seconds
        end_s = max(start_s + 1, item.end_offset_seconds)
        window_scores = [sc for off, sc in sample_offsets if start_s <= off <= end_s]
        has_distraction = any(start_s <= off <= end_s for off in event_offsets)
        avg_att = round(sum(window_scores) / len(window_scores), 2) if window_scores else None
        is_missed = has_distraction or (avg_att is not None and avg_att < 45.0)

        seg = SessionContentSegment(
            session_id=session.id,
            student_id=student_id,
            segment_index=existing_count + idx,
            title=item.title.strip(),
            content_text=item.content_text.strip(),
            start_offset_seconds=start_s,
            end_offset_seconds=end_s,
            average_attention_at_segment=avg_att,
            is_missed=is_missed,
        )
        db.add(seg)
        created.append(seg)

    db.commit()
    for seg in created:
        db.refresh(seg)
    return created


def _extractive_summary_from_segments(segments: list[SessionContentSegment]) -> str:
    lines: list[str] = [
        "Note: Local Ollama LLM is currently offline, so this recovery summary contains key sentences extracted directly from your captured session material:",
        "",
    ]
    for seg in segments:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", seg.content_text) if s.strip()]
        excerpt = " ".join(sentences[:3]) if sentences else seg.content_text[:300]
        att_txt = (
            f"{round(seg.average_attention_at_segment)}%"
            if seg.average_attention_at_segment is not None
            else "unscored"
        )
        lines.append(
            f"- {seg.title} ({seg.start_offset_seconds}s-{seg.end_offset_seconds}s, attention: {att_txt}): {excerpt}"
        )
    return "\n".join(lines)


async def generate_missed_content_recovery(
    db: Session,
    student_id: UUID,
    session: StudySession,
) -> MissedContentRecovery:
    """Identify missed/unattended segments and summarize them only if real source content exists."""
    segments = list(
        db.scalars(
            select(SessionContentSegment)
            .where(
                SessionContentSegment.session_id == session.id,
                SessionContentSegment.student_id == student_id,
            )
            .order_by(SessionContentSegment.segment_index.asc())
        ).all()
    )
    linked_materials = list(
        db.scalars(
            select(LearningMaterial).where(
                LearningMaterial.session_id == session.id,
                LearningMaterial.student_id == student_id,
            )
        ).all()
    )

    existing = db.scalar(
        select(MissedContentRecovery).where(MissedContentRecovery.session_id == session.id)
    )

    if not segments and not linked_materials:
        summary = (
            "No learning content, notes, or transcript was captured or uploaded for this study session. "
            "Add session segments or attach study notes first; EyeLock StudyGuard will never invent missed content."
        )
        missed_topics: list[dict] = []
        source_available = False
        missed_count = 0
        model_name = None
    else:
        source_available = True
        missed = [s for s in segments if s.is_missed]
        missed_count = len(missed)

        if missed:
            missed_topics = [
                {
                    "segment_id": str(s.id),
                    "title": s.title,
                    "start_offset_seconds": s.start_offset_seconds,
                    "end_offset_seconds": s.end_offset_seconds,
                    "average_attention_at_segment": s.average_attention_at_segment,
                }
                for s in missed
            ]
            context_block = "\n\n".join(
                f"[{s.title} | {s.start_offset_seconds}s-{s.end_offset_seconds}s | att={s.average_attention_at_segment}]\n{s.content_text[:2500]}"
                for s in missed[:8]
            )
            prompt = (
                f"A student lost focus during '{session.chapter_name}'. Summarize ONLY the unattended sections below "
                "into clear catch-up bullet points, key formulas/definitions, and 2 quick self-check questions. "
                "Do not invent facts outside the provided sections.\n\n"
                f"{context_block}"
            )
            try:
                summary, model_name = await call_ollama_chat(
                    [
                        {
                            "role": "system",
                            "content": "You help students recover missed study material accurately from provided excerpts only.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    expect_json=False,
                )
            except OllamaUnavailableError:
                summary = _extractive_summary_from_segments(missed)
                model_name = "extractive-fallback"
        elif segments:
            missed_topics = []
            summary = (
                f"All {len(segments)} captured section(s) for '{session.chapter_name}' occurred without recorded "
                "distraction windows or below-threshold attention (<45%)."
            )
            model_name = "attention-verified"
        else:
            # Session has linked learning_materials without timestamped segments
            missed_topics = [
                {"material_id": str(m.id), "title": m.title, "source_type": m.source_type}
                for m in linked_materials
            ]
            combined = "\n\n".join(f"[{m.title}]\n{m.content_text[:2500]}" for m in linked_materials[:4])
            try:
                summary, model_name = await call_ollama_chat(
                    [
                        {
                            "role": "system",
                            "content": "Summarize provided study materials accurately into concise catch-up revision points.",
                        },
                        {
                            "role": "user",
                            "content": f"Session distraction count was {session.distraction_count}. Provide a concise catch-up review of these attached study materials:\n\n{combined}",
                        },
                    ],
                    expect_json=False,
                )
            except OllamaUnavailableError:
                summary = (
                    "Note: Local Ollama LLM is offline. Attached session material excerpts:\n\n"
                    + "\n\n".join(f"- {m.title}: {m.content_text[:400]}" for m in linked_materials[:4])
                )
                model_name = "extractive-fallback"

    if existing is None:
        existing = MissedContentRecovery(
            session_id=session.id,
            student_id=student_id,
            source_available=source_available,
            missed_segments_count=missed_count,
            recovery_summary=summary,
            missed_topics_json=missed_topics,
            generator_model=model_name,
        )
        db.add(existing)
    else:
        existing.source_available = source_available
        existing.missed_segments_count = missed_count
        existing.recovery_summary = summary
        existing.missed_topics_json = missed_topics
        existing.generator_model = model_name

    db.commit()
    db.refresh(existing)
    return existing


def retrieve_rag_context(
    db: Session,
    student_id: UUID,
    query: str,
    subject_id: UUID | None = None,
    top_k: int = 3,
) -> list[dict[str, str]]:
    """Retrieve top relevant learning material / session content chunks via scikit-learn TF-IDF."""
    mat_stmt = select(LearningMaterial).where(LearningMaterial.student_id == student_id)
    if subject_id is not None:
        mat_stmt = mat_stmt.where(
            (LearningMaterial.subject_id == subject_id) | (LearningMaterial.subject_id.is_(None))
        )
    materials = list(db.scalars(mat_stmt).all())
    segments = list(
        db.scalars(
            select(SessionContentSegment).where(SessionContentSegment.student_id == student_id)
        ).all()
    )

    chunks: list[dict[str, str]] = []
    for mat in materials:
        text = mat.content_text.strip()
        for idx in range(0, len(text), 900):
            snippet = text[idx : idx + 900].strip()
            if snippet:
                chunks.append({"title": mat.title, "text": snippet})
    for seg in segments:
        if seg.content_text.strip():
            chunks.append({"title": f"Session Section: {seg.title}", "text": seg.content_text.strip()[:900]})

    if not chunks:
        return []

    corpus = [c["text"] for c in chunks]
    try:
        vectorizer = TfidfVectorizer(stop_words="english", max_features=4000)
        tfidf = vectorizer.fit_transform(corpus + [query])
        sims = cosine_similarity(tfidf[-1:], tfidf[:-1]).flatten()
        ranked_indices = sorted(range(len(chunks)), key=lambda i: float(sims[i]), reverse=True)
        selected = [chunks[i] for i in ranked_indices[:top_k] if sims[i] > 0.03]
        return selected or chunks[:min(1, len(chunks))]
    except ValueError:
        # Fallback keyword overlap if vocabulary is empty
        q_words = set(re.findall(r"\w+", query.lower()))
        scored = sorted(
            chunks,
            key=lambda c: len(q_words & set(re.findall(r"\w+", c["text"].lower()))),
            reverse=True,
        )
        return scored[:top_k]
