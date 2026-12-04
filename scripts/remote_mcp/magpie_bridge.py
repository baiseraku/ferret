"""Manage Ferret's optional Magpie integration through its public CLI."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess


MCP_NAME = "ferret-remote"
PLUGIN_NAME = "ferret-remote-guard"
APP_BINARY = "/Applications/magpie.app/Contents/MacOS/magpie"


def _binary():
    return shutil.which("magpie") or (APP_BINARY if os.access(APP_BINARY, os.X_OK) else None)


def _command(binary, *args):
    try:
        result = subprocess.run([binary, *args], stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "detail": str(error), "stdout": ""}
    detail = result.stderr.strip() or (result.stdout.strip() if result.returncode else "")
    return {"ok": result.returncode == 0, "detail": detail, "stdout": result.stdout.strip()}


def _report(result):
    return {"ok": result["ok"], "detail": result["detail"]}


def _read_json(result, description):
    if result["ok"]:
        try:
            return json.loads(result["stdout"])
        except ValueError:
            result["detail"] = f"Magpie {description} did not return JSON"


def _agent_ids(value):
    if isinstance(value, list) and all(isinstance(agent, str) and agent for agent in value):
        return sorted(set(value))
    return None


def _plugin_agents(binary):
    result = _command(binary, "library", "plugin", "list", "--json")
    plugins = _read_json(result, "plugin list")
    if isinstance(plugins, dict):
        plugins = plugins.get("plugins")
    if isinstance(plugins, list):
        for plugin in plugins:
            if isinstance(plugin, dict) and plugin.get("name") == PLUGIN_NAME:
                agents = _agent_ids(plugin.get("agents"))
                if agents is not None:
                    return agents, ""
    return None, result["detail"] or f"Magpie did not report the agents for {PLUGIN_NAME}"


def _mcp_info(result):
    info = _read_json(result, "MCP show")
    return info if isinstance(info, dict) else {}


def _contains_plugin(value):
    if isinstance(value, list):
        return any(_contains_plugin(item) for item in value)
    if isinstance(value, dict):
        return PLUGIN_NAME in value or any(_contains_plugin(item) for item in value.values())
    return value == PLUGIN_NAME


def magpie_status():
    binary = _binary()
    status = {"available": bool(binary), "binary": binary, "version": None,
              "mcpRegistered": False, "mcpAgents": [], "mcpHub": None,
              "pluginRegistered": False, "detail": {}}
    if not binary:
        status["detail"] = {"cli": "Magpie CLI was not found"}
        return status
    mcp = _command(binary, "library", "mcp", "show", MCP_NAME)
    plugins = _command(binary, "library", "plugin", "list", "--json")
    version = _command(binary, "--version")
    status["version"] = version["stdout"] if version["ok"] else None
    status["mcpRegistered"] = mcp["ok"]
    info = _mcp_info(mcp)
    status["mcpAgents"] = _agent_ids(info.get("agents")) or []
    hub = info.get("hub")
    status["mcpHub"] = hub if isinstance(hub, str) else None
    status["pluginRegistered"] = _contains_plugin(_read_json(plugins, "plugin list"))
    status["detail"] = {name: result["detail"] for name, result in
                        (("mcp", mcp), ("plugin", plugins), ("version", version)) if result["detail"]}
    return status


def magpie_register(mcp_script, plugin_dir, scope="global"):
    if scope not in ("global", "project"):
        raise ValueError("Magpie scope must be global or project")
    binary = _binary()
    if not binary:
        return {"ok": False, "detail": "Magpie CLI was not found"}
    script = str(Path(mcp_script).expanduser().resolve())
    plugin = str(Path(plugin_dir).expanduser().resolve())
    plugin_selection = ("agents=none",) if scope == "project" else ()
    imported = _command(binary, "library", "plugin", "import", plugin, *plugin_selection)
    steps = {"plugin": _report(imported)}
    if scope == "global":
        # Plugin import defaults to detected agents. The MCP add command defaults to no agents.
        agents, detail = _plugin_agents(binary) if imported["ok"] else (None, imported["detail"])
        if agents is None:
            steps["agents"] = {"ok": False, "detail": detail}
            return {"ok": False, "scope": scope, "detail": steps}
    else:
        agents = []

    selection = ",".join(agents) or "none"
    add = ("library", "mcp", "add", MCP_NAME, "/usr/bin/python3", "--local", f"agents={selection}", "--", script)
    registered = _command(binary, *add)
    existing = False
    if not registered["ok"] and re.search(r"already (?:exists|registered|has a server)|duplicate",
                                         registered["detail"], re.I):
        shown = _command(binary, "library", "mcp", "show", MCP_NAME)
        info = _mcp_info(shown)
        existing = (info.get("command") == "/usr/bin/python3" and info.get("args") == [script]
                    and info.get("local") is True)
        if existing:
            registered = shown
        elif info:
            removed = _command(binary, "library", "mcp", "rm", MCP_NAME)
            steps["replace"] = _report(removed)
            if removed["ok"]:
                registered = _command(binary, *add)
    steps["mcp"] = _report(registered)
    if registered["ok"]:
        steps["router"] = _report(_command(binary, "library", "mcp", "router", MCP_NAME, "direct"))
        if existing and steps["router"]["ok"]:
            steps["agents"] = _report(_command(binary, "library", "mcp", "agents", MCP_NAME, selection))
        if scope == "global" and all(step["ok"] for step in steps.values()):
            shown = _command(binary, "library", "mcp", "show", MCP_NAME)
            actual = _agent_ids(_mcp_info(shown).get("agents"))
            detail = shown["detail"] or f"Expected Magpie MCP agents {agents}, got {actual}"
            steps["agents"] = {"ok": actual == agents, "detail": "" if actual == agents else detail}
    return {"ok": all(step["ok"] for step in steps.values()), "scope": scope, "detail": steps}


def magpie_unregister():
    binary = _binary()
    if not binary:
        return {"ok": False, "detail": "Magpie CLI was not found"}
    mcp = _command(binary, "library", "mcp", "rm", MCP_NAME)
    help_text = _command(binary, "library", "plugin", "help")["stdout"]
    removal = re.search(r"\bmagpie library plugin (rm|remove|uninstall)\s+[<\[]", help_text)
    plugin = (_report(_command(binary, "library", "plugin", removal[1], PLUGIN_NAME))
              if removal else {"ok": None, "detail": "Magpie CLI exposes no plugin removal command"})
    return {"ok": mcp["ok"] and plugin["ok"] is not False, "mcpRemoved": mcp["ok"],
            "pluginRemoved": plugin["ok"], "detail": {"mcp": _report(mcp), "plugin": plugin}}


def _project(mirror_dir, commands):
    binary = _binary()
    if not binary:
        return {"ok": False, "detail": "Magpie CLI was not found"}
    path = str(Path(mirror_dir).expanduser().resolve())
    steps = {}
    for name, prefix, suffix in commands:
        steps[name] = _report(_command(binary, "library", "project", *prefix, path, *suffix))
    return {"ok": all(step["ok"] for step in steps.values()), "detail": steps}


def magpie_project_attach(mirror_dir):
    return _project(mirror_dir, (
        ("project", ("add",), ()),
        ("mcp", ("server", "add"), (MCP_NAME,)),
        ("plugin", ("plugin", "on"), (PLUGIN_NAME,)),
    ))


def magpie_project_detach(mirror_dir):
    return _project(mirror_dir, (("project", ("rm",), ()),))
