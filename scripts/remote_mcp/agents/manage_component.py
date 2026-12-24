"""Per-agent, opt-in Ferret management registration."""

from functools import partial

from .native_components import MCPComponent


class ManageComponent(MCPComponent):
    feature = "manage"
    name = "ferret-manage"
    title = "本机管理"
    relative_script = "manage_mcp/server.py"

    def __init__(self, agent, target):
        super().__init__(agent, partial(target, component=self), scopes=("global",))
