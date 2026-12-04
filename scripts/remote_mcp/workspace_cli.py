"""JSON CLI for the Ferret application's remote workspace controls."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "remote_mcp"

from . import binding, magpie_bridge, mirror_docs, mirror_fs, remote_ops


def create_mirror(mirror_root, server_name, host, remote_path, sandbox="workspace-write", magpie_attach=False):
    if not remote_path.startswith("/"):
        raise ValueError("Remote workspace path must be absolute")
    remote_path = binding.normalize_remote_path(remote_path)
    binding.validate_host(host)
    if sandbox not in binding.SANDBOX_MODES or not server_name.strip():
        raise ValueError("Specify a server name and a supported sandbox mode")
    root = Path(mirror_root).expanduser().resolve()
    if any(ord(char) < 32 for char in str(root)):
        raise ValueError("Mirror root cannot contain control characters")
    root.mkdir(parents=True, exist_ok=True)
    with binding.directory_lock(root):
        mirror = binding.mirror_dir_for(root, server_name, host, remote_path)
        if mirror.exists():
            workspace = binding.load_binding(mirror)
        else:
            workspace = binding.Binding(mirror, binding.mirror_id(host, remote_path), mirror.name,
                                        server_name, host, remote_path, sandbox, binding.utc_now())
            mirror.mkdir(mode=0o700)
            try:
                initialize_mirror(workspace)
            except BaseException:
                shutil.rmtree(mirror)
                raise
    result = workspace.info()
    try:
        mirror_docs.refresh_docs(workspace)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        result["docsError"] = str(error)
    if magpie_attach:
        result["magpie"] = magpie_bridge.magpie_project_attach(mirror)
    return result


def initialize_mirror(workspace):
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret", create=True)
    binding.real_child(mirror, "cache", create=True)
    mirror_fs.write_json(mirror, control / "cache-index.json", {})
    for name in ("remote-tree.txt", "audit.log"):
        mirror_fs.write_local(mirror, control / name, b"")
    managed = mirror_docs.managed_block(workspace, "").encode()
    for name in mirror_docs.DOC_NAMES:
        mirror_fs.write_local(mirror, mirror / name, managed, mode=0o644)
    mirror_docs.write_antigravity_hooks(workspace)
    mirror_fs.write_json(mirror, control / "meta.json", workspace.metadata())


def stats_all(mirrors_json):
    mirrors = json.loads(mirrors_json)
    if not isinstance(mirrors, list) or any(not isinstance(path, str) or not path for path in mirrors):
        raise ValueError("--mirrors-json must contain an array of mirror path strings")
    return [mirror_fs.mirror_stats(path) for path in mirrors]


def check_busy(path):
    workspace = binding.load_binding(path)
    try:
        result = subprocess.run(["lsof", "-Fpc", "+D", str(workspace.mirror_dir)], capture_output=True,
                                text=True, errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"processes": [], "detail": str(error)}
    processes = {}
    pid = None
    for line in result.stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("c") and pid is not None:
            processes[pid] = line[1:]
    details = {"detail": result.stderr.strip()} if result.stderr.strip() else {}
    return {"processes": [{"pid": pid, "command": cmd} for pid, cmd in processes.items()], **details}


def _mirror_command(commands, name, action):
    command = commands.add_parser(name)
    command.add_argument("--mirror", dest="path", required=True)
    command.set_defaults(action=action)
    return command


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parser():
    cli = JsonArgumentParser(description=__doc__)
    commands = cli.add_subparsers(required=True)
    listing = commands.add_parser("list-remote")
    listing.add_argument("--host", required=True)
    listing.add_argument("--path", required=True)
    listing.set_defaults(action=remote_ops.list_remote)

    create = commands.add_parser("create")
    create.add_argument("--mirror-root", default=str(binding.MIRROR_ROOT))
    create.add_argument("--server-name", required=True)
    create.add_argument("--host", required=True)
    create.add_argument("--remote-path", required=True)
    create.add_argument("--sandbox", default="workspace-write", choices=binding.SANDBOX_MODES)
    create.add_argument("--magpie-attach", action="store_true")
    create.set_defaults(action=create_mirror)

    _mirror_command(commands, "refresh-docs", lambda path: mirror_docs.refresh_docs(binding.load_binding(path)))
    _mirror_command(commands, "stats", mirror_fs.mirror_stats)
    _mirror_command(commands, "clear-cache", mirror_fs.clear_cache)
    _mirror_command(commands, "check-busy", check_busy)
    delete = _mirror_command(commands, "delete", _delete)
    delete.add_argument("--magpie-detach", action="store_true")

    stats = commands.add_parser("stats-all")
    stats.add_argument("--mirrors-json", required=True)
    stats.set_defaults(action=stats_all)

    commands.add_parser("magpie-status").set_defaults(action=magpie_bridge.magpie_status)
    commands.add_parser("magpie-unregister").set_defaults(action=magpie_bridge.magpie_unregister)
    register = commands.add_parser("magpie-register")
    register.add_argument("--scope", default="global", choices=("global", "project"))
    register.add_argument("--mcp-script", required=True)
    register.add_argument("--plugin-dir", required=True)
    register.set_defaults(action=magpie_bridge.magpie_register)
    return cli


def _delete(path, magpie_detach=False):
    detach = magpie_bridge.magpie_project_detach if magpie_detach else None
    return mirror_fs.delete_mirror(path, detach=detach)


def main(argv=None):
    try:
        options = vars(parser().parse_args(argv))
        action = options.pop("action")
        result = action(**options)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 1 if isinstance(result, dict) and result.get("ok") is False else 0


if __name__ == "__main__":
    sys.exit(main())
