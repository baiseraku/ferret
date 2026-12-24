"""Live Unix socket tests with a local mock executable on a pseudo-terminal."""
import json
import os
from pathlib import Path
import pty
import socket
import threading
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from scripts.codex_switch import sessions


MOCK = r"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

instance = os.environ["FERRET_CODEX_INSTANCE_ID"]
if os.getenv("USE_HOOK"):
    hook = Path(os.environ["FERRET_CODEX_REGISTER_CLI"]).with_name("session_hook.py")
    event = json.dumps(dict(thread_id=os.environ["TEST_UUID"], cwd=os.getcwd()))
    subprocess.run([sys.executable, "-B", str(hook)], input=event.encode(), check=True)
elif not os.getenv("SKIP_REGISTER"):
    result = subprocess.run([sys.executable, "-B", os.environ["FERRET_CODEX_REGISTER_CLI"],
        "sessions", "register", "--instance", instance, "--session", os.environ["TEST_UUID"]],
        stdout=subprocess.PIPE, check=True)
    assert json.loads(result.stdout)["ok"]
if "resume" in sys.argv[1:] and os.getenv("FAIL_RESUME"):
    sys.exit(2)
if os.getenv("IGNORE_TERM"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGWINCH, lambda *_: Path("resized").touch())
signal.signal(signal.SIGINT, lambda *_: Path("interrupted").touch())
with (Path(os.environ["HOME"]) / "calls").open("a") as stream:
    stream.write(json.dumps(dict(pid=os.getpid(), parent=os.getppid(), instance=instance,
        argv=sys.argv[1:], cwd=os.getcwd(), tty=all(os.isatty(fd) for fd in range(3)))) + "\n")
while not Path("finish").exists():
    time.sleep(.03)
"""


class LauncherTest(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform == "darwin" else None)
        self.addCleanup(box.cleanup)
        self.root = Path(box.name)
        self.sid = str(uuid.uuid4())
        binary = self.root / "mock-codex"
        binary.write_text("#!" + sys.executable + "\n" + MOCK, encoding="utf-8")
        binary.chmod(0o700)
        self.cli = Path(sessions.__file__).with_name("cli.py")
        env = patch.dict(os.environ, {
            "HOME": box.name, "CODEX_HOME": str(self.root / "home"),
            "FERRET_CODEX_BIN": str(binary), "TEST_UUID": self.sid,
            "FERRET_CODEX_SESSIONS_FILE": str(self.root / "sessions.json"),
            "FERRET_CODEX_LAUNCHERS_DIR": str(self.root / "sockets"),
            "HC_TERMINAL_ID": "t-test",
        })
        env.start()
        self.addCleanup(env.stop)

    def wait_for(self, predicate):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if predicate():
                return
            if self.parent.poll() is not None:
                self.fail("launcher exited early")
            time.sleep(0.03)
        self.fail("launcher timeout")

    def start(self, args=None, entry="launcher.py", **settings):
        args = args or ["initial", "prompt"]
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        try:
            self.parent = subprocess.Popen(
                [sys.executable, "-B", str(self.cli.with_name(entry)), *args],
                cwd=self.root, env=dict(os.environ, **settings), stdin=slave, stdout=slave,
                stderr=slave, start_new_session=True)
        finally:
            os.close(slave)
        self.addCleanup(self.cleanup_parent)
        self.calls = self.root / "calls"
        self.wait_for(lambda: self.calls.exists() and self.calls.stat().st_size > 0)
        self.first = json.loads(self.calls.read_text().splitlines()[0])
        self.instance = self.first["instance"]
        self.path = sessions.socket_path(self.instance)

    def cleanup_parent(self):
        if self.parent.poll() is None:
            (self.root / "finish").touch()
            self.parent.terminate()
            self.parent.wait(timeout=6)

    def command(self, action):
        result = subprocess.run(
            [sys.executable, "-B", str(self.cli), "sessions", action, "--instances", self.instance],
            capture_output=True, timeout=10)
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)["results"][0]

    def test_stop_resume_same_parent(self):
        self.start()
        self.assertTrue(self.first["tty"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.first["parent"], self.parent.pid)
        for sig, name in ((signal.SIGWINCH, "resized"), (signal.SIGINT, "interrupted")):
            self.parent.send_signal(sig)
            self.wait_for(lambda: (self.root / name).exists())
        stopped = self.command("stop")
        self.assertTrue(stopped["ok"], stopped)
        self.assertEqual(stopped["sessionId"], self.sid)
        self.assertIsNone(self.parent.poll())
        self.assertIsNone(stopped["childPid"])
        self.assertEqual(sessions.control_launchers([self.instance], "status")["results"][0]
                         ["status"], "stopped")
        resumed = self.command("resume")
        self.assertTrue(resumed["ok"], resumed)
        self.wait_for(lambda: len(self.calls.read_text().splitlines()) == 2)
        second = json.loads(self.calls.read_text().splitlines()[1])
        self.assertEqual(second["parent"], self.parent.pid)
        self.assertEqual(second["cwd"], self.first["cwd"])
        self.assertTrue(second["tty"])
        self.assertNotEqual(second["pid"], self.first["pid"])
        self.assertEqual(second["pid"], resumed["childPid"])
        self.assertEqual(second["argv"], ["--no-daemon", "resume", self.sid])
        self.assertEqual(second["instance"], self.instance)
        self.assertFalse(self.command("resume")["ok"])
        (self.root / "finish").touch()
        self.assertEqual(self.parent.wait(timeout=5), 0)
        self.assertFalse(self.path.exists())
        self.assertEqual(sessions.lookup(self.instance), {})

    def test_template_model_resume(self):
        path = str(self.root / "hc.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(path)
            server.listen(1)
            server.settimeout(5)
            def reply():
                conn, _ = server.accept()
                with conn:
                    conn.recv(4096)
                    labels = {"ferret.model": "gpt-6.3-astra", "ferret.effort": "high"}
                    row = dict(address="t-test", template="codex", labels=labels)
                    conn.sendall(json.dumps(dict(id=1, result=row)).encode() + b"\n")
            worker = threading.Thread(target=reply, daemon=True)
            worker.start()
            self.start(["codex", "--herdr-template"], entry="agent_launcher.py", HC_SOCKET=path)
            worker.join(5)
        args = ["--no-daemon", "--model", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"']
        self.assertEqual(self.first["argv"], args)
        self.assertEqual(sessions.lookup(self.instance)["helperOptions"]["effort"], "high")
        self.assertTrue(self.command("stop")["ok"])
        self.assertTrue(self.command("resume")["ok"])
        second = json.loads(self.calls.read_text().splitlines()[1])
        self.assertEqual(second["argv"], args + ["resume", self.sid])

    def test_blank_stop_resume(self):
        self.start(["-m", "example", "--", "--remote"], SKIP_REGISTER="1")
        self.assertEqual(self.first["argv"][0], "--no-daemon")
        self.assertTrue(self.command("stop")["ok"])
        paused, = sessions.discover_sessions(lambda _: [])["sessions"]
        self.assertTrue(paused["canAutoRestore"])
        self.assertIsNone(paused["sessionId"])
        self.assertTrue(self.command("resume")["ok"])
        second = json.loads(self.calls.read_text().splitlines()[1])
        self.assertEqual(second["argv"], ["--no-daemon", "-m", "example"])
        self.assertEqual(second["cwd"], self.first["cwd"])

    def test_explicit_remote(self):
        args = ["resume", self.sid, "--remote=ws://localhost:9999", "--remote-auth-token-env", "TOKEN"]
        self.start(args, USE_HOOK="1")
        self.assertEqual(self.first["argv"], args)
        self.assertTrue(self.command("stop")["ok"])
        self.assertTrue(self.command("resume")["ok"])
        second = json.loads(self.calls.read_text().splitlines()[1])
        self.assertEqual(second["argv"], ["--remote", "ws://localhost:9999",
                                          "--remote-auth-token-env", "TOKEN", "resume", self.sid])

    def test_resume_failure(self):
        self.start(FAIL_RESUME="1")
        self.assertTrue(self.command("stop")["ok"])
        self.assertEqual(self.command("resume")["error"], "resume_exited")
        self.assertIsNone(self.parent.poll())

    def test_unsafe_socket(self):
        self.start()
        self.path.chmod(0o666)
        self.assertFalse(self.command("stop")["ok"])
        self.assertIsNone(self.parent.poll())

    def hook(self, generation, sid, cwd):
        env = dict(os.environ, HC_TERMINAL_ID="", HERDR_PANE_ID="",
                   FERRET_CODEX_INSTANCE_ID=self.instance,
                   FERRET_CODEX_GENERATION=str(generation))
        return subprocess.run([sys.executable, "-B", str(self.cli.with_name("session_hook.py"))],
                              input=json.dumps(dict(session_id=sid, cwd=str(cwd))).encode(),
                              capture_output=True, env=env)

    def test_hook_generation_and_paused_discovery(self):
        self.start(args=["-p", "dev", "--model=example", "-C", ".", "--no-daemon",
                         "--approve-for-me", "--dangerously-bypass-approvals-and-sandbox",
                         "--unknown-flag", "prompt"],
                   USE_HOOK="1", HC_TERMINAL_ID="", HERDR_PANE_ID="")
        row = sessions.lookup(self.instance)
        self.assertEqual(row["generation"], 1)
        self.assertEqual(row["sessionId"], self.sid)
        self.assertEqual(row["codexHome"], str((self.root / "home").resolve()))
        checks = {self.instance: dict(sessionId=self.sid, childPid=self.first["pid"] + 1)}
        failed = sessions.control_launchers([self.instance], "stop_for_switch", expected=checks)
        self.assertEqual(failed["results"][0]["error"], "expectation_mismatch")
        checks[self.instance]["childPid"] = self.first["pid"]
        checks[self.instance]["sessionId"] = str(uuid.uuid4())
        self.assertFalse(sessions.control_launchers(
            [self.instance], "stop_for_switch", expected=checks)["ok"])
        latest = self.root / "latest"
        latest.mkdir()
        self.assertEqual(self.hook(1, self.sid, latest).returncode, 0)
        checks[self.instance]["sessionId"] = self.sid
        stopped = sessions.control_launchers([self.instance], "stop_for_switch", expected=checks)
        self.assertTrue(stopped["ok"])
        item = sessions.discover_sessions(lambda _: [])["sessions"][0]
        self.assertEqual(item["state"], "paused")
        self.assertEqual(item["childPid"], 0)
        self.assertTrue(item["canAutoRestore"])
        self.assertEqual(item["herdrAddress"], "instance:" + self.instance)
        self.assertNotEqual(self.hook(1, str(uuid.uuid4()), latest).returncode, 0)
        self.assertTrue(self.command("resume")["ok"])
        self.wait_for(lambda: len(self.calls.read_text().splitlines()) == 2)
        call = json.loads(self.calls.read_text().splitlines()[1])
        self.assertEqual(call["cwd"], str(latest))
        self.assertEqual(call["argv"], ["-p", "dev", "--model", "example", "-C", str(latest),
                                        "--no-daemon", "--approve-for-me",
                                        "--dangerously-bypass-approvals-and-sandbox",
                                        "resume", self.sid])
        self.assertEqual(sessions.lookup(self.instance)["generation"], 2)
        self.assertNotEqual(self.hook(1, str(uuid.uuid4()), latest).returncode, 0)
        self.assertEqual(sessions.lookup(self.instance)["sessionId"], self.sid)

    def test_stop_timeout_keeps_running(self):
        self.start(IGNORE_TERM="1")
        result = sessions.control_launchers([self.instance], "stop_for_switch",
                                            timeout={self.instance: 0.6})
        self.assertEqual(result["results"][0]["error"], "stop_timeout")
        row = sessions.lookup(self.instance)
        self.assertEqual(row["state"], "running")
        self.assertEqual(row["childPid"], self.first["pid"])
        self.assertFalse(self.command("resume")["ok"])

    def test_hook_outside_launcher(self):
        result = subprocess.run([sys.executable, "-B", str(self.cli.with_name("session_hook.py"))],
                                env=dict(os.environ, FERRET_CODEX_INSTANCE_ID=""),
                                input=b"not json", capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))
        self.assertFalse((self.root / "sessions.json").exists())
