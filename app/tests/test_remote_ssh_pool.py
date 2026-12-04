"""SSH pool hardening: bounded I/O, retry semantics, and timeout validation."""

import errno
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_remote_mcp import REPO  # noqa: F401  (inserts scripts/ on sys.path)
from remote_mcp import ssh_pool


# The grandchild inherits the parent's stdout/stderr pipes and outlives it,
# exactly like a hung OpenSSH mux master holding a dead client's descriptors.
PIPE_HOLDER = r"""
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w") as handle:
    handle.write("%d %d" % (os.getpid(), child.pid))
time.sleep(60)
"""


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class PipeHolderTests(unittest.TestCase):
    def setUp(self):
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        self.state = Path(session.name)
        self.pidfile = self.state / "holder.pids"
        self.addCleanup(self.kill_holders)

    def kill_holders(self):
        try:
            parent, child = (int(part) for part in self.pidfile.read_text().split())
        except (OSError, ValueError):
            return
        for pid in (parent, child):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def start_holder(self):
        return [sys.executable, "-c", PIPE_HOLDER, str(self.pidfile)]

    def read_holder_pids(self):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                return [int(part) for part in self.pidfile.read_text().split()]
            except (OSError, ValueError):
                time.sleep(0.01)
        raise AssertionError("holder process never reported its pids")

    def test_timeout_returns_promptly_with_held_pipes(self):
        argv = self.start_holder()
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            ssh_pool._run(argv, b"", 0.5, ssh_pool.CancelToken())
        self.assertLess(time.monotonic() - started, 2.0)
        parent = self.read_holder_pids()[0]
        self.assertFalse(process_alive(parent), "local ssh child leaked")

    def test_cancel_returns_promptly_with_held_pipes(self):
        argv = self.start_holder()
        token = ssh_pool.CancelToken()

        def cancel_when_ready():
            self.read_holder_pids()
            token.cancel()

        canceller = threading.Thread(target=cancel_when_ready, daemon=True)
        canceller.start()
        started = time.monotonic()
        with self.assertRaises(ssh_pool.RequestCancelledError):
            ssh_pool._run(argv, b"", 30, token)
        self.assertLess(time.monotonic() - started, 2.0)
        parent = self.read_holder_pids()[0]
        self.assertFalse(process_alive(parent), "local ssh child leaked")


class EarlyExitTests(unittest.TestCase):
    def test_closed_output_pipes_before_exit_return_zero_not_sigterm(self):
        # Both pipes hit EOF while the process is still exiting: cleanup must
        # wait for the real exit status instead of SIGTERMing it.
        script = (
            "import os, sys, time\n"
            "os.close(1)\n"
            "os.close(2)\n"
            "time.sleep(0.3)\n"
            "sys.exit(0)\n"
        )
        result = ssh_pool._run([sys.executable, "-c", script], b"", 10,
                               ssh_pool.CancelToken())
        self.assertEqual(result.returncode, 0)


class SelectorFailureTests(unittest.TestCase):
    def test_emfile_before_popen_leaks_no_process_or_pipes(self):
        failure = OSError(errno.EMFILE, "Too many open files")
        with patch.object(ssh_pool.selectors, "DefaultSelector", side_effect=failure), \
                patch.object(ssh_pool.subprocess, "Popen") as popen:
            with self.assertRaises(OSError) as caught:
                ssh_pool._run(["/usr/bin/ssh", "probe", "true"], b"", 30,
                              ssh_pool.CancelToken())
        self.assertEqual(caught.exception.errno, errno.EMFILE)
        popen.assert_not_called()


class RetrySemanticsTests(unittest.TestCase):
    def setUp(self):
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        self.root = Path(session.name)
        patcher = patch.object(ssh_pool, "SOCKET_DIR", self.root / "mux")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.socket_path = ssh_pool._socket_path("probe")

    def run_with(self, first, retryable, second=None):
        self.socket_path.touch()
        effects = [first] if second is None else [first, second]

        def socket_lstat(path):
            if Path(path) == self.socket_path:
                return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_dev=0, st_ino=0)
            return os.lstat(path)

        with patch.object(Path, "lstat", socket_lstat), \
                patch.object(ssh_pool.subprocess, "run", side_effect=effects) as run:
            result = ssh_pool.run_ssh("probe", "true", retryable=retryable)
        return result, run

    def test_busy_master_is_not_replayed_for_non_idempotent_calls(self):
        busy = subprocess.CompletedProcess(
            [], 255, b"", b"mux_client_request_session: session request failed")
        result, run = self.run_with(busy, retryable=False)
        self.assertIs(result, busy)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(self.socket_path.exists())

    def test_busy_master_retries_direct_for_idempotent_calls(self):
        busy = subprocess.CompletedProcess(
            [], 255, b"", b"mux_client_request_session: session request failed")
        okay = subprocess.CompletedProcess([], 0, b"ok", b"")
        result, run = self.run_with(busy, retryable=True, second=okay)
        self.assertIs(result, okay)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(self.socket_path.exists(), "a healthy busy master must not be unlinked")
        mux, direct = (item.args[0] for item in run.call_args_list)
        self.assertIn("ControlMaster=auto", mux)
        self.assertIn("ControlMaster=no", direct)
        self.assertIn("ControlPath=none", direct)
        for flag in ("ServerAliveInterval=10", "ServerAliveCountMax=2",
                     "BatchMode=yes", "ConnectTimeout=10"):
            self.assertIn(flag, direct)

    def test_stale_socket_is_evicted_but_not_replayed_for_mutations(self):
        stale = subprocess.CompletedProcess(
            [], 255, b"", b"Control socket connect: Connection refused")
        result, run = self.run_with(stale, retryable=False)
        self.assertIs(result, stale)
        self.assertEqual(run.call_count, 1)
        self.assertFalse(self.socket_path.exists(), "stale socket must always be evicted")

    def test_stale_socket_retries_once_when_idempotent(self):
        stale = subprocess.CompletedProcess(
            [], 255, b"", b"Control socket connect: Connection refused")
        okay = subprocess.CompletedProcess([], 0, b"ok", b"")
        result, run = self.run_with(stale, retryable=True, second=okay)
        self.assertIs(result, okay)
        self.assertEqual(run.call_count, 2)
        self.assertFalse(self.socket_path.exists())

    def test_stale_eviction_uses_the_inode_captured_before_ssh(self):
        stale = subprocess.CompletedProcess(
            [], 255, b"", b"Control socket connect: Connection refused")
        self.socket_path.touch()
        before = os.lstat(self.socket_path)
        with patch.object(ssh_pool, "_run", return_value=stale), \
                patch.object(ssh_pool, "_evict") as evict:
            ssh_pool.run_ssh("probe", "true", retryable=False)
        evict.assert_called_once()
        captured = evict.call_args.args[1]
        self.assertEqual((captured.st_dev, captured.st_ino),
                         (before.st_dev, before.st_ino))

    def test_timeout_never_retries_and_only_probes_the_mux_it_used(self):
        timeout = subprocess.TimeoutExpired(["ssh"], 30)
        with patch.object(ssh_pool, "_run", side_effect=[timeout]) as run, \
                patch.object(ssh_pool, "_mux_alive", return_value=False) as alive, \
                patch.object(ssh_pool, "_evict") as evict:
            with self.assertRaises(subprocess.TimeoutExpired):
                ssh_pool.run_ssh("probe", "true")
        self.assertEqual(run.call_count, 1)
        alive.assert_called_once()
        evict.assert_called_once()

    def test_direct_retry_timeout_never_touches_the_mux_socket(self):
        busy = subprocess.CompletedProcess(
            [], 255, b"", b"mux_client_request_session: session request failed")
        timeout = subprocess.TimeoutExpired(["ssh"], 30)
        with patch.object(ssh_pool, "_run", side_effect=[busy, timeout]) as run, \
                patch.object(ssh_pool, "_mux_alive") as alive, \
                patch.object(ssh_pool, "_evict") as evict:
            with self.assertRaises(subprocess.TimeoutExpired):
                ssh_pool.run_ssh("probe", "true")
        self.assertEqual(run.call_count, 2)
        alive.assert_not_called()
        evict.assert_not_called()


class EvictInodeTests(unittest.TestCase):
    def setUp(self):
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        self.socket = Path(session.name) / "mux.sock"
        self.socket.touch()
        self.before = os.lstat(self.socket)

    def fake_stat(self, inode):
        return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600,
                               st_dev=self.before.st_dev, st_ino=inode)

    def test_replaced_socket_with_a_different_inode_is_not_unlinked(self):
        with patch.object(Path, "lstat", lambda path: self.fake_stat(self.before.st_ino + 1)):
            ssh_pool._evict(self.socket, self.before)
        self.assertTrue(self.socket.exists(), "a replaced mux socket must survive eviction")

    def test_same_inode_socket_is_unlinked(self):
        with patch.object(Path, "lstat", lambda path: self.fake_stat(self.before.st_ino)):
            ssh_pool._evict(self.socket, self.before)
        self.assertFalse(self.socket.exists())

    def test_missing_before_info_never_unlinks(self):
        ssh_pool._evict(self.socket, None)
        self.assertTrue(self.socket.exists())


class TimeoutValidationTests(unittest.TestCase):
    def test_invalid_timeouts_are_rejected_before_spawning(self):
        invalid = (0, -1, float("inf"), float("-inf"), float("nan"), 86400.1,
                   1e300, "30", None, True)
        for token in (None, ssh_pool.CancelToken()):
            for value in invalid:
                with self.subTest(timeout=value, token=token is not None), \
                        patch.object(ssh_pool.subprocess, "Popen") as popen, \
                        patch.object(ssh_pool.subprocess, "run") as run, \
                        ssh_pool.use_cancel_token(token):
                    with self.assertRaisesRegex(ValueError, "Invalid SSH timeout"):
                        ssh_pool.run_ssh("probe", "true", timeout=value)
                    popen.assert_not_called()
                    run.assert_not_called()

    def test_large_finite_timeout_does_not_raise_overflow(self):
        with patch.object(ssh_pool.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Invalid SSH timeout"):
                ssh_pool.run_ssh("probe", "true", timeout=sys.maxsize)
            run.assert_not_called()

    def test_huge_integer_timeout_raises_value_error_not_overflow(self):
        with self.assertRaisesRegex(ValueError, "Invalid SSH timeout"):
            ssh_pool._check_timeout(10 ** 400)


if __name__ == "__main__":
    unittest.main()
