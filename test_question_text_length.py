"""Focused test: a question_text longer than 300 characters must survive
transcription-result handling, database storage, retrieval, and Telegram
message construction/splitting.

Runs the real photo_handler with fake Telegram objects and mocked AI calls
(no network). Uses a throwaway database via DB_PATH set before imports.

Run: venv/Scripts/python.exe test_question_text_length.py
"""

import asyncio
import os
import sqlite3
import tempfile
import types
import unittest
from pathlib import Path

# Point the DB layer at a throwaway file BEFORE importing project modules
# (db.database reads DB_PATH once, at import time).
_TMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(_TMP.name) / "test.db")

import bot.photo_handler as ph
from ai.transcriber import _validate
from db.database import get_question, init_db, list_questions

# ~4,300 chars: longer than the old 300-char cut AND longer than Telegram's
# 4096-char message limit, so both the truncation and the splitting paths run.
LONG_QUESTION = (
    "Within a square section of land, a landscaper will build a path, as "
    "represented by the shaded section in the diagram below. "
    "[Figure: A square diagram with a shaded parallelogram-shaped path running "
    "diagonally from the top-left to the bottom-right. The top-left corner of "
    "the square has a 30-degree angle marked between the diagonal and the top "
    "edge, and the path has a uniform width of 2 meters.]"
    + " Padding sentence to push the question text far past the old limit."
    * 60
)
assert len(LONG_QUESTION) > 4096

OPTIONS = ["First option text", "Second option text"]
SOLUTION = {"correct_answer": "A", "explanation": "Because the path forms a 30-60-90 triangle."}


class _FakeFile:
    async def download_to_drive(self, custom_path):
        Path(custom_path).write_bytes(b"fake image bytes")


class _FakeBot:
    async def get_file(self, file_id):
        return _FakeFile()


class _RecordingMessage:
    """Stands in for telegram.Message; records every reply_text call."""

    def __init__(self):
        self.photo = [types.SimpleNamespace(file_id="file-1")]
        self.replies = []

    async def reply_text(self, text):
        self.replies.append(text)


class _FakeUpdate:
    def __init__(self, message):
        self.message = message
        self.effective_user = types.SimpleNamespace(id=12345)


class _FakeContext:
    def __init__(self):
        self.bot = _FakeBot()


class QuestionTextLengthTest(unittest.TestCase):
    def setUp(self):
        init_db()
        # Redirect image writes into the temp dir and stub out the AI calls.
        self._orig_image_dir = ph.IMAGE_DIR_PATH
        ph.IMAGE_DIR_PATH = Path(_TMP.name) / "images"
        ph.transcribe_question = lambda path: {
            "question_text": LONG_QUESTION,
            "options": OPTIONS,
        }
        ph.solve_question = lambda qid: SOLUTION

    def tearDown(self):
        ph.IMAGE_DIR_PATH = self._orig_image_dir

    def test_transcription_result_handling_preserves_full_text(self):
        # ai.transcriber._validate is the last step of transcription-result
        # handling; it must return the text unstripped of content.
        result = _validate({"question_text": LONG_QUESTION, "options": OPTIONS})
        self.assertIsNotNone(result)
        self.assertEqual(result["question_text"], LONG_QUESTION)
        self.assertNotIn("user_answer", result)

    def test_validate_rejects_grading_fields(self):
        result = _validate({
            "question_text": "Question",
            "options": ["A"],
            "user_answer": "A",
        })
        self.assertIsNone(result)

    def test_init_db_drops_legacy_grading_columns(self):
        database_path = Path(_TMP.name) / "test.db"
        conn = sqlite3.connect(database_path)
        try:
            conn.execute("ALTER TABLE questions ADD COLUMN user_answer TEXT")
            conn.execute("ALTER TABLE questions ADD COLUMN is_correct INTEGER")
            conn.commit()
        finally:
            conn.close()

        init_db()

        conn = sqlite3.connect(database_path)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(questions)")}
        finally:
            conn.close()
        self.assertNotIn("user_answer", columns)
        self.assertNotIn("is_correct", columns)

    def test_split_message_respects_limit_and_drops_nothing(self):
        chunks = ph._split_message("Question: " + LONG_QUESTION)
        self.assertGreater(len(chunks), 1, "long text should be split")
        for chunk in chunks:
            self.assertLessEqual(len(chunk), ph.TELEGRAM_MAX_MESSAGE_LENGTH)
        # Only separator whitespace may be dropped at the cut points.
        self.assertEqual(
            "".join("".join(chunks).split()),
            "".join(("Question: " + LONG_QUESTION).split()),
        )

    def test_handler_end_to_end(self):
        message = _RecordingMessage()
        asyncio.run(ph.photo_handler(_FakeUpdate(message), _FakeContext()))

        # 1. Database storage + retrieval: the full text must come back.
        rows = list_questions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["question_text"], LONG_QUESTION)
        self.assertEqual(get_question(rows[0]["id"])["question_text"], LONG_QUESTION)

        # 2. Telegram message construction: every message within the limit,
        #    and the transcription replies contain the complete question text.
        self.assertTrue(message.replies)
        for reply in message.replies:
            self.assertLessEqual(len(reply), ph.TELEGRAM_MAX_MESSAGE_LENGTH)
        solution_start = next(
            i for i, r in enumerate(message.replies) if r.startswith("The correct answer is:")
        )
        transcription = "\n".join(message.replies[:solution_start])
        # Splitting may replace the whitespace at a cut point with a message
        # boundary, so compare with whitespace normalized: every word of the
        # full question must appear, in order, with nothing cut.
        normalize = lambda s: " ".join(s.split())
        self.assertIn(normalize("Question: " + LONG_QUESTION), normalize(transcription))
        for option in OPTIONS:
            self.assertIn(option, transcription)
        self.assertIn(SOLUTION["correct_answer"], message.replies[solution_start])


if __name__ == "__main__":
    unittest.main(verbosity=2)
