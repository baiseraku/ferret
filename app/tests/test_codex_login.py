"""Isolated NDJSON login tests. Real OAuth start/cancel is explicitly opt-in."""
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from scripts.codex_switch import login_flow, vault


CLI = Path(login_flow.__file__).with_name("cli.py")
MOCK = r'''
import json
import os
from pathlib import Path
import stat
import sys
import time

root = Path(os.environ["TEST_ROOT"])
mode = os.environ["TEST_MODE"]
home = Path(os.environ["CODEX_HOME"])
assert Path.cwd() == home == Path.home()
assert stat.S_IMODE(home.stat().st_mode) == 0o700
assert sys.argv[1:] == ["app-server", "--listen", "stdio://"]
config = (home / "config.toml").read_text()
assert 'cli_auth_credentials_store = "file"' in config
assert "check_for_update_on_startup = false" in config
assert "[analytics]\nenabled = false" in config
assert "OPENAI_API_KEY" not in os.environ
(root / "temporary").write_text(str(home))
print("private-upstream-message", file=sys.stderr, flush=True)

def get(method):
    req = json.loads(sys.stdin.readline())
    assert req["method"] == method
    return req

def send(value):
    print(json.dumps(value), flush=True)

def completed(ok, ident="login-1"):
    send(dict(method="account/login/completed", params=dict(
        success=ok, loginId=ident, error="private-upstream-message")))

init = get("initialize")
client = init["params"]["clientInfo"]
assert client["name"] == "ferret" and client["version"] == "1.0.1"
send(dict(id=init["id"], result={}))
assert "id" not in get("initialized")
start = get("account/login/start")
assert start["params"] == dict(type="chatgpt")
if mode == "start_failure":
    send(dict(id=start["id"], error={"message": "private-upstream-message"}))
    sys.exit()
if mode == "early_exit":
    sys.exit(9)
url = "https://auth.openai.com/oauth/authorize?state=fiction"
if mode == "invalid_url":
    url = "https://auth.openai.com@other.invalid/oauth/authorize"
send(dict(id=start["id"], result=dict(type="chatgpt", authUrl=url, loginId="login-1")))
send(dict(method="account/updated", params={"message": "private-upstream-message"}))
completed(False, "irrelevant")
if mode in ("cancel", "timeout", "invalid_url"):
    cancel = get("account/login/cancel")
    assert cancel["params"] == {"loginId": "login-1"}
    (root / "canceled").touch()
    send(dict(id=cancel["id"], result={"status": "canceled"}))
elif mode == "failure":
    completed(False)
elif mode == "missing_auth":
    completed(True)
else:
    while not (root / "continue").exists():
        time.sleep(.02)
    value = dict(auth_mode="chatgpt", tokens=dict(account_id="example-workspace",
                 access_token="fiction-access", refresh_token="fiction-refresh"),
                 extra={"future": True})
    (home / "auth.json").write_text(json.dumps(value))
    completed(True)
sys.stdin.read()
'''


class LoginTests(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        self.home = self.root / "untouched"
        self.home.mkdir()
        (self.home / "auth.json").write_bytes(b"original")
        self.vault = self.root / "vault"
        self.mock = self.root / "mock-codex"
        self.mock.write_text("#!" + sys.executable + "\n" + MOCK, encoding="utf-8")
        self.mock.chmod(0o700)
        trap = self.root / "open"
        trap.write_text('#!/bin/sh\ntouch "$TEST_ROOT/browser-called"\nexit 1\n')
        trap.chmod(0o700)
        self.env = dict(HOME=str(self.root), CODEX_HOME=str(self.home),
                        FERRET_CODEX_VAULT_DIR=str(self.vault), TEST_ROOT=str(self.root),
                        FERRET_CODEX_BIN=str(self.mock), OPENAI_API_KEY="fake",
                        PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        BROWSER=str(trap), TMPDIR=str(self.root), LANG="en_US.UTF-8")

    def start(self, mode, timeout=15, binary=None, ident=None):
        env = dict(self.env, TEST_MODE=mode)
        if binary:
            env["FERRET_CODEX_BIN"] = binary
        target = ["--id", ident] if ident is not None else ["--label", "工作"]
        self.before = self.vault_files()
        self.live = (self.home / "auth.json").read_bytes()
        self.proc = subprocess.Popen(
            [sys.executable, "-B", str(CLI), "accounts", "login", *target,
             "--timeout", str(timeout)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, cwd=self.root, bufsize=0)
        self.addCleanup(self.close_process, self.proc)

    def close_process(self, proc=None):
        proc = proc or self.proc
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)
        proc.stdout.close()
        proc.stderr.close()

    def event(self):
        with selectors.DefaultSelector() as selector:
            selector.register(self.proc.stdout, selectors.EVENT_READ)
            if not selector.select(20):
                self.fail("Login event timeout")
        line = self.proc.stdout.readline()
        if not line:
            self.fail("Missing login event")
        for value in (b"fiction-access", b"fiction-refresh", b"example-workspace",
                      b"private-upstream-message"):
            if value in line:
                self.fail("Private data in login output")
        try:
            return json.loads(line)
        except ValueError:
            self.fail("Invalid NDJSON")

    def check_link(self):
        first = self.event()
        if first.get("event") != "auth_url":
            self.fail("No login URL: " + str(first.get("errorCode")))
        self.assertTrue(bool(first.get("loginId")))
        url = urlsplit(first["authUrl"])
        self.assertTrue(url.scheme == "https" and url.netloc == "auth.openai.com" and bool(url.path))
        self.assertFalse((self.root / "browser-called").exists())

    def vault_files(self):
        return {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}

    def finish(self, code=None, renewed_active=False):
        result = self.event()
        self.assertEqual(result.get("event"), "completed")
        temp = self.root / "temporary"
        if temp.exists():
            self.assertFalse(Path(temp.read_text()).exists())
        self.assertFalse(any(self.root.glob("ferret-login-*")))
        self.assertEqual(self.proc.wait(timeout=6), 1 if code else 0)
        self.assertFalse(self.proc.stdout.read())
        self.assertFalse(self.proc.stderr.read())
        self.assertEqual(result["ok"], not code)
        if code:
            self.assertEqual(result["errorCode"], code)
            self.assertTrue(result["error"])
            self.assertEqual(self.vault_files(), self.before)
            if not self.before:
                self.assertFalse(self.vault.exists())
        if not renewed_active:
            self.assertEqual((self.home / "auth.json").read_bytes(), self.live)
        self.assertEqual(list(self.home.iterdir()), [self.home / "auth.json"])
        self.assertFalse((self.root / "browser-called").exists())
        return result

    def test_success(self):
        self.start("success")
        self.check_link()
        self.assertIsNone(self.proc.poll())
        self.assertFalse(self.vault.exists())
        (self.root / "continue").touch()
        account = self.finish()["account"]
        self.assertEqual(account["label"], "工作")
        meta = json.loads((self.vault / "accounts.json").read_bytes())
        self.assertEqual(meta["accounts"], [account])
        slot = self.vault / "snapshots" / (account["id"] + ".auth.json")
        self.assertEqual(stat.S_IMODE(slot.stat().st_mode), 0o600)
        self.assertTrue(json.loads(slot.read_bytes())["extra"]["future"])

    def seed_account(self, workspace="example-workspace", active=False):
        live = self.home / "auth.json"
        def credentials(account):
            return json.dumps(dict(tokens=dict(account_id=account, access_token="expired"))).encode()
        live.write_bytes(credentials(workspace))
        response = subprocess.check_output(
            [sys.executable, "-B", str(CLI), "accounts", "enroll", "--label", "原名称"],
            cwd=self.root, env=self.env)
        row = json.loads(response)["account"]
        if not active:
            live.write_bytes(credentials("another-account"))
        self.slot = self.vault / "snapshots" / (row["id"] + ".auth.json")
        return row

    def test_relogin(self):
        row = self.seed_account()
        self.start("success", ident=row["id"])
        self.check_link()
        self.assertEqual(self.vault_files(), self.before)
        (self.root / "continue").touch()
        updated = self.finish()["account"]
        self.assertEqual(updated, dict(row, updatedAt=updated["updatedAt"]))
        self.assertEqual(json.loads((self.vault / "accounts.json").read_bytes())["accounts"], [updated])
        self.assertEqual(json.loads(self.slot.read_bytes())["tokens"]["access_token"], "fiction-access")
        self.assertEqual(stat.S_IMODE(self.slot.stat().st_mode), 0o600)

    def test_relogin_active(self):
        row = self.seed_account(active=True)
        self.start("success", ident=row["id"])
        self.check_link()
        (self.root / "continue").touch()
        self.assertEqual(self.finish(renewed_active=True)["account"]["id"], row["id"])
        self.assertNotEqual(self.slot.read_bytes(), self.live)
        self.assertEqual((self.home / "auth.json").read_bytes(), self.slot.read_bytes())

    def test_relogin_live_write_failed(self):
        row = self.seed_account(active=True)
        live = self.home / "auth.json"
        original = live.read_bytes()
        before = self.vault_files()
        write = vault.write

        def fail_live(path, data):
            if path == live:
                raise OSError("cannot save")
            write(path, data)

        with patch.dict(os.environ, self.env), patch.object(vault, "write", fail_live):
            with vault.probe_vault() as store:
                state = login_flow.target_state(store, row["id"])
            with self.assertRaisesRegex(OSError, "cannot save"):
                login_flow.renew(row["id"], state, original.replace(b"expired", b"renewed"))
        self.assertEqual(live.read_bytes(), original)
        self.assertEqual(self.vault_files(), before)

    def test_relogin_missing_snapshot(self):
        row = self.seed_account()
        self.slot.unlink()
        self.start("success", ident=row["id"])
        self.check_link()
        (self.root / "continue").touch()
        self.assertEqual(self.finish()["account"]["id"], row["id"])
        self.assertTrue(self.slot.is_file())

    def test_relogin_wrong_identity(self):
        row = self.seed_account("original-workspace")
        self.start("success", ident=row["id"])
        self.check_link()
        (self.root / "continue").touch()
        self.finish("account_mismatch")

    def test_relogin_interrupted(self):
        row = self.seed_account()
        self.start("cancel", ident=row["id"])
        self.check_link()
        self.proc.terminate()
        self.finish("canceled")

    def test_relogin_concurrent_change(self):
        row = self.seed_account(active=True)
        self.start("success", ident=row["id"])
        self.check_link()
        self.live = self.live.replace(b"expired", b"rotated")
        (self.home / "auth.json").write_bytes(self.live)
        (self.root / "continue").touch()
        self.finish("credentials_changed")

    def test_relogin_removed_during_authorization(self):
        row = self.seed_account()
        # A previously active row stays protected until a new active account is registered.
        subprocess.check_output([sys.executable, "-B", str(CLI), "accounts", "enroll", "--label", "当前"],
                                cwd=self.root, env=self.env)
        self.start("success", ident=row["id"])
        self.check_link()
        subprocess.check_output([sys.executable, "-B", str(CLI), "accounts", "remove", "--id", row["id"]],
                                cwd=self.root, env=self.env)
        self.before = self.vault_files()
        (self.root / "continue").touch()
        self.finish("account_not_found")

    def test_cancel_signals(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(sig=sig):
                self.start("cancel")
                self.check_link()
                self.proc.send_signal(sig)
                self.assertEqual(self.finish("canceled")["error"], "已取消登录")
                (self.root / "canceled").unlink()
                self.close_process()

    def test_timeout(self):
        self.start("timeout", timeout=1.5)
        self.check_link()
        self.finish("canceled")
        self.assertTrue((self.root / "canceled").exists())

    def test_failure_redaction(self):
        for mode, code in (("failure", "login_failed"), ("start_failure", "login_failed"),
                           ("missing_auth", "enroll_failed"), ("early_exit", "server_failed"),
                           ("invalid_url", "invalid_login_url")):
            with self.subTest(mode=mode):
                self.start(mode)
                if mode in ("failure", "missing_auth"):
                    self.check_link()
                self.finish(code)
                self.close_process()

    @unittest.skipUnless(os.getenv("FERRET_TEST_REAL_CODEX_LOGIN") == "1",
                         "requires an explicit local OAuth start/cancel smoke test")
    def test_real_start_cancel(self):
        binary = shutil.which("codex")
        self.assertTrue(binary)
        self.start("real", binary=binary)
        self.check_link()
        self.proc.terminate()
        self.finish("canceled")
