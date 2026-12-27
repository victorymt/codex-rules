"""Regression tests for the shared CLI, TUI and web rule operations."""

import importlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    rules = importlib.import_module("codex-prefix-rule")
finally:
    sys.path.pop(0)


class RuleTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.rules"

    def test_replacing_parent_cleans_only_covered_descendants(self):
        original = "# 说明\nother_setting(42)\n"
        self.path.write_text(original, encoding="utf-8")
        self.path.chmod(0o640)
        rules.add_rule(self.path, ["git"], "allow", None, False)
        rules.add_rule(self.path, ["git", "push"], "prompt", None, False)
        rules.add_rule(self.path, ["git", "reset"], "forbidden", None, False)
        with self.assertRaises(rules.RulesError):
            rules.add_rule(self.path, ["git"], "prompt", None, False)

        result = rules.add_rule(self.path, ["git"], "prompt", "确认", True)
        self.assertEqual(result.action, "replaced")
        self.assertTrue(result.retained)
        self.assertEqual([r.pattern for r in result.removed], [("git", "push")])
        skipped = rules.add_rule(self.path, ["git", "add"], "allow", None, False)
        self.assertFalse(skipped.retained)
        self.assertEqual(rules.remove_rule(self.path, ["git"]), 1)
        self.assertEqual(rules.remove_rule(self.path, ["git"]), 0)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(
            rules.read_rules(self.path),
            original + "prefix_rule(pattern=['git', 'reset'], decision='forbidden')\n",
        )

    def test_organize_keeps_stricter_descendants_and_unrelated_content(self):
        keep = "# 配置\nprefix_rule(pattern=['git'], decision='allow')\n"
        tail = "prefix_rule(pattern=['git', 'push'], decision='prompt')\n"
        extra = "prefix_rule(pattern=['git', 'log'], decision='allow')\n"
        self.path.write_text(keep + extra + tail, encoding="utf-8")
        removed = rules.organize_rules(self.path)
        self.assertEqual([r.line for r in removed], [3])
        self.assertEqual(rules.read_rules(self.path), keep + tail)
        self.assertEqual(rules.organize_rules(self.path), [])

    def test_text_operations_match_file_operations(self):
        text = "prefix_rule(pattern=['git', 'log'], decision='allow')\n"
        self.path.write_text(text, encoding="utf-8")
        args = (["git"], "prompt", "说明", False)
        updated, result = rules.add_rule_text(text, *args)
        self.assertEqual(rules.read_rules(self.path), text)
        self.assertEqual(rules.add_rule(self.path, *args), result)
        self.assertEqual(rules.read_rules(self.path), updated)
        cleaned, removed = rules.organize_rules_text(updated + text)
        self.assertEqual(cleaned, updated)
        self.assertEqual([r.pattern for r in removed], [("git", "log")])
        self.assertEqual(rules.remove_rule_text(updated + updated, ["git"]), ("", 2))

    def test_only_live_rule_arguments_are_parsed(self):
        untouched = (
            "# prefix_rule(pattern=['git'], decision='forbidden')\n"
            'example = "prefix_rule(pattern=[\'git\'], decision=\'prompt\')"\n'
        )
        block = (
            "prefix_rule(\n"
            "    # pattern=['ignored'], decision='forbidden'\n"
            '    pattern=["git", "decision=\'forbidden\'", "justification=\'oops\'"],\n'
            '    match=["git log"], decision="prompt", justification="看这里 )",\n'
            ")\n"
        )
        text = untouched + block
        (current,) = rules.parse_rules(text)
        self.assertEqual(current.line, 3)
        self.assertEqual(current.pattern, ("git", "decision='forbidden'", "justification='oops'"))
        self.assertEqual(current.decision, "prompt")
        self.assertEqual(current.justification, "看这里 )")
        self.assertEqual(rules.remove_rule_text(text, list(current.pattern)), (untouched, 1))

    def test_invalid_rule_does_not_get_rewritten(self):
        text = "prefix_rule(pattern=['git'], decision=unknown)\n"
        self.path.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(rules.RulesError, "line 1"):
            rules.add_rule(self.path, ["git"], "prompt", None, True)
        self.assertEqual(rules.read_rules(self.path), text)
