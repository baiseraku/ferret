"""JSON CLI with streaming NDJSON for account login."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from codex_switch.mode import selected_mode
    from codex_switch import login_flow, notify, quota_probe, sessions, t3code, vault
else:
    from .mode import selected_mode
    from . import login_flow, notify, quota_probe, sessions, t3code, vault


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs, add_help=False, allow_abbrev=False)

    def error(self, message):
        raise vault.SwitchError("invalid_arguments")


def session_list():
    if selected_mode() == "herdr":
        return dict(sessions.discover_sessions(), herdrEnabled=True)
    # No terminal registry or RPC, including when Core is still shutting down.
    return dict(ok=True, herdrEnabled=False, hcAvailable=True, allIdle=True,
                blockingCount=0, managedRestorableCount=0, sessions=[], t3=t3code.status())


def run(argv):
    parser = Parser()
    groups = parser.add_subparsers(required=True)
    accounts = groups.add_parser("accounts").add_subparsers(required=True)
    active = groups.add_parser("sessions").add_subparsers(required=True)
    quota = groups.add_parser("quota").add_subparsers(required=True)
    magpie = groups.add_parser("magpie").add_subparsers(required=True)

    def command(group, name, handler, *options):
        sub = group.add_parser(name)
        sub.set_defaults(handler=handler)
        for option in options:
            sub.add_argument("--" + option, required=True)
        return sub

    login = command(accounts, "login", lambda a: login_flow.login(a.label, a.timeout, a.id))
    target = login.add_mutually_exclusive_group(required=True)
    target.add_argument("--label")
    target.add_argument("--id")
    login.add_argument("--timeout", type=float, default=300)
    command(accounts, "pending", lambda a: vault.pending_status())
    command(accounts, "retry-pending", lambda a: vault.retry_pending())
    command(accounts, "list", lambda a: vault.list_accounts())
    command(accounts, "enroll", lambda a: vault.enroll_current(a.label), "label")
    command(accounts, "rename", lambda a: vault.rename_account(a.id, a.label), "id", "label")
    command(accounts, "remove", lambda a: vault.remove_account(a.id), "id")
    switch = command(accounts, "switch", lambda a: t3code.switch(
        target_id=a.to, expected_source=a.source_key, restart_daemon=not a.no_daemon_restart), "to")
    switch.add_argument("--source-key")
    switch.add_argument("--no-daemon-restart", action="store_true")
    check = command(quota, "check", lambda a: quota_probe.check_quota(threshold=a.threshold, local_only=a.local_only))
    check.add_argument("--local-only", action="store_true")
    check.add_argument("--threshold", type=float, default=10.0)
    command(magpie, "status", lambda a: dict(ok=True, magpieState=quota_probe.magpie_state()))
    command(active, "list", lambda a: session_list())
    notices = command(active, "notify-parents", lambda a: notify.notify_parents(
        a.kind, a.targets, a.account, a.detail, a.exclude, a.timeout), "kind")
    for option in ("targets", "account", "detail", "exclude"):
        notices.add_argument("--" + option, default="")
    notices.add_argument("--timeout", type=float, default=10)
    register = command(active, "register", lambda a: sessions.register_session(
        a.instance, a.session, cwd=a.cwd, generation=a.generation), "instance", "session")
    register.add_argument("--cwd")
    register.add_argument("--generation", type=int)
    for name, action in (("stop", "stop_for_switch"), ("resume", "resume")):
        control = command(active, name, lambda a, action=action: sessions.control_launchers(
            a.instances.split(","), action, timeout=a.timeout, expected=json.loads(a.expected)),
            "instances")
        control.add_argument("--expected", default="{}")
        control.add_argument("--timeout", type=float, default=8.0)
    args = parser.parse_args(argv)
    return args.handler(args)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        response = run(argv)
        line = json.dumps(response, ensure_ascii=False, allow_nan=False)
        line.encode("utf-8")
    except Exception as exc:
        code = exc.code if isinstance(exc, vault.SwitchError) else "operation_failed"
        response = dict(ok=False, errorCode=code, error="操作未完成，请检查参数、权限和当前状态")
        if argv[:2] == ["accounts", "login"]:
            response["event"] = "completed"
        line = json.dumps(response, ensure_ascii=False)
    sys.stdout.buffer.write((line + "\n").encode("utf-8"))
    return 0 if response["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
