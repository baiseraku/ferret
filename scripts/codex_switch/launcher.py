"""Run Codex on the inherited terminal while keeping a stable launcher PID."""
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from codex_switch import sessions
else:
    from . import sessions


def connection_args(args):
    """Global connection options can appear on either side of the resume subcommand."""
    options = []
    tokens = iter(args[:args.index("--")] if "--" in args else args)
    for arg in tokens:
        option, sep, value = arg.partition("=")
        if option in ("--remote", "--remote-auth-token-env"):
            options.extend([option, value if sep else next(tokens, "")])
    return options


def safe_args(args, cwd):
    """Only preserve explicit CLI options before the initial prompt."""
    allowed = {"-p", "--profile", "-C", "--cd", "-m", "--model",
               "-s", "--sandbox", "-a", "--ask-for-approval"}
    result = connection_args(args)
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg == "--" or not arg.startswith("-"):
            break
        if arg in ("--no-daemon", "--approve-for-me", "--dangerously-bypass-approvals-and-sandbox"):
            result.append(arg)
            continue
        option, sep, value = arg.partition("=")
        if option in ("--remote", "--remote-auth-token-env"):
            if not sep:
                index += 1
            continue
        if option not in allowed:
            continue
        if not sep:
            if index >= len(args) or args[index].startswith("-"):
                continue
            value = args[index]
            index += 1
        if cwd is not None and option in ("-C", "--cd"):
            value = cwd
        if value and not value.startswith("-"):
            result.extend([option, value])
    return result


class Launcher:
    def __init__(self, settings=None):
        self.helper_options = settings
        self.instance = secrets.token_hex(8)
        self.path = sessions.socket_path(self.instance)
        self.cwd = os.getcwd()
        self.binary = os.environ.get("FERRET_CODEX_BIN") or "codex"
        self.env = dict(os.environ, FERRET_CODEX_INSTANCE_ID=self.instance,
                        FERRET_CODEX_REGISTER_CLI=str(Path(__file__).resolve().with_name("cli.py")))
        self.guard = threading.Lock()
        self.closing = False
        self.child = None
        self.paused = False
        self.generation = 0
        self.home = sessions.vault.home_path().resolve()
        self.env["CODEX_HOME"] = str(self.home)

    def record(self, state, pid, cwd=None):
        sessions.register_session(self.instance, None, cwd=cwd, launcher_pid=os.getpid(),
                                  child_pid=pid, generation=self.generation, state=state,
                                  codex_home=self.home, helper_options=self.helper_options)

    def spawn(self, args, cwd):
        self.generation += 1
        self.env["FERRET_CODEX_GENERATION"] = str(self.generation)
        # Publish before Popen so even an immediate SessionStart can register.
        self.record("starting", None, cwd)
        flags = args[:args.index("--")] if "--" in args else args
        if not any(arg == "--remote" or arg.startswith("--remote=") or arg == "--no-daemon"
                   for arg in flags):
            args = ["--no-daemon", *args]
        self.child = subprocess.Popen([self.binary, *args], cwd=cwd, env=self.env)
        self.record("running", self.child.pid)

    def signal(self, signum, frame):
        if signum in (signal.SIGTERM, signal.SIGHUP):
            self.closing = True
        child = self.child
        if child is not None:
            try:
                if signum == signal.SIGINT:
                    try:
                        if os.tcgetpgrp(0) == os.getpgrp() == os.getpgid(child.pid):
                            return  # The foreground group already receives terminal Ctrl+C.
                    except OSError:
                        pass
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    def handle(self, action, request=None):
        request = request or {}
        with self.guard:
            row = sessions.lookup(self.instance)
            sid = row.get("sessionId")
            error = None
            if self.closing:
                error = "closing"
            elif action == "stop_for_switch":
                expected_sid = request.get("expectedSessionId", request.get("sessionId", sid))
                expected_pid = request.get("expectedChildPid", request.get("childPid", row.get("childPid")))
                if expected_sid != sid or expected_pid != row.get("childPid"):
                    error = "expectation_mismatch"
                elif not self.paused and self.child.poll() is not None:
                    error = "already_exited"
                else:
                    budget = max(0.05, min(5.0, float(request.get("timeout", 8)) - 0.1))
                    if self.child.poll() is None:
                        self.child.terminate()
                    try:
                        self.child.wait(timeout=budget)
                    except subprocess.TimeoutExpired:
                        error = "stop_timeout"
                    if not error:
                        self.paused = True
                        self.record("paused", 0)
                        sid = sessions.lookup(self.instance).get("sessionId")
                        if sid != expected_sid:
                            error = "session_changed"
            elif action == "resume":
                if not self.paused or self.child.poll() is None:
                    error = "not_stopped"
                else:
                    try:
                        cwd = row.get("cwd") or self.cwd
                        options = safe_args(self.args, cwd if sid else None)
                        if self.helper_options and "effort" in self.helper_options:
                            effort = self.helper_options["effort"]
                            options.extend(["-c", f'model_reasoning_effort="{effort}"'])
                        if sid:
                            options.extend(["resume", sessions.session_uuid(sid)])
                        self.spawn(options, cwd)
                        time.sleep(0.25)
                        if self.child.poll() is None:
                            self.paused = False
                        else:
                            self.record("paused", 0)
                            error = "resume_exited"
                    except OSError:
                        if self.child.poll() is not None:
                            self.record("paused", 0)
                        error = "resume_failed"
            elif action != "status":
                error = "invalid_action"
            alive = self.child is not None and self.child.poll() is None
            return dict(ok=not error, launcherPid=os.getpid(), status="running" if alive else "stopped",
                        sessionId=sid, childPid=self.child.pid if alive else None, error=error)

    def listen(self, server):
        while not self.closing:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(2)
                    if sessions.peer_uid(conn) != os.getuid():
                        continue
                    request = sessions.receive(conn)
                    if not isinstance(request, dict):
                        continue
                    result = self.handle(request.get("action"), request)
                    conn.sendall((json.dumps(result) + "\n").encode("utf-8"))
                except (OSError, TypeError, ValueError, sessions.vault.SwitchError):
                    continue

    def unregister(self):
        sessions.unregister_session(self.instance)

    def run(self, args):
        for sig in (signal.SIGWINCH, signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, self.signal)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            mask = os.umask(0o177)
            try:
                server.bind(str(self.path))
            finally:
                os.umask(mask)
            try:
                self.path.chmod(0o600)
                server.listen(8)
                server.settimeout(0.2)
                self.args = args
                self.spawn(args, self.cwd)
                worker = threading.Thread(target=self.listen, args=(server,), daemon=True)
                worker.start()
                while not self.closing:
                    with self.guard:
                        if not self.paused and self.child.poll() is not None:
                            self.closing = True
                            break
                    time.sleep(0.05)
                worker.join(timeout=6)
                return self.child.poll() or 0
            finally:
                self.closing = True
                if self.child is not None and self.child.poll() is None:
                    self.child.terminate()
                    try:
                        self.child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self.child.kill()
                        try:
                            self.child.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            pass
                self.path.unlink(missing_ok=True)
                self.unregister()


if __name__ == "__main__":
    try:
        sys.exit(Launcher().run(sys.argv[1:]))
    except Exception:
        sys.exit("Ferret: Codex launcher failed")
