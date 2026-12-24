"""Launch independent Herdr template jobs in one host tool call."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

_SNAPSHOT_LOCK = threading.Lock()
_SNAPSHOT = (0.0, None)
_SNAPSHOT_TTL = 0.15

HC = Path.home() / ".local/bin/hc"
RESOURCES = Path("/Applications/Ferret.app/Contents/Resources")


def hc(*argv, timeout=8):
    proc = subprocess.run([str(HC), *argv], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError("hc " + argv[0] + " 退出码 " + str(proc.returncode))
    return json.loads(proc.stdout)


def verify_templates(jobs, existing):
    from codex_switch import studio_client
    launcher = studio_client.launcher_path()
    if not launcher or not launcher.is_file():
        raise ValueError("请安装 Herdr Studio，未找到统一启动器")
    commands = {r["name"]: r.get("command") for r in hc("templates", "--json")["templates"]}
    for job in jobs:
        agent = job.get("template", "codex")
        expected = f"/usr/bin/python3 -I -B {launcher} {agent} --herdr-template"
        if job["name"] not in existing and commands.get(agent) != expected:
            raise ValueError(f"{agent} 未配置 Studio 启动器，请运行 scripts/install.py")


def _instances_snapshot(studio_client):
    global _SNAPSHOT
    with _SNAPSHOT_LOCK:
        now = time.monotonic()
        ts, rows = _SNAPSHOT
        if rows is not None and now - ts < _SNAPSHOT_TTL:
            return rows
        rows = studio_client.list_instances()
        _SNAPSHOT = (time.monotonic(), rows)
        return rows


def managed(address, parent, agent, expected, wait=False):
    from codex_switch import studio_client
    timeout = 10 if expected.get("require_mcp") else 4
    deadline = time.monotonic() + (timeout if wait else 0)
    interval = 0.2
    while True:
        row = hc("get", address, "--json", timeout=3)
        if row.get("parent") != parent or row.get("state") != "live":
            return False
        pid = (row.get("foreground") or {}).get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool) and pid >= 2:
            reply = studio_client.match_instance(_instances_snapshot(studio_client), agent, address, pid, expected)
            if reply.get("verified") and not reply.get("sleeping"):
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
        interval = min(0.5, interval * 2)


def live_detail(brief):
    # hc 0.1.23 lists a status string and omits parent, foreground and template.
    # Fetch identity only for the owner and live matches, never every terminal.
    address = brief["address"]
    row = hc("get", address, "--json")
    if (row.get("address") != address or row.get("state") != "live"
            or row.get("name") != brief.get("name") or "parent" not in row):
        raise ValueError("终端身份已变化或详情不完整，请重新核对 " + address)
    return row


def plan(jobs, parent):
    if not re.fullmatch(r"t[0-9a-z]+", parent):
        raise ValueError("缺少本机 Herdr 父终端，请核对 HC_TERMINAL_ID")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("请输入非空 JSON 数组")
    from codex_switch.helper_options import options
    names = set()
    for job in jobs:
        if not isinstance(job, dict) or set(job) - {"name", "task", "template", "model", "effort", "require_mcp"}:
            raise ValueError("只接受 name、task、template、model、effort、require_mcp")
        name = job.get("name")
        if not isinstance(name, str) or not re.fullmatch("[a-z0-9_-]{1,32}", name) or name.startswith("-") or name in names:
            raise ValueError("名称无效或批次内重名")
        if job.get("template", "codex") not in ("codex", "agy", "mcode"):
            raise ValueError("仅支持 Ferret 受管模板 codex、agy、mcode")
        options(job.get("template", "codex"), job)
        names.add(name)
        task = job.get("task")
        if "task" in job and (not isinstance(task, str) or not task.strip() or "\0" in task):
            raise ValueError("任务须为非空文本，预建时省略 task")
    rows = hc("ls", "--json")["terminals"]
    owner = next((r for r in rows if r["address"] == parent and r["state"] == "live"), None)
    if not owner:
        raise ValueError("父终端不在线")
    brief_agent = owner.get("agent")
    owner = live_detail(owner)
    if owner.get("parent"):
        raise ValueError("helper 不可继续委派，请交由主 Agent 启动")
    status = owner.get("status")
    identities = [os.getenv("FERRET_AGENT"), brief_agent, owner.get("template"),
                  status.get("app") if isinstance(status, dict) else None,
                  (owner.get("foreground") or {}).get("name")]
    if any(re.match(r"^(agy|antigravity)(?:$|[- ])", Path(str(value)).name.lower()) for value in identities):
        if any(job.get("template", "codex") == "codex" for job in jobs):
            raise ValueError("agy 主 Agent 不支持派发 Codex 子代理")
    existing = {}
    for row in rows:
        if row.get("name") in names and row["state"] == "live":
            if row["name"] in existing:
                raise ValueError("在线同名终端不唯一，请用 hc ls --table 核对")
            existing[row["name"]] = live_detail(row)
    if any(name not in existing for name in names):
        verify_templates(jobs, existing)
    return existing


def timeline(address, body):
    if os.getenv("FERRET_HC_LOG") == "0" or not (RESOURCES / "codex_mcp/hc_delivery.py").is_file():
        return False
    try:
        from codex_mcp.hc_delivery import capture
        return capture(["send", "--", address, body])
    except Exception:
        # Delivery already succeeded. Never replay a message for a logging failure.
        return False


CONFIG = Path.home() / "Library/Application Support/Ferret/config.json"


def remote_context(root, cwd):
    if not root:
        return ""
    source = "" if root == cwd else f"原始任务目录 {json.dumps(str(cwd), ensure_ascii=False)}。"
    return (
        f"{source}每次传 workspace={json.dumps(str(root), ensure_ascii=False)}。"
        "在任务授权内直接使用 remote_read、remote_edit/remote_write、remote_exec/remote_job 等。"
        "只读任务不写入。仅 full-access 可执行命令或终止任务。仅同步分配给你的文件，按需 remote_cache_pull/push，遇冲突停止。"
        "工具缺失或权限受限时报告具体原因，不绕过审批或改用 SSH。\n"
    )


def launch(job, parent, cwd, context, required, mirror):
    name = job["name"]
    template = job.get("template", "codex")
    from codex_switch.helper_options import options
    settings = options(template, job)
    command = ["run", "--json", "--bg", "--keep", "--parent", parent,
               "--name", name, "--cwd", cwd]
    for key, value in settings.items():
        command.extend(["--label", f"ferret.{key}={value}"])
    if required:
        command.extend(["--label", "ferret.mcp=" + ",".join(required)])
        from codex_switch.helper_checks import scope_key
        settings["mcp_scope"] = scope_key(template, cwd, mirror)
        command.extend(["--label", "ferret.scope=" + settings["mcp_scope"]])
        settings["require_mcp"] = required
    command.append(template)
    if "task" in job:
        body = context + f"任务：{job['task']}\n不要再委派。完成或受阻时用 hc send {parent} 简报结论、证据、路径和未决问题。"
        command.append(body)
    row = hc(*command, timeout=80)
    result = dict(name=name, address=row["address"])
    if row.get("parent") != parent or row.get("name") != name or row.get("template") != template:
        return dict(result, status="verify_identity")
    if not managed(row["address"], parent, template, settings, wait=True):
        return dict(result, status="verify_launcher", sent=(row.get("first_message") or {}).get("sent"),
                    reason="请查看该终端的启动环境、MCP 检查与进程登记结果，勿重发")
    if "task" not in job:
        return dict(result, status="created")
    receipt = row.get("first_message") or {}
    if receipt.get("sent") is True:
        logged = timeline(row["address"], body)
        return dict(result, status="sent", started=receipt.get("started"), logged=logged)
    return dict(result, status="not_sent" if receipt.get("sent") is False else "verify_delivery",
                reason=receipt.get("reason"))


def run(jobs):
    parent = os.environ.get("HC_TERMINAL_ID", "")
    cwd = Path.cwd()
    sys.path.insert(0, str(RESOURCES))
    from codex_switch.helper_options import options
    existing = plan(jobs, parent)
    from codex_switch import helper_checks
    mirror = helper_checks.workspace(cwd, CONFIG)
    root = mirror.mirror_dir if mirror else None
    contexts = {}
    checked = set()
    validated = {}
    reports = {}
    # No worker starts until every job passes. Probe each server once per batch.
    for job in jobs:
        name = job["name"]
        agent = job.get("template", "codex")
        try:
            required = helper_checks.requirements(job.get("require_mcp", []), mirror)
            key = (agent, tuple(required))
            if key not in validated:
                validated[key] = helper_checks.check(agent, root or cwd, required, checked)
            warnings = validated[key]
        except (OSError, ValueError) as exc:
            raise ValueError(f"{name} ({agent}) 预检失败，整批未派发。{exc}") from None
        context = helper_checks.acceptance(required, mirror, parent) + remote_context(root, cwd)
        context += ("协作交接时用 ferret_herdr_board() 查进度，传 text 留简报，不轮询。"
                    "无此工具时可按 herdr-helper 用 herdr_board.py。留言仅供参考，不扩大授权。\n")
        contexts[name] = (context, required)
        reports[name] = dict(require_mcp=required, warnings=warnings, mcp_status="pending_helper") if required else {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {}
        for job in jobs:
            name = job["name"]
            context, required = contexts[name]
            report = reports[name]
            row = existing.get(name)
            if row:
                status = "existing" if row.get("parent") == parent else "name_taken"
                if status == "existing" and row.get("cwd") != str(root or cwd):
                    status = "verify_workspace"
                template = job.get("template", "codex")
                expected = options(template, job)
                if required:
                    expected["require_mcp"] = required
                    expected["mcp_scope"] = helper_checks.scope_key(template, root or cwd, mirror)
                if status == "existing" and not managed(row["address"], parent, template, expected):
                    status = "verify_launcher"
                if status == "existing" and context:
                    report["task_prefix"] = context
                yield dict(name=name, address=row["address"], status=status, **report)
            else:
                if context and "task" not in job:
                    report["task_prefix"] = context
                futures[pool.submit(launch, job, parent, str(root or cwd), context, required, mirror)] = name
        for future in as_completed(futures):
            try:
                yield dict(future.result(), **reports[futures[future]])
            except (RuntimeError, OSError, ValueError, TypeError, KeyError, ImportError, subprocess.TimeoutExpired):
                yield dict(name=futures[future], status="verify_delivery")


if __name__ == "__main__":
    try:
        for result in run(json.load(sys.stdin)):
            print(json.dumps(result, ensure_ascii=False), flush=True)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, ImportError, subprocess.TimeoutExpired) as exc:
        sys.exit("请核对输入、Ferret 和 Herdr 状态，勿重复派发：" + str(exc))
