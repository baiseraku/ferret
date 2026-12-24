"""ZCode shared JSON files and its workspace MCP fallback."""

from pathlib import Path

from .base import AgentAdapter, MCP, PYTHON
from .config_io import json_object
from .formats.json_config import JsonEntry, JsonHookGroups, object_at
from .hook_protocol import AliasedHookProtocol
from .native_components import HookComponent, MCPComponent
from .preview_component import PreviewComponent
from .manage_component import ManageComponent


class ZCodeAdapter(AgentAdapter):
    id = "zcode"
    display_name = "ZCode"
    executables = ("zcode",)
    app = Path("/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs")

    def mount_components(self):
        self.attach("preview", PreviewComponent(self, self._mcp_target))
        self.attach("manage", ManageComponent(self, self._mcp_target))
        self.attach("mcp", MCPComponent(self, self._mcp_target, prepare=self._clear_mcp_alternates))
        self.attach("hooks", HookComponent(self, self._hook_target, prepare=self._clear_hook_alternate,
                                           protocol=AliasedHookProtocol(), trust_scopes=("project",)))

    def _paths(self, scope, root):
        if scope == "global":
            return root / ".zcode/cli/config.json", None, None
        return root / ".zcode/config.json", root / "zcode.json", root / ".agents/mcp.json"

    def _mcp(self, path, parents=("mcp", "servers"), *, component=None):
        mcp = component or self.mcp_component
        return JsonEntry(path, parents, mcp.name, mcp.value(type="stdio"), mcp.owns)

    def _hooks(self, path):
        handler = {"type": "process", "command": PYTHON, "args": self.hook_component.args()}
        groups = {
            "SessionStart": {"hooks": [handler]},
            "PreToolUse": {"matcher": "Write|Edit", "hooks": [handler]},
        }
        return JsonHookGroups(path, ("hooks", "events"), groups, self.hook_component.owns)

    def _mcp_target(self, scope, root, transaction, *, component=None):
        native, alternate, compatible = self._paths(scope, root)
        if compatible is None:
            return self._mcp(native, component=component)
        parents = ("mcp", "servers")
        paths = (native, alternate) if alternate else (native,)
        def has_user_servers(path, keys):
            servers = object_at(json_object(transaction.read(path)), keys)
            return any(name != MCP or not self.mcp_component.owns(value) for name, value in servers.items())

        native_servers = any(has_user_servers(path, parents) for path in paths)
        compatible_servers = has_user_servers(compatible, ("mcpServers",))
        if compatible_servers and not native_servers:
            return self._mcp(compatible, ("mcpServers",), component=component)
        return self._mcp(native, component=component)

    def _hook_target(self, scope, root, transaction):
        native, _, _ = self._paths(scope, root)
        return self._hooks(native)

    def _clear_mcp_alternates(self, transaction, scope, root, enabled, target):
        native, alternate, compatible = self._paths(scope, root)
        if alternate:
            self._mcp(alternate).revise(transaction, False)
        if compatible:
            alternate_mcp = (self._mcp(compatible, ("mcpServers",))
                             if target.path == native else self._mcp(native))
            alternate_mcp.revise(transaction, False)

    def _clear_hook_alternate(self, transaction, scope, root, enabled, target):
        _, alternate, _ = self._paths(scope, root)
        if alternate:
            self._hooks(alternate).revise(transaction, False)
