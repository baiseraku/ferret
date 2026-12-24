"""Isolated backend tests. All identities and usage replies are fictional."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

from scripts.codex_switch import quota_probe, sessions, vault


CLI = Path(vault.__file__).with_name("cli.py")


def document(account, generation=1):
    return json.dumps(dict(auth_mode="chatgpt", tokens=dict(
        account_id="fixture-" + account, access_token="fiction-" + account + str(generation),
        refresh_token="unused-" + str(generation)), unknown={"keep": generation})).encode()


class Fixture(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name)
        self.home = self.root / "codex"
        self.home.mkdir()
        self.live = self.home / "auth.json"
        self.base = self.root / "store"
        self.index = self.base / "accounts.json"
        self.intent = self.base / "switch-intent.json"
        env = patch.dict(os.environ, {
            "HOME": str(self.root), "CODEX_HOME": str(self.home),
            "FERRET_CODEX_VAULT_DIR": str(self.base),
            "FERRET_CODEX_SESSIONS_FILE": str(self.root / "registry.json"),
            "FERRET_CODEX_LAUNCHERS_DIR": str(self.root / "sockets"),
            "HC_TERMINAL_ID": "", "HERDR_PANE_ID": "",
        })
        env.start()
        self.addCleanup(env.stop)

    def enroll(self, name):
        self.live.write_bytes(document(name))
        return vault.enroll_current(name, self.home)["account"]["id"]

    def slot(self, ident):
        return self.base / "snapshots" / (ident + ".auth.json")

    def cli(self, *args):
        proc = subprocess.run([sys.executable, "-B", str(CLI), *args], capture_output=True)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(len(proc.stdout.splitlines()), 1)
        self.assertNotIn(b"fiction-", proc.stdout)
        item = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0 if item["ok"] else 1)
        return item


class VaultTests(Fixture):
    def test_source_changed_before_commit(self):
        target = self.enroll("target")
        self.enroll("source")
        before = self.live.read_bytes()
        with self.assertRaises(vault.SwitchError):
            vault.switch_account(target, restart_daemon=False, expected_source="stale")
        self.assertEqual(before, self.live.read_bytes())

    def test_desktop_queue_command_removed(self):
        self.assertEqual(self.cli("desktop", "recover")["errorCode"], "invalid_arguments")

    def test_metadata_permissions_rename_remove(self):
        first = self.enroll("甲")
        self.assertEqual(self.enroll("甲"), first)
        self.enroll("乙")
        meta = json.loads(self.index.read_bytes())
        self.assertEqual(len(meta["accounts"]), 2)
        key = (self.base / "vault.key").read_bytes()
        self.assertEqual(meta["accounts"][0]["accountKey"],
                         hmac.new(key, "fixture-甲".encode(), hashlib.sha256).hexdigest()[:24])
        self.assertNotIn("fixture-", self.index.read_text())
        for path in (self.base, *self.base.rglob("*")):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)
        self.assertEqual(vault.rename_account(first, "个人")["account"]["label"], "个人")
        for invalid in ("user@example.invalid", "sk-placeholder", "fixture-甲", "unused-1"):
            with self.assertRaises(vault.SwitchError):
                vault.rename_account(first, invalid)
        with self.assertRaisesRegex(vault.SwitchError, "active_account"):
            vault.remove_account(meta["activeId"])
        vault.remove_account(first)
        self.assertFalse(self.slot(first).exists())
        self.assertEqual(len(vault.list_accounts(self.home)["accounts"]), 1)

    def test_remove_after_external_switch(self):
        current = self.enroll("A")
        old = self.enroll("B")
        self.live.write_bytes(document("A"))
        self.assertEqual(self.cli("accounts", "remove", "--id", current)["errorCode"], "active_account")
        self.assertEqual(self.cli("accounts", "remove", "--id", old)["removedId"], old)
        self.assertEqual(json.loads(self.index.read_bytes())["activeId"], current)
        self.assertEqual(self.live.read_bytes(), document("A"))

    def test_atomic_save_and_reverse(self):
        a = self.enroll("A")
        b = self.enroll("B")
        self.live.write_bytes(document("B", 2))

        def restart(args):
            self.assertEqual(args[1:], ["app-server", "daemon", "restart"])
            self.assertEqual(json.loads(self.intent.read_bytes())["phase"], "swapped")
            self.assertNotIn(b"fixture-", self.intent.read_bytes())
            self.assertEqual(self.slot(b).read_bytes(), document("B", 2))
            self.assertEqual(self.live.read_bytes(), document("A"))
            return subprocess.CompletedProcess(args, 1, "", "daemon not running")

        with self.live.open("rb") as old:
            result = vault.switch_account(a, self.home, daemon_runner=restart)
            self.assertEqual(old.read(), document("B", 2))
        self.assertEqual(result["daemonDetail"], "not_running")
        self.assertFalse(self.intent.exists())
        self.assertEqual(stat.S_IMODE(self.live.stat().st_mode), 0o600)
        self.live.write_bytes(document("A", 3))
        vault.switch_account(b, self.home, False)
        self.assertEqual(self.live.read_bytes(), document("B", 2))
        self.assertEqual(self.slot(a).read_bytes(), document("A", 3))

    def test_unregistered_source(self):
        a = self.enroll("A")
        self.live.write_bytes(document("C"))
        vault.switch_account(a, self.home, False)
        extra = vault.list_accounts(self.home)["accounts"][1]
        self.assertEqual(extra["label"], "当前账号")
        self.assertEqual(self.slot(extra["id"]).read_bytes(), document("C"))

    def test_crash_recovery(self):
        a = self.enroll("A")
        b = self.enroll("B")
        actual = vault.Vault.stage
        for phase in ("saved_source", "swapped", "committed"):
            def interrupt(store, txn, name):
                actual(store, txn, name)
                if name == phase:
                    raise InterruptedError
            with patch.object(vault.Vault, "stage", interrupt):
                with self.assertRaises(InterruptedError):
                    vault.switch_account(a, self.home, False)
            self.assertTrue(self.intent.exists())
            state = vault.list_accounts(self.home)
            self.assertFalse(self.intent.exists())
            self.assertEqual(state["activeId"], b if phase == "saved_source" else a)
            vault.switch_account(b, self.home, False)

    def test_crash_after_replace_before_record(self):
        a = self.enroll("A")
        self.enroll("B")
        actual = vault.write

        def interrupt(path, data):
            actual(path, data)
            if path == self.live:
                raise InterruptedError

        with patch.object(vault, "write", interrupt):
            with self.assertRaises(InterruptedError):
                vault.switch_account(a, self.home, False)
        self.assertEqual(vault.list_accounts(self.home)["activeId"], a)
        self.assertFalse(self.intent.exists())

    def test_daemon_retry(self):
        self.assertFalse(vault.pending_status(self.home)["hasPending"])
        self.assertFalse(self.base.exists())
        a = self.enroll("A")
        b = self.enroll("B")
        pid = self.home / "app-server-daemon" / "daemon.pid"
        pid.parent.mkdir()
        pid.write_text(str(os.getpid()))
        failed = vault.switch_account(a, self.home, daemon_runner=lambda cmd:
                                      subprocess.CompletedProcess(cmd, 3, "", "daemon not running"))
        self.assertEqual(failed["daemonStatus"], "failed")
        self.assertFalse(failed["ok"])
        self.assertEqual((failed["fromId"], failed["toId"]), (b, a))
        with vault.locked(self.base / "vault.lock"):
            pending = self.cli("accounts", "pending")
        self.assertTrue(pending["txId"])
        self.assertEqual(pending["stage"], "swapped")
        with self.assertRaisesRegex(vault.SwitchError, "restart_pending"):
            vault.list_accounts(self.home)
        self.live.write_bytes(document("B", 3))
        self.assertEqual(self.cli("accounts", "retry-pending")["errorCode"], "recovery_conflict")
        self.live.write_bytes(document("A", 4))

        def restart(cmd):
            self.assertEqual(self.slot(a).read_bytes(), document("A", 4))
            self.live.write_bytes(document("A", 5))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        result = vault.retry_pending(self.home, restart)
        self.assertTrue(result["daemonRestarted"])
        self.assertEqual(result["activeId"], a)
        self.assertEqual(self.slot(a).read_bytes(), document("A", 5))
        self.assertFalse(self.intent.exists())
        self.assertEqual(result["codexHomeFingerprint"], vault.fingerprint(self.home))

    def test_same_workspace_separate_subjects(self):
        import base64
        for subject in ("one", "two"):
            doc = json.loads(document("shared"))
            body = base64.urlsafe_b64encode(json.dumps(dict(sub=subject)).encode()).decode()
            doc["tokens"]["id_token"] = "header." + body + ".sig"
            self.live.write_text(json.dumps(doc))
            vault.enroll_current("成员", self.home)
        self.assertEqual(len({r["accountKey"] for r in vault.list_accounts()["accounts"]}), 2)

    def test_live_changed_while_restarting(self):
        a = self.enroll("A")
        b = self.enroll("B")

        def mutate(cmd):
            self.live.write_bytes(document("A", 5))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        self.assertTrue(vault.switch_account(a, self.home, daemon_runner=mutate)["ok"])
        self.assertFalse(vault.pending_status(self.home)["hasPending"])
        self.assertEqual(self.live.read_bytes(), document("A", 5))

        def different(cmd):
            self.live.write_bytes(document("C", 7))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with self.assertRaisesRegex(vault.SwitchError, "recovery_conflict"):
            vault.switch_account(b, self.home, daemon_runner=different)
        self.assertEqual(self.live.read_bytes(), document("C", 7))

    def test_lock_and_links(self):
        a = self.enroll("A")
        self.enroll("B")
        with vault.locked(self.base / "vault.lock"):
            with self.assertRaisesRegex(vault.SwitchError, "vault_busy"):
                vault.switch_account(a, self.home, False)
        self.slot(a).chmod(0o644)
        with self.assertRaisesRegex(vault.SwitchError, "unsafe_permissions"):
            vault.switch_account(a, self.home, False)
        self.slot(a).unlink()
        self.slot(a).symlink_to(self.live)
        with self.assertRaises(vault.SwitchError):
            vault.switch_account(a, self.home, False)
        self.assertEqual(self.live.read_bytes(), document("B"))
        self.live.unlink()
        self.live.symlink_to(self.index)
        with self.assertRaises(vault.SwitchError):
            vault.enroll_current("X", self.home)
        link = self.root / "linked"
        link.symlink_to(self.base)
        with patch.dict(os.environ, FERRET_CODEX_VAULT_DIR=str(link)):
            with self.assertRaises(vault.SwitchError):
                vault.list_accounts(self.home)

    def test_cli(self):
        self.live.write_bytes(document("A"))
        a = self.cli("accounts", "enroll", "--label", "A")["activeId"]
        self.assertEqual(self.cli("accounts", "list")["activeId"], a)
        self.assertTrue(self.cli("accounts", "rename", "--id", a, "--label", "新")["ok"])
        b = self.enroll("B")
        self.cli("accounts", "switch", "--to", a, "--no-daemon-restart")
        self.assertTrue(self.cli("accounts", "remove", "--id", b)["ok"])
        for args in (("accounts", "switch"), ("--bad",), ("quota", "check", "--threshold", "nan")):
            self.assertIn("errorCode", self.cli(*args))

    def test_failed_save_never_swaps(self):
        a = self.enroll("A")
        b = self.enroll("B")
        self.live.write_bytes(document("B", 8))
        actual = os.replace

        def fail(source, dest):
            if dest == self.slot(b):
                raise OSError("simulated write failure")
            actual(source, dest)

        with patch.object(os, "replace", fail):
            with self.assertRaises(OSError):
                vault.switch_account(a, self.home, False)
        self.assertFalse(self.intent.exists())
        self.assertEqual(self.live.read_bytes(), document("B", 8))
        self.assertEqual(self.slot(b).read_bytes(), document("B"))
        self.assertFalse(list(self.base.rglob(".stage-*")))


class ProbeTests(Fixture):
    def test_read_only_multi_account(self):
        self.enroll("A")
        self.enroll("B")
        self.live.write_bytes(document("B", 7))
        seen = []

        def get(url, headers, timeout, maximum):
            self.assertEqual(url, "https://chatgpt.com/backend-api/wham/usage")
            seen.append(headers["Authorization"])
            if headers["ChatGPT-Account-Id"] == "fixture-A":
                return 401, b"ignored"
            return 200, json.dumps({"plan_type": "plus", "rate_limit": {
                "primary_window": {"limit_window_seconds": 604800, "used_percent": 90},
                "secondary_window": {"limit_window_seconds": 18000, "used_percent": 90.01,
                                     "reset_at": 1800000000}}}).encode()

        reply = quota_probe.check_quota(self.home, transport=get)
        self.assertCountEqual(seen, ["Bearer fiction-A1", "Bearer fiction-B7"])
        self.assertNotIn("fixture-", json.dumps(reply))
        self.assertEqual(reply["accounts"][0]["errorCode"], "auth_expired")
        self.assertTrue(reply["accounts"][1]["isActive"])
        self.assertEqual([w["isLow"] for w in reply["accounts"][1]["windows"]], [False, True])
        self.assertEqual(len(reply["lowAlerts"]), 1)
        self.assertAlmostEqual(reply["lowAlerts"][0]["rawRemainingPercent"], 9.99)
        self.assertEqual(reply["lowAlerts"][0]["resetsAtEpoch"], 1800000000)
        self.assertEqual(self.live.read_bytes(), document("B", 7))

    def test_unenrolled_first_probe_creates_nothing(self):
        self.live.write_bytes(document("fresh"))
        result = quota_probe.check_quota(transport=lambda *args: (401, b""))
        self.assertEqual(result["accounts"][0]["id"], "__live__")
        self.assertEqual(result["accounts"][0]["errorCode"], "auth_expired")
        self.assertFalse(self.base.exists())

    def test_live_only_alerts(self):
        self.enroll("A")
        self.live.write_bytes(document("B"))
        original = self.index.read_bytes()
        payload = {"rate_limit": {"primary_window": {
            "used_percent": 99, "limit_window_seconds": 604800}}}
        reply = quota_probe.check_quota(transport=lambda *args: (200, json.dumps(payload).encode()))
        self.assertEqual([a["accountId"] for a in reply["lowAlerts"]], ["__live__"])
        self.assertTrue(reply["accounts"][1]["isActive"])
        self.assertTrue(reply["accounts"][0]["windows"][0]["isLow"])
        self.assertEqual(self.index.read_bytes(), original)

    def test_precision(self):
        for used, low in [(90.0001, True), (90, False), (100, True), (101, False)]:
            data = {"rate_limit": {"primary_window": {
                "used_percent": used, "limit_window_seconds": 18000}}}
            self.assertEqual(quota_probe._windows(data, 10)[0]["isLow"], low)

    def test_magpie(self):
        base = "http://127.0.0.1:3425/backend-api/codex"
        config = self.home / "config.toml"
        config.write_text('openai_base_url = "' + base + '?private=x"\n' + "".join(
            '[mcp_servers.m%d]\nurl = "http://127.0.0.1:3425/mcp/run/private"\n' % i
            for i in range(4)))
        for parser in (quota_probe.tomllib, None):
            with patch.object(quota_probe, "tomllib", parser):
                state = quota_probe.magpie_state(self.home)
                self.assertEqual(state["openaiBaseUrl"], base)
                self.assertEqual(state["mcpCountOn3425"], 4)
                self.assertTrue(state["conflictWarning"])
                self.assertNotIn("private", json.dumps(state))
        config.write_text('openai_base_url="http://127.0.0.1:34250"\n')
        self.assertFalse(self.cli("magpie", "status")["magpieState"]["pointsToMagpie3425"])


class DiscoveryTests(Fixture):
    def test_hc(self):
        sid = str(uuid.uuid4())
        sessions.register_session("main", sid, herdr_address="t1", launcher_pid=10, child_pid=11)
        states = {"t1": "idle", "t2": "working", "t3": "idle"}

        def hc(cmd):
            if cmd[1] == "ls":
                return {"terminals": [dict(address=a, state="live", agent="codex")
                                      for a in states] + [dict(address="t4", agent="zsh")]}
            addr = cmd[2]
            return dict(parent="t1" if addr == "t2" else None, state="live",
                        status=dict(app="codex", state=states[addr]),
                        foreground=dict(pid=10 + int(addr[1]), cwd="/example"),
                        screen="hidden-body", argv=["hidden-body"])

        result = sessions.discover_sessions(hc)
        self.assertNotIn("hidden-body", json.dumps(result))
        self.assertEqual(result["blockingCount"], 1)
        self.assertEqual(result["managedRestorableCount"], 1)
        self.assertFalse(result["allIdle"])
        self.assertEqual([s["role"] for s in result["sessions"]],
                         ["managed_main", "helper", "unmanaged_main"])
        states["t2"] = "idle"
        self.assertTrue(sessions.discover_sessions(hc)["allIdle"])
        sessions.register_session("helper", None, herdr_address="t2", launcher_pid=12, child_pid=13)
        managed = sessions.discover_sessions(hc)
        self.assertEqual(managed["managedRestorableCount"], 2)
        self.assertTrue(managed["sessions"][1]["canAutoRestore"])
        other = sessions.discover_sessions(hc, self.root / "other")
        self.assertEqual(other["sessions"][1]["blockingReason"], "CODEX_HOME 不一致")
        states["t2"] = "blocked"
        self.assertFalse(sessions.discover_sessions(hc)["allIdle"])
        sessions.unregister_session("main")
        self.assertEqual(sessions.discover_sessions(hc)["managedRestorableCount"], 0)

    def test_missing_id_without_hc_binary(self):
        binary = self.root / ".local/bin/hc"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        sessions.register_session("test", None, herdr_address="t1", launcher_pid=os.getpid(), child_pid=5)

        def runner(args):
            self.assertEqual(args[0], "hc")
            if args[1] == "ls":
                return [dict(agent="codex", address="t1")]
            return dict(status="idle", foreground={"pid": os.getpid()})

        with patch.dict(os.environ, PATH=""):
            item, = sessions.discover_sessions(runner)["sessions"]
            self.assertTrue(item["canAutoRestore"])
            self.assertIsNone(item["blockingReason"])
            self.assertEqual((item["instanceId"], item["childPid"]), ("test", 5))
            other = sessions.discover_sessions(runner, self.root / "other")
            self.assertEqual(other["sessions"][0]["blockingReason"], "CODEX_HOME 不一致")

    def test_unavailable(self):
        def missing(cmd):
            raise FileNotFoundError
        result = sessions.discover_sessions(missing)
        self.assertFalse(result["hcAvailable"])
        self.assertFalse(result["allIdle"])
