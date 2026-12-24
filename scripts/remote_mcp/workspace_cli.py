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

from preview_mcp.resolver import refresh_command

from . import binding, mirror_docs, mirror_fs, remote_ops
from .agents import cli as agent_cli
from .agents.config_io import AgentError
from .ssh_gate import CooldownError
from .agents.manager import Manager


def create_mirror(mirror_root, server_name, host, remote_path, sandbox="workspace-write", config_path=None):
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
        reused = mirror.exists()
        if reused:
            workspace = binding.load_binding(mirror)
            if workspace.sandbox != sandbox:
                raise AgentError("SANDBOX_CONFLICT",
                                 f"现有镜像权限为 {workspace.sandbox}，与请求的 {sandbox} 不符。已保留原镜像。")
        else:
            workspace = binding.Binding(mirror, binding.mirror_id(host, remote_path), mirror.name,
                                        server_name, host, remote_path, sandbox, binding.utc_now())
            mirror.mkdir(mode=0o700)
            try:
                initialize_mirror(workspace)
            except BaseException:
                shutil.rmtree(mirror)
                raise
    result = dict(workspace.info(), reused=reused)
    result.update(refresh_mirror(workspace, config_path))
    return result


def _agent_lifecycle(operation, mirror, config_path, **options):
    try:
        return operation(mirror, config_path=config_path, **options)
    except (AgentError, CooldownError) as error:
        return {"ok": False, "error": {"code": error.code, "message": str(error)}}
    except (OSError, ValueError):
        return {"ok": False, "error": {
            "code": "AGENT_LIFECYCLE_FAILED", "message": "无法更新镜像的 Agent 配置。"
        }}


def refresh_mirror(workspace, config_path=None):
    try:
        result = mirror_docs.refresh_docs(workspace)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        result = {"mirrorPath": str(workspace.mirror_dir), "docsError": str(error)}
    result["agentSync"] = _agent_lifecycle(agent_cli.sync_mirror, workspace.mirror_dir, config_path)
    return result


def initialize_mirror(workspace):
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret", create=True)
    binding.real_child(mirror, "cache", create=True)
    mirror_fs.write_json(mirror, control / "cache-index.json", {})
    mirror_fs.write_local(mirror, control / "audit.log", b"")
    managed = mirror_docs.managed_block(workspace).encode()
    for name in mirror_docs.DOC_NAMES:
        mirror_fs.write_local(mirror, mirror / name, managed, mode=0o644)
    for name in reversed(binding.BINDING_NAMES):
        mirror_fs.write_json(mirror, control / name, workspace.metadata())


def stats_all(mirrors_json):
    mirrors = json.loads(mirrors_json)
    if not isinstance(mirrors, list) or any(not isinstance(path, str) or not path for path in mirrors):
        raise ValueError("--mirrors-json must contain an array of mirror path strings")
    return [mirror_fs.mirror_stats(path) for path in mirrors]


def check_busy(path, config_path=None):
    workspace, issue = Manager(config_path).inspect_mirror(path)
    if issue is not None:
        return {"processes": [], "bindingIssue": issue}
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
    create.add_argument("--config", dest="config_path")
    create.set_defaults(action=create_mirror)

    refresh = _mirror_command(
        commands, "refresh-docs",
        lambda path, config_path: refresh_mirror(binding.load_binding(path), config_path)
    )
    refresh.add_argument("--config", dest="config_path")
    _mirror_command(commands, "stats", mirror_fs.mirror_stats)
    _mirror_command(commands, "clear-cache", mirror_fs.clear_cache)
    busy = _mirror_command(commands, "check-busy", check_busy)
    busy.add_argument("--config", dest="config_path")
    delete = _mirror_command(commands, "delete", _delete)
    delete.add_argument("--config", dest="config_path")

    stats = commands.add_parser("stats-all")
    stats.add_argument("--mirrors-json", required=True)
    stats.set_defaults(action=stats_all)

    preview = _mirror_command(commands, "preview-refresh", refresh_command)
    preview.add_argument("--remote-path", required=True)
    agent_cli.register_commands(commands)
    return cli


def _delete(path, config_path=None):
    def detach(mirror, finalize):
        return _agent_lifecycle(agent_cli.detach_mirror, mirror, config_path, finalize=finalize)

    return mirror_fs.delete_mirror(path, detach=detach)


def main(argv=None):
    try:
        options = vars(parser().parse_args(argv))
        action = options.pop("action")
        result = action(**options)
    except (AgentError, CooldownError) as error:
        print(json.dumps({"ok": False, "error": {"code": error.code, "message": str(error)}}, ensure_ascii=True))
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 1 if isinstance(result, dict) and result.get("ok") is False else 0


if __name__ == "__main__":
    sys.exit(main())
