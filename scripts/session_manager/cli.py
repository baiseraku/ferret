"""JSON CLI for Ferret's local session manager (read-only by default)."""

import argparse
import json
import os
import sqlite3
import sys
import time

if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    __package__ = "session_manager"

from . import agy_store, codex_store, common, dsh_store


def _boolean(value):
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError("需要 true 或 false")
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError("需要 true 或 false")


def _add_roots(parser):
    parser.add_argument("--codex-home", default=None)
    parser.add_argument("--agy-cli-home", default=None)
    parser.add_argument("--agy-desktop-home", default=None)
    parser.add_argument("--dsh-home", default=None)
    parser.add_argument("--dsh-tui-home", default=None)
    parser.add_argument("--allow-direct-for-test", action="store_true",
                        help="仅在隔离临时根上模拟原生补清，禁止用于真实根")


def _agy_root(args, source):
    if source == agy_store.CLI:
        return os.path.abspath(os.path.expanduser(args.agy_cli_home or agy_store.default_root(agy_store.CLI)))
    return os.path.abspath(os.path.expanduser(
        args.agy_desktop_home or agy_store.default_root(agy_store.DESKTOP)))


def _codex_root(args):
    return os.path.abspath(os.path.expanduser(args.codex_home or codex_store.default_root()))


def _dsh_homes(args):
    return dsh_store.homes(args.dsh_home, args.dsh_tui_home)


def _matches(item, query):
    if not query:
        return True
    needle = query.casefold()
    for key in ("title", "cwd", "model", "id", "source", "activeReason"):
        if needle in str(item.get(key) or "").casefold():
            return True
    return False


def command_list(args):
    requested = ["codex", "agy-cli", "agy-desktop", "dsh"]
    if args.source == "codex":
        requested = ["codex"]
    elif args.source == "agy":
        requested = ["agy-cli", "agy-desktop"]
    elif args.source == "dsh":
        requested = ["dsh"]
    items, sources, notes = [], [], []
    for source in requested:
        try:
            if source == "codex":
                found, extra = codex_store.list_sessions(_codex_root(args))
            elif source == "dsh":
                home, tui = _dsh_homes(args)
                found, extra = dsh_store.list_sessions(home, tui)
            else:
                found, extra = agy_store.list_sessions(_agy_root(args, source), source)
        except (common.SessionError, OSError, sqlite3.Error) as error:
            found, extra = [], [str(error)]
        sources.append({"source": source, "count": len(found),
                        "bytes": sum(item.get("bytes") or 0 for item in found),
                        "error": extra[0] if extra else None,
                        "notes": extra})
        notes.extend("%s: %s" % (source, note) for note in extra)
        items.extend(item for item in found if _matches(item, args.query))
    items.sort(key=lambda item: item.get("updatedAt") or 0, reverse=True)
    return {"items": items, "sources": sources, "notes": notes,
            "query": args.query or "", "generatedAt": time.time()}


def _identity(raw):
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise common.SessionError("--identity-json 不是合法 JSON：%s" % error)
    if not isinstance(data, dict) or any(
            not isinstance(path, str) or not isinstance(value, str)
            for path, value in data.items()):
        raise common.SessionError("identity 必须是路径到 dev:ino 的字符串映射")
    return data


def command_inspect(args):
    uuid = common.require_uuid(args.id)
    source = args.source
    identity = _identity(args.identity_json)
    if args.root:
        root = os.path.abspath(os.path.expanduser(args.root))
        if source not in (agy_store.CLI, agy_store.DESKTOP):
            raise common.SessionError("--root 仅用于 AGY 来源")
        return agy_store.inspect_session(root, uuid, args.allow_missing, identity)
    if source == "codex":
        return codex_store.inspect_session(_codex_root(args), uuid, args.allow_missing, identity)
    if source in (agy_store.CLI, agy_store.DESKTOP):
        return agy_store.inspect_session(
            _agy_root(args, source), uuid, args.allow_missing, identity)
    if source == "dsh":
        home, tui = _dsh_homes(args)
        return dsh_store.inspect_session(home, tui, uuid, args.allow_missing, identity)
    raise common.SessionError("inspect 需要 --source codex|agy-cli|agy-desktop|dsh")


def _parse_items(raw, include_artifacts=True):
    try:
        items = json.loads(raw)
    except ValueError as error:
        raise common.SessionError("--items-json 不是合法 JSON：%s" % error)
    if not isinstance(items, list) or not items:
        raise common.SessionError("--items-json 必须是非空数组")
    if len(items) > 50:
        raise common.SessionError("单次最多清理 50 项")
    parsed, seen = [], set()
    for entry in items:
        if not isinstance(entry, dict):
            raise common.SessionError("清理项必须是对象")
        source = common.require_source(entry.get("source"))
        uuid = common.require_uuid(entry.get("id"))
        identity = entry.get("identity") or {}
        if not isinstance(identity, dict) or any(
                not isinstance(path, str) or not isinstance(value, str)
                for path, value in identity.items()):
            raise common.SessionError("identity 必须是路径到 dev:ino 的字符串映射")
        try:
            include = _boolean(entry.get("includeArtifacts", include_artifacts))
        except argparse.ArgumentTypeError as error:
            raise common.SessionError("includeArtifacts 需要布尔值：%s" % error)
        native = entry.get("expectedNativeMatched")
        if native is not None and (not isinstance(native, list) or any(
                not isinstance(value, str) for value in native)):
            raise common.SessionError("expectedNativeMatched 必须是字符串数组")
        if (source, uuid) in seen:
            continue
        seen.add((source, uuid))
        parsed.append({"source": source, "id": uuid, "identity": identity,
                       "includeArtifacts": include, "expectedNativeMatched": native})
    return parsed


def command_delete(args):
    entries = _parse_items(args.items_json, args.include_artifacts)
    results = []
    for entry in entries:
        source, uuid = entry["source"], entry["id"]
        try:
            if source == "codex":
                result = codex_store.delete_session(
                    _codex_root(args), uuid, entry["identity"], args.allow_direct_for_test)
            elif source in (agy_store.CLI, agy_store.DESKTOP):
                result = agy_store.delete_session(
                    _agy_root(args, source), uuid, entry["identity"],
                    entry["includeArtifacts"], args.allow_direct_for_test,
                    entry["expectedNativeMatched"])
            else:
                home, tui = _dsh_homes(args)
                result = dsh_store.delete_session(home, tui, uuid, entry["identity"])
        except (common.SessionError, OSError, sqlite3.Error) as error:
            result = common.result_item(source, uuid, "failed", error=str(error))
        results.append(result)
    summary = {"total": len(results), "deleted": 0, "partial": 0, "blocked": 0, "failed": 0,
               "freedBytes": sum(result.get("freedBytes") or 0 for result in results)}
    for result in results:
        summary[result["status"]] = summary.get(result["status"], 0) + 1
    return {"items": results, "summary": summary, "generatedAt": time.time()}


def build_parser():
    parser = argparse.ArgumentParser(prog="session_manager",
                                     description="Ferret local session manager")
    subparsers = parser.add_subparsers(dest="command", required=True)
    listing = subparsers.add_parser("list")
    listing.add_argument("--source", choices=("all", "codex", "agy", "dsh"), default="all")
    listing.add_argument("--query", default="")
    _add_roots(listing)
    inspect = subparsers.add_parser("inspect")
    inspect.add_argument("--source", required=True,
                         choices=("codex", "agy-cli", "agy-desktop", "dsh"))
    inspect.add_argument("--id", required=True)
    inspect.add_argument("--root", default=None)
    inspect.add_argument("--allow-missing", action="store_true")
    inspect.add_argument("--identity-json", default=None)
    _add_roots(inspect)
    delete = subparsers.add_parser("delete")
    delete.add_argument("--items-json", required=True)
    delete.add_argument("--include-artifacts", type=_boolean, default=True)
    _add_roots(delete)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            payload = command_list(args)
        elif args.command == "inspect":
            payload = command_inspect(args)
        else:
            payload = command_delete(args)
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except (common.SessionError, ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2
    except Exception as error:  # never leak a traceback to the app
        print(json.dumps({"error": "内部错误：%s: %s" % (type(error).__name__, error)},
                         ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
