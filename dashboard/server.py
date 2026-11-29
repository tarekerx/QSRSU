"""Read-only FastAPI dashboard for the QSRSU question archive.

Run it from the project root (the same folder as ``qsrsu.db``)::

    uvicorn dashboard.server:app --reload --port 8000

Then open http://127.0.0.1:8000/ while the Telegram bot keeps running.

The dashboard never writes to the database. It reuses the existing helpers in
``db/database.py`` instead of duplicating SQL, so both the bot and the web page
read exactly the same rows.
"""

from __future__ import annotations

import html
import json
import mimetypes
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from db.database import get_question, list_questions

# Paths are built from this file's location, so the server works no matter
# which directory uvicorn is started from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Read IMAGE_DIR straight from the environment instead of importing
# bot.config: that module raises at import time when the Telegram/Groq/Gemini
# keys are missing, and the dashboard does not need those keys at all.
IMAGE_DIR = Path(os.getenv("IMAGE_DIR", "images"))

app = FastAPI(title="QSRSU Dashboard", docs_url=None, redoc_url=None)

# Serve CSS/JS from their own files instead of inlining them in the template.
# Two reasons:
#   1. Caching: the browser stores /static/style.css and /static/app.js
#      separately. The HTML changes whenever the question list changes, but
#      the assets rarely do, so repeat visits reuse the cached files instead
#      of re-downloading them inside every HTML response.
#   2. Separation of concerns: templates/index.html is structure only,
#      style.css is presentation, and app.js is behaviour.
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------------------------------------------------------------------------
# Category labels
# ---------------------------------------------------------------------------
# The questions table has no category/type column, so the card label is derived
# from the question text with a few keyword rules. This keeps the API shape the
# UI expects (id + category) without inventing database columns. When a real
# column is added, delete these rules and read the column instead.
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Order matters: a logic question can mention a square, and a Venn-diagram
    # question can mention circles, so the more specific labels are checked
    # before Geometry.
    (
        "Logic",
        (
            "conditional",
            "converse",
            "biconditional",
            "counterexample",
            "definition",
        ),
    ),
    (
        "Data & Probability",
        (
            "venn",
            "probability",
            "students play",
            "people were asked",
        ),
    ),
    (
        "Geometry",
        (
            "angle",
            "triangle",
            "quadrilateral",
            "pentagon",
            "polygon",
            "prism",
            "cone",
            "circle",
            "tetrahedron",
            "icosahedron",
            "midsegment",
            "bisector",
            "median",
            "tangent",
            "surface area",
            "vertices",
            "edges",
            "faces",
            "rectangle",
            "square",
            "plane",
        ),
    ),
    (
        "Word Problem",
        (
            "bakery",
            "cupcakes",
            "dimes",
            "quarters",
            "worth $",
            "invitations",
        ),
    ),
)


def categorize(question_text: str | None) -> str:
    """Return a coarse subject label for a question."""
    text = (question_text or "").lower()
    for label, keywords in _CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return label
    return "Other"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _parse_options(raw: str | None) -> list[str]:
    """Turn the JSON string stored in the ``options`` column into a list.

    The bot writes ``json.dumps([...])``, but old/partial rows may contain
    plain text or nothing at all, so this never raises.
    """
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return [str(raw)]
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _render_card(question: dict) -> str:
    """Server-render one archive card: id + category only, nothing else."""
    question_id = int(question["id"])
    label = html.escape(categorize(question.get("question_text")))
    return (
        f'<button class="card" type="button" data-id="{question_id}">'
        f'<span class="card-id">Q{question_id:02d}</span>'
        f'<span class="card-cat">{label}</span>'
        f"</button>"
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Serve the archive page with the card grid already rendered."""
    rows = sorted(list_questions(), key=lambda row: row["created_at"])
    cards = "\n".join(_render_card(row) for row in rows)

    # Plain HTMLResponse keeps the dashboard dependency-free: the template is
    # structure-only and these two markers are the only dynamic parts. (Jinja2
    # would work too, but it is not needed for two replacements.) Reading the
    # template per request means a refresh is enough to see edits.
    page = TEMPLATE_PATH.read_text(encoding="utf-8")
    page = page.replace("<!--QUESTION_CARDS-->", cards)
    page = page.replace("__COUNT__", str(len(rows)))
    return HTMLResponse(page)


@app.get("/api/questions")
def questions() -> list[dict]:
    """List endpoint: only the fields the compact cards need."""
    rows = sorted(list_questions(), key=lambda row: row["id"])
    return [
        {"id": row["id"], "category": categorize(row.get("question_text"))}
        for row in rows
    ]


@app.get("/api/questions/{question_id}")
def question(question_id: int) -> dict:
    """Full record for the modal (fetched when a card is clicked)."""
    row = get_question(question_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Question not found")

    has_answer = bool(row.get("correct_answer"))

    return {
        "id": row["id"],
        "question_text": row.get("question_text") or "",
        "options": _parse_options(row.get("options")),
        "correct_answer": row.get("correct_answer") or "",
        "explanation": row.get("explanation") or "",
        "category": categorize(row.get("question_text")),
        # The schema no longer stores a student answer, so the closest honest
        # verdict is "does this question have a graded answer at all?".
        # The modal shows ✅ / ❌ based on this flag.
        "is_correct": has_answer,
        "image_url": f"/api/images/{row['id']}",
        "created_at": row.get("created_at"),
    }


@app.get("/api/images/{question_id}")
def image(question_id: int) -> FileResponse:
    """Serve the stored image for a question from the images directory."""
    row = get_question(question_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Question not found")

    image_root = (PROJECT_ROOT / IMAGE_DIR).resolve()

    # Prefer the path stored in the DB; fall back to images/<id>.jpg for rows
    # whose image_path is still empty.
    relative = row.get("image_path") or f"{IMAGE_DIR}/{question_id}.jpg"
    candidate = (PROJECT_ROOT / relative).resolve()

    # Refuse anything that escapes the images directory (defence against a
    # bad or malicious image_path value in the database).
    if candidate != image_root and image_root not in candidate.parents:
        raise HTTPException(status_code=404, detail="Image not found")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Image not found")

    media_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    return FileResponse(candidate, media_type=media_type)


if __name__ == "__main__":
    # Convenience for `python -m dashboard.server`; the documented command is
    # still `uvicorn dashboard.server:app --reload --port 8000`.
    import uvicorn

    uvicorn.run("dashboard.server:app", host="127.0.0.1", port=8000, reload=True)
