"""Helper runtime policy, batch wakeups and SSH admission without a live model."""
import inspect
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from codex_mcp.client import Client
from codex_mcp.pool import Jobs, Project
from codex_mcp.server import arguments, Server
from codex_mcp.wait import wait_batch
from remote_mcp import ssh_pool


class DispatchTests(unittest.TestCase):
    def test_permission_defaults(self):
        full = "danger-full-access"
        self.assertEqual(inspect.signature(Project.create).parameters["access"].default, "read-only")
        self.assertEqual(arguments("codex_send", dict(id=str(uuid.uuid4()), prompt="ok", access=full))["access"], full)
        client = Client(Path.cwd())
        remote = dict(command="/usr/bin/python3", args=["-u", "/Applications/Ferret.app/Contents/Resources/remote_mcp/server.py"])
        cfg = dict(mcp_servers={"ferret-remote": remote, "other": {}})
        with patch.object(client, "rpc", return_value={"config": cfg}):
            for profile in ("lean", "full"):
                opts = client.options(None, None, full, profile)
                self.assertEqual(opts["sandbox"], full)
                self.assertEqual(opts["config"], {"mcp_servers.ferret-remote.default_tools_approval_mode": "approve"})
                self.assertNotIn("config", client.options(None, None, "read-only", profile))
            remote["args"] = ["different"]
            self.assertNotIn("config", client.options(None, None, full))

    def test_wait_validates_ids(self):
        tid = str(uuid.uuid4())
        for bad in ([], "id", [tid, tid], [None], ["other"], [str(uuid.uuid4()) for _ in range(9)]):
            with self.assertRaises(ValueError):
                arguments("codex_wait", dict(ids=bad))

    def test_batch_wait_and_status(self):
        project = Mock()
        jobs = Jobs()
        self.addCleanup(jobs.close)
        a, b = str(uuid.uuid4()), str(uuid.uuid4())
        rows = {a: dict(id=a, state="completed", answer="ok"),
                b: dict(id=b, state="running", team="private", answer="")}
        project.status.side_effect = rows.get
        self.assertEqual(wait_batch(jobs, project, [a,b], 0)["pending"], [b])
        server = Server(sys.stdout)
        self.addCleanup(server.close)
        with patch.object(server.jobs.archives, "track"):
            self.assertEqual(server.call("codex_status", dict(id=b), project), dict(id=b, state="running"))

        def finish():
            with jobs.finished:
                rows[b] = dict(id=b, state="completed", answer="x"*2100)
                jobs.generation += 1
                jobs.finished.notify_all()

        threading.Timer(0.05, finish).start()
        result = wait_batch(jobs, project, [a,b], 2)
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["results"][0], rows[a])
        self.assertEqual(result["results"][1]["nextOffset"], 2000)

    def test_ssh_cooldown_no_replay(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(ssh_pool, "SOCKET_DIR", Path(temp)), \
                patch.object(ssh_pool, "_run") as run:
            run.return_value = subprocess.CompletedProcess([],255,b"",b"Connection closed by test")
            self.assertEqual(ssh_pool.run_ssh("host","mock",retryable=False).returncode, 255)
            with self.assertRaisesRegex(ValueError,"冷却"):
                ssh_pool.run_ssh("host","mock")
            self.assertEqual(run.call_count, 1)
            run.return_value = subprocess.CompletedProcess([],0,b"",b"")
            self.assertEqual(ssh_pool.run_ssh("other","mock").returncode, 0)

    def test_ssh_concurrency_bounded(self):
        from remote_mcp.ssh_gate import admit
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            sock = Path(temp) / "example.sock"
            stack.enter_context(admit(sock, 1, lambda: None))
            with self.assertRaises(subprocess.TimeoutExpired):
                with admit(sock, 0.02, lambda: None):
                    self.fail("two cold leaders")
            sock.touch()
            for _ in range(3):
                stack.enter_context(admit(sock, 1, lambda: None))
            with self.assertRaises(subprocess.TimeoutExpired):
                with admit(sock, 0.02, lambda: None):
                    self.fail("exceeded four sessions")
