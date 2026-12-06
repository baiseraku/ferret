"""Agent identity, component mounting and transactional integration facade."""

from dataclasses import dataclass
import os
from pathlib import Path
import shutil

from .config_io import AgentError, Transaction, absolute

MCP = "ferret-remote"
HOOK = "ferret-remote-guard"
SCOPES = ("project", "global")
PYTHON = "/usr/bin/python3"
SERVER_REL = "remote_mcp/server.py"
HOOK_REL = "remote_plugin/hooks/hook_guard.py"
INSTALLED_RESOURCES = Path("/Applications/Ferret.app/Contents/Resources")
REPO_SCRIPTS = Path(__file__).absolute().parents[2]


def executable(names, home, app=None):
    for name in names:
        if shutil.which(name):
            return True
        for directory in (home / ".local/bin", home / ".bun/bin", "/opt/homebrew/bin"):
            candidate = Path(directory) / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return True
        candidates = (*home.glob(f".nvm/versions/node/*/bin/{name}"),
                      *home.glob(f".volta/bin/{name}"))
        if any(p.is_file() and os.access(p, os.X_OK) for p in candidates):
            return True
    return app is not None and app.is_file()


@dataclass(frozen=True)
class Context:
    home: Path
    env: object
    mcp_script: Path
    hook_script: Path

    def user_dir(self, fallback, *variables):
        value = next((self.env[key] for key in variables if self.env.get(key)), None)
        if value is None:
            return absolute(self.home / fallback)
        if value == "~" or value.startswith("~/"):
            return absolute(self.home / value[2:])
        return absolute(value)

    def script_paths(self, relative, current):
        return {str(ROOT / relative) for ROOT in (INSTALLED_RESOURCES, REPO_SCRIPTS)} | {str(current)}


def mirror_path(workspace):
    return absolute(getattr(workspace, "mirror_dir", workspace))


class AgentAdapter:
    id = ""
    display_name = ""
    executables = ()
    app = None

    def __init__(self, context):
        self.context = context
        self._components = {}
        self.mount_components()

    def mount_components(self):
        """Attach the components this Agent supports."""

    def attach(self, kind, component):
        self._components[kind] = component

    def component(self, kind):
        return self._components.get(kind)

    def capabilities(self):
        return tuple(self._components)

    def detect(self):
        return executable(self.executables, self.context.home, self.app)

    @property
    def quota_component(self):
        return self.component("quota")

    @property
    def supports_quota(self):
        return self.quota_component is not None

    def quota_provider(self):
        return self.quota_component.collect_quota if self.supports_quota else None

    @property
    def mcp_component(self):
        return self.component("mcp")

    @property
    def hook_component(self):
        return self.component("hooks")

    @property
    def hook_trust_scopes(self):
        return self.hook_component.trust_scopes if self.hook_component else ()

    def hook_command(self):
        return self.hook_component.command()

    def managed_components(self):
        from .native_components import MCPComponent

        return {mcp.feature: mcp for mcp in self._components.values() if isinstance(mcp, MCPComponent)}

    def default_scope(self, feature):
        scopes = self.supported_scopes(feature)
        return next(iter(scopes), None)

    def _integration(self, scope, feature="remote"):
        components = (self.mcp_component, self.hook_component) if feature == "remote" else (
            self.managed_components().get(feature),)
        return tuple(component if component is not None and scope in component.scopes else None
                     for component in components)

    def supported_scopes(self, feature="remote"):
        return [scope for scope in SCOPES if any(self._integration(scope, feature))]

    def revise(self, transaction, scope, root, enabled, feature="remote"):
        components = self._integration(scope, feature)
        if enabled and not any(components):
            raise AgentError("UNSUPPORTED_SCOPE", f"{self.display_name} 不支持此范围。")
        for component in components:
            if component is not None:
                component.revise(transaction, scope, root, enabled)

    def status(self, mirrors, transaction=None):
        transaction = transaction or Transaction()
        mcp, hooks = {}, {}
        synced = 0
        for scope in self.supported_scopes():
            components = self._integration(scope)
            roots = [self.context.home] if scope == "global" else [mirror_path(item) for item in mirrors]
            for root in roots:
                active_mcp, active_hook = [
                    bool(component and component.active(transaction, scope, root)) for component in components
                ]
                mcp[scope] = mcp.get(scope, False) or active_mcp
                hooks[scope] = hooks.get(scope, False) or active_hook
                if scope == "project" and all(active or component is None for active, component in
                                               zip((active_mcp, active_hook), components)):
                    synced += 1
        return mcp, hooks, synced

    def enable(self, scope, mirrors, mcp_script, hook_script):
        if scope not in self.supported_scopes():
            raise AgentError("UNSUPPORTED_SCOPE", f"{self.display_name} 不支持此范围。")
        context = Context(self.context.home, self.context.env, Path(mcp_script), Path(hook_script))
        adapter = type(self)(context)
        transaction = Transaction()
        if scope == "project":
            adapter.revise(transaction, "global", context.home, False)
        for workspace in mirrors:
            adapter.revise(transaction, "project", mirror_path(workspace), scope == "project")
        if scope == "global":
            adapter.revise(transaction, "global", context.home, True)
        return transaction.commit()

    def disable(self, mirrors):
        transaction = Transaction()
        self.revise(transaction, "global", self.context.home, False)
        for workspace in mirrors:
            self.revise(transaction, "project", mirror_path(workspace), False)
        return transaction.commit()

    def sync_mirror(self, mirror_dir, enabled):
        transaction = Transaction()
        self.revise(transaction, "project", mirror_path(mirror_dir), enabled)
        return transaction.commit()
