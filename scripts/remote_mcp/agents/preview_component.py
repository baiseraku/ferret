"""Global Ferret file preview registration."""

from functools import partial

from .native_components import MCPComponent


class PreviewComponent(MCPComponent):
    feature = "preview"
    name = "ferret-preview"
    title = "文件预览 MCP"
    relative_script = "preview_mcp/server.py"

    def __init__(self, agent, target):
        super().__init__(agent, partial(target, component=self), scopes=("global",))
