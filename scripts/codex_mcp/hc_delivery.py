"""Post-delivery hook. Never invokes hc or sends a second message."""
import os
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_mcp"

from . import herdr


def sent_args(args):
    """Parse only known hc send forms. Ignore ambiguous invocations."""
    args = iter(args)
    verb = next(args, None)
    if verb == "--json":
        verb = next(args, None)
    if verb != "send":
        return None
    fields = []
    for arg in args:
        if arg == "--":
            fields.extend(args)
            break
        if arg in ("--if", "--timeout"):
            next(args, None)
        elif arg in ("--wait", "--json", "--force") or arg.startswith(("--if=", "--timeout=")):
            continue
        elif arg.startswith("-"):
            return None
        else:
            fields.append(arg)
    if len(fields) != 2 or "/" in fields[0] or not fields[1].strip():
        return None
    return fields


def capture(args):
    pair = sent_args(args)
    sender = os.getenv("HC_TERMINAL_ID")
    if not sender or not pair or not herdr.active():
        return False
    target, body = pair
    agents = herdr.agents_online()
    if sender not in agents:
        return False
    matches = [address for address, (row, _) in agents.items()
               if address == target or row.get("name") == target]
    if len(matches) != 1 or matches[0] == sender:
        return False
    recipient = matches[0]
    from . import peer_links
    origin, endpoint = agents[sender][1], agents[recipient][1]
    for bucket in peer_links.groups(agents):
        if {origin["id"], endpoint["id"]} <= peer_links.roster(bucket).keys():
            first, second = origin["id"], endpoint["id"]
            related = (origin["parentID"] == second or endpoint["parentID"] == first or
                       (origin["parentID"] and origin["parentID"] == endpoint["parentID"]))
            if not related and not any({link["a"], link["b"]} == {first, second}
                                       for link in peer_links.links(bucket)):
                return False
            group = bucket["key"]
            break
    else:
        return False
    preview = body if len(body) <= 4000 else body[:4000] + "…"
    herdr.record(group, origin["id"], endpoint["id"], preview)
    return True


if __name__ == "__main__":
    capture(sys.argv[1:])
