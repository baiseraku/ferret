"""Bind only uncustomized local providers, preserving T3's other settings."""
import os
from codex_switch.t3code import settings_path
from .base import INSTALLED_RESOURCES, executable
from .config_io import AgentError, json_bytes, json_object

BIN = INSTALLED_RESOURCES / "codex_switch/t3-bin"
DRIVERS = {"codex": "codex", "antigravity": "agy", "claudeAgent": "claude"}


MCODE_ID = "ferret-minimax-code"


def bind_mcode(providers, home, enabled):
    # A stable instance ID lets T3 associate existing threads on re-entry.
    entry = BIN / "mcode"
    # T3 resolves official icons only for registry entries. Keep our local
    # executable override and use the registry's native "acp" arguments.
    base = dict(driver="acpRegistry", displayName="MiniMax Code", enabled=True)
    instance = dict(base, config=dict(source="registry", agentId="minimax-code",
                                      commandPath=str(entry)))
    legacy = dict(base, config=dict(source="local", commandPath=str(entry), commandArgs=["acp"]))
    current = providers.get(MCODE_ID)
    if not enabled:
        if current in (instance, legacy):
            del providers[MCODE_ID]
            return True
        return False
    if current == legacy:
        providers[MCODE_ID] = instance
        return True
    if MCODE_ID in providers or not executable(["mcode"], home):
        return False
    for provider in providers.values():
        if not isinstance(provider, dict) or provider.get("driver") != "acpRegistry":
            continue
        config = provider.get("config")
        if isinstance(config, dict) and (
                str(config.get("commandPath", "")).split("/")[-1] == "mcode"
                or config.get("agentId") in ("minimax-code", "mcode")):
            return False
    if not os.access(entry, os.X_OK):
        raise AgentError("MISSING_LAUNCHER", "请先安装带有 MiniMax Code 启动器的 Ferret。")
    providers[MCODE_ID] = instance
    return True


def revise(tx, home, enabled):
    path = settings_path(home)
    data = tx.read(path)
    if data is None:
        return
    settings = json_object(data)
    providers = settings.get("providerInstances", {})
    if not isinstance(providers, dict):
        raise AgentError("INVALID_CONFIG", "T3 Code 的提供商设置无效。")
    changed = bind_mcode(providers, home, enabled)
    # T3 may omit the built-in Codex entry until its first customization.
    if enabled and "codex" not in providers and executable(["codex"], home):
        providers["codex"] = {"driver": "codex"}
        settings["providerInstances"] = providers
    for provider in providers.values():
        if not isinstance(provider, dict):
            continue
        agent = DRIVERS.get(provider.get("driver"))
        config = provider.get("config", {})
        if not agent or not isinstance(config, dict):
            continue
        entry = BIN / agent
        current = config.get("binaryPath")
        if enabled:
            if current not in (None, "") or provider.get("enabled") is False or config.get("enabled") is False:
                continue
            if not executable([agent], home):
                continue
            if not os.access(entry, os.X_OK):
                raise AgentError("MISSING_LAUNCHER", "请先安装带有 T3 Code 启动器的 Ferret。")
            config["binaryPath"] = str(entry)
            provider["config"] = config
        elif current == str(entry):
            del config["binaryPath"]
            if not config:
                del provider["config"]
        else:
            continue
        changed = True
    if changed:
        settings["providerInstances"] = providers
        tx.write(path, json_bytes(settings))
