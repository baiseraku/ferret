"""Deliver quota notices without interrupting approval prompts."""
import re
import subprocess

from . import sessions, vault
from .mode import selected_mode


def _valid(value):
    # hc treats leading dashes as switches even in positional arguments.
    return (isinstance(value, str) and not value.startswith("-")
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value))


def _addresses(text):
    items = set(text.split(",")) if text else set()
    if not all(map(_valid, items)):
        raise vault.SwitchError("invalid_arguments")
    return items


def _plain(text):
    # Never forward arbitrary terminal names, raw hc output or credential-like text.
    if not text or re.search(r"(?i)sk-|eyJ|bearer|token|password|secret|[a-z0-9_-]{24}", text):
        return ""
    return " ".join(text.split())[:400]


def _groups(exclude):
    snapshot = sessions.discover_sessions()
    groups = {}
    for row in snapshot["sessions"]:
        parent, child = row.get("parentAddress"), row.get("herdrAddress")
        if (row.get("role") != "helper" or row.get("state") in ("idle", "done", "paused")
                or not _valid(parent) or not _valid(child) or parent == child or parent in exclude):
            continue
        managed = row.get("canAutoRestore") or (row.get("instanceId") and
            row.get("blockingReason") not in ("unverified_terminal", "CODEX_HOME 不一致"))
        groups.setdefault(parent, {})[child] = bool(managed)
    return groups, snapshot["hcAvailable"]


def _message(kind, account, detail, helpers):
    label = _plain(account) or "当前账号"
    summary = _plain(detail)
    if kind == "switched":
        return (f"【Ferret 切号恢复通知】已切换至「{label}」。{summary}"
                "请先核对未恢复项，可继续向已就绪的 helper 派发后续任务。")
    running = "、".join(addr + ("（受管，空闲后可自动恢复）" if managed else "（需手动恢复）")
                       for addr, managed in sorted(helpers.items()))
    return (f"【Ferret 低额提醒】账号「{label}」{summary}。运行中的 helper：{running}。"
            "请为这些 helper 找合适的 checkpoint，阶段性收尾并暂停派发，待全部空闲后由用户在 Ferret 切号。")


def notify_parents(kind, targets="", account="", detail="", exclude="", timeout=10):
    if kind not in ("low_quota", "switched") or not 0 < timeout <= 60:
        raise vault.SwitchError("invalid_arguments")
    requested, skipped = _addresses(targets), _addresses(exclude)
    reply = dict(ok=True, hcAvailable=True, kind=kind, results=[])
    if selected_mode() != "herdr":
        return reply
    if kind == "low_quota":
        groups, reply["hcAvailable"] = _groups(skipped)
    else:
        groups = {addr: {} for addr in requested - skipped}
    if not groups:
        return reply
    try:
        listing = sessions._hc(["hc", "ls", "--json"], None)
        rows = listing["terminals"] if isinstance(listing, dict) else listing
        if not isinstance(rows, list):
            raise ValueError
        terminals = {row["address"]: row for row in rows if isinstance(row, dict) and _valid(row.get("address"))}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, vault.SwitchError):
        reply["hcAvailable"] = False
        return reply

    for addr, helpers in sorted(groups.items()):
        item = dict(parentAddress=addr, ok=False, status="not_found", helpers=sorted(helpers))
        reply["results"].append(item)
        parent = terminals.get(addr)
        if not parent or parent.get("state") != "live":
            continue
        status = parent.get("status")
        if isinstance(status, dict):
            status = status.get("state")
        if status == "blocked":
            item["status"] = "parent_blocked"
            continue
        item["status"] = "send_failed"
        message = _message(kind, account, detail, helpers)
        try:
            payload = sessions.send_notice(addr, message, timeout)
            if not isinstance(payload, dict) or payload.get("ok") is False or payload.get("sent") is False:
                continue
            if payload.get("status") in ("failed", "blocked", "error"):
                continue
            turn = payload.get("turn")
            has_turn = isinstance(turn, int) and not isinstance(turn, bool) and turn >= 0
            if not has_turn and payload.get("started") is False:
                continue
            if has_turn or payload.get("started") is True or payload.get("ok") is True or payload.get("status") in ("done", "sent"):
                item.update(ok=True, status="sent")
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, vault.SwitchError):
            continue
    return reply
