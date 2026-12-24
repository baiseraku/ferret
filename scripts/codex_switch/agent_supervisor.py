"""Keep agy and mcode attached to their original PTY while the CLI sleeps."""
import os
import sqlite3
import subprocess

from . import agent_history as history, sessions, vault
from .agent_launcher import registry, update
from .launcher import Launcher


class AgentSupervisor(Launcher):
    def __init__(self, agent, settings):
        super().__init__(settings)
        self.agent = agent
        self.env = dict(os.environ, FERRET_AGENT=agent, FERRET_AGENT_INSTANCE_ID=self.instance)
        for key in ("FERRET_CODEX_INSTANCE_ID", "FERRET_CODEX_GENERATION", "FERRET_CODEX_REGISTER_CLI"):
            self.env.pop(key, None)
        self.address = self.env.get("HC_TERMINAL_ID") or self.env.get("HERDR_PANE_ID")
        self.sleep_row = None

    def unregister(self):
        update(self.instance)

    def spawn(self, args, cwd):
        self.generation += 1
        self.child = subprocess.Popen([self.agent, *args], cwd=cwd, env=self.env)
        session = self.sleep_row["sessionId"] if self.sleep_row else None
        if self.agent == "mcode" and "--session" in args:
            index = args.index("--session")+1
            if index < len(args):
                session = args[index]
        update(self.instance, dict(agent=self.agent, instanceId=self.instance, generation=self.generation,
               helperOptions=self.helper_options, launcherPid=os.getpid(), childPid=self.child.pid,
               state="running", cwd=cwd, herdrAddress=self.address, controllable=True,
               sessionId=session, runtime=history.runtime(self.env) if self.agent == "mcode" else None))

    def pause(self, row, request):
        if self.agent == "agy":
            row = dict(row, sessionId=history.agy_id(self.child.pid))
        sid = row.get("sessionId")
        if (self.paused or row.get("state") != "running" or not sid or not request.get("created")
                or row["childPid"] != self.child.pid or request.get("expectedChildPid") != self.child.pid
                or request.get("expectedSessionId") != sid or self.child.poll() is not None
                or not history.resume_args(self.agent, self.args, sid) or not history.saved(row)):
            return "expectation_mismatch"
        if self.agent == "mcode":
            current = sessions._load(registry()).get(self.instance)
            if current != row:
                return "conversation_changed"
        self.child.terminate()
        try:
            self.child.wait(timeout=4)
        except subprocess.TimeoutExpired:
            return "stop_timeout"
        self.paused = True
        self.sleep_row = dict(row, childPid=0, state="paused",
            studioSleep=dict(created=request["created"], session=sid, address=self.address, launcher=os.getpid()))
        update(self.instance, self.sleep_row)
        return None

    def wake(self, row, request):
        if (not self.paused or self.sleep_row != row or not sessions.sleeping(row)
                or row["sessionId"] != request.get("expectedSessionId") or not history.saved(row)):
            return "not_stopped"
        args = history.resume_args(self.agent, self.args, row["sessionId"])
        if not args:
            return "unsupported_args"
        try:
            self.spawn(args, self.cwd)
            # Early startup errors must not close the original terminal.
            try:
                self.child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.paused = False
                self.sleep_row = None
                return None
        except OSError:
            pass
        update(self.instance, self.sleep_row)
        return "resume_failed"

    def handle(self, action, request=None):
        with self.guard:
            row = sessions._load(registry()).get(self.instance, {})
            error = None
            try:
                if self.closing or row.get("launcherPid") != os.getpid():
                    error = "closing"
                elif action == "hibernate":
                    error = self.pause(row, request or {})
                elif action == "wake":
                    error = self.wake(row, request or {})
                elif action != "status":
                    error = "invalid_action"
            except (OSError, KeyError, TypeError, ValueError, sqlite3.Error, subprocess.SubprocessError,
                    vault.SwitchError):
                error = "verification_failed"
            alive = self.child.poll() is None
            return dict(ok=not error, error=error, launcherPid=os.getpid(),
                        sessionId=(self.sleep_row or row).get("sessionId"),
                        childPid=self.child.pid if alive else None, status="running" if alive else "stopped")
