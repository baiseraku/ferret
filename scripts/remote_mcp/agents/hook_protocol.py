"""Hook request and response protocols installed by native components."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HookRequest:
    client: str
    event: str | None
    cwd: Path | None
    tool: str | None
    inputs: dict


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def absolute_path(value):
    if isinstance(value, str) and value.startswith("/") and "\0" not in value:
        return Path(value)
    return None


class StandardHookProtocol:
    def decode(self, payload, client):
        return HookRequest(client, payload.get("hook_event_name"), absolute_path(payload.get("cwd")),
                           payload.get("tool_name"), object_or_empty(payload.get("tool_input")))

    def encode(self, request, *, reason=None, context=None):
        if reason:
            output = {"permissionDecision": "deny", "permissionDecisionReason": reason}
        elif context:
            output = {"additionalContext": context}
        else:
            return None
        return {"hookSpecificOutput": {"hookEventName": request.event, **output}}


class AliasedHookProtocol(StandardHookProtocol):
    def decode(self, payload, client):
        data = dict(payload)
        for snake, camel in (("hook_event_name", "hookEventName"), ("tool_name", "toolName"),
                             ("tool_input", "toolInput")):
            if data.get(snake) is None:
                data[snake] = data.get(camel)
        return super().decode(data, client)


class AntigravityHookProtocol:
    def decode(self, payload, client):
        cwd = absolute_path(payload.get("cwd"))
        tool = object_or_empty(payload.get("toolCall"))
        roots = payload.get("workspacePaths")
        if payload.get("cwd") in (None, "") and isinstance(roots, list) and roots:
            cwd = absolute_path(roots[0])
        return HookRequest(client, payload.get("hookEventName"), cwd,
                           tool.get("name"), object_or_empty(tool.get("args")))

    def encode(self, request, *, reason=None, context=None):
        if request.event == "PreToolUse":
            return {"decision": "deny", "reason": reason} if reason else {"decision": "allow"}
        if context:
            return {"injectSteps": [{"systemMessage": {"systemMessage": context}}]}
        return {}
