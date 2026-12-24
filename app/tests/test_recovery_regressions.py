"""Switch transaction and mirror registration regressions using local fixtures."""
from unittest.mock import patch
import subprocess

from test_codex_switch import Fixture, document, vault, sessions
from test_remote_mcp import MirrorFixture, workspace_cli


class TransactionTests(Fixture):
    def interrupt(self, identity, crash=False):
        target = self.enroll("A")
        source = self.enroll("B")
        original = vault.Vault.stage

        def refresh(store, txn, phase):
            original(store, txn, phase)
            self.live.write_bytes(document(identity, 2))
            if crash:
                raise InterruptedError()

        with patch.object(vault.Vault, "stage", refresh):
            with self.assertRaises(InterruptedError if crash else vault.SwitchError):
                vault.switch_account(target, self.home, False)
        return source, target

    def test_source_refresh_aborts_cleanly(self):
        source, target = self.interrupt("B")
        self.assertFalse(self.intent.exists())
        self.assertEqual(self.live.read_bytes(), document("B", 2))
        self.assertTrue(self.cli("quota", "check", "--local-only")["ok"])
        self.assertTrue(vault.switch_account(target, self.home, False)["ok"])
        self.assertEqual(self.slot(source).read_bytes(), document("B", 2))

    def test_crashed_transaction_returns_source_not_target(self):
        source, _ = self.interrupt("B", crash=True)
        reply = vault.retry_pending(self.home)
        self.assertEqual((reply["daemonStatus"], reply["activeId"]), ("rolled_back", source))
        self.assertFalse(self.intent.exists())

    def test_unrelated_identity_preserves_conflict(self):
        self.interrupt("C")
        with self.assertRaisesRegex(vault.SwitchError, "recovery_conflict"):
            vault.retry_pending(self.home)
        self.assertTrue(self.intent.exists())
        self.assertEqual(self.live.read_bytes(), document("C", 2))

    def test_retry_absent_daemon(self):
        a = self.enroll("A")
        self.enroll("B")
        def runner(message):
            return lambda cmd: subprocess.CompletedProcess(cmd, 1, "", message)
        result = vault.switch_account(a, self.home, daemon_runner=runner("failed"))
        self.assertFalse(result["ok"])
        reply = vault.retry_pending(self.home, runner("daemon not running"))
        self.assertEqual((reply["activeId"], reply["daemonStatus"]), (a, "not_running"))
        self.assertTrue(reply["ok"])
        self.assertFalse(self.intent.exists())

    def test_dead_paused_launcher(self):
        sessions.register_session("gone", None, launcher_pid=98765, child_pid=0, state="paused")
        with patch.object(sessions.os, "kill", side_effect=ProcessLookupError()):
            reply = sessions.discover_sessions(lambda _: [])
        self.assertEqual(reply["sessions"], [])


class MirrorModeTests(MirrorFixture):
    def test_mode_conflict_precedes_refresh(self):
        workspace = self.create()
        args = ["create", "--mirror-root", self.root, "--server-name", "Test",
                "--host", "probe", "--remote-path", self.remote, "--sandbox", "read-only"]
        path = workspace.mirror_dir / ".ferret/binding.json"
        before = path.read_bytes()
        code, reply = self.cli(*args)
        self.assertEqual(code, 1)
        self.assertEqual(reply["error"]["code"], "SANDBOX_CONFLICT")
        self.assertEqual(before, path.read_bytes())
        with patch.object(workspace_cli, "refresh_mirror", return_value={}):
            result = workspace_cli.create_mirror(self.root, "Test", "probe", str(self.remote))
        self.assertTrue(result["reused"])

    def test_existing_read_only_cannot_be_upgraded_by_create(self):
        self.create(sandbox="read-only")
        with patch.object(workspace_cli, "refresh_mirror") as refresh:
            with self.assertRaises(workspace_cli.AgentError) as error:
                workspace_cli.create_mirror(self.root, "Test", "probe", str(self.remote))
            self.assertEqual(error.exception.code, "SANDBOX_CONFLICT")
            refresh.assert_not_called()
