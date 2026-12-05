"""Read-only FastAPI dashboard for the QSRSU question archive.

Run it from the project root (the same folder as ``qsrsu.db``)::

    uvicorn dashboard.server:app --reload --port 8000

Then open http://127.0.0.1:8000/ while the Telegram bot keeps running.

The dashboard never writes to the database. It reuses the existing helpers in
``db/database.py`` instead of duplicating SQL, so both the bot and the web page
read exactly the same rows.
"""

from __future__ import annotations

import json
import mimetypes
import os
from pathlib import Path

from dotenv import load_dotenv

# Paths are built from this file's location, so the server works no matter
# which directory uvicorn is started from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Load the same .env the bot uses BEFORE importing db.database: that module
# reads DB_PATH once, at import time, so the environment must be populated
# first. This is also what makes DASHBOARD_HOST / DASHBOARD_PORT / IMAGE_DIR
# work when the dashboard is started by hand instead of through systemd.
load_dotenv(PROJECT_ROOT / ".env")

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from db.database import get_question, list_questions  # noqa: E402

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
    """Server-render one archive card: just the question id."""
    question_id = int(question["id"])
    return (
        f'<button class="card" type="button" data-id="{question_id}">'
        f'<span class="card-id">Q{question_id:02d}</span>'
        f"</button>"
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Serve the archive page with the card grid already rendered."""
    # list_questions() already returns newest first.
    rows = list_questions()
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
    # Same order as the page (newest first), so the modal's prev/next walk
    # matches the grid after a refresh too.
    return [{"id": row["id"]} for row in list_questions()]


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

    # Honour DASHBOARD_HOST / DASHBOARD_PORT from .env so this entry point and
    # the systemd unit agree. reload is off: a service must not restart itself
    # every time a file is copied in; use `uvicorn --reload` for development.
    uvicorn.run(
        "dashboard.server:app",
        host=os.getenv("DASHBOARD_HOST", "127.0.0.1"),
        port=int(os.getenv("DASHBOARD_PORT", "8000")),
        reload=False,
    )
