"""Offline regressions for the final quota review residuals."""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import agy, cache, cli, codex, http_client

BASE = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
STAMP = cache.rfc3339(BASE)


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path, payload):
    write_text(path, json.dumps(payload))


def data_for(card_id, plan="plus"):
    if card_id == "deepseek":
        return {"available": True, "balances": [{
            "currency": "CNY", "total": "1.00", "toppedUp": "1.00", "granted": "0.00"}]}
    if card_id == "codex":
        return {"plan": plan, "windows": [{
            "id": "primary", "label": "5 小时", "durationSeconds": 18000,
            "remainingPercent": 50, "resetsAt": None}],
            "sessionAccountVerified": None}
    if card_id == "minimax":
        return {"groups": [{"id": "group-1", "kind": "other",
                            "available": False, "windows": []}]}
    return {"groups": [{"id": "gemini", "label": "Gemini", "buckets": [{
        "id": "weekly", "label": "周", "durationSeconds": 604800,
        "remainingPercent": 80, "resetsAt": None}]}]}


def fresh(card_id, plan="plus"):
    return cache.Outcome(
        status="fresh",
        source={"deepseek": "deepseekOfficial", "codex": "codexUsage",
                "agy": "agyUsage", "minimax": "minimaxTokenPlan"}[card_id],
        credential_source="dsh" if card_id == "deepseek" else None,
        sampled_at=STAMP, data=data_for(card_id, plan))


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.cache_path = self.home / "quota-cache.json"
        self.dsh = self.home / ".dsh" / ".credentials.yaml"
        write_text(self.dsh, "refs:\n  DEEPSEEK_API_KEY: sk-synthetic\n")
        self.auth = self.home / "codex" / "auth.json"
        write_json(self.auth, {"auth_mode": "chatgpt", "tokens": {
            "access_token": "synthetic-access", "account_id": "acct-1"}})
        old = BASE.timestamp() - 3600
        os.utime(self.dsh, (old, old))
        os.utime(self.auth, (old, old))
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                    "CODEX_HOME": str(self.home / "codex")}

    def run_cli(self, collectors, now=BASE, **kwargs):
        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(now=now, cache_path=self.cache_path, collectors=collectors,
                            stdout=out, stderr=err, home=self.home, env=self.env, **kwargs)
        return code, out.getvalue(), err.getvalue()


class SpawnManagedTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.scripts = REPO / "scripts"
        self.child = self.home / "guard_child.py"
        write_text(self.child, '''import os, sys, time, threading
sys.path.insert(0, os.environ["GUARD_SCRIPTS"])
import quota.procguard as pg
from quota import agy, http_client
real_popen = pg.subprocess.Popen
if os.environ.get("GUARD_SLOW") == "1":
    def slow_popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        with open(os.environ["GUARD_PIDFILE"], "w") as handle:
            handle.write(str(process.pid))
        time.sleep(1.0)
        return process
    pg.subprocess.Popen = slow_popen
real_kill = pg._kill
if os.environ.get("GUARD_DELAYED_KILL") == "1":
    def slow_kill(process):
        time.sleep(0.7)
        real_kill(process)
    pg._kill = slow_kill
real_spawn = pg.spawn_managed
def tracked_spawn(*args, **kwargs):
    process = real_spawn(*args, **kwargs)
    open(os.environ["GUARD_REGISTERED"], "w").close()
    return process
pg.spawn_managed = tracked_spawn
pg.install_signal_handlers()
def work():
    try:
        if os.environ["GUARD_TAG"] == "agy":
            agy.run_usage(os.environ["GUARD_FAKE_AGY"], dict(os.environ), 30)
        else:
            http_client._worker_command = lambda: [
                sys.executable, "-B", os.environ["GUARD_FAKE_WORKER"]]
            http_client.get_json("https://example.invalid", {}, timeout=30, tag="http")
    except Exception:
        pass
threading.Thread(target=work).start()
while True:
    time.sleep(0.1)
''')
        self.fake_agy = self.home / "fake_agy"
        write_text(self.fake_agy, (
            "#!/bin/sh\n"
            "echo $$ > \"$GUARD_PIDFILE\"\n"
            ": > \"$GUARD_STARTED\"\n"
            "sleep 30\n"
        ))
        self.fake_agy.chmod(0o755)
        self.fake_worker = self.home / "fake_worker.py"
        write_text(self.fake_worker, (
            "import os, time\n"
            "open(os.environ['GUARD_PIDFILE'], 'w').write(str(os.getpid()))\n"
            "open(os.environ['GUARD_STARTED'], 'w').close()\n"
            "time.sleep(30)\n"
        ))

    def test_sigterm_before_and_after_registration_reaps(self):
        for tag in ("agy", "http"):
            for slow in ("1", "0"):
                with self.subTest(tag=tag, slow=slow):
                    self._run_case(tag, slow)

    def test_delayed_kill_holds_spawning_until_reaped(self):
        self._run_case("agy", "1", delayed="1")

    def _run_case(self, tag, slow, delayed="0"):
        key = "%s-%s-%s" % (tag, slow, delayed)
        pidfile = self.home / ("%s.pid" % key)
        started = self.home / ("%s.started" % key)
        registered = self.home / ("%s.registered" % key)
        env = dict(os.environ, HOME=str(self.home), PATH="/usr/bin:/bin",
                   GUARD_SCRIPTS=str(self.scripts), GUARD_TAG=tag, GUARD_SLOW=slow,
                   GUARD_DELAYED_KILL=delayed,
                   GUARD_PIDFILE=str(pidfile), GUARD_STARTED=str(started),
                   GUARD_REGISTERED=str(registered),
                   GUARD_FAKE_AGY=str(self.fake_agy),
                   GUARD_FAKE_WORKER=str(self.fake_worker))
        process = subprocess.Popen([sys.executable, "-B", str(self.child)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        try:
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and process.poll() is None:
                if pidfile.exists() and started.exists():
                    break
                time.sleep(0.02)
            self.assertTrue(pidfile.exists() and started.exists(),
                            process.stderr.read().decode("utf-8", "replace")
                            if process.poll() is not None else "")
            spawned = int(pidfile.read_text(encoding="utf-8"))
            if slow == "0":
                time.sleep(0.3)
            process.send_signal(signal.SIGTERM)
            sent = time.monotonic()
            process.communicate(timeout=8)
            elapsed = time.monotonic() - sent
            self.assertEqual(registered.exists(), slow == "0")
            if delayed == "1":
                self.assertGreater(elapsed, 0.5)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    os.kill(spawned, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.02)
            with self.assertRaises(ProcessLookupError):
                os.kill(spawned, 0)
        finally:
            if process.poll() is None:
                process.kill()
            try:
                os.kill(spawned, signal.SIGKILL)
            except (ProcessLookupError, UnboundLocalError):
                pass


class MetaFailureTests(Base):
    def test_failed_meta_write_cannot_reuse_other_profile(self):
        other = self.home / "codex-b"
        write_json(other / "auth.json", {"auth_mode": "chatgpt", "tokens": {
            "access_token": "synthetic-b", "account_id": "acct-2"}})
        old = BASE.timestamp() - 3600
        os.utime(other / "auth.json", (old, old))
        calls = []

        def tasks(plan):
            def task(card_id):
                def run():
                    calls.append(card_id)
                    return fresh(card_id, plan)
                return run
            return {card_id: task(card_id) for card_id in cache.CARD_IDS[:3]}

        code, out, _ = self.run_cli(tasks("plus"), now=BASE)
        self.assertEqual(code, 0)
        meta = cache.load_meta(self.cache_path)
        first_digest = meta["codex"]["snapshotDigest"]
        self.assertEqual(first_digest, cache.snapshot_digest(self.cache_path))
        calls.clear()
        env_a = dict(self.env)
        env_b = dict(self.env, CODEX_HOME=str(other))
        self.env = env_b
        with patch.object(cache, "write_meta", side_effect=OSError("failed")):
            code, out, err = self.run_cli(tasks("pro"), now=BASE)
        self.assertEqual(code, 0)
        self.assertIn(b"local_read", err)
        self.assertEqual(calls, ["codex"])
        meta = cache.load_meta(self.cache_path)
        self.assertEqual(meta["codex"]["fingerprint"],
                         codex.profile_fingerprint(self.home, env_a))
        self.assertEqual(meta["codex"]["snapshotDigest"], first_digest)
        self.assertNotEqual(cache.snapshot_digest(self.cache_path), first_digest)
        calls.clear()
        self.env = env_a
        code, out, _ = self.run_cli(tasks("plus"), now=BASE)
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["codex"])
        self.assertEqual(json.loads(out)["cards"][1]["data"]["plan"], "plus")


class FromCacheTests(Base):
    def test_from_cache_flags_cache_hit_and_live(self):
        calls = []

        def collectors(plan="plus"):
            def task(card_id):
                def run():
                    calls.append(card_id)
                    return fresh(card_id, plan)
                return run
            return {card_id: task(card_id) for card_id in cache.CARD_IDS}

        code, out, _ = self.run_cli(collectors())
        self.assertEqual(code, 0)
        first = json.loads(out)
        self.assertTrue(all(card["fromCache"] is False for card in first["cards"]))
        self.assertNotIn(b"fromCache", self.cache_path.read_bytes())
        calls.clear()

        def boom():
            raise AssertionError("cache should hit")

        code, out, _ = self.run_cli({card_id: boom for card_id in cache.CARD_IDS})
        self.assertEqual(code, 0)
        second = json.loads(out)
        self.assertTrue(all(card["fromCache"] is True for card in second["cards"][:3]))
        self.assertEqual(calls, [])
        self.assertEqual(second["generatedAt"], first["generatedAt"])
        code, out, _ = self.run_cli(collectors("pro"), force=True)
        self.assertEqual(code, 0)
        self.assertTrue(all(card["fromCache"] is False for card in json.loads(out)["cards"]))
        self.assertTrue(calls)


    def test_stream_keeps_old_codex_true_until_completed(self):
        def clean(card_id):
            return lambda: fresh(card_id)

        self.run_cli({card_id: clean(card_id) for card_id in cache.CARD_IDS})

        def fast(card_id):
            return lambda: fresh(card_id)

        def slow_codex():
            time.sleep(0.2)
            return fresh("codex", "pro")

        collectors = {"deepseek": fast("deepseek"), "agy": fast("agy"),
                      "codex": slow_codex}
        code, out, _ = self.run_cli(collectors, force=True, stream=True)
        self.assertEqual(code, 0)
        lines = out.decode("utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertTrue(first["cards"][1]["fromCache"])
        self.assertFalse(first["cards"][0]["fromCache"])
        final = json.loads(lines[-1])
        self.assertFalse(final["cards"][1]["fromCache"])
        self.assertEqual(final["cards"][1]["data"]["plan"], "pro")


class SingleReadTests(Base):
    def _card(self, card_id, plan):
        return {
            "id": card_id, "status": "fresh",
            "source": {"deepseek": "deepseekOfficial", "codex": "codexUsage",
                       "agy": "agyUsage", "minimax": "minimaxTokenPlan"}[card_id],
            "credentialSource": "dsh" if card_id == "deepseek" else None,
            "sampledAt": STAMP,
            "data": data_for(card_id, plan)}

    def test_cache_and_digest_use_one_raw_read(self):
        first = {"schemaVersion": 1, "generatedAt": STAMP,
                 "cards": [self._card(card_id, "plus") for card_id in cache.CARD_IDS]}
        second = {"schemaVersion": 1, "generatedAt": STAMP,
                  "cards": [self._card(card_id, "pro") for card_id in cache.CARD_IDS]}
        first_bytes = cache.serialize(first)
        second_bytes = cache.serialize(second)
        self.cache_path.write_bytes(first_bytes)
        cache.write_meta(self.cache_path, {"codex": {
            "fingerprint": codex.profile_fingerprint(self.home, self.env),
            "snapshotDigest": cache.digest_bytes(first_bytes)}})
        original = Path.read_bytes
        reads = []

        def reader(path):
            if path == self.cache_path:
                reads.append(path)
                return first_bytes if len(reads) == 1 else second_bytes
            return original(path)

        def boom():
            raise AssertionError("cache should hit")

        with patch.object(Path, "read_bytes", reader):
            code, out, _ = self.run_cli(
                {card_id: boom for card_id in cache.CARD_IDS})
        self.assertEqual(code, 0)
        self.assertEqual(len(reads), 1)
        self.assertEqual(json.loads(out)["cards"][1]["data"]["plan"], "plus")


class SignalFastCleanupTests(unittest.TestCase):
    def test_sigterm_ignored_agy_is_sigkilled_quickly(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            binary = home / ".local" / "bin" / "agy"
            write_text(binary, (
                "#!/bin/sh\n"
                "trap '' TERM\n"
                "echo $$ > \"$HOME/agy.pid\"\n"
                ": > \"$HOME/agy.started\"\n"
                "sleep 30\n"
                "echo done > \"$HOME/agy.done\"\n"
            ))
            binary.chmod(0o755)
            env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
            process = subprocess.Popen(
                [sys.executable, "-B", str(REPO / "scripts/quota/cli.py"),
                 "read", "--cache-path", str(home / "cache.json")],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(REPO))
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and process.poll() is None:
                    if (home / "agy.started").exists():
                        break
                    time.sleep(0.02)
                self.assertTrue((home / "agy.started").exists())
                started = time.monotonic()
                process.send_signal(signal.SIGTERM)
                process.communicate(timeout=5)
                elapsed = time.monotonic() - started
                self.assertNotEqual(process.returncode, 0)
                self.assertGreater(elapsed, 0.3)
                self.assertLess(elapsed, 1.0)
                child = int((home / "agy.pid").read_text(encoding="utf-8"))
                with self.assertRaises(ProcessLookupError):
                    os.kill(child, 0)
                self.assertFalse((home / "agy.done").exists())
            finally:
                if process.poll() is None:
                    process.kill()


class GroupDescendantCleanupTests(unittest.TestCase):
    def test_leader_exit_still_kills_ignoring_descendant(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            binary = home / ".local" / "bin" / "agy"
            script = (
                "#!%s\n"
                "import os, signal, time\n"
                "child = os.fork()\n"
                "if child == 0:\n"
                "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "    with open(os.environ['HOME'] + '/agy-child.pid', 'w') as f:\n"
                "        f.write(str(os.getpid()))\n"
                "    while True: time.sleep(1)\n"
                "with open(os.environ['HOME'] + '/agy-leader.pid', 'w') as f:\n"
                "    f.write(str(os.getpid()))\n"
                "open(os.environ['HOME'] + '/agy-started', 'w').close()\n"
                "time.sleep(30)\n" % sys.executable)
            write_text(binary, script)
            binary.chmod(0o755)
            env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
            process = subprocess.Popen(
                [sys.executable, "-B", str(REPO / "scripts/quota/cli.py"),
                 "read", "--cache-path", str(home / "cache.json")],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(REPO))
            leader = 0
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and process.poll() is None:
                    if (home / "agy-started").exists() and (home / "agy-child.pid").exists():
                        break
                    time.sleep(0.02)
                self.assertTrue((home / "agy-child.pid").exists())
                leader = int((home / "agy-leader.pid").read_text(encoding="utf-8"))
                started = time.monotonic()
                process.send_signal(signal.SIGTERM)
                process.communicate(timeout=5)
                self.assertLess(time.monotonic() - started, 1.0)
                child = int((home / "agy-child.pid").read_text(encoding="utf-8"))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    try:
                        os.kill(child, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.02)
                with self.assertRaises(ProcessLookupError):
                    os.kill(child, 0)
            finally:
                if process.poll() is None:
                    process.kill()
                if leader:
                    try:
                        os.killpg(leader, signal.SIGKILL)
                    except OSError:
                        pass


class EnvHookIgnoredTests(unittest.TestCase):
    def test_worker_env_hooks_are_ignored(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"value": 7}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {
                    "FERRET_QUOTA_HTTP_WORKER": "/bin/false",
                    "FERRET_QUOTA_HTTP_TIMEOUT": "0.001"}):
                value = http_client.get_json(
                    "http://127.0.0.1:%d/x" % server.server_port, {}, timeout=5)
            self.assertEqual(value, {"value": 7})
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
