"""Read or post from the current Herdr agent. Never accept a board or sender ID."""
import json
import os
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_mcp"

from codex_switch import studio_client
from . import board, herdr


def not_exited(pid):
    if type(pid) is not int or pid < 2:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def registrations():
    for item in studio_client.list_instances():
        if item.get("state") == "running" and item.get("herdrAddress") and item.get("instanceId"):
            yield item["instanceId"], item


def verified(agents):
    result = {}
    for key, item in registrations():
        source = item["herdrAddress"]
        if source not in agents:
            continue
        row = agents[source][0]
        pid = (row.get("foreground") or {}).get("pid")
        if (type(pid) is int and pid > 1 and pid in (item.get("launcherPid"), item.get("childPid"))
                and not_exited(item.get("childPid"))
                and not_exited(item.get("launcherPid"))):
            if source in result:
                result[source] = None
            else:
                result[source] = (key, item["childPid"])
    return {address: entry for address, entry in result.items() if entry}


def caller(managed, *, mcp):
    # A stdio server can have a filtered environment. Match its actual parent.
    # CLI commands run in separate sandbox sessions and inherit the launcher ID.
    address = os.getenv("HC_TERMINAL_ID")
    instance = (os.getenv("STUDIO_INSTANCE_ID")
                or os.getenv("FERRET_CODEX_INSTANCE_ID")
                or os.getenv("FERRET_AGENT_INSTANCE_ID"))
    for source, (key, child) in managed.items():
        matches = child == os.getppid() if mcp else source == address and key == instance
        if matches:
            return source
    raise ValueError("无法确认当前 Herdr 受管终端")


def family(agents, managed, source):
    row, _ = agents[source]
    parent = row["parent"]
    # Never promote an orphan or follow peer links, workspace leaders or grandparents.
    root = source if parent is None else parent
    if root not in managed or agents[root][0]["parent"] is not None:
        raise ValueError("主 Agent 不在线或不是直属 helper")
    leader, _ = agents[root]
    if parent is not None and leader["created_ms"] > row["created_ms"]:
        raise ValueError("父终端已更换")
    return root


def scope_for(agents, managed, root):
    return [str(herdr._core_socket()), agents[root][1]["id"], managed[root][0]]


def access(text=None, *, mcp=False):
    if not herdr.active() or os.getenv("FERRET_HELPER_CHILD") == "1":
        raise ValueError("仅限 Herdr 模式的受管 Agent")
    agents = herdr.agents_online()
    managed = verified(agents)
    source = caller(managed, mcp=mcp)
    root = family(agents, managed, source)
    scope = scope_for(agents, managed, root)
    sender = "supervisor" if root == source else agents[source][1]["id"]
    return board.access(herdr.support(), scope, sender, text)


if __name__ == "__main__":
    if sys.argv[1:] not in (["read"], ["post"]):
        sys.exit("usage: herdr_board.py read | post < text")
    try:
        text = sys.stdin.read(board.LIMIT + 1) if sys.argv[1] == "post" else None
        print(json.dumps(access(text), ensure_ascii=False, separators=(",", ":")))
    except (OSError, KeyError, TypeError, vault.SwitchError):
        sys.exit("无法核对 Herdr 终端或读写留言板，请检查运行状态及权限。")
    except ValueError as exc:
        sys.exit(str(exc))
