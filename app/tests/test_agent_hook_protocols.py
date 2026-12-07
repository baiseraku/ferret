"""Run each native Hook protocol against isolated mirror metadata."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


HOOK = Path(__file__).resolve().parents[2] / "scripts/remote_plugin/hooks/hook_guard.py"


class AgentHookTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.mirror = self.root / "mirror"
        self.cache = self.mirror / "cache"
        self.cache.mkdir(parents=True)
        self.control = self.mirror / ".ferret"
        self.control.mkdir()
        self.info = {"version": 1, "id": "one", "name": "Mirror", "serverName": "Test server",
                     "probeHost": "fixture", "remotePath": "/remote/work", "sandbox": "workspace-write",
                     "createdAt": "2026-12-05T07:00:00Z"}
        self.canonical = self.control / "binding.json"
        self.legacy = self.control / "meta.json"
        self.canonical.write_text(json.dumps(self.info))

    def run_hook(self, client, payload):
        arguments = [sys.executable, "-B", str(HOOK)]
        if client:
            arguments += ["--client", client]
        result = subprocess.run(arguments, input=json.dumps(payload), cwd=self.cache,
                                capture_output=True, text=True, check=True, timeout=5)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout) if result.stdout else None

    def hook(self, client, tool=None, *, cwd=None, **inputs):
        event = "PreToolUse" if tool else "SessionStart"
        payload = {"cwd": str(cwd if cwd is not None else self.mirror), "hook_event_name": event,
                   "tool_name": tool, "tool_input": inputs}
        if client == "zcode":
            payload.update(hookEventName=event, toolName=tool, toolInput=inputs)
        result = self.run_hook(client, payload)
        return result["hookSpecificOutput"] if result else None

    def assert_denies(self, response, tool):
        self.assertIsNotNone(response)
        self.assertEqual(response["hookEventName"], "PreToolUse")
        self.assertEqual(response["permissionDecision"], "deny")
        self.assertIn(tool, response["permissionDecisionReason"])

    def test_explicit_minimax_native_tools(self):
        self.assertIsNone(self.hook("minimax", "bash", command="ls .."))
        self.assertIsNone(self.hook("minimax", "bash", command="hc ls --table"))
        self.assert_denies(self.hook("minimax", "write", path="AGENTS.md"), "remote_write")
        self.assert_denies(self.hook("minimax", "edit", file_path="AGENTS.md"), "remote_edit")
        self.assertIsNone(self.hook("minimax", "edit", file_path="cache/note.md"))

    def test_zcode_uses_native_envelope_with_both_field_spellings(self):
        self.assertIsNone(self.hook("zcode", "Bash", command="git status"))
        self.assertIsNone(self.hook("zcode", "Bash", command="hc wait --children all"))
        self.assert_denies(self.hook("zcode", "Edit", file_path="AGENTS.md"), "remote_edit")
        payload = {"cwd": str(self.mirror), "hookEventName": "PreToolUse",
                   "toolName": "Write", "toolInput": {"file_path": "AGENTS.md"}}
        reply = self.run_hook("zcode", payload)
        self.assert_denies(reply["hookSpecificOutput"], "remote_write")

    def test_codex_shell_and_apply_patch(self):
        self.assertIsNone(self.hook("codex", "Bash", workdir=str(self.root), command="ls cache"))
        self.assertIsNone(self.hook("codex", "Bash", command='hc run --bg --name r reviewer "check $HC_TERMINAL_ID"'))
        patches = ("*** Update File: AGENTS.md\n@@\n-existing\n+replacement",
                   "*** Add File: cache/report.md\n+local\n*** Delete File: CLAUDE.md",
                   "*** Update File: cache/report.md\n*** Move to: moved.md\n@@\n-local\n+replacement")
        for chunk in patches:
            with self.subTest(chunk=chunk):
                patch = f"*** Begin Patch\n{chunk}\n*** End Patch"
                self.assert_denies(self.hook("codex", "apply_patch", command=patch), "remote_edit")
        patch = "*** Begin Patch\n*** Add File: cache/report.md\n+local\n*** End Patch"
        self.assertIsNone(self.hook("codex", "apply_patch", command=patch))
        self.assert_denies(self.hook("codex", "apply_patch", command="invalid"), "remote_edit")

    def test_project_gate_and_session_context(self):
        for client in ("codex", "minimax", "zcode", None):
            with self.subTest(client=client):
                self.assertIn("fixture:/remote/work", self.hook(client, cwd=self.cache)["additionalContext"])
                self.assertIsNone(self.hook(client, cwd=self.root))
                self.assertIsNone(self.hook(client, cwd="relative"))
                self.assertIsNone(self.run_hook(client, {"hook_event_name": "SessionStart"}))

    def test_accepts_matching_markers_and_legacy_only(self):
        self.legacy.write_text(json.dumps(self.info))
        self.assertIsNotNone(self.hook("minimax"))
        self.canonical.unlink()
        self.assertIsNotNone(self.hook("codex"))

    def test_conflicting_or_malformed_markers_are_inactive(self):
        self.legacy.write_text(json.dumps({**self.info, "probeHost": "other"}))
        self.assertIsNone(self.hook("minimax"))
        self.legacy.write_text(json.dumps(self.info))
        self.canonical.write_text("{")
        self.assertIsNone(self.hook("codex"))

    def test_invalid_nested_marker_does_not_hide_mirror(self):
        nested = self.cache / ".ferret"
        patch = "*** Begin Patch\n*** Update File: ../AGENTS.md\n@@\n-a\n+b\n*** End Patch"
        nested.write_text("not a directory")
        self.assert_denies(self.hook("codex", "apply_patch", cwd=self.cache, command=patch), "remote_edit")
        nested.unlink()
        nested.symlink_to(nested)
        self.assert_denies(self.hook("codex", "apply_patch", cwd=self.cache, command=patch), "remote_edit")
        nested.unlink()
        nested.mkdir()
        (nested / "binding.json").write_text("{")
        self.assert_denies(self.hook("codex", "apply_patch", cwd=self.cache, command=patch), "remote_edit")

    def test_mirror_guard_applies_at_any_depth(self):
        deep = self.cache.joinpath(*(["folder"] * 15))
        deep.mkdir(parents=True)
        root_patch = f"*** Begin Patch\n*** Add File: {self.mirror / 'x.py'}\n+1\n*** End Patch"
        cache_patch = "*** Begin Patch\n*** Add File: note.md\n+1\n*** End Patch"
        self.assert_denies(self.hook("codex", "apply_patch", cwd=deep, command=root_patch), "remote_edit")
        self.assertIsNone(self.hook("codex", "apply_patch", cwd=deep, command=cache_patch))

    def test_binding_symlink_does_not_read_target_or_fall_back(self):
        target = self.root / "outside"
        self.canonical.rename(target)
        self.canonical.symlink_to(target)
        self.legacy.write_text(json.dumps(self.info))
        self.assertIsNone(self.hook("zcode"))
        self.canonical.unlink()
        self.control.rename(self.root / "control")
        self.control.symlink_to(self.root / "control", target_is_directory=True)
        self.assertIsNone(self.hook("zcode"))
