"""Per-terminal model options shared by Herdr dispatch and Ferret launchers."""
import re

EFFORTS = {
    "codex": ("none", "minimal", "low", "medium", "high", "xhigh"),
    "agy": ("none", "low", "medium", "high", "xhigh", "max"),
    "mcode": (),
}
FIELDS = ("model", "effort")


def options(agent, job):
    if "model" in job:
        model = job["model"]
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,159}", model):
            raise ValueError("model 须为单个模型 ID")
    if agent == "mcode" and "effort" in job:
        raise ValueError("mcode 请用完整 model ID 同时选择模型和思考强度，省略 effort")
    if "effort" in job and job["effort"] not in EFFORTS[agent]:
        raise ValueError(f"{agent} 不支持该 effort")
    return {key: job[key] for key in FIELDS if key in job}


def template_options(agent, address):
    from . import sessions
    if not address:
        raise ValueError("缺少 Herdr 终端地址")
    row = sessions._hc(["hc", "get", address, "--json"], None)
    if row.get("address") != address or row.get("template") != agent:
        raise ValueError("Herdr 模板与终端不匹配")
    labels = row.get("labels") or {}
    settings = options(agent, {key: labels["ferret." + key] for key in FIELDS if "ferret." + key in labels})
    # MCP preflight belongs to the parent dispatcher. The Helper process only
    # consumes immutable labels, so startup does not repeat IPC/config probes.
    if "ferret.mcp" in labels:
        settings["require_mcp"] = labels["ferret.mcp"].split(",")
    if "ferret.scope" in labels:
        settings["mcp_scope"] = labels["ferret.scope"]
    return settings


def arguments(agent, settings):
    args = ["--model", settings["model"]] if "model" in settings else []
    if "effort" in settings:
        effort = settings["effort"]
        if agent == "codex":
            args.extend(["-c", f'model_reasoning_effort="{effort}"'])
        elif agent == "agy":
            args.extend(["--effort", effort])
        else:
            raise ValueError("不支持 effort")
    return args
