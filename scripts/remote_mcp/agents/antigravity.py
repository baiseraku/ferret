"""Antigravity's direct MCP and named Hook configurations."""

from pathlib import Path

from .base import AgentAdapter, HOOK, MCP
from .config_io import AgentError
from .formats.json_config import JsonEntry
from .hook_protocol import AntigravityHookProtocol
from .quota_component import QuotaComponent
from .native_components import HookComponent, MCPComponent
from .preview_component import PreviewComponent
from .manage_component import ManageComponent


class AntigravityAdapter(AgentAdapter):
    id = "antigravity"
    display_name = "Antigravity"
    executables = ("agy", "antigravity")
    app = Path("/Applications/Antigravity.app/Contents/MacOS/Antigravity")

    def mount_components(self):
        self.attach("preview", PreviewComponent(self, self._mcp_target))
        self.attach("manage", ManageComponent(self, self._mcp_target))
        self.attach("mcp", MCPComponent(self, self._mcp_target, prepare=self._clear_legacy_mcp))
        self.attach("hooks", HookComponent(self, self._hook_target, protocol=AntigravityHookProtocol(),
                                           prepare=self._clear_legacy_hooks))
        self.attach("quota", AntigravityQuota(self))

    def _folder(self, scope, root):
        return self.context.home / ".gemini/config" if scope == "global" else root / ".agents"

    def _mcp_target(self, scope, root, transaction, *, component=None):
        return self._mcp(self._folder(scope, root), component)

    def _hook_target(self, scope, root, transaction):
        return self._hooks(self._folder(scope, root), allow_old=scope == "project")

    def _mcp(self, folder, component=None):
        mcp = component or self.mcp_component
        return JsonEntry(folder / "mcp_config.json", ("mcpServers",), mcp.name, mcp.value(), mcp.owns)

    def _hooks(self, folder, *, allow_old=False):
        handler = {"type": "command", "command": self.hook_command(), "timeout": 10}
        value = {
            "SessionStart": [handler],
            "PreToolUse": [{"matcher": "write_file|edit_file", "hooks": [handler]}],
        }
        return JsonEntry(folder / "hooks.json", (), HOOK, value,
                         lambda entry: self._owns_named(entry, allow_old))

    def _owns_named(self, entry, allow_old):
        if not isinstance(entry, dict) or set(entry) != {"SessionStart", "PreToolUse"}:
            return False
        start = entry["SessionStart"]
        before = entry["PreToolUse"]
        if not isinstance(start, list) or not isinstance(before, list) or not start or not before:
            return False
        handlers = list(start)
        for group in before:
            if (not isinstance(group, dict) or set(group) != {"matcher", "hooks"}
                    or group["matcher"] not in ("write_file|edit_file", "run_command|write_file|edit_file")
                    or not isinstance(group["hooks"], list) or not group["hooks"]):
                return False
            handlers.extend(group["hooks"])
        return all(self.hook_component.owns(handler, allow_old=allow_old) for handler in handlers)

    def _clear_legacy_mcp(self, transaction, scope, root, enabled, target):
        for name in (MCP, HOOK):
            self._mcp(self._folder(scope, root) / "plugins" / name).revise(transaction, False)

    def _clear_legacy_hooks(self, transaction, scope, root, enabled, target):
        for name in (MCP, HOOK):
            self._hooks(self._folder(scope, root) / "plugins" / name,
                        allow_old=True).revise(transaction, False)


class AntigravityQuota(QuotaComponent):
    quota_id = "agy"
    quota_order = 30
    quota_timeout = 28.0
    legacy_quota_sources = ("agyUsage",)

    def collect_quota(self, home, env, now=None):
        from quota import agy

        return self.normalize_quota(agy.collect(home=home, env=env, now=now))

    def convert_legacy_quota(self, data, source, error_code):
        from quota.legacy import grouped_payload

        return grouped_payload(data)

    def error_message(self, error_code):
        if error_code in ("missing_cli", "missing_credentials", "unsupported_auth"):
            return "未找到 agy"
        if error_code == "non_official_config":
            return "未配置官方 Key"
