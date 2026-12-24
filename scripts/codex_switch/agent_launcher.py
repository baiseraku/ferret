"""Local Herdr and T3 Code entry point. Only Codex participates in account switching."""
import os
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_switch"

from . import helper_options, sessions, vault
from .launcher import Launcher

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
    from .agent_supervisor import AgentSupervisor
    code = AgentSupervisor(agent, settings).run(args)
    return code if code >= 0 else 128 - code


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
