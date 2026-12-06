"""Dispatch Hook wire protocols through the registered Agent components."""

from remote_mcp.agents.hook_protocol import AntigravityHookProtocol, StandardHookProtocol, absolute_path
from remote_mcp.agents.registry import hook_protocols as registered_protocols

STANDARD = StandardHookProtocol()
LEGACY_ANTIGRAVITY = AntigravityHookProtocol()


def infer_client(payload):
    if "toolCall" in payload or ("hookEventName" in payload
                                 and not {"hook_event_name", "toolName", "tool_name"} & payload.keys()):
        return "antigravity"
    return "claude"


def _protocol(client):
    legacy = LEGACY_ANTIGRAVITY if client == "antigravity" else STANDARD
    return registered_protocols().get(client, legacy)


def decode(payload, explicit_client):
    client = explicit_client or infer_client(payload)
    return _protocol(client).decode(payload, client)


def encode(request, *, reason=None, context=None):
    return _protocol(request.client).encode(request, reason=reason, context=context)
