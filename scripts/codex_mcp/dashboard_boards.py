"""Read-only dashboard projections. Resolve every board from the selected live roster."""
from datetime import datetime

from codex_switch import vault
from . import board, herdr, herdr_board


def families(group, agents):
    managed = herdr_board.verified(agents)
    roots = {}
    for member in [group["leader"], *group["members"]]:
        source = member["address"]
        if source not in managed:
            continue
        try:
            root = herdr_board.family(agents, managed, source)
        except ValueError:
            continue
        main = agents[root][1]
        title = f'{main["name"]} · {root}'
        scope = herdr_board.scope_for(agents, managed, root)
        roots.setdefault(root, (title, scope, {}))[2][member["id"]] = member["name"]
    return herdr.support(), list(roots.values())


def desktop(group, project):
    roots = {}
    for item in group["members"]:
        try:
            row = project.load(item["id"])
        except ValueError:
            continue
        owner = row.get("supervisor")
        if owner and row.get("team") == group["team"] and group["team"] != "legacy":
            roots.setdefault(owner, {})[row["id"]] = row["name"]
    return project.path, [(next(iter(names.values())) + " 等" if len(names) > 1 else next(iter(names.values())),
                           [owner, group["team"]], names) for owner, names in roots.items()]


def view(args, group, *, agents=None, project=None):
    if "board" not in args or not group:
        return None
    result = dict(choices=[])
    try:
        base, entries = families(group, agents) if agents is not None else desktop(group, project)
        choices = []
        sources = {}
        focus = None
        for title, scope, names in entries:
            # The identifier is for UI selection only. Never pass it to storage as a path.
            key = vault.digest(board.encode([str(base), scope]))
            if project is not None:
                title = f'{key[:6]} · 成员 {title}'
            choices.append(dict(id=key, title=title))
            sources[key] = scope, names
            if args.get("focus") in names:
                focus = key
        if not choices:
            return dict(choices=[], error="当前没有可查看的受管主 Agent")
        selected = args["board"]
        if selected not in sources:
            selected = focus or choices[0]["id"]
        result = dict(choices=choices, selected=selected)
        scope, names = sources[selected]
        data = board.access(base, scope, "supervisor")
        notes = []
        for note in data["notes"]:
            sender = note["sender"]
            name = "主 Agent" if sender == "supervisor" else names.get(sender, sender.split("@")[0])
            notes.append(dict(sender=sender, name=name, body=note["text"],
                              stamp=datetime.fromisoformat(note["time"].replace("Z", "+00:00")).timestamp()))
        return dict(result, notes=notes, bytes=data["bytes"], limit=data["limit"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError, vault.SwitchError):
        return dict(result, error="共享信息板读取失败，稍后重试")
