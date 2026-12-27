"""Exercise the web subcommand with disposable rules on an ephemeral local port."""

import json
import os
import select
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "codex-prefix-rule.py"
HEADER = "# 保留此注释\nother_setting = 'leave alone'\n"
STATUS = "prefix_rule(pattern=['git', 'status'], decision='allow')\n"
FORCE = "prefix_rule(pattern=['git', 'push', '--force'], decision='forbidden')\n"
PARENT = "prefix_rule(pattern=['git'], decision='prompt')\n"


class WebTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.rules"
        self.cli = [sys.executable, "-B", str(SCRIPT), "--file", str(self.path)]
        self.env = dict(os.environ, CODEX_HOME=temp.name)
        server = subprocess.Popen(
            [*self.cli, "web", "--port", "0"], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(server.communicate, timeout=5)
        self.addCleanup(server.terminate)
        self.assertTrue(select.select([server.stdout], [], [], 5)[0], "server startup timed out")
        self.origin = server.stdout.readline().strip().rstrip("/")
        if not self.origin:
            self.fail(server.stderr.read())
        self.assertRegex(self.origin, r"^http://127\.0\.0\.1:\d+$")
        self.host = self.origin.removeprefix("http://")
        self.initial = self.request("rules")

    def request(self, endpoint, body=None, *, status=200, headers=None):
        payload = json.dumps(body).encode() if body is not None else None
        defaults = {}
        if payload:
            defaults = {
                "Origin": self.origin,
                "Content-Type": "application/json",
                "X-Rules-Token": self.initial["token"],
            }
        conn = HTTPConnection(self.host, timeout=15)
        try:
            conn.request("POST" if payload else "GET", "/api/" + endpoint,
                         payload, defaults | (headers or {}))
            response = conn.getresponse()
            data = response.read().decode()
            self.assertEqual(response.status, status, data)
            return json.loads(data)
        finally:
            conn.close()

    def test_create_edit_and_remove_quoted_prefix(self):
        self.assertEqual(self.initial["path"], str(self.path))
        self.assertEqual(self.initial["rules"], [])
        create = dict(action="add", command="git -C 'my repo' status", decision="allow",
                      version=self.initial["version"])
        preview = self.request("preview", create)
        self.assertFalse(self.path.exists())
        result = self.request("apply", create)
        self.assertEqual(result["rules"], preview["added"])
        rule, = result["rules"]
        self.assertEqual(rule["pattern"], ["git", "-C", "my repo", "status"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        edit = dict(action="edit", original=rule["command"], command="git push",
                    decision="prompt", justification="先确认", version=result["version"])
        preview = self.request("preview", edit)
        self.assertEqual(preview["removed"], [rule])
        result = self.request("apply", edit)
        changed, = result["rules"]
        self.assertEqual(changed["command"], "git push")
        self.assertEqual(changed["decision"], "prompt")
        self.assertEqual(changed["justification"], "先确认")
        listing = subprocess.check_output([*self.cli, "list"], env=self.env, text=True, timeout=5)
        self.assertIn("prompt", listing)
        self.assertIn("git push; 先确认", listing)
        result = self.request("apply", dict(action="remove", command="git push",
                                             version=result["version"]))
        self.assertEqual(result["rules"], [])
        self.assertEqual(self.path.read_text(), "")

    def test_preview_parent_rule_and_preserve_other_content(self):
        self.path.write_text(HEADER + STATUS + FORCE)
        self.path.chmod(0o640)
        create = dict(action="add", command="git", decision="prompt",
                      version=self.request("rules")["version"])
        preview = self.request("preview", create)
        self.assertEqual([r["command"] for r in preview["removed"]], ["git status"])
        self.assertEqual(self.path.read_text(), HEADER + STATUS + FORCE)
        current = self.request("apply", create)
        self.assertEqual(self.path.read_text(), HEADER + FORCE + PARENT)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        covered = dict(create, command="git log", version=current["version"])
        preview = self.request("preview", covered)
        self.assertTrue(preview["warning"])
        self.assertEqual(preview["added"], [])
        self.assertEqual(preview["removed"], [])

    def test_organize_reports_and_removes_only_covered_descendants(self):
        self.path.write_text(HEADER + STATUS + PARENT + FORCE)
        state = self.request("rules")
        self.assertEqual([r["redundant"] for r in state["rules"]], [True, False, False])
        data = dict(action="organize", version=state["version"])
        preview = self.request("preview", data)
        self.assertEqual([r["line"] for r in preview["removed"]], [3])
        self.assertEqual(self.path.read_text(), HEADER + STATUS + PARENT + FORCE)
        self.request("apply", data)
        self.assertEqual(self.path.read_text(), HEADER + PARENT + FORCE)

    def test_external_change_after_preview_is_preserved(self):
        data = dict(action="add", command="git", decision="prompt", version=self.initial["version"])
        self.request("preview", data)
        self.path.write_text(STATUS)
        self.request("apply", data, status=409)
        self.assertEqual(self.path.read_text(), STATUS)

    def test_rejected_edits_leave_file_unchanged(self):
        self.path.write_text(STATUS + FORCE)
        version = self.request("rules")["version"]
        for command in ("git status", "git '", ""):
            with self.subTest(command=command):
                data = dict(action="edit", original="git push --force", command=command,
                            decision="allow", version=version)
                self.request("apply", data, status=400)
                self.assertEqual(self.path.read_text(), STATUS + FORCE)

    def test_source_and_example_fields_are_preserved(self):
        source = "prefix_rule(\n pattern=['git'],\n match=['git log'], not_match=['ls'],\n)"
        self.path.write_text(HEADER + source)
        state = self.request("rules")
        rule, = state["rules"]
        self.assertEqual(rule["source"], source)
        self.assertEqual(rule["decision"], "allow")
        data = dict(action="edit", original="git", command="git", decision="prompt",
                    version=state["version"])
        for endpoint in ("preview", "apply"):
            self.assertIn("附加字段", self.request(endpoint, data, status=400)["error"])
        self.assertEqual(self.path.read_text(), HEADER + source)
        removed = self.request("preview", dict(data, action="remove"))["removed"]
        self.assertEqual(removed, [rule])

    def test_invalid_rules_do_not_get_rewritten(self):
        bad = STATUS + "prefix_rule(pattern=['missing end']"
        self.path.write_text(bad)
        self.request("rules", status=400)
        self.request("apply", dict(action="organize", version=self.initial["version"]), status=409)
        self.assertEqual(self.path.read_text(), bad)

    def test_static_page_and_local_assets(self):
        for path, mime, marker in [
            ("/", "text/html", "授权规则"), ("/app.js", "text/javascript", "preview"),
            ("/style.css", "text/css", "#rows"), ("/logo.svg", "image/svg+xml", "<svg"),
        ]:
            with self.subTest(path=path):
                conn = HTTPConnection(self.host, timeout=5)
                try:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_type(), mime)
                    self.assertIn(marker, response.read().decode())
                finally:
                    conn.close()

    def test_duplicate_prefixes_and_multiline_arguments(self):
        self.path.write_text(STATUS + STATUS.replace("allow", "prompt"))
        data = dict(action="edit", original="git status", command="git log 'one\ntwo'",
                    decision="allow", version=self.request("rules")["version"])
        preview = self.request("preview", data)
        self.assertEqual([r["line"] for r in preview["removed"]], [1, 2])
        result = self.request("apply", data)
        self.assertEqual(result["rules"], preview["added"])
        self.assertEqual(result["rules"][0]["pattern"], ["git", "log", "one\ntwo"])

    def test_request_must_come_from_the_local_ui(self):
        data = dict(action="add", command="git", decision="prompt", version=self.initial["version"])
        for headers in ({"Host": "example.invalid"}, {"Origin": "https://example.invalid"},
                        {"X-Rules-Token": ""}):
            with self.subTest(headers=headers):
                self.request("apply", data, headers=headers, status=403)
        self.request("apply", data, headers={"Content-Type": "text/plain"}, status=415)
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(shutil.which("codex"), "requires codex execpolicy check")
    def test_check_runs_only_the_policy_evaluator(self):
        marker = self.path.parent / "must stay absent"
        self.path.write_text("prefix_rule(pattern=['touch'], decision='prompt')\n")
        result = self.request("check", {"command": shlex.join(["touch", str(marker)])})
        self.assertFalse(marker.exists())
        self.assertEqual(result["decision"], "prompt")
        self.assertEqual(result["matchedRules"][0]["prefixRuleMatch"]["matchedPrefix"], ["touch"])
        self.request("check", {"command": "touch x", "version": self.initial["version"]}, status=409)
