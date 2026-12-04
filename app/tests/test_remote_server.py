"""JSON-RPC server hardening: worker errors, duplicate IDs, cancellation, roots."""

import io
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from test_remote_mcp import REPO  # noqa: F401  (inserts scripts/ on sys.path)
from remote_mcp import server, ssh_pool


BLOCKED_STDOUT_BOOTSTRAP = '''\
import sys
sys.path.insert(0, {scripts!r})
from remote_mcp import server

def huge(*args, **kwargs):
    return {{"content": [{{"type": "text", "text": "x" * 4000000}}]}}

server.tool_result = huge
server.main()
'''


def request(method, message_id, params=None):
    return {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}}


def call(name, message_id, **arguments):
    return request("tools/call", message_id, {"name": name, "arguments": arguments})


def messages(output):
    return [json.loads(line) for line in output.getvalue().splitlines()]


def wait_until(predicate, timeout=5.0, message="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {message}")


class ServerFixture(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.mcp = server.Server(self.output)
        self.addCleanup(self.mcp.close)

    def inflight(self):
        with self.mcp._state_lock:
            return dict(self.mcp._inflight)

    def wait_reply(self, count=1):
        wait_until(lambda: len(messages(self.output)) >= count, message="server reply")
        return messages(self.output)


class RequestIdValidationTests(ServerFixture):
    def test_non_string_or_integer_ids_are_rejected(self):
        for bad in (None, 1.5, True, [], {}):
            with self.subTest(request_id=bad):
                self.mcp.receive({"jsonrpc": "2.0", "id": bad, "method": "ping", "params": {}})
        replies = self.wait_reply(5)
        for reply in replies:
            self.assertIsNone(reply["id"])
            self.assertEqual(reply["error"]["code"], -32600)
        self.mcp.receive(request("ping", "valid-id"))
        self.assertEqual(self.wait_reply(6)[-1]["result"], {})


class WorkerErrorTests(ServerFixture):
    def test_unexpected_worker_error_returns_internal_error_and_cleans_up(self):
        with patch.object(server, "tool_result", side_effect=RuntimeError("worker exploded")):
            self.mcp.receive(call("remote_info", 1))
            replies = self.wait_reply()
        self.assertEqual(replies[0]["id"], 1)
        self.assertEqual(replies[0]["error"]["code"], -32603)
        self.assertIn("Internal error: worker exploded", replies[0]["error"]["message"])
        wait_until(lambda: 1 not in self.inflight(), message="_inflight cleanup")

    def test_unserializable_result_returns_internal_error_and_cleans_up(self):
        with patch.object(server, "tool_result", return_value={"bad": object()}):
            self.mcp.receive(call("remote_info", 2))
            replies = self.wait_reply()
        self.assertEqual(replies[0]["error"]["code"], -32603)
        wait_until(lambda: 2 not in self.inflight(), message="_inflight cleanup")

    def test_circular_result_returns_internal_error_not_invalid_params(self):
        circular = []
        circular.append(circular)
        with patch.object(server, "tool_result", return_value={"bad": circular}):
            self.mcp.receive(call("remote_info", 3))
            replies = self.wait_reply()
        self.assertEqual(replies[0]["error"]["code"], -32603)
        wait_until(lambda: 3 not in self.inflight(), message="_inflight cleanup")


class DuplicateRequestTests(ServerFixture):
    def test_duplicate_queued_request_keeps_the_original(self):
        self.mcp.receive(request("initialize", 1, {
            "protocolVersion": "2025-06-18", "capabilities": {"roots": {}}}))
        self.mcp.receive({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.mcp.receive(call("remote_info", 2))
        self.mcp.receive(call("remote_info", 2))
        self.assertEqual([item["id"] for item in self.mcp.waiting_for_roots], [2])
        replies = self.wait_reply(3)
        self.assertEqual(replies[-1]["id"], 2)
        self.assertEqual(replies[-1]["error"]["code"], -32600)

    def test_duplicate_request_id_is_rejected_and_original_survives(self):
        started = threading.Event()
        release = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(10)
            return {"ok": True}

        self.addCleanup(release.set)
        with patch.object(server, "tool_result", side_effect=slow):
            self.mcp.receive(call("remote_info", 7))
            wait_until(started.is_set, message="worker to start")
            token = self.inflight()[7]
            self.mcp.receive(call("remote_info", 7))
            replies = self.wait_reply()
            self.assertEqual(replies[0]["id"], 7)
            self.assertEqual(replies[0]["error"]["code"], -32600)
            self.assertIn("Duplicate in-flight request ID: 7", replies[0]["error"]["message"])
            self.assertFalse(token.is_cancelled(), "duplicate must not cancel the original")
            self.assertIs(self.inflight()[7], token)
            release.set()
            wait_until(lambda: 7 not in self.inflight(), message="original request to finish")
            replies = self.wait_reply(2)
        self.assertEqual(replies[1]["id"], 7)
        self.assertEqual(replies[1]["result"], {"ok": True})


class DuplicateMethodTests(ServerFixture):
    def test_ping_reusing_an_inflight_id_is_rejected(self):
        started = threading.Event()
        release = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(10)
            return {"ok": True}

        self.addCleanup(release.set)
        with patch.object(server, "tool_result", side_effect=slow):
            self.mcp.receive(call("remote_info", 11))
            wait_until(started.is_set, message="worker to start")
            token = self.inflight()[11]
            self.mcp.receive(request("ping", 11))
            replies = self.wait_reply()
            self.assertEqual(replies[0]["id"], 11)
            self.assertEqual(replies[0]["error"]["code"], -32600)
            self.assertIn("Duplicate in-flight request ID: 11", replies[0]["error"]["message"])
            self.assertFalse(token.is_cancelled(), "duplicate must not cancel the original")
            self.assertIs(self.inflight()[11], token)
            release.set()
            wait_until(lambda: 11 not in self.inflight(), message="original request to finish")
            replies = self.wait_reply(2)
        self.assertEqual(replies[1]["result"], {"ok": True})

    def test_ping_reusing_a_roots_waiting_id_is_rejected(self):
        self.mcp.receive(request("initialize", 1, {
            "protocolVersion": "2025-06-18", "capabilities": {"roots": {}}}))
        self.mcp.receive({"jsonrpc": "2.0", "method": "notifications/initialized"})
        pending = self.mcp.roots_pending
        self.mcp.receive(call("remote_info", 12))
        with patch.object(server, "tool_result", return_value={"ok": True}):
            self.mcp.receive(request("ping", 12))
            replies = self.wait_reply(2)
            self.assertEqual(replies[-1]["id"], 12)
            self.assertEqual(replies[-1]["error"]["code"], -32600)
            self.assertEqual([item["id"] for item in self.mcp.waiting_for_roots], [12])
            self.mcp.receive({"jsonrpc": "2.0", "id": pending, "result": {"roots": []}})
            replies = self.wait_reply(3)
        self.assertEqual(replies[-1]["id"], 12)
        self.assertEqual(replies[-1]["result"], {"ok": True})


class CancellationTests(ServerFixture):
    def test_malformed_cancelled_notifications_are_ignored(self):
        token = ssh_pool.CancelToken()
        with self.mcp._state_lock:
            self.mcp._inflight[3] = token
        malformed = ([], "x", None, {"requestId": []}, {"requestId": {}}, {"requestId": None},
                     {"requestId": 1.5}, {"requestId": True})
        for params in malformed:
            with self.subTest(params=params):
                self.mcp.receive({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                  "params": params})
        self.assertFalse(token.is_cancelled())
        self.mcp.receive({"jsonrpc": "2.0", "method": "notifications/cancelled",
                          "params": {"requestId": 3}})
        self.assertTrue(token.is_cancelled())
        self.mcp.receive(request("ping", 9))
        self.assertEqual(self.wait_reply()[-1]["id"], 9)


class CloseTests(ServerFixture):
    def test_close_reports_clean_when_every_worker_finished(self):
        self.assertTrue(self.mcp.close(wait=True, timeout=1.0))

    def test_close_timeout_cancels_stuck_workers_and_returns_promptly(self):
        started = threading.Event()
        release = threading.Event()

        def stuck(*args, **kwargs):
            started.set()
            release.wait(10)
            return {}

        self.addCleanup(release.set)
        with patch.object(server, "tool_result", side_effect=stuck):
            self.mcp.receive(call("remote_info", 1))
            wait_until(started.is_set, message="worker to start")
            token = self.inflight()[1]
            began = time.monotonic()
            clean = self.mcp.close(wait=True, timeout=0.1)
            self.assertLess(time.monotonic() - began, 2.0)
            self.assertFalse(clean)
            self.assertTrue(token.is_cancelled())

    def test_eof_with_blocked_stdout_exits_cleanly(self):
        cache = REPO / ".cache"
        cache.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache, prefix="blocked-stdout-") as root:
            script = Path(root) / "bootstrap.py"
            script.write_text(BLOCKED_STDOUT_BOOTSTRAP.format(scripts=str(REPO / "scripts")))
            process = subprocess.Popen(
                [sys.executable, "-B", str(script)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            self.addCleanup(process.stdout.close)

            def stop():
                if process.poll() is None:
                    process.kill()
                    process.wait(5)

            self.addCleanup(stop)
            process.stdin.write((json.dumps(call("remote_info", 1)) + "\n").encode())
            process.stdin.flush()
            readable, _, _ = select.select([process.stdout], [], [], 10)
            self.assertTrue(readable, "worker never began writing its result")
            time.sleep(0.5)
            process.stdin.close()
            began = time.monotonic()
            try:
                code = process.wait(timeout=9)
            except subprocess.TimeoutExpired:
                self.fail("server hung after stdin EOF with a blocked stdout pipe")
            self.assertLess(time.monotonic() - began, 8.0)
            self.assertEqual(code, 0)


class RootsAtomicityTests(ServerFixture):
    def test_unrequested_responses_never_overwrite_roots(self):
        keep = [{"uri": "file:///keep"}]
        self.mcp.roots = list(keep)
        for message in (
            {"jsonrpc": "2.0", "result": {"roots": []}},
            {"jsonrpc": "2.0", "id": None, "result": {"roots": []}},
            {"jsonrpc": "2.0", "id": "ferret-roots-9", "result": {"roots": []}},
        ):
            self.mcp.receive(message)
        self.mcp.got_roots({"jsonrpc": "2.0", "result": {"roots": []}})
        self.assertEqual(self.mcp.roots, keep)
        self.assertIsNone(self.mcp.roots_pending)

    def test_got_roots_registers_queued_requests_before_dispatch(self):
        started = threading.Event()
        release = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(10)
            return {"ok": True}

        self.addCleanup(release.set)
        self.mcp.receive(request("initialize", 1, {
            "protocolVersion": "2025-06-18", "capabilities": {"roots": {}}}))
        self.mcp.receive({"jsonrpc": "2.0", "method": "notifications/initialized"})
        pending = self.mcp.roots_pending
        self.assertIsNotNone(pending)
        self.mcp.receive(call("remote_info", 2))
        self.assertEqual([item["id"] for item in self.mcp.waiting_for_roots], [2])
        with patch.object(server, "tool_result", side_effect=slow):
            self.mcp.receive({"jsonrpc": "2.0", "id": pending, "result": {"roots": []}})
            self.assertIn(2, self.inflight())
            self.assertIsNone(self.mcp.roots_pending)
            self.assertEqual(self.mcp.waiting_for_roots, [])
            wait_until(started.is_set, message="queued worker to start")
        release.set()
        wait_until(lambda: 2 not in self.inflight(), message="queued request to finish")


if __name__ == "__main__":
    unittest.main()
