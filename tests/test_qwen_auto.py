"""Tests for qwen_auto.py helpers (stdlib unittest only)."""

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "qwen_auto.py"
_spec = importlib.util.spec_from_file_location("qwen_auto", SCRIPT)
assert _spec is not None and _spec.loader is not None
qwen_auto = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qwen_auto)


class ModeFromFilenameTests(unittest.TestCase):
    def test_red_prefix(self):
        self.assertEqual(qwen_auto.mode_from_filename("red_case.txt", "purple"), ("red", False))

    def test_blue_prefix(self):
        self.assertEqual(qwen_auto.mode_from_filename("blue_alert.log", "purple"), ("blue", False))

    def test_script_prefix(self):
        self.assertEqual(qwen_auto.mode_from_filename("script_fix.py", "purple"), ("script", False))

    def test_triage_prefix(self):
        self.assertEqual(qwen_auto.mode_from_filename("triage_login.log", "purple"), ("triage", False))

    def test_purple_prefix(self):
        self.assertEqual(qwen_auto.mode_from_filename("purple_notes.md", "red"), ("purple", False))

    def test_think_prefix_sets_thinking_only(self):
        # think_ is a separate prefix; it does not change the mode.
        self.assertEqual(qwen_auto.mode_from_filename("think_crypto.txt", "purple"), ("purple", True))

    def test_think_prefix_uses_default_mode(self):
        self.assertEqual(qwen_auto.mode_from_filename("think_crypto.txt", "triage"), ("triage", True))

    def test_dot_tokens(self):
        self.assertEqual(qwen_auto.mode_from_filename("scan.red.log", "purple"), ("red", False))
        self.assertEqual(qwen_auto.mode_from_filename("math.think.txt", "purple"), ("purple", True))
        self.assertEqual(qwen_auto.mode_from_filename("puzzle.red.think.txt", "purple"), ("red", True))

    def test_case_insensitive(self):
        self.assertEqual(qwen_auto.mode_from_filename("RED_CASE.TXT", "purple"), ("red", False))
        self.assertEqual(qwen_auto.mode_from_filename("Think_Math.TXT", "purple"), ("purple", True))

    def test_no_prefix_keeps_default(self):
        self.assertEqual(qwen_auto.mode_from_filename("plain.txt", "blue"), ("blue", False))
        self.assertEqual(qwen_auto.mode_from_filename("plain.txt", "purple"), ("purple", False))

    def test_think_only_as_prefix_or_dot_token(self):
        # A think_ in the middle is not matched; .think. is the token form.
        self.assertEqual(qwen_auto.mode_from_filename("red_think_case.txt", "purple"), ("red", False))
        self.assertEqual(qwen_auto.mode_from_filename("case.red.think.txt", "purple"), ("red", True))
        # A mode token needs a leading dot or a trailing underscore.
        self.assertEqual(qwen_auto.mode_from_filename("red.think.txt", "purple"), ("purple", True))


class TrimTextTests(unittest.TestCase):
    SAMPLE = "0123456789abcdefghijABCDEFGHIJ"  # 30 chars

    def test_short_text_unchanged(self):
        self.assertEqual(qwen_auto.trim_text(self.SAMPLE, 100, tail=False), self.SAMPLE)
        self.assertEqual(qwen_auto.trim_text(self.SAMPLE, 30, tail=False), self.SAMPLE)

    def test_zero_or_negative_disables_truncation(self):
        self.assertEqual(qwen_auto.trim_text(self.SAMPLE, 0, tail=False), self.SAMPLE)
        self.assertEqual(qwen_auto.trim_text(self.SAMPLE, -5, tail=True), self.SAMPLE)

    def test_head_keeps_start_and_adds_note(self):
        out = qwen_auto.trim_text(self.SAMPLE, 10, tail=False)
        self.assertTrue(out.startswith("0123456789"))
        self.assertNotIn("ABCDEFGHIJ", out)
        self.assertEqual(out, "0123456789\n\n[Truncated: showing first 10 of 30 chars]")

    def test_tail_keeps_end_and_adds_note(self):
        out = qwen_auto.trim_text(self.SAMPLE, 10, tail=True)
        self.assertTrue(out.endswith("ABCDEFGHIJ"))
        self.assertNotIn("0123456789", out)
        self.assertEqual(out, "[Truncated: showing last 10 of 30 chars]\n\nABCDEFGHIJ")

    def test_truncated_output_is_longer_than_limit_due_to_note(self):
        out = qwen_auto.trim_text(self.SAMPLE, 10, tail=False)
        self.assertGreater(len(out), 10)


if __name__ == "__main__":
    unittest.main()
