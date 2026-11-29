"""Shared category taxonomy for QSRSU.

Why a fixed list (an "enum") instead of free text?
--------------------------------------------------
Every question stores one value from ``ALLOWED_CATEGORIES``. A closed set gives
us three things that free text would quietly break:

* the dashboard can render a stable row of filter buttons -- there are only
  five possible values, so no "Geometry" vs "geometry" vs "Geom" duplicates;
* SQL can ``GROUP BY category`` to count questions per topic and trust that
  the buckets are real;
* ``idx_questions_category`` can serve ``WHERE category = ?`` lookups. Free
  text would force ``LIKE '%...%'`` scans, which cannot use an index.

The list lives here in Python (not as a DB ``CHECK`` constraint) so adding a
category later is a one-line code change instead of a table rebuild.

Priority order at ingest time
-----------------------------
1. The vision model (``ai/transcriber.py``) classifies first: it sees the
   whole image, including diagrams, graphs and answer layouts.
2. ``categorize()`` below is the fallback: it only sees the transcribed text,
   so it is weaker, but it is free, instant, and never returns ``None``.
"""

# The only values ever written to ``questions.category``. Anything else the
# model returns is coerced to "Other" by the transcriber's validator.
ALLOWED_CATEGORIES: tuple[str, ...] = (
    "Logic",
    "Data & Probability",
    "Geometry",
    "Word Problem",
    "Other",
)

# Keyword rules used ONLY as a fallback when the model abstains (missing
# category, or "Other" with an empty subcategory). This is the same table the
# dashboard keeps its own copy of; that copy is intentionally left untouched.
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
    """Return a coarse category for ``question_text`` (never ``None``).

    This is the fallback classifier. The first rule whose keyword appears in
    the lowercased text wins; if no rule matches we return ``"Other"``.
    """
    text = (question_text or "").lower()
    for label, keywords in _CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return label
    return "Other"
