"""Run the AppKit and Agent entry points against a private local Core fixture."""
import json
import os
from pathlib import Path
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest


class PeerCore(socketserver.StreamRequestHandler):
    def handle(self):
        req = json.loads(self.rfile.readline())
        if req["method"] in ("terminal.list", "terminal.get"):
            rows = [dict(address=address, cwd=self.server.home, state="live", created_ms=42,
                         reported=True, status=dict(state="done" if address == "t2" else "idle", app=app), foreground=dict(name=app))
                    for address, app in (("t1", "codex"), ("t2", "mcode"))]
            result = dict(terminals=rows)
            if req["method"] == "terminal.get":
                result = next(row for row in rows if row["address"] == req["params"]["terminal"])
        elif req["method"] == "terminal.send":
            self.server.messages.append(req["params"])
            result = dict(turn=len(self.server.messages))
        else:
            return
        self.wfile.write(json.dumps(dict(id=req["id"], jsonrpc="2.0", result=result)).encode() + b"\n")


class PeerBridgeTests(unittest.TestCase):
    def test_roundtrip(self):
        repo = Path(__file__).resolve().parents[2]
        scripts = Path(os.environ.get("FERRET_TEST_RESOURCES", repo / "scripts")) / "codex_mcp"
        with tempfile.TemporaryDirectory(dir=repo / ".cache") as home:
            env = dict(HOME=home, HC_SOCKET=home + "/ipc.sock", PATH="/usr/bin:/bin", LANG="en_US.UTF-8")

            def dashboard(**args):
                output = subprocess.check_output([sys.executable, "-B", scripts / "dashboard.py"],
                                                 input=json.dumps(args), text=True, env=env, timeout=10)
                return json.loads(output)

            with socketserver.UnixStreamServer(env["HC_SOCKET"], PeerCore) as server:
                server.home = home
                server.messages = []
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    key = dashboard()["key"]
                    self.assertTrue(key.startswith("workspace:"))
                    pair = ["t1@42", "t2@42"]
                    dashboard(key=key, pair=pair)
                    for _ in range(3):
                        dashboard(notifyPeers=True)
                    link = dashboard()["links"][0]["id"]
                    for sender in ("t1", "t2"):
                        env["HC_TERMINAL_ID"] = sender
                        subprocess.run([sys.executable, "-I", "-B", scripts / "peer_links.py", link],
                                       input="测试 " + sender, text=True, env=env, timeout=10,
                                       check=True, stdout=subprocess.PIPE)
                    dashboard(key=key, pair=pair, disconnect=link)
                    for _ in range(3):
                        dashboard(notifyPeers=True)
                    failed = subprocess.run([sys.executable, "-I", "-B", scripts / "peer_links.py", link],
                                            input="过期消息", text=True, env=env, timeout=10, capture_output=True)
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertIn("连接已断开", failed.stderr)
                    result = dashboard()
                    self.assertFalse(result["links"])
                    self.assertEqual([n["body"] for n in result["notes"]], ["测试 t1", "测试 t2"])
                    self.assertEqual([m["terminal"] for m in server.messages], ["t1", "t2", "t2", "t1", "t1", "t2"])
                    for msg in server.messages[-2:]:
                        self.assertIn("自由通信已断开", msg["text"])
                        self.assertIn(link, msg["text"])
                    self.assertTrue(all(m["if"] == ("idle" if m["terminal"] == "t1" else None) and not m["force"] for m in server.messages))
                finally:
                    server.shutdown()
                    worker.join()
