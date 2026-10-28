#!/usr/bin/env python3
"""Behavioral fixtures for exclusion, time boundaries, deduplication, and evidence privacy."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("audit", Path(__file__).resolve().parents[1] / "scripts/audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.since = audit.timestamp("2026-01-02")
        self.until = audit.timestamp("2026-01-03")

    def store(self, name, records, cwd="/work/example"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        records = [{"type": "session", "id": name, "cwd": cwd}] + records
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        return path

    def message(self, identity, role, content, when="2026-01-02T12:00:00Z", **extra):
        return {"type": "message", "id": identity, "timestamp": when,
                "message": {"role": role, "content": content, **extra}}

    def scan(self, **kwargs):
        return audit.audit(self.root, self.since, self.until, **kwargs)

    def test_exclusions_apply_to_encoded_paths_and_header_cwd(self):
        user = self.message("u", "user", "continue")
        self.store("-work-private/one.jsonl", [user])
        self.store("renamed/two.jsonl", [user], cwd="/work/private")
        self.store("-work-public/three.jsonl", [self.message("v", "user", "eta?")])
        result = self.scan(projects=["private"])
        self.assertEqual(result["counts"]["files_excluded_project"], 2)
        self.assertEqual(result["unique_user_messages"], 1)
        self.assertNotIn("bare_continue", result["counts"])
        self.assertEqual(result["counts"]["bare_eta"], 1)
        self.assertFalse(audit.excluded("/work/privateer", ["private"]))

    def test_dates_use_event_time_and_until_is_exclusive(self):
        self.store("project/session.jsonl", [
            self.message("old", "user", "continue", "2026-01-01T23:59:59Z"),
            self.message("start", "user", "continue", "2026-01-02T05:30:00+05:30"),
            self.message("end", "user", "eta?", "2026-01-03T00:00:00Z"),
        ])
        result = self.scan()
        self.assertEqual(result["unique_user_messages"], 1)
        self.assertEqual(result["counts"]["bare_continue"], 1)
        self.assertNotIn("bare_eta", result["counts"])

    def test_duplicate_calls_and_results_do_not_inflate_errors(self):
        call = self.message("a", "assistant", [{"type": "toolCall", "id": "call-1", "name": "edit", "arguments": {}}])
        failure = self.message("r", "toolResult", [{"type": "text", "text": "never displayed; re-read"}], toolCallId="call-1", isError=True)
        self.store("project/original.jsonl", [call, failure])
        self.store("project/copy.jsonl", [call, failure])
        result = self.scan()
        self.assertEqual(result["tool_calls"], {"edit": 1})
        self.assertEqual(result["matched_tool_results"], {"edit": 1})
        self.assertEqual(result["tool_errors"], {"edit": 1})
        self.assertEqual(result["edit_error_classes"], {"unread_or_truncated_anchor": 1})
        self.assertEqual(result["counts"]["duplicate_tool_calls"], 1)

    def test_subagent_briefs_are_not_human_corrections_and_current_audit_is_excluded(self):
        self.store("project/current-audit.jsonl", [self.message("audit", "user", "continue")])
        self.store("project/root/child.jsonl", [
            self.message("brief", "user", "don't use this tool"),
            self.message("child-call", "assistant", [{"type": "toolCall", "id": "c", "name": "bash", "arguments": {"command": "sleep 2"}}]),
        ])
        default = self.scan(excluded_sessions=["current-audit"])
        self.assertEqual(default["tool_calls"], {})
        included = self.scan(excluded_sessions=["current-audit"], include_subagents=True)
        self.assertEqual(included["unique_user_messages"], 0)
        self.assertEqual(included["tool_calls"], {"bash": 1})
        self.assertEqual(included["counts"]["shell_sleep"], 1)

    def test_output_omits_bodies_and_reports_malformed_lines(self):
        path = self.store("project/session.jsonl", [
            self.message("sensitive", "user", "don't use SECRET_SENTINEL"),
            self.message("command", "assistant", [{"type": "toolCall", "id": "shell", "name": "bash", "arguments": {"command": "print SECRET_SENTINEL | head -1"}}]),
        ])
        with path.open("a") as stream:
            stream.write("{unfinished\n")
        result = self.scan()
        self.assertNotIn("SECRET_SENTINEL", json.dumps(result))
        self.assertEqual(result["counts"]["malformed_lines"], 1)
        self.assertEqual(result["counts"]["shell_output_trimming"], 1)
        self.assertEqual(result["evidence"]["correction_candidate"][0]["event_id"], "sensitive")


if __name__ == "__main__":
    unittest.main()
