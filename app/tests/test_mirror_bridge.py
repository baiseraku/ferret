"""Unit tests for the public remote_mcp.mirror_bridge CLI (protocol v1)."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from remote_mcp import binding, mirror_bridge as mb, remote_helper


class MirrorBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform == "darwin" else None)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.local = self.base / "mirror"
        self.cache = self.local / "cache"
        self.remote = self.base / "remote"
        (self.local / ".ferret").mkdir(parents=True)
        self.cache.mkdir()
        self.remote.mkdir()
        (self.remote / "sub").mkdir()
        (self.remote / "hello.txt").write_bytes(b"hello")
        (self.remote / "hello.txt").chmod(0o640)
        (self.remote / ".secret").write_bytes(b"hidden")
        (self.remote / ".env").write_bytes(b"KEY=1")

        self.ws = binding.Binding(
            mirror_dir=self.local, id="ws-1", name="demo", server_name="srv",
            probe_host="test-only", remote_path=str(self.remote),
            sandbox="workspace-write", created_at="2026-12-25T00:00:00Z",
        )
        (self.local / ".ferret/binding.json").write_text(json.dumps(self.ws.metadata()))
        self.config = self.base / "config.json"
        self.config.write_text(json.dumps({"workspaces": [{
            "id": "ws-1", "localPath": str(self.local),
            "probeHost": "test-only", "remotePath": str(self.remote),
            "sandbox": "workspace-write",
        }]}))

        self.env = patch.dict(os.environ, {"FERRET_CONFIG_FILE": str(self.config)})
        self.env.start()
        self.addCleanup(self.env.stop)

        def fake_request(host, program, action, args, **kw):
            self.assertEqual(host, "test-only")
            return remote_helper.handle(action, args, io.BytesIO(kw.get("data", b"")))

        def fake_run_python(host, program, action, args, stdin_bytes=b"", timeout=30, retryable=True):
            self.assertEqual(host, "test-only")
            self.assertFalse(retryable)
            frame = json.dumps({"action": action, "args": args}).encode() + b"\n"
            return subprocess.check_output(
                [sys.executable, "-I", "-B", "-c", program], input=frame + stdin_bytes,
            ).decode("utf-8")

        def fake_exec(ws, command, timeout=20, max_output=2_000_000):
            run = subprocess.run(["/bin/sh", "-c", command], cwd=ws.remote_path,
                                 capture_output=True, text=True, timeout=timeout)
            return dict(timedOut=False, truncated=False, exitCode=run.returncode, stdout=run.stdout)

        self.mocks = [
            patch.object(mb.remote_ops, "_request", side_effect=fake_request),
            patch.object(mb.remote_ops.ssh_pool, "run_remote_python", side_effect=fake_run_python),
            patch.object(mb.remote_ops, "remote_exec", side_effect=fake_exec),
        ]
        for m in self.mocks:
            m.start()
            self.addCleanup(m.stop)

    def _call(self, op, header, binary=b""):
        buf = io.BytesIO(json.dumps(header).encode("utf-8") + (b"\n" + binary if binary else b""))
        out = io.BytesIO()
        fake_stdin = type("S", (), {"buffer": buf})()
        fake_stdout = type("S", (), {"buffer": out})()
        with patch.object(sys, "stdin", fake_stdin), patch.object(sys, "stdout", fake_stdout):
            code = mb.main([op])
        return code, out.getvalue()

    def test_detect_and_list(self):
        code, raw = self._call("detect", {"cwd": str(self.base)})
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(raw)["mirror"])

        sub = self.cache / "sub"
        sub.mkdir()
        code, raw = self._call("detect", {"cwd": str(sub)})
        self.assertEqual(code, 0)
        info = json.loads(raw)["mirror"]
        self.assertEqual(info["id"], "ws-1")
        self.assertEqual(info["relative"], "sub")
        self.assertTrue(info["writable"])
        self.assertEqual(info["dir"], str(self.remote / "sub"))

        code, raw = self._call("list", {
            "cwd": str(self.local), "id": "ws-1", "binding": info["binding"],
            "path": str(self.remote),
        })
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["entries"], ["dsub", "fhello.txt"])

    def test_fetch_and_save_and_conflict(self):
        key = mb.identity(self.ws)
        target = str(self.remote / "hello.txt")
        code, raw = self._call("fetch", {
            "cwd": str(self.local), "id": "ws-1", "binding": key,
            "path": target, "previewLimit": True,
        })
        self.assertEqual(code, 0)
        head, _, body = raw.partition(b"\n")
        meta = json.loads(head)
        self.assertTrue(meta["ok"])
        self.assertEqual(body, b"hello")
        self.assertEqual(meta["sha256"], hashlib.sha256(b"hello").hexdigest())

        prog = """
import hashlib, json, os, sys, tempfile
head, _, data = sys.stdin.buffer.read().partition(b"\\n")
args = json.loads(head)["args"]
p = os.path.join(args["root"], args["relative"])
cur = open(p, "rb").read()
if hashlib.sha256(cur).hexdigest() != args["sha256"]:
    print(json.dumps({"error": "conflict"}))
else:
    mode = os.stat(p).st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p))
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, p)
    print(json.dumps({"saved": True}))
"""
        code, raw = self._call("save", {
            "cwd": str(self.local), "id": "ws-1", "binding": key, "path": target,
            "program": prog, "originalSize": 5, "originalSha256": meta["sha256"],
            "args": {"root": str(self.remote), "relative": "hello.txt", "sha256": meta["sha256"]},
        }, binary="你好".encode("utf-8"))
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(json.loads(raw)["output"])["saved"])
        self.assertEqual((self.remote / "hello.txt").read_text(encoding="utf-8"), "你好")
        self.assertEqual((self.remote / "hello.txt").stat().st_mode & 0o777, 0o640)

        code, raw = self._call("save", {
            "cwd": str(self.local), "id": "ws-1", "binding": key, "path": target,
            "program": prog, "originalSize": 5, "originalSha256": meta["sha256"],
            "args": {"root": str(self.remote), "relative": "hello.txt", "sha256": meta["sha256"]},
        }, binary=b"overwrite")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(raw)["code"], "conflict")

    def test_upload_and_exec_guards(self):
        key = mb.identity(self.ws)
        src = self.base / "local.bin"
        payload = bytes(range(64))
        src.write_bytes(payload)
        prog = """
import json, os, sys
head, _, data = sys.stdin.buffer.read().partition(b"\\n")
args = json.loads(head)["args"]
with open(os.path.join(args["root"], args["relative"]), "wb") as f:
    f.write(data)
print(json.dumps({"saved": True}))
"""
        code, raw = self._call("upload", {
            "cwd": str(self.local), "id": "ws-1", "binding": key,
            "path": str(self.remote / "local.bin"), "sourcePath": str(src),
            "program": prog, "args": {"root": str(self.remote), "relative": "local.bin"},
            "limit": 1024,
        }, binary=payload)
        self.assertEqual(code, 0)
        self.assertEqual((self.remote / "local.bin").read_bytes(), payload)

        # workspace-write cannot run exec
        code, raw = self._call("exec", {
            "cwd": str(self.local), "id": "ws-1", "binding": key, "command": "echo hi",
        })
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(raw)["code"], "sandbox")

        # Upgrade to full-access and verify exec works, stale binding rejected
        meta = self.ws.metadata()
        meta["sandbox"] = "full-access"
        (self.local / ".ferret/binding.json").write_text(json.dumps(meta))
        cfg = json.loads(self.config.read_text())
        cfg["workspaces"][0]["sandbox"] = "full-access"
        self.config.write_text(json.dumps(cfg))

        code, raw = self._call("exec", {
            "cwd": str(self.local), "id": "ws-1", "binding": key, "command": "echo hi",
        })
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(raw)["code"], "binding")

        code, raw = self._call("exec", {
            "cwd": str(self.local), "command": "echo ok",
        })
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["result"]["stdout"].strip(), "ok")


if __name__ == "__main__":
    unittest.main()
