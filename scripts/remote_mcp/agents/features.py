"""Preferences and status shared by the managed MCP components."""

from .base import SCOPES
from .config_io import AgentError, Transaction


def records(config, feature):
    if feature == "remote":
        selected = config.get("agentIntegrations", {})
    else:
        features = config.get("agentFeatures", {})
        if not isinstance(features, dict):
            raise AgentError("INVALID_CONFIG", "Ferret Agent 能力设置必须是对象。")
        selected = features.get(feature, {})
    if not isinstance(selected, dict):
        raise AgentError("INVALID_CONFIG", "Ferret Agent 集成设置必须是对象。")
    return selected


def preference(config, agent_id, feature="remote", default_scope="project"):
    record = records(config, feature).get(agent_id, {})
    if (not isinstance(record, dict) or type(record.get("enabled", False)) is not bool
            or record.get("scope", default_scope) not in SCOPES):
        raise AgentError("INVALID_CONFIG", "Ferret Agent 集成设置无法识别。")
    return record


def update(config, feature, agent, record):
    selected = {**records(config, feature), agent: record}
    if feature == "remote":
        config["agentIntegrations"] = selected
    else:
        config["agentFeatures"] = {**config.get("agentFeatures", {}), feature: selected}


def statuses(adapter, mirrors, config, remote):
    features = {}
    for feature, mcp in adapter.managed_components().items():
        scopes = adapter.supported_scopes(feature)
        default = adapter.default_scope(feature)
        if feature == "remote":
            enabled = remote["enabled"]
            active = remote["mcpScope"]
            detail = remote["detail"]
            default = remote["defaultScope"]
        else:
            enabled, active, detail = False, None, {"code": "OK", "message": ""}
            try:
                preference(config, adapter.id, feature, default)
                transaction = Transaction()
                active = next((scope for scope in scopes if any(
                    mcp.active(transaction, scope, root)
                    for root in ([adapter.context.home] if scope == "global" else mirrors)
                )), None)
                enabled = active is not None
            except AgentError as error:
                detail = {"code": error.code, "message": str(error)}
        features[feature] = {
            "name": mcp.name, "title": mcp.title, "enabled": enabled, "mcpScope": active,
            "supportedScopes": scopes, "defaultScope": default, "detail": detail,
        }
    return features
