"""MiniMax Code's project MCP config and native JSON hooks."""

from .base import AgentAdapter
from .config_io import AgentError, json_bytes, json_object
from .formats.json_config import JsonEntry, JsonHookGroups, object_at
from .quota_component import QuotaComponent, profile_matches
from .native_components import HookComponent, MCPComponent
from .preview_component import PreviewComponent
from .manage_component import ManageComponent


class MiniMaxAdapter(AgentAdapter):
    id = "minimax"
    display_name = "MiniMax Code"
    executables = ("mcode", "minimax")

    def mount_components(self):
        self.attach("preview", PreviewComponent(self, self._mcp_target))
        self.attach("manage", ManageComponent(self, self._mcp_target))
        self.attach("mcp", MCPComponent(self, self._mcp_target))
        self.attach("hooks", HookComponent(self, self._hook_target, trust_scopes=("project",),
                                           prepare=self._ensure_hook_enabled))
        self.attach("quota", MiniMaxQuota(self))

    def _home(self):
        return self.context.user_dir(".minimax", "MINIMAX_DATA_DIR", "MAVIS_DATA_DIR")

    def _mcp_target(self, scope, root, transaction, *, component=None):
        path = root / ".mcp.json" if scope == "project" else self._home() / "mcp.json"
        mcp = component or self.mcp_component
        return JsonEntry(path, ("mcpServers",), mcp.name, mcp.value(type="stdio"), mcp.owns)

    def _hook_target(self, scope, root, transaction):
        path = root / ".minimax/hooks.json" if scope == "project" else self._home() / "hooks.json"
        hooks = self.hook_component
        return JsonHookGroups(path, ("hooks",), hooks.groups("write|edit"), hooks.owns)

    def _ensure_hook_enabled(self, transaction, scope, root, enabled, target):
        if scope == "global" and enabled:
            path = target.path
            document = json_object(transaction.read(path))
            if document.get("enabled") is not True:
                events = object_at(document, ("hooks",))
                if "enabled" in document or any(events.values()):
                    raise AgentError("HOOK_DISABLED", "MiniMax 用户 Hook 已停用，请在 MiniMax 内开启。")
                document["enabled"] = True
                transaction.write(path, json_bytes(document))


class MiniMaxQuota(QuotaComponent):
    quota_id = "minimax"
    quota_title = "MiniMax"
    quota_order = 40
    quota_timeout = 13.0
    require_live_verification = True
    empty_message = "暂无周额度"
    legacy_quota_sources = ("minimaxTokenPlan",)

    def __init__(self, agent):
        super().__init__(agent)
        self._verified_selection = None

    def collect_quota(self, home, env, now=None):
        from quota import minimax

        selection = None
        if self._verified_selection is not None:
            verified_home, verified_env, candidate = self._verified_selection
            if (home, env) == (verified_home, verified_env):
                selection = candidate
        return self.normalize_quota(minimax.collect(home=home, env=env, now=now, selection=selection))

    def convert_legacy_quota(self, data, source, error_code):
        from quota.legacy import minimax_payload

        return minimax_payload(data)

    def quota_presentation(self, source, error_code):
        return {"sampleStyle": "previousWhenCached"} if source else {}

    def profile_state(self, home, env, now=None):
        from quota import minimax

        selection = minimax.select_credential(home, env, now=now)
        self._verified_selection = (home, env, selection)
        return self._profile(selection)

    @staticmethod
    def _profile(selection):
        credential, _ = selection
        if credential is None:
            return None
        return {"profile": credential.profile, "fingerprint": credential.profile}

    def cache_profile_valid(self, cached_card, meta_entry, cache_digest, home, env, now=None):
        if self._verified_selection is None or (home, env) != self._verified_selection[:2]:
            state = self.profile_state(home, env, now)
        else:
            state = self._profile(self._verified_selection[2])
        if state is None:
            return not cached_card or cached_card.get("payload") is None
        if isinstance(meta_entry, dict) and not meta_entry.get("profile"):
            meta_entry = {**meta_entry, "profile": meta_entry.get("fingerprint")}
        return profile_matches(state, meta_entry, cache_digest)

    def error_message(self, error_code):
        return {
            "missing_credentials": "未配置官方订阅 Key",
            "unsupported_auth": "需要官方订阅 Key",
            "non_official_config": "请配置官方订阅地区和 Key",
        }.get(error_code)
