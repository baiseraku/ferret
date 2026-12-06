"""Register the versioned JSON Agent commands on workspace_cli."""

from .base import SCOPES
from .manager import Manager


def _options(command, *, select=False, mirrors=False):
    command.add_argument("--config")
    if select:
        command.add_argument("--agent", dest="agents", action="append")
    if mirrors:
        command.add_argument("--mirrors", nargs="*")
    return command


def _status(config=None, **kwargs):
    return Manager(config).status(**kwargs)


def _apply(config=None, **kwargs):
    return Manager(config).apply(**kwargs)


def sync_mirror(path, *, config_path=None):
    return Manager(config_path).lifecycle(path)


def detach_mirror(path, *, config_path=None, finalize=None):
    return Manager(config_path).lifecycle(path, detach=True, finalize=finalize)


def _sync(path, config=None):
    return sync_mirror(path, config_path=config)


def _detach(path, config=None):
    return detach_mirror(path, config_path=config)


def _cleanup(config=None, **kwargs):
    return Manager(config).cleanup(**kwargs)


def register_commands(commands):
    status = _options(commands.add_parser("agent-status"), select=True, mirrors=True)
    status.set_defaults(action=_status)

    apply = _options(commands.add_parser("agent-apply"), select=True, mirrors=True)
    operation = apply.add_mutually_exclusive_group(required=True)
    operation.add_argument("--enable", dest="enabled", action="store_true")
    operation.add_argument("--disable", dest="enabled", action="store_false")
    apply.add_argument("--scope", choices=SCOPES)
    apply.add_argument("--feature", default="remote")
    apply.set_defaults(action=_apply)

    for name, action in (("agent-sync-mirror", _sync), ("agent-detach-mirror", _detach)):
        command = _options(commands.add_parser(name))
        command.add_argument("--mirror", dest="path", required=True)
        command.set_defaults(action=action)

    cleanup = _options(commands.add_parser("legacy-magpie-cleanup"), mirrors=True)
    cleanup.add_argument("--dry-run", action="store_true")
    cleanup.set_defaults(action=_cleanup)
