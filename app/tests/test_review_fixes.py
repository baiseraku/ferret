"""Regression tests for the 2026-12-20 review. Never contact a real host."""
import json
import subprocess
import sys
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from test_codex_switch import Fixture, sessions
from remote_mcp import binding, cache_ops, mirror_docs, remote_ops, server, ssh_gate, ssh_pool


class MirrorReview(MirrorFixture):
    def test_batch_and_concurrent_edit(self):
        for name in mirror_docs.DOC_NAMES:
            (self.remote / name).write_text("upstream")
        workspace = self.create()
        with patch.object(ssh_pool, "run_ssh", wraps=ssh_pool.run_ssh) as ssh:
            mirror_docs.refresh_docs(workspace)
            self.assertEqual(ssh.call_count, 1)
        path = workspace.mirror_dir / "AGENTS.md"

        def concurrent(*args):
            with binding.directory_lock(workspace.mirror_dir / ".ferret"):
                path.write_text("concurrent edit")
            return dict.fromkeys(mirror_docs.DOC_NAMES, "new")

        with patch.object(remote_ops, "documents", side_effect=concurrent):
            with self.assertRaisesRegex(ValueError, "已修改"):
                mirror_docs.refresh_docs(workspace)
        self.assertEqual(path.read_text(), "concurrent edit")

    def test_no_command_or_oversized_requests(self):
        workspace = self.create()
        with patch.object(remote_ops, "_request") as request:
            for background in (False, True):
                with self.assertRaises(PermissionError):
                    remote_ops.remote_exec(workspace, "pwd", background=background)
            with self.assertRaises(PermissionError):
                remote_ops.remote_job(workspace, "kill", "fixture")
            for args in ({"max_bytes": 2097153}, {"offset": 1000001}, {"limit": 100001}):
                with self.assertRaises(ValueError):
                    remote_ops.remote_read(workspace, "test", **args)
            for args in ({"max_matches": 1001}, {"timeout": 61}):
                with self.assertRaises(ValueError):
                    remote_ops.remote_search(workspace, "test", **args)
            request.assert_not_called()

    def test_invalid_document_does_not_block_other_files(self):
        workspace = self.create()
        (workspace.cache_dir / "AGENTS.md").write_text(mirror_docs.BEGIN + "\n")
        (workspace.cache_dir / "other").write_text("ok")
        result = cache_ops.cache_push(workspace, ["AGENTS.md", "other"], force=True)
        self.assertEqual(result["conflicts"][0]["reason"], "invalid-instruction-document")
        self.assertFalse((self.remote / "AGENTS.md").exists())
        self.assertEqual((self.remote / "other").read_text(), "ok")

    def test_cooldown_is_structured(self):
        workspace = self.create()
        args = dict(name="remote_read", arguments=dict(workspace=str(workspace.mirror_dir), path="x"))
        with patch.object(remote_ops, "_request", side_effect=ssh_gate.CooldownError("wait")):
            reply = server.tool_result(args, [], self.state)
        self.assertEqual(reply["structuredContent"]["code"], "SSH_COOLDOWN")

    def test_timeout_shared_between_attempts(self):
        busy = subprocess.CompletedProcess([], 255, b"", b"mux_client_request_session: session request failed")
        good = subprocess.CompletedProcess([], 0, b"", b"")
        with patch.object(ssh_pool, "_run", side_effect=[busy, good]) as run, \
             patch.object(ssh_pool.time, "monotonic", side_effect=[100, 108]):
            ssh_pool._session("host", self.state / "socket", "test", b"", 10, None, True)
        self.assertEqual(run.call_args.args[2], 2)


class LocalReview(Fixture):
    def test_dashboard_error_reply(self):
        result = subprocess.run([sys.executable, "-IB", str(REPO / "scripts/codex_mcp/dashboard.py")],
                                input=b"invalid-input", capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["errorCode"], "invalid_request")
        self.assertEqual(result.stderr, b"")

    def test_dead_session_cleanup_preserves_new_generation(self):
        sessions.register_session("fixture", None, launcher_pid=98765, child_pid=0, state="paused")
        old = sessions.lookup("fixture")
        sessions.register_session("fixture", None, launcher_pid=98766, child_pid=0, state="paused")
        sessions.unregister_session("fixture", expected=old)
        self.assertEqual(sessions.lookup("fixture")["launcherPid"], 98766)
        with patch.object(sessions.os, "kill", side_effect=ProcessLookupError()):
            sessions.discover_sessions(lambda _: [])
        self.assertFalse(sessions.lookup("fixture"))
