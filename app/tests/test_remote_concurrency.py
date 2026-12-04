"""Concurrent tools/call, cancellation, and SSH mux hardening for ferret-remote."""

import io
import json
import os
from pathlib import Path
from queue import Empty, Queue
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp import remote_ops, server, ssh_pool


BOOTSTRAP = '''\
import shlex, sys
from pathlib import Path
sys.path.insert(0, {scripts!r})
from remote_mcp import server, ssh_pool

REAL = server.subprocess
SLOW = Path({slow!r})
RELEASE = Path({release!r})
PID = Path({pid!r})

class FakeSubprocess:
    PIPE = REAL.PIPE
    CompletedProcess = REAL.CompletedProcess
    TimeoutExpired = REAL.TimeoutExpired

    def Popen(self, argv, **kwargs):
        if not SLOW.exists():
            SLOW.write_text("slow")
            local = [sys.executable, "-c",
                     "import os,time\\nwhile not os.path.exists(%r): time.sleep(0.02)\\nprint('[]')"
                     % str(RELEASE)]
        else:
            local = [sys.executable, "-B", *shlex.split(argv[-1])[1:]]
        process = REAL.Popen(local, **kwargs)
        PID.write_text(str(process.pid))
        return process

    def run(self, argv, **kwargs):
        return REAL.run([sys.executable, "-B", *shlex.split(argv[-1])[1:]], **kwargs)

ssh_pool.subprocess = FakeSubprocess()
ssh_pool.SOCKET_DIR = Path({mux!r})
server.Server(sys.stdout).serve(sys.stdin)
'''


def wait_for(predicate, timeout=10, message="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {message}")


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_for_pid(path, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return int(path.read_text())
        except (OSError, ValueError):
            time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for pid file: {path}")


class Client:
    def __init__(self, script, cwd, env):
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(script)], cwd=cwd, env=env, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.messages = Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self.messages.put(json.loads(line))

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def read(self, timeout=10):
        try:
            return self.messages.get(timeout=timeout)
        except Empty:
            raise AssertionError("Timed out waiting for a server response") from None

    def close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
            raise AssertionError("server did not exit after stdin was closed") from None
        error = self.process.stderr.read()
        self.process.stdout.close()
        self.process.stderr.close()
        if error:
            raise AssertionError(f"server wrote to stderr: {error}")
        if self.process.returncode != 0:
            raise AssertionError(
                f"server exited with {self.process.returncode}: {error or 'no stderr'}")


def request(method, message_id, params=None):
    return {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}}


def call(name, message_id, workspace, **arguments):
    return request("tools/call", message_id,
                   {"name": name, "arguments": {"workspace": str(workspace), **arguments}})


class ConcurrencyFixture(MirrorFixture):
    def start(self):
        workspace = self.create()
        self.script = self.state / "bootstrap.py"
        self.slow = self.state / "slow.marker"
        self.release = self.state / "release.marker"
        self.pid = self.state / "ssh.pid"
        self.script.write_text(BOOTSTRAP.format(
            scripts=str(REPO / "scripts"), slow=str(self.slow), release=str(self.release),
            pid=str(self.pid), mux=str(self.state / "mux"),
        ))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        client = Client(self.script, self.state, env)
        self.addCleanup(client.close)
        return workspace, client


class ParallelCallTests(ConcurrencyFixture):
    def test_slow_call_does_not_block_ping_or_fast_call(self):
        workspace, client = self.start()
        client.send(call("remote_list_dir", 1, workspace.mirror_dir))
        client.send(request("ping", 2))
        client.send(call("remote_info", 3, workspace.mirror_dir))
        wait_for(self.slow.exists, message="slow tool call to block")
        first, second = client.read(), client.read()
        self.assertEqual({first["id"], second["id"]}, {2, 3})
        self.assertTrue(client.messages.empty(), "slow tools/call completed before release")
        self.release.write_text("go")
        slow = client.read()
        self.assertEqual(slow["id"], 1)
        self.assertTrue(slow["result"]["content"][0]["text"].startswith("[]"))


class CancellationTests(ConcurrencyFixture):
    def test_cancel_kills_inflight_ssh_and_suppresses_response(self):
        workspace, client = self.start()
        client.send(call("remote_list_dir", 11, workspace.mirror_dir))
        wait_for(self.slow.exists, message="slow tool call to start")
        pid = wait_for_pid(self.pid)
        client.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 11}})
        wait_for(lambda: not process_alive(pid), timeout=2, message="ssh child to be killed")
        client.send(request("ping", 12))
        self.assertEqual(client.read()["id"], 12)
        client.send(call("remote_list_dir", 13, workspace.mirror_dir))
        result = client.read()
        self.assertEqual(result["id"], 13)
        self.assertFalse(result["result"].get("isError", False))
        client.send(request("ping", 14))
        self.assertEqual(client.read()["id"], 14)


class RootsCancellationTests(unittest.TestCase):
    def test_cancelled_request_waiting_for_roots_is_never_executed(self):
        output = io.StringIO()
        mcp = server.Server(output)
        self.addCleanup(mcp.close)
        mcp.receive(request("initialize", 1, {"protocolVersion": "2025-06-18",
                                              "capabilities": {"roots": {}}}))
        mcp.receive({"jsonrpc": "2.0", "method": "notifications/initialized"})
        mcp.receive(request("tools/call", 7, {"name": "remote_info", "arguments": {}}))
        self.assertEqual([item["id"] for item in mcp.waiting_for_roots], [7])
        mcp.receive({"jsonrpc": "2.0", "method": "notifications/cancelled",
                     "params": {"requestId": 7}})
        self.assertEqual(mcp.waiting_for_roots, [])
        mcp.receive({"jsonrpc": "2.0", "id": "ferret-roots-1", "result": {"roots": []}})
        mcp.close()
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([reply.get("id") for reply in replies], [1, "ferret-roots-1"])


class SshPoolTests(unittest.TestCase):
    def test_keepalive_flags_are_always_passed(self):
        done = subprocess.CompletedProcess([], 0, b"", b"")
        with tempfile.TemporaryDirectory() as root, \
                patch.object(ssh_pool, "SOCKET_DIR", Path(root)), \
                patch.object(ssh_pool.subprocess, "run", return_value=done) as run:
            self.assertIs(ssh_pool.run_ssh("probe", "true"), done)
        argv = run.call_args.args[0]
        self.assertIn("ServerAliveInterval=10", argv)
        self.assertIn("ServerAliveCountMax=2", argv)

    def test_mux_busy_retries_direct_without_unlinking(self):
        busy = subprocess.CompletedProcess(
            [], 255, b"", b"mux_client_request_session: session request failed")
        okay = subprocess.CompletedProcess([], 0, b"ok", b"")
        with tempfile.TemporaryDirectory() as root, \
                patch.object(ssh_pool, "SOCKET_DIR", Path(root)), \
                patch.object(ssh_pool.subprocess, "run", side_effect=[busy, okay]) as run:
            socket_path = ssh_pool._socket_path("probe")
            socket_path.touch()
            self.assertIs(ssh_pool.run_ssh("probe", "true"), okay)
            self.assertTrue(socket_path.exists())
        self.assertEqual(run.call_count, 2)
        mux, direct = (item.args[0] for item in run.call_args_list)
        self.assertIn("ControlMaster=auto", mux)
        self.assertIn("ControlMaster=no", direct)
        self.assertIn("ControlPath=none", direct)
        for flag in ("ServerAliveInterval=10", "ServerAliveCountMax=2",
                     "BatchMode=yes", "ConnectTimeout=10"):
            self.assertIn(flag, direct)

    @staticmethod
    def socket_lstat(socket_path):
        def lstat(path):
            if path == socket_path:
                report = os.lstat(path)
                return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600,
                                       st_dev=report.st_dev, st_ino=report.st_ino)
            return os.lstat(path)
        return lstat

    def run_timeout(self, check):
        timeout = subprocess.TimeoutExpired(["ssh"], 30)
        with tempfile.TemporaryDirectory() as root, \
                patch.object(ssh_pool, "SOCKET_DIR", Path(root)):
            socket_path = ssh_pool._socket_path("probe")
            socket_path.touch()
            with patch.object(Path, "lstat", self.socket_lstat(socket_path)), \
                    patch.object(ssh_pool.subprocess, "run", side_effect=[timeout, check]) as run:
                with self.assertRaises(subprocess.TimeoutExpired):
                    ssh_pool.run_ssh("probe", "true")
                self.assertEqual(run.call_count, 2)
                return socket_path.exists()

    def test_timeout_evicts_dead_mux_without_retrying_command(self):
        self.assertFalse(self.run_timeout(subprocess.CompletedProcess([], 1, b"", b"")))

    def test_timeout_keeps_healthy_mux(self):
        self.assertTrue(self.run_timeout(subprocess.CompletedProcess([], 0, b"", b"")))


class PathMutationLockTests(MirrorFixture):
    def test_concurrent_edits_serialize_and_preserve_both(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "notes.txt", "alpha beta\n")
        original = remote_ops._request
        guard = threading.Lock()
        active = peak = 0

        def slow_request(*args, **kwargs):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(0.05)
                return original(*args, **kwargs)
            finally:
                with guard:
                    active -= 1

        barrier = threading.Barrier(3)
        failures = []

        def edit(old, new):
            barrier.wait()
            try:
                remote_ops.remote_edit(workspace, "notes.txt", old, new)
            except Exception as error:  # noqa: BLE001 - reported by the assertion below
                failures.append(error)

        with patch.object(remote_ops, "_request", side_effect=slow_request):
            workers = [threading.Thread(target=edit, args=("alpha", "ALPHA")),
                       threading.Thread(target=edit, args=("beta", "BETA"))]
            for worker in workers:
                worker.start()
            barrier.wait()
            for worker in workers:
                worker.join(10)
        self.assertEqual(failures, [])
        self.assertEqual(peak, 1, "mutations of one remote path must serialize")
        self.assertEqual((self.remote / "notes.txt").read_text(), "ALPHA BETA\n")

    def test_push_blob_serializes_with_remote_edit_on_the_same_target(self):
        workspace = self.create()
        (self.remote / "blob.txt").write_text("alpha")
        original = remote_ops._request
        guard = threading.Lock()
        active = peak = 0

        def slow_request(*args, **kwargs):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(0.1)
                return original(*args, **kwargs)
            finally:
                with guard:
                    active -= 1

        barrier = threading.Barrier(3)
        failures = []

        def push():
            barrier.wait()
            try:
                remote_ops.push_blob(workspace, "blob.txt", b"alpha", None, force=True)
            except Exception as error:  # noqa: BLE001 - reported by the assertion below
                failures.append(error)

        def edit():
            barrier.wait()
            try:
                remote_ops.remote_edit(workspace, "blob.txt", "alpha", "ALPHA")
            except Exception as error:  # noqa: BLE001 - reported by the assertion below
                failures.append(error)

        with patch.object(remote_ops, "_request", side_effect=slow_request), \
                patch.object(remote_ops, "_write_result", return_value={}):
            workers = [threading.Thread(target=push), threading.Thread(target=edit)]
            for worker in workers:
                worker.start()
            barrier.wait()
            for worker in workers:
                worker.join(10)
        self.assertEqual(failures, [])
        self.assertEqual(peak, 1, "push_blob must serialize with remote_edit")
