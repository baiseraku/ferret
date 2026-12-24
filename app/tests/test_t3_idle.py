"""Protocol and lifecycle checks with inert stdio peers and synthetic identities."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.codex_switch import t3_idle

ROOT = Path(__file__).resolve().parents[2]


class T3IdleTests(unittest.TestCase):
    def setUp(self):
        self.state = t3_idle.Activity()
        self.send(True, "initialized")

    def send(self, incoming, method, **params):
        self.state.observe(incoming, json.dumps(dict(method=method, params=params)))

    def turn(self, thread, phase):
        self.send(False, "turn/" + phase, threadId=thread, turn=dict(id="turn" + thread))

    def test_concurrent(self):
        self.assertFalse(self.state.idle)
        for name in ("first", "other"):
            self.turn(name, "started")
        self.turn("first", "completed")
        self.assertFalse(self.state.idle)
        self.turn("other", "completed")
        self.assertTrue(self.state.idle)

    def test_usage_limit_waits_for_final_notification(self):
        # An earlier successful turn already made the server eligible for retirement.
        self.turn("previous", "completed")
        self.send(False, "thread/status/changed", threadId="t", status=dict(type="active"))
        self.turn("t", "started")
        self.send(False, "thread/status/changed", threadId="t", status=dict(type="systemError"))
        error = dict(codexErrorInfo="usageLimitExceeded")
        self.send(False, "error", threadId="t", error=error, willRetry=False)
        self.assertFalse(self.state.idle)
        self.send(False, "turn/completed", threadId="t",
                  turn=dict(id="turnt", status="failed", error=error))
        self.assertTrue(self.state.idle)

    def test_start_rpc_error_allows_retirement(self):
        self.assertFalse(self.state.idle)
        self.state.observe(True, '{"method":"turn/start","id":1,"params":{"threadId":"t"}}')
        self.assertFalse(self.state.idle)
        self.state.observe(False, '{"id":1,"error":{"code":-32000,"message":"usage limit"}}')
        self.assertTrue(self.state.idle)

    def test_start_before_notification(self):
        self.turn("first", "completed")
        self.state.observe(True, '{"method":"turn/start","id":1,"params":{"threadId":"new"}}')
        self.assertFalse(self.state.idle)
        self.state.observe(False, '{"id":1,"result":{"turn":{"id":"turnnew","status":"inProgress"}}}')
        self.assertFalse(self.state.idle)
        self.turn("new", "completed")
        self.assertTrue(self.state.idle)

    def test_pending_approval_and_unrecognized_input(self):
        self.turn("one", "completed")
        self.state.observe(False, '{"method":"item/commandExecution/requestApproval","id":1}')
        self.assertFalse(self.state.idle)
        self.state.observe(True, '{"id":1,"result":{}}')
        self.assertTrue(self.state.idle)
        self.state.observe(False, b"invalid")
        self.assertFalse(self.state.idle)

    def test_real_relay(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
            root = Path(tmp)
            peer = root / "codex"
            peer.write_text('#!/bin/sh\nexec /bin/cat\n')
            peer.chmod(0o755)

            def login(account, token):
                stage = root / "next"
                stage.write_text(json.dumps(dict(tokens=dict(account_id=account, access_token=token))))
                stage.replace(root / "auth.json")

            login("A", "old")
            cmd = [sys.executable, "-I", "-B", ROOT / "scripts/codex_switch/agent_launcher.py",
                   "--t3", "codex", "app-server"]
            with subprocess.Popen(cmd, env=dict(os.environ, CODEX_HOME=tmp, PATH=tmp),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                def exchange(method, tid):
                    msg = dict(method=method, params=dict(threadId="id", turn=dict(id=tid)))
                    line = json.dumps(msg).encode() + b"\n"
                    proc.stdin.write(line)
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline(), line)
                try:
                    exchange("initialized", "0")
                    exchange("turn/started", "1")
                    login("A", "fresh")
                    exchange("turn/completed", "1")
                    with self.assertRaises(subprocess.TimeoutExpired):
                        proc.wait(.35)
                    exchange("turn/started", "2")
                    login("B", "other")
                    with self.assertRaises(subprocess.TimeoutExpired):
                        proc.wait(.35)
                    exchange("turn/completed", "2")
                    self.assertEqual(proc.wait(3), 0)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
