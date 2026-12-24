"""Check Ferret terminal discovery with a private socket and a forbidden hc executable."""
import json
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest

from scripts.codex_switch import sessions


class Core(socketserver.StreamRequestHandler):
    def handle(self):
        req = json.loads(self.rfile.readline())
        params = req["params"]
        self.server.requests.append(req)
        if req["method"] == "server.stop":
            result = {"stopped": True}
        elif req["method"] == "terminal.list":
            result = {"terminals": [dict(address="t1", state="live", status="idle", agent="zsh"),
                                    dict(address="t2", state="live", parent="t1", agent="codex")]}
        elif req["method"] == "terminal.get" and params["terminal"] == "t2":
            result = dict(parent="t1", status=dict(app="codex", state="working"))
        elif req["method"] == "terminal.send" and params["terminal"] == "t1" and not params["force"]:
            result = dict(started=True, status="done")
        else:
            return
        self.wfile.write(json.dumps(dict(id=req["id"], jsonrpc="2.0", result=result)).encode()+b"\n")


class PassiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=str(Path.cwd() / ".cache"))
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = str(self.root / "core.sock")
        self.registry = self.root / "sessions.json"
        hc = self.root / "hc"
        hc.write_text('#!/bin/sh\n: > "$HOME/spawned"\nexit 1\n')
        hc.chmod(0o700)
        self.env = dict(HOME=temp.name, PATH=temp.name, CODEX_HOME=temp.name,
                        HC_SOCKET=self.path, FERRET_CODEX_SESSIONS_FILE=str(self.registry))

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-B", str(Path(sessions.__file__).with_name("cli.py")),
                                 "sessions", *args], env=self.env, capture_output=True, check=True)
        self.assertFalse((self.root / "spawned").exists())
        return json.loads(result.stdout)

    def test_missing_stale_and_stopped(self):
        for stale in (False, True):
            if stale:
                with socket.socket(socket.AF_UNIX) as dead:
                    dead.bind(self.path)
            self.assertTrue(self.cli("list")["allIdle"])
            for kind in ["switched", "low_quota"]:
                reply = self.cli("notify-parents", "--kind", kind, "--targets", "t1")
                self.assertEqual(reply["results"], [])
        self.registry.write_text(json.dumps({"a": dict(instanceId="a", launcherPid=os.getpid(),
                                                        state="running", childPid=os.getpid())}))
        self.registry.chmod(0o600)
        self.assertFalse(self.cli("list")["hcAvailable"])

    def test_mode_stop_and_hide(self):
        dashboard = Path(sessions.__file__).parents[1] / "codex_mcp/dashboard.py"
        def select(mode):
            result = subprocess.check_output([sys.executable, "-B", dashboard], env=self.env,
                                             input=json.dumps(dict(mode=mode)).encode())
            return json.loads(result)
        with socketserver.UnixStreamServer(self.path, Core) as server:
            server.requests = []
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for mode in ("native", "t3code"):
                    self.assertEqual(select(mode)["coreStop"], "stopped")
                    snapshot = self.cli("list")
                    self.assertFalse(snapshot["herdrEnabled"])
                    self.assertEqual(snapshot["sessions"], [])
                    self.assertEqual(self.cli("notify-parents", "--kind", "switched",
                                              "--targets", "t1")["results"], [])
                self.assertNotIn("coreStop", select("herdr"))
                self.assertEqual([r["method"] for r in server.requests], ["server.stop"] * 2)
                self.assertTrue(self.cli("list")["herdrEnabled"])
            finally:
                server.shutdown()
                worker.join()

    def test_running(self):
        with socketserver.UnixStreamServer(self.path, Core) as server:
            server.requests = []
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                reply = self.cli("notify-parents", "--kind", "switched", "--targets", "t1,t1")
                self.assertEqual(reply["results"][0]["status"], "sent")
                reply = self.cli("notify-parents", "--kind", "low_quota")
                self.assertEqual(reply["results"], [
                    dict(parentAddress="t1", helpers=["t2"], status="sent", ok=True)])
                reply = self.cli("notify-parents", "--kind", "low_quota", "--exclude", "t1")
                self.assertEqual(reply["results"], [])
                self.assertEqual(sum(r["method"] == "terminal.send" for r in server.requests), 2)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(self.cli("list")["sessions"], [])
