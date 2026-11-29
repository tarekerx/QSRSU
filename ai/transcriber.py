"""Transcribe a photographed math quiz question without solving it."""

import base64
import json
import logging
import time

from groq import Groq

from ai.categories import ALLOWED_CATEGORIES
from bot.config import GROQ_API_KEY

logger = logging.getLogger(__name__)

_MODEL = "qwen/qwen3.8-27b"
client = Groq(api_key=GROQ_API_KEY)

_SYSTEM_PROMPT = """You are only an exam-question transcriber.

Never solve, explain, or select an answer. Return only valid JSON with exactly:
{
  "question_text": "string",
  "options": ["string"],
  "user_answer": "string",
  "category": "string",
  "subcategory": "string"
}

Never return correct_answer, answer, explanation, solution, or reasoning."""

_PROMPT = r"""Transcribe the photographed multiple-choice math question.

Rules:
- Copy the complete question accurately. Do not solve or correct it.
- Preserve numbers, signs, units, variables, and words such as NOT or EXCEPT.
- Put the visible choices in "options", in order, without labels such as "A)".
- Do not repeat options inside "question_text".
- Capture a student's answer in "user_answer" only when it is clearly marked
  (circled choice, tick, or handwritten answer); otherwise use an empty string.
  Ignore scratch work and other handwriting.
- Write "[illegible]" for unreadable content instead of guessing.
- Use LaTeX inside "$...$" for math when needed. Escape JSON backslashes,
  for example "$\\frac{3}{4}$" and "$\\sqrt{x+1}$".
- If a diagram, shape, graph, or table is needed to understand the question,
  append "[Figure: ...]" to "question_text".
- Describe visible labels, vertices, lengths, angles, coordinates, axes,
  scales, markings, shaded regions, and relationships precisely.
- Do not infer unstated measurements or geometric relationships.

Classify the question into exactly one of these categories — `Logic`, `Data & Probability`, `Geometry`, `Word Problem`, `Other` — and a short `subcategory` (2–4 words, e.g. `Triangles`, `Conditional Statements`, `Venn Diagrams`, `Systems of Equations`). If genuinely ambiguous, use `Other` and leave `subcategory` as an empty string. Never invent categories outside the list.

Return only:
{
  "question_text": "<question plus any necessary figure description>",
  "options": ["<first option>", "<second option>"],
  "user_answer": "<clearly marked student answer, or empty string>",
  "category": "<one of: Logic, Data & Probability, Geometry, Word Problem, Other>",
  "subcategory": "<2-4 words, or empty string when category is Other>"
}"""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1:]
        text = text.rstrip()
        if text.endswith("```"):
            text = text[:-3]
    return text.strip()


def _parse_json(raw: str):
    cleaned = _strip_code_fences(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            return None
    return None


def _validate(data) -> dict | None:
    """Normalize the model's JSON, or return None if it is unusable.

    Two fields are mandatory: ``question_text`` and ``options``. Without text
    there is no question to show or solve, and without options this is not a
    multiple-choice question, so those failures return ``None`` (the caller
    retries once and then gives up).

    ``category`` is different: a missing or invalid category only costs us a
    label, not the question itself. Losing a real question over a bad label
    would be the wrong trade, so an unknown category is coerced to "Other"
    and transcription still succeeds.
    """
    if not isinstance(data, dict):
        return None

    # Reject unknown keys. The contract is fixed; an extra key usually means
    # the model drifted into solving (e.g. "correct_answer").
    allowed_keys = {"question_text", "options", "user_answer", "category", "subcategory"}
    if not set(data) <= allowed_keys:
        return None

    question_text = data.get("question_text")
    if not isinstance(question_text, str) or not question_text.strip():
        return None

    options = data.get("options")
    if not isinstance(options, list) or not options:
        return None
    if not all(isinstance(option, str) for option in options):
        return None

    # Optional: a student answer may not be marked on the photo. A wrong type
    # is treated as "no answer" rather than a failed transcription.
    user_answer = data.get("user_answer")
    if not isinstance(user_answer, str):
        user_answer = ""

    # Fixed list instead of free text: five known values mean no duplicate
    # spellings, reliable GROUP BY counts, and an index-friendly equality
    # filter in the dashboard. Anything outside the list becomes "Other".
    raw_category = data.get("category")
    category = raw_category.strip() if isinstance(raw_category, str) else ""
    if category not in ALLOWED_CATEGORIES:
        category = "Other"

    # Subcategory is free text on purpose: it is display-only, so we cannot
    # enumerate it, but it must still never be None in the response.
    raw_subcategory = data.get("subcategory")
    subcategory = raw_subcategory.strip() if isinstance(raw_subcategory, str) else ""

    return {
        "question_text": question_text.strip(),
        "options": [option.strip() for option in options],
        "user_answer": user_answer.strip(),
        "category": category,
        "subcategory": subcategory,
    }


def _call_model(image_b64: str) -> str:
    response = client.chat.completions.create(
        model=_MODEL,
        temperature=0,
        max_tokens=900,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": _SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_b64}"
                        },
                    },
                ],
            },
        ],
    )
    return response.choices[0].message.content or ""


def transcribe_question(image_path: str) -> dict | None:
    """Return the transcription dict, or None if transcription fails.

    Success shape: ``question_text``, ``options``, ``user_answer``,
    ``category`` and ``subcategory`` (see ``_validate``).
    """
    try:
        with open(image_path, "rb") as image_file:
            image_b64 = base64.b64encode(image_file.read()).decode("ascii")
    except OSError:
        logger.exception("Could not read image %s", image_path)
        return None

    for attempt in (1, 2):
        try:
            raw = _call_model(image_b64)
            data = _parse_json(raw)
            validated = _validate(data) if data is not None else None
            if validated is not None:
                return validated
            logger.warning(
                "Attempt %d: unusable model output: %.300s",
                attempt,
                raw,
            )
        except Exception:
            logger.exception("Attempt %d: Groq request failed", attempt)

        if attempt == 1:
            time.sleep(2)

    return None