"""SQLite database layer for QSRSU (no ORM)."""

import os
import sqlite3

DB_PATH: str = os.getenv("DB_PATH", "qsrsu.db")

# Whitelist of columns that may be updated via update_question().
_ALLOWED_FIELDS = {
    "telegram_user_id",
    "image_path",
    "question_text",
    "options",
    "correct_answer",
    "explanation",
    "created_at",
    "category",
    "subcategory",
}


def _connect() -> sqlite3.Connection:
    """Open a connection with Row factory for dict conversion."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_column(conn: sqlite3.Connection, name: str, ddl: str) -> None:
    """Add a column to ``questions`` only when it is not already there.

    SQLite has no ``ADD COLUMN IF NOT EXISTS``, so the migration pattern is:

    1. ``PRAGMA table_info(questions)`` returns one row per column, and the
       column name is at index 1 (``cid, name, type, notnull, dflt, pk``).
    2. If the name is missing, run ``ALTER TABLE ... ADD COLUMN``.
    3. If it is present, do nothing.

    This makes ``init_db()`` safe to call on every startup: an existing
    database is upgraded once, and a brand-new one already has the columns
    from the ``CREATE TABLE``. Never ``DROP``/recreate -- that would destroy
    the user's rows.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(questions)")}
    if name not in existing:
        conn.execute(f"ALTER TABLE questions ADD COLUMN {ddl}")  # noqa: S608


def init_db() -> None:
    """Create the questions table and upgrade older databases in place."""
    conn = _connect()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_user_id INTEGER NOT NULL,
                image_path TEXT NOT NULL,
                question_text TEXT,
                options TEXT,
                correct_answer TEXT,
                explanation TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                -- Nullable: rows that predate classification keep NULL until
                -- scripts/backfill_categories.py fills them. No DEFAULT: an
                -- unknown category must stay unknown, not look like "Other".
                category TEXT,
                subcategory TEXT
            )
            """
        )

        # Existing databases were created before the two columns above, so
        # add them if needed. Both stay NULL for old rows until backfilled.
        _ensure_column(conn, "category", "category TEXT")
        _ensure_column(conn, "subcategory", "subcategory TEXT")

        # The index makes `WHERE category = ?` (dashboard filters) and
        # `GROUP BY category` cheap once the table grows.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_questions_category "
            "ON questions(category)"
        )
        conn.commit()
    finally:
        conn.close()


def create_question(
    telegram_user_id: int,
    image_path: str,
    category: str | None = None,
    subcategory: str | None = None,
) -> int:
    """Insert a row; return the new id.

    ``category``/``subcategory`` are trailing optional parameters so existing
    callers that pass only the first two positional arguments keep working.
    """
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO questions "
            "(telegram_user_id, image_path, category, subcategory) "
            "VALUES (?, ?, ?, ?)",
            (telegram_user_id, image_path, category, subcategory),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def update_category(
    question_id: int,
    category: str,
    subcategory: str | None,
) -> None:
    """Set category + subcategory on one row (used by the backfill script)."""
    conn = _connect()
    try:
        conn.execute(
            "UPDATE questions SET category = ?, subcategory = ? WHERE id = ?",
            (category, subcategory, question_id),
        )
        conn.commit()
    finally:
        conn.close()


def update_question(question_id: int, **fields) -> None:
    """Update any given fields of a question by id."""
    if not fields:
        return

    for key in fields:
        if key not in _ALLOWED_FIELDS:
            raise ValueError(f"Invalid field: {key}")

    set_clause = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [question_id]

    conn = _connect()
    try:
        conn.execute(
            f"UPDATE questions SET {set_clause} WHERE id = ?",  # noqa: S608
            values,
        )
        conn.commit()
    finally:
        conn.close()


def get_question(question_id: int):
    """Return the full row as a dict, or None if not found."""
    conn = _connect()
    try:
        cursor = conn.execute(
            "SELECT * FROM questions WHERE id = ?",
            (question_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return dict(row)
    finally:
        conn.close()


def list_questions() -> list:
    """Return all rows as a list of dicts."""
    conn = _connect()
    try:
        cursor = conn.execute("SELECT * FROM questions")
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_question(question_id: int) -> None:
    """Delete a question by its id (used for rollback if file saving fails)."""
    conn = _connect()
    try:
        conn.execute(
            "DELETE FROM questions WHERE id = ?",
            (question_id,),
        )
        conn.commit()
    finally:
        conn.close()
