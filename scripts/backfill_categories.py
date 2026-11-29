"""Fill ``category``/``subcategory`` on rows created before classification.

Run from anywhere:

    venv/Scripts/python.exe scripts/backfill_categories.py

The script is idempotent: it only touches rows where ``category IS NULL``,
so running it twice updates 0 rows the second time.
"""

import sys
from pathlib import Path

# `python scripts/backfill_categories.py` puts scripts/ on sys.path, not the
# project root, so `import ai...`/`import db...` would fail. Add the root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai.categories import categorize
from db.database import init_db, list_questions, update_category


def main() -> None:
    # Run the schema migration first so selecting `category` cannot fail on a
    # database that was created before the column existed.
    init_db()

    # At 32 rows, filtering in Python keeps the script to the existing DB API.
    # A much larger table would move `WHERE category IS NULL` into SQL.
    pending = [row for row in list_questions() if row.get("category") is None]

    for row in pending:
        category = categorize(row.get("question_text"))
        # Keyword rules do not produce a subcategory, so store an empty string
        # (NULL stays reserved for "never classified").
        update_category(row["id"], category, "")

    print(f"Backfilled {len(pending)} question(s).")


if __name__ == "__main__":
    main()
