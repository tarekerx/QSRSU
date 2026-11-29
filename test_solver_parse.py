"""Focused test: _parse_json must handle LaTeX backslashes in model output."""

import unittest

from ai.solver import _escape_lone_backslashes, _parse_json, _validate

# Shape of the real production failure: LaTeX with single backslashes inside
# JSON string values. "\c" (from \cdot, \cos, \circ) is an invalid JSON escape
# and made json.loads reject the whole answer.
LATEX_RAW = (
    '{\n  "correct_answer": "7.5 ft",\n'
    '  "explanation": "Using trigonometry, $y = 15 \\cdot \\cos(60^\\circ)'
    ' = 15 \\cdot 0.5 = 7.5\\text{ ft}$."\n}'
)

CLEAN_RAW = '{"correct_answer": "A", "explanation": "Simple."}'
FENCED_RAW = '```json\n{"correct_answer": "B", "explanation": "Fenced."}\n```'
WRAPPED_RAW = 'Here is the JSON: {"correct_answer": "C", "explanation": "Wrapped \\sqrt{2}."} Hope that helps!'
GARBAGE_RAW = "I cannot solve this question."


class ParseJsonLatexTest(unittest.TestCase):
    def test_latex_single_backslashes_parse(self):
        data = _parse_json(LATEX_RAW)
        self.assertIsNotNone(data)
        validated = _validate(data)
        self.assertIsNotNone(validated)
        self.assertEqual(validated["correct_answer"], "7.5 ft")
        # The LaTeX content survives as literal backslashes.
        self.assertIn(r"\cos", validated["explanation"])

    def test_clean_json_unchanged(self):
        self.assertEqual(_parse_json(CLEAN_RAW)["correct_answer"], "A")

    def test_code_fences_still_stripped(self):
        self.assertEqual(_parse_json(FENCED_RAW)["correct_answer"], "B")

    def test_wrapped_json_fallback_with_latex(self):
        data = _parse_json(WRAPPED_RAW)
        self.assertIsNotNone(data)
        self.assertEqual(data["correct_answer"], "C")

    def test_garbage_still_returns_none(self):
        self.assertIsNone(_parse_json(GARBAGE_RAW))

    def test_valid_escapes_not_double_escaped(self):
        # "\n" and "\\" are valid JSON escapes and must pass through untouched.
        raw = '{"correct_answer": "A", "explanation": "line1\\nline2 \\\\ done"}'
        data = _parse_json(raw)
        self.assertEqual(data["explanation"], "line1\nline2 \\ done")
        self.assertEqual(_escape_lone_backslashes("a\\nb"), "a\\nb")


if __name__ == "__main__":
    unittest.main(verbosity=2)
