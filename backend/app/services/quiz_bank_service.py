import re
from typing import Any


def _difficulty_counts(num_questions: int) -> dict[str, int]:
    easy = num_questions // 3
    difficult = num_questions // 3
    return {
        "easy": easy,
        "medium": num_questions - easy - difficult,
        "difficult": difficult,
    }


def _is_placeholder_option(option: str) -> bool:
    normalized = re.sub(r"[\s:.-]+", "", option).casefold()
    return (
        not normalized
        or re.fullmatch(r"(?:option|answer)?[a-d]", normalized) is not None
        or normalized in {"none", "null", "n/a", "na", "tbd", "placeholder"}
    )


def validate_generated_quiz(
    items: list[dict[str, Any]],
    num_questions: int,
) -> list[dict[str, Any]]:
    """Reject incomplete or malformed MCQ sets before they are persisted or shown."""
    if len(items) != num_questions:
        raise ValueError(f"Expected {num_questions} questions; received {len(items)}.")

    validated: list[dict[str, Any]] = []
    seen_questions: set[str] = set()
    difficulty_counts = {level: 0 for level in ("easy", "medium", "difficult")}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("A generated question was malformed.")

        question_text = item.get("question_text")
        options = item.get("options")
        correct_index = item.get("correct_index")
        difficulty = str(item.get("difficulty", "")).strip().lower()
        if difficulty == "hard":
            difficulty = "difficult"
        if (
            not isinstance(question_text, str)
            or not question_text.strip()
            or question_text.strip().casefold() in seen_questions
            or not isinstance(options, list)
            or len(options) != 4
            or any(not isinstance(option, str) for option in options)
            or type(correct_index) is not int
            or correct_index not in range(4)
            or difficulty not in difficulty_counts
        ):
            raise ValueError("A generated question failed validation.")

        normalized_options = [option.strip() for option in options]
        folded_options = [re.sub(r"\s+", " ", option).casefold() for option in normalized_options]
        if (
            any(_is_placeholder_option(option) for option in normalized_options)
            or len(set(folded_options)) != 4
        ):
            raise ValueError("A generated question has empty, placeholder, or duplicate options.")

        seen_questions.add(question_text.strip().casefold())
        difficulty_counts[difficulty] += 1
        validated.append(
            {
                **item,
                "question_text": question_text.strip(),
                "topic_label": str(item.get("topic_label") or "General Study").strip()[:160],
                "options": normalized_options,
                "correct_index": correct_index,
                "explanation": str(item.get("explanation") or "").strip(),
                "difficulty": difficulty,
            }
        )

    required_counts = _difficulty_counts(num_questions)
    if any(difficulty_counts[level] < required_counts[level] for level in required_counts):
        raise ValueError("The generated questions do not include the required difficulty mix.")
    return validated


def generate_fallback_topic_quiz(
    subject_name: str,
    chapter_name: str,
    topic_title: str | None = None,
    num_questions: int = 10,
    study_context: str = "",
) -> tuple[list[dict[str, Any]], str]:
    """Deterministic domain-aware fallback MCQ bank used when Ollama AI is unavailable."""
    subject = (subject_name or "General Study").strip()
    chapter = (chapter_name or subject).strip()
    topic = (topic_title or chapter).strip()
    combined = f"{subject} {chapter} {topic}".lower()

    domain_bank: list[dict[str, Any]] = []

    if any(k in combined for k in ("math", "calc", "algebra", "trigon", "geometry", "stat")):
        domain_bank = [
            {
                "question_text": f"When solving multi-step problems in {topic}, what is the most reliable way to prevent sign and algebra errors?",
                "topic_label": topic,
                "options": [
                    "Skip intermediate steps and estimate mentally",
                    "Verify domain constraints and substitute solutions back into the original equation",
                    "Memorize final numeric answers from sample sets",
                    "Round every intermediate coefficient to the nearest integer",
                ],
                "correct_index": 1,
                "explanation": "Checking domain restrictions and back-substituting confirms algebraic validity and catches extraneous roots.",
            },
            {
                "question_text": f"In {chapter}, how should two unfamiliar solution methods best be compared during revision?",
                "topic_label": f"{chapter} — Method Selection",
                "options": [
                    "Compare their assumptions, boundary conditions, and step efficiency on a test case",
                    "Always pick the equation with fewer variables regardless of validity",
                    "Ignore edge cases such as division by zero",
                    "Assume linearity holds for all non-linear functions",
                ],
                "correct_index": 0,
                "explanation": "Valid mathematical methods depend on preconditions and boundary cases.",
            },
            {
                "question_text": f"If a graph-based question in {subject} shows a sudden change in slope, what does that typically indicate?",
                "topic_label": f"{topic} — Rate of Change",
                "options": [
                    "A constant function over the entire interval",
                    "A regime change, corner point, or critical threshold in the modeled quantity",
                    "Measurement units are automatically invalid",
                    "The function must be periodic everywhere",
                ],
                "correct_index": 1,
                "explanation": "Slope represents rate of change; an abrupt change marks a transition or non-differentiable corner.",
            },
            {
                "question_text": f"Before applying a standard theorem in {topic}, what must you check first?",
                "topic_label": f"{topic} — Prerequisites",
                "options": [
                    "Whether the hypotheses (e.g., continuity, domain, or independence) actually hold",
                    "Whether the answer is an even number",
                    "Only the final units of the problem",
                    "Whether a calculator is allowed in the exam",
                ],
                "correct_index": 0,
                "explanation": "Applying a theorem outside its required hypotheses is a common exam pitfall.",
            },
            {
                "question_text": f"When reviewing missed practice problems in {chapter}, which follow-up builds lasting mastery?",
                "topic_label": f"{chapter} — Error Analysis",
                "options": [
                    "Copy the answer key once without re-solving",
                    "Pinpoint the exact misapplied rule and re-solve a fresh variant without notes",
                    "Switch immediately to an unrelated subject",
                    "Only re-read highlighted textbook margins",
                ],
                "correct_index": 1,
                "explanation": "Active retrieval on a fresh problem ensures you corrected the underlying misconception.",
            },
        ]
    elif any(k in combined for k in ("algorithm", "program", "python", "java", "cs", "computer", "code", "data structure", "memo", "dp")):
        domain_bank = [
            {
                "question_text": f"In {subject} ({chapter}), why is analyzing both time and space complexity critical before coding?",
                "topic_label": topic,
                "options": [
                    "To ensure the algorithm scales within input constraints without exceeding memory or time limits",
                    "To eliminate the need for edge-case unit tests",
                    "Because syntax errors disappear when complexity is O(1)",
                    "To avoid writing helper functions",
                ],
                "correct_index": 0,
                "explanation": "Asymptotic complexity predicts scalability for large inputs and guides data structure selection.",
            },
            {
                "question_text": f"Which debugging check catches most subtle failures in {topic} implementations?",
                "topic_label": f"{topic} — Edge Cases",
                "options": [
                    "Testing only sorted non-empty inputs",
                    "Verifying empty inputs, single-element inputs, duplicates, and boundary indices",
                    "Disabling error handling and assertions",
                    "Ignoring off-by-one loop bounds",
                ],
                "correct_index": 1,
                "explanation": "Boundary and degenerate inputs account for the majority of logic and off-by-one bugs.",
            },
            {
                "question_text": f"When studying {chapter}, what distinguishes an optimal approach from a brute-force solution?",
                "topic_label": f"{chapter} — Optimization",
                "options": [
                    "Using longer variable names",
                    "Eliminating redundant recomputation by leveraging structure, invariants, or caching",
                    "Avoiding recursion in every language",
                    "Removing type annotations",
                ],
                "correct_index": 1,
                "explanation": "Optimization stems from exploiting invariants, sorted order, hashing, or overlapping subproblems.",
            },
            {
                "question_text": f"How does trading extra memory often benefit algorithms studied in {topic}?",
                "topic_label": f"{topic} — Space-Time Tradeoff",
                "options": [
                    "It slows down lookups linearly",
                    "Lookup tables, caches, or hash maps reduce repeated search work",
                    "It guarantees constant disk usage",
                    "It removes the need for base cases",
                ],
                "correct_index": 1,
                "explanation": "Caching or auxiliary indexing frequently reduces quadratic work to linear time.",
            },
            {
                "question_text": f"What makes code in {subject} maintainable under exam or project review?",
                "topic_label": f"{subject} — Clarity",
                "options": [
                    "Duplicating core loops across modules",
                    "Clear base cases, cohesive helper functions, and documented invariants",
                    "Deeply nested single-letter flags",
                    "Catching and silently ignoring all exceptions",
                ],
                "correct_index": 1,
                "explanation": "Cohesive helpers and clear invariants simplify correctness proofs and testing.",
            },
        ]
    elif any(k in combined for k in ("phys", "chem", "bio", "science", "thermo", "optic", "mech", "organ", "cell", "genet")):
        domain_bank = [
            {
                "question_text": f"When solving quantitative problems in {topic}, what immediate sanity check catches unit conversion mistakes?",
                "topic_label": topic,
                "options": [
                    "Dimensional analysis across every term in the equation",
                    "Dropping units until the final line",
                    "Assuming Celsius and Kelvin are interchangeable in ratios",
                    "Using larger significant-figure counts only",
                ],
                "correct_index": 0,
                "explanation": "Dimensional consistency ensures terms share compatible physical dimensions before arithmetic.",
            },
            {
                "question_text": f"In {chapter}, how do experimental controls strengthen a scientific conclusion?",
                "topic_label": f"{chapter} — Experimental Design",
                "options": [
                    "They let multiple independent variables change at once",
                    "They isolate the effect of the tested variable against a baseline condition",
                    "They eliminate the need for repeat measurements",
                    "They guarantee zero measurement uncertainty",
                ],
                "correct_index": 1,
                "explanation": "Control groups hold confounding factors steady so observed differences map to the tested variable.",
            },
            {
                "question_text": f"Which strategy helps you retain core laws and mechanisms from {topic}?",
                "topic_label": f"{topic} — Conceptual Links",
                "options": [
                    "Connecting cause-and-effect mechanisms rather than rote-memorizing isolated numbers",
                    "Skipping diagrams and free-body or reaction sketches",
                    "Studying only definitions without numerical practice",
                    "Ignoring limiting behavior at zero or infinity",
                ],
                "correct_index": 0,
                "explanation": "Mechanistic understanding makes formulas derivable and transferable to unfamiliar contexts.",
            },
            {
                "question_text": f"What does examining limiting cases (very small or very large values) reveal about a formula in {subject}?",
                "topic_label": f"{subject} — Limiting Behavior",
                "options": [
                    "Nothing useful for conceptual accuracy",
                    "Whether the derived relationship behaves physically as expected",
                    "Exact laboratory instrument calibration",
                    "Only the molecular weight of a solvent",
                ],
                "correct_index": 1,
                "explanation": "Checking limiting behavior quickly exposes sign flips or inverted proportionality.",
            },
            {
                "question_text": f"During revision of {chapter}, what is the primary benefit of sketching diagrams before substituting numbers?",
                "topic_label": f"{chapter} — Visual Modeling",
                "options": [
                    "It helps identify reference frames, directions, conservation laws, or reaction pathways",
                    "It doubles the number of unknowns",
                    "It replaces conservation equations",
                    "It eliminates sig-fig rules",
                ],
                "correct_index": 0,
                "explanation": "Visual sketches clarify directions, signs, and system boundaries before algebraic manipulation.",
            },
        ]

    # Always append or fill up to num_questions with structured active-recall study questions tailored to subject/topic
    generic_tail = [
        {
            "question_text": f"What is the most effective immediate step after finishing a study block on {topic} ({subject})?",
            "topic_label": topic,
            "options": [
                "Passively re-reading the same chapter three times immediately",
                "Closing notes and recalling core concepts, formulas, and examples from memory",
                "Waiting until the night before the exam to revisit the topic",
                "Skipping practice questions because the chapter felt familiar",
            ],
            "correct_index": 1,
            "explanation": "Active recall identifies true knowledge gaps early and strengthens long-term memory.",
        },
        {
            "question_text": f"If you missed two practice questions in {chapter}, how should your Exam Planner prioritize your next session?",
            "topic_label": f"{chapter} — Targeted Revision",
            "options": [
                "Focus extra revision time on those weak sub-topics using worked examples",
                f"Skip {chapter} completely and review your easiest subject instead",
                "Only memorize the question wording",
                "Avoid testing yourself again on {chapter}",
            ],
            "correct_index": 0,
            "explanation": "Focused spaced repetition on weak topics lifts exam readiness far faster than reviewing mastered material.",
        },
        {
            "question_text": f"Why is separating core concepts from edge cases helpful when mastering {subject}: {chapter}?",
            "topic_label": f"{topic} — Core Principles",
            "options": [
                "It allows you to apply foundational rules reliably before handling exceptions",
                "It reduces the number of topics on the syllabus",
                "It prevents distraction events during focus mode",
                "It removes the need to understand explanations",
            ],
            "correct_index": 0,
            "explanation": "A solid mental model of core principles makes exceptions easy to categorize.",
        },
        {
            "question_text": f"Which revision artifact helps most when reviewing {topic} a week later?",
            "topic_label": f"{topic} — Spaced Retrieval",
            "options": [
                "Self-testing summary prompts with key definitions, traps, and worked examples",
                "Copy-pasting an entire textbook page verbatim",
                "Reading headings without solving problems",
                "Discarding error logs after each quiz",
            ],
            "correct_index": 0,
            "explanation": "Compact retrieval prompts enable fast, high-yield spaced revision.",
        },
        {
            "question_text": f"During a monitored session on {chapter}, what signals genuine topic mastery?",
            "topic_label": f"{chapter} — Mastery Check",
            "options": [
                "Explaining the concept clearly in your own words and solving unseen problems accurately",
                "Merely highlighting every line in the chapter",
                "Recognizing terms when shown an answer key",
                "Finishing reading as fast as possible without self-checks",
            ],
            "correct_index": 0,
            "explanation": "Fluency of reading can create an illusion of competence; independent explanation and transfer verify mastery.",
        },
    ]

    additional_prompts = [
        (
            f"When first approaching an unfamiliar problem in {topic}, what should you identify?",
            f"{topic} — Problem Setup",
            "Identifying the goal, known information, and relevant principle makes the solution path clearer.",
        ),
        (
            f"When a formula for {chapter} is uncertain, what is the best next step?",
            f"{chapter} — Formula Recall",
            "Re-deriving a relationship from its definitions is more reliable than guessing or memorizing an unsupported result.",
        ),
        (
            f"How can you check whether a numerical answer in {topic} is plausible?",
            f"{topic} — Answer Checking",
            "Checking units and approximate magnitude can reveal calculation or setup errors.",
        ),
        (
            f"After getting a practice question on {chapter} wrong, what review is most useful?",
            f"{chapter} — Error Analysis",
            "Finding the first mistaken step addresses the underlying misconception rather than just the final answer.",
        ),
        (
            f"How should you review a concept from {topic} that you learned several days ago?",
            f"{topic} — Spaced Practice",
            "Attempting recall after a gap strengthens retention better than repeatedly rereading immediately.",
        ),
        (
            f"What is a useful way to test whether you understand a concept in {chapter}?",
            f"{chapter} — Explain and Apply",
            "Explaining an idea in your own words and applying it to a new example checks understanding and transfer.",
        ),
        (
            f"When two ideas in {topic} seem similar, how can you tell them apart?",
            f"{topic} — Compare Concepts",
            "Comparing their definitions, assumptions, and examples makes important distinctions explicit.",
        ),
        (
            f"If you are stuck on a difficult {chapter} problem, what is a productive next step?",
            f"{chapter} — Simplify a Problem",
            "Trying a simpler case can expose the relevant pattern without abandoning the underlying problem.",
        ),
        (
            f"What should a useful error log for {topic} record?",
            f"{topic} — Learning from Errors",
            "Recording the mistake, its cause, and a correction helps prevent the same error on later problems.",
        ),
        (
            f"If you guessed correctly on a question about {chapter}, what should you do?",
            f"{chapter} — Verify Understanding",
            "Re-solving and explaining the answer confirms understanding rather than relying on a lucky guess.",
        ),
        (
            f"How can you turn a section heading about {topic} into an effective self-test?",
            f"{topic} — Retrieval Practice",
            "Turning the heading into a question and answering it without notes practices active retrieval.",
        ),
        (
            f"When preparing for an assessment on {chapter}, how should you prioritize topics?",
            f"{chapter} — Study Priorities",
            "Prioritizing topics you find difficult while revisiting mastered material periodically balances learning and retention.",
        ),
        (
            f"What is the benefit of solving a new example after reviewing {topic}?",
            f"{topic} — Transfer Practice",
            "A new example checks whether you can apply the concept beyond a memorized solution.",
        ),
        (
            f"How should you respond when your first approach to a {chapter} problem does not work?",
            f"{chapter} — Strategy Adjustment",
            "Rechecking assumptions and trying another relevant principle is more effective than repeating the same failed steps.",
        ),
        (
            f"How can you make a short revision session on {topic} effective?",
            f"{topic} — Focused Revision",
            "Setting a specific recall or practice goal keeps a short session focused and measurable.",
        ),
    ]
    generic_tail.extend(
        {
            "question_text": question_text,
            "topic_label": topic_label,
            "options": [
                "Use the deliberate strategy described in the question",
                "Guess without checking the problem or the underlying concept",
                "Skip practice and rely only on rereading familiar material",
                "Ignore feedback and repeat the same approach each time",
            ],
            "correct_index": 0,
            "explanation": explanation,
        }
        for question_text, topic_label, explanation in additional_prompts
    )

    context_questions: list[dict[str, Any]] = []
    context_body = "\n".join(
        line.strip()
        for line in study_context.splitlines()
        if line.strip() and not (line.strip().startswith("[") and line.strip().endswith("]"))
    )
    context_sentences = re.split(r"(?<=[.!?])\s+|\n+", context_body)
    distinct_sentences: list[str] = []
    seen_sentences: set[str] = set()
    for sentence in context_sentences:
        clean_sentence = re.sub(r"\s+", " ", sentence).strip()
        key = clean_sentence.casefold()
        if len(clean_sentence) < 35 or key in seen_sentences:
            continue
        seen_sentences.add(key)
        distinct_sentences.append(clean_sentence[:500])
        if len(distinct_sentences) == 3:
            break

    for index, statement in enumerate(distinct_sentences, start=1):
        options = [
            statement,
            f"The session material recommends disregarding this concept when studying {topic}.",
            f"The session material states that the opposite conclusion applies to {topic}.",
            f"The session material connects this statement only to an unrelated subject.",
        ]
        correct_index = (index - 1) % len(options)
        options[0], options[correct_index] = options[correct_index], options[0]
        context_questions.append(
            {
                "question_text": (
                    f"Which statement is directly supported by the session content "
                    f"about {topic} (source item {index})?"
                ),
                "topic_label": f"{topic} — Session Content {index}",
                "options": options,
                "correct_index": correct_index,
                "explanation": (
                    "This statement is taken from the study material or session content "
                    "provided for this quiz."
                ),
            }
        )

    pool = context_questions + domain_bank + generic_tail
    selected = pool[: max(1, min(num_questions, len(pool)))]
    difficulty_counts = _difficulty_counts(len(selected))
    difficulty_sequence = (
        ["easy"] * difficulty_counts["easy"]
        + ["medium"] * difficulty_counts["medium"]
        + ["difficult"] * difficulty_counts["difficult"]
    )
    for item, difficulty in zip(selected, difficulty_sequence):
        item["difficulty"] = difficulty
    return selected, "fallback_question_bank"
