"""Local Herdr and T3 Code entry point. Only Codex participates in account switching."""
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_switch import helper_options, sessions, vault
from codex_switch.launcher import Launcher

AGENTS = ("codex", "agy", "mcode")


def registry():
    root = Path.home() / "Library/Application Support/Ferret"
    vault.directory(root, private=not root.exists())
    return root / "agent-processes.json"


def not_exited(pid):
    if type(pid) is not int or pid < 2:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        # A sandbox can deny signal 0. Keep the record and rely on Herdr's
        # live terminal address + foreground PID match for identification.
        return True
    except OSError:
        return False


def update(key, row=None):
    path = registry()
    with vault.locked(path.with_suffix(".lock"), wait=True):
        entries = {k: v for k, v in sessions._load(path).items()
                   if k != key and not_exited(v.get("launcherPid"))}
        if row:
            entries[key] = row
        vault.write(path, entries)


def registered(agent, address, pid, expected=None):
    if agent not in AGENTS or not address or type(pid) is not int or pid < 2:
        return False
    path = sessions._registry() if agent == "codex" else registry()
    for row in sessions._load(path).values():
        if (row.get("agent", "codex") == agent and row.get("herdrAddress") == address
                and row.get("state") == "running" and pid in (row.get("launcherPid"), row.get("childPid"))
                and not_exited(row.get("launcherPid")) and not_exited(row.get("childPid"))):
            if expected is None:
                return True
            actual = row.get("helperOptions") or {}
            if any(actual.get(key) != expected.get(key) for key in ("require_mcp", "mcp_scope")):
                return False
            return all(actual.get(k) == v for k, v in expected.items())
    return False


def supervise(agent, args, settings=None):
    # Keep stdin, cwd, terminal group and native approval behavior intact.
    env = dict(os.environ)
    for name in ("FERRET_CODEX_INSTANCE_ID", "FERRET_CODEX_GENERATION", "FERRET_CODEX_REGISTER_CLI"):
        env.pop(name, None)
    key = secrets.token_hex(12)
    env.update(FERRET_AGENT=agent, FERRET_AGENT_INSTANCE_ID=key)
    child = None
    pending = []

    def forward(sig, _frame):
        if child is None:
            pending.append(sig)
            return
        try:
            if sig == signal.SIGINT and os.isatty(0) and os.tcgetpgrp(0) == os.getpgrp():
                return
            child.send_signal(sig)
        except ProcessLookupError:
            pass

    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT, signal.SIGWINCH):
        signal.signal(sig, forward)
    child = subprocess.Popen([agent, *args], env=env)
    try:
        for sig in pending:
            forward(sig, None)
        update(key, dict(agent=agent, instanceId=key, helperOptions=settings, launcherPid=os.getpid(),
                         childPid=child.pid, state="running", cwd=os.getcwd(),
                         herdrAddress=env.get("HC_TERMINAL_ID") or env.get("HERDR_PANE_ID")))
        code = child.wait()
        return code if code >= 0 else 128 - code
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        update(key)


def main(args):
    if len(args) >= 2 and args[0] == "--t3":
        from codex_switch.t3code import launch
        return launch(args[1], args[2:])
    if not args or args[0] not in AGENTS:
        sys.exit("Usage: agent_launcher.py {codex|agy|mcode} [CLI arguments...]")
    agent, cli = args[0], args[1:]
    settings = None
    if cli == ["--herdr-template"]:
        settings = helper_options.template_options(agent, os.getenv("HC_TERMINAL_ID") or os.getenv("HERDR_PANE_ID"))
        cli = helper_options.arguments(agent, settings)
    if agent == "codex":
        return Launcher(settings).run(cli)
    return supervise(agent, cli, settings)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, vault.SwitchError) as error:
        sys.exit(f"Ferret launcher: {error}")
