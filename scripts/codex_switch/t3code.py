"""T3 owns its stdio sessions and reloads the default Codex home's auth.json."""
import json
import os
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_switch"

from . import vault


def settings_path(home):
    base = os.environ.get("T3CODE_HOME") or home / ".t3"
    return Path(base).expanduser() / "userdata/settings.json"


def account_state(settings, home):
    provider = settings.get("providerInstances", {}).get("codex", {})
    if provider.get("driver", "codex") != "codex" or provider.get("enabled") is False:
        return "disabled"
    config = provider.get("config", {})
    if config.get("enabled") is False:
        return "disabled"
    override = config.get("shadowHomePath", "").strip() or config.get("homePath", "").strip()
    if not override:
        for entry in reversed(provider.get("environment", [])):
            if entry.get("name") == "CODEX_HOME":
                override = entry.get("value")
                if not isinstance(override, str):
                    return "unknown"
                break
    path = Path(override or home / ".codex").expanduser()
    if not path.is_absolute():
        return "unknown"
    return "shared" if path.resolve() == vault.home_path().resolve() else "separate"


def status():
    home = Path.home()
    selected = False
    try:
        config = home / "Library/Application Support/Ferret/config.json"
        if config.exists():
            selected = json.loads(config.read_bytes()).get("collaborationMode") == "t3code"
        if not selected:
            return None
        path = settings_path(home)
        if not path.exists():
            return dict(required=True, state="missing")
        state = account_state(json.loads(path.read_bytes()), home)
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
        state = "unknown"
    return dict(required=selected, state=state)


def switch(**kwargs):
    info = status()
    if info and info["required"] and info["state"] != "shared":
        raise vault.SwitchError("t3_home_unconfirmed")
    return vault.switch_account(**kwargs)


def launch(agent, args):
    # Never attach the TTY supervisor or inject CLI flags into JSON-RPC/ACP.
    if agent not in ("codex", "agy", "claude", "mcode"):
        raise ValueError("unsupported T3 agent")
    env = dict(os.environ)
    for key in ("FERRET_CODEX_INSTANCE_ID", "FERRET_CODEX_GENERATION", "FERRET_CODEX_REGISTER_CLI"):
        env.pop(key, None)
    env.update(FERRET_AGENT=agent, FERRET_AGENT_HOST="t3code")
    own = Path(__file__).resolve().parent / "t3-bin"
    dirs = os.get_exec_path(env) + [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin",
                                    str(Path.home() / ".bun/bin"), str(Path.home() / ".volta/bin")]
    dirs.extend(str(path) for path in sorted(Path.home().glob(".nvm/versions/node/*/bin"), reverse=True))
    for folder in dirs:
        if not os.path.isabs(folder):
            continue
        binary = shutil.which(agent, path=folder)
        if binary and Path(binary).resolve().parent != own:
            # npm installs mcode with an env node shebang. GUI launches can
            # find the CLI via the nvm fallback but lack its sibling runtime.
            if agent == "mcode" and shutil.which("node", path=folder):
                env["PATH"] = os.pathsep.join([folder, *os.get_exec_path(env)])
            if agent == "codex" and args[:1] == ["app-server"] and "--version" not in args:
                from .t3_idle import identity, relay
                path = vault.home_path() / "auth.json"
                original = identity(path)
                if original and not any(a.split("=")[0] == "--listen" for a in args):
                    return relay([binary, *args], env, path, original)
            os.execve(binary, [binary, *args], env)
    raise FileNotFoundError(f"找不到 {agent} 可执行文件")


if __name__ == "__main__":
    sys.exit(launch(sys.argv[1], sys.argv[2:]))
