"""Local AppKit bridge. Read only the roster and notes, never CLI answers."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_mcp"

from . import dashboard_boards
from .desktop import base_dir, enabled
from .maintenance import folders, clean
from .mail import Mailbox
from .pool import Project


def projects():
    for path in folders(base_dir()):
        for record in path.glob("*.json"):
            try:
                if record.is_symlink():
                    continue
                root = Path(json.loads(record.read_text())["project"])
                if root.is_absolute():
                    project = Project(root)
                    if project.path == path:
                        yield project
                        break
            except (ValueError, TypeError, KeyError, OSError):
                continue


def history(project, team, members):
    path = project.path / "mail.sqlite3"
    if not path.is_file() or path.is_symlink():
        return []
    allowed = {"agy", "user:" + team, *(m["id"] for m in members)}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.create_function("member", 1, allowed.__contains__)
        rows = db.execute("""SELECT sender,recipient,body,stamp FROM notes
            WHERE member(sender) AND member(recipient) ORDER BY seq DESC LIMIT 60""").fetchall()
        return [dict(row) for row in reversed(rows)]


def request(args):
    if "clean" in args:
        return dict(removed=clean(base_dir(), args["clean"]))
    if "launch" in args:
        marker = base_dir() / "launch-desktop"
        if args["launch"] is True:
            marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            marker.touch(mode=0o600)
        else:
            marker.unlink(missing_ok=True)
    groups, sources = {}, {}
    for project in projects():
        for row in project.list():
            team = row.get("team", "legacy")
            key = hashlib.sha256((project.path.name + team).encode()).hexdigest()
            sources[key] = project
            group = groups.setdefault(key, dict(key=key, team=team, project=str(project.root),
                                                members=[], updated=row["updated"]))
            group["members"].append({k: row.get(k) for k in ("id", "name", "state", "model", "effort")})
    ordered = sorted(groups.values(), key=lambda g: -g["updated"])
    for group in ordered:
        group["members"].sort(key=lambda m: (m["name"], m["id"]))
    selected = groups.get(args.get("key"))
    if "text" in args:
        if not selected:
            raise ValueError("协作组已断开")
        project = sources[selected["key"]]
        Mailbox(project).dashboard_note(selected["team"], args["to"], args["text"])
        return dict(sent=True)
    selected = selected or next(iter(ordered), None)
    notes = history(sources[selected["key"]], selected["team"], selected["members"]) if selected else []
    board = dashboard_boards.view(args, selected, project=sources[selected["key"]]) if selected else None
    return dict(groups=ordered, key=selected and selected["key"], notes=notes, launch=enabled(), board=board)


if __name__ == "__main__":
    from . import herdr
    try:
        args = json.load(sys.stdin)
        if not isinstance(args, dict):
            raise ValueError()
        if "mode" in args:
            from remote_mcp.agents.collaboration import switch
            try:
                result = switch(args["mode"], stop_core=herdr.stop_core)
            except ValueError as exc:
                print(json.dumps(dict(errorCode="mode", detail=str(exc))))
                sys.exit(1)
        elif "herdrIds" in args:
            from . import herdr_ids
            try:
                result = herdr_ids.handle(args["herdrIds"])
            except ValueError as exc:
                text = str(exc)
                if text.startswith("CONFIRM_REQUIRED:"):
                    print(json.dumps(dict(errorCode="confirm_required", detail=text.split(":", 1)[1]), ensure_ascii=False))
                else:
                    print(json.dumps(dict(errorCode="invalid_request", detail=text), ensure_ascii=False))
                sys.exit(1)
        else:
            mode = herdr.selected_mode()
            if mode != "herdr" and any(k in args for k in ("pair", "notifyPeers", "maintain", "autoKeep")):
                raise ValueError()
            if mode != "desktop" and "launch" in args:
                raise ValueError()
            if "clean" in args:
                result = request(args)
            elif mode in ("native", "t3code"):
                if set(args) - {"key", "board", "focus"}:
                    raise ValueError()
                result = dict(mode=mode, groups=[], key=None, notes=[], launch=False)
            else:
                result = (herdr.request if mode == "herdr" else request)(args)
                if "groups" in result:
                    result["mode"] = mode
        print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:
        code = "invalid_request" if isinstance(exc, (ValueError, KeyError)) else "dashboard_unavailable"
        print(json.dumps(dict(ok=False, errorCode=code)))
        sys.exit(1)
