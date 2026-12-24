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


def apply_preview(manager, enabled, selected, config):
    """Commit all selected registrations and the shared skill together."""
    from . import features
    from .collaboration import skill_file, skill_root
    from .config_io import AgentError, Transaction, json_bytes, json_object

    tx = Transaction()
    previous = tx.read(manager.config_path)
    updated = json_object(previous)
    if updated != config:
        raise AgentError("CONCURRENT_CHANGE", "配置已变更，请刷新后重试。")
    if not {"sshHost", "desktopHost"}.intersection(updated):
        updated.setdefault("servers", [])
    home = manager.context.home
    targets = []
    active = False
    for key, adapter in manager.adapters.items():
        component = adapter.managed_components().get("preview")
        if component is None:
            continue
        if selected is not None and key not in selected:
            active |= component.active(tx, "global", home)
            continue
        if enabled and not adapter.detect():
            if selected is not None:
                raise AgentError("AGENT_NOT_INSTALLED", f"未找到 {adapter.display_name} 入口。")
            continue
        adapter.revise(tx, "global", home, enabled, "preview")
        targets.append(key)
        active |= enabled
        features.update(updated, "preview", key, dict(enabled=enabled, scope="global"))
    if enabled and not targets:
        raise AgentError("AGENT_NOT_INSTALLED", "未找到支持文件预览的 Agent。")
    relative = "ferret-preview/SKILL.md"
    skill_file(tx, home / ".agents/skills" / relative, skill_root() / relative, active)
    if updated != config:
        backup = manager.config_path.with_name("config.json.bak")
        if previous is not None and tx.read(backup) is None:
            tx.write(backup, previous)
        tx.write(manager.config_path, json_bytes(updated))
    return targets, tx.commit()
