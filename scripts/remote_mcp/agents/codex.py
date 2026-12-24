"""Codex TOML servers and standalone JSON hooks."""

from pathlib import Path

from .base import AgentAdapter, HOOK_REL
from .config_io import AgentError
from .formats.json_config import JsonHookGroups
from .formats.toml_config import TomlMCP, contains_inline_hook
from .quota_component import QuotaComponent, credential_modified, profile_matches
from .native_components import HookComponent, MCPComponent
from .preview_component import PreviewComponent
from .manage_component import ManageComponent


class CodexAdapter(AgentAdapter):
    id = "codex"
    display_name = "Codex"
    executables = ("codex",)
    app = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex")

    def mount_components(self):
        self.attach("preview", PreviewComponent(self, self._mcp_target))
        self.attach("manage", ManageComponent(self, self._mcp_target))
        self.attach("mcp", MCPComponent(self, self._mcp_target, prepare=self._check_inline_hook))
        self.attach("hooks", HookComponent(self, self._hook_target, trust_scopes=("project", "global")))
        self.attach("quota", CodexQuota(self))

    def _directory(self, scope, root):
        if scope == "global":
            return self.context.user_dir(".codex", "CODEX_HOME")
        return root / ".codex"

    def _mcp_target(self, scope, root, transaction, *, component=None):
        folder = self._directory(scope, root)
        mcp = component or self.mcp_component
        return TomlMCP(folder / "config.toml", mcp.value(), mcp.owns, mcp.name)

    def _hook_target(self, scope, root, transaction):
        folder = self._directory(scope, root)
        hooks = self.hook_component
        return JsonHookGroups(folder / "hooks.json", ("hooks",),
                              hooks.groups("apply_patch"), hooks.owns)

    def _check_inline_hook(self, transaction, scope, root, enabled, target):
        if enabled:
            known = self.context.script_paths(HOOK_REL, self.context.hook_script)
            if contains_inline_hook(transaction.read(target.path), known):
                raise AgentError("CONFLICT", "Codex TOML 已声明 Ferret Hook，请先清理旧条目。")


class CodexQuota(QuotaComponent):
    quota_id = "codex"
    quota_order = 20
    quota_timeout = 18.0
    empty_message = "暂无额度窗口"
    legacy_quota_sources = ("codexUsage", "codexSession")

    def collect_quota(self, home, env, now=None):
        from quota import codex

        return self.normalize_quota(codex.collect(home=home, env=env, now=now))

    def convert_legacy_quota(self, data, source, error_code):
        from quota.legacy import codex_payload

        return codex_payload(data)

    def decorate_payload(self, payload, source, error_code):
        from quota.model import error_text

        if not isinstance(payload, dict) or source != "codexSession":
            return payload
        notices = payload.get("notices", [])
        if not isinstance(notices, list):
            return payload
        prefix = "实时查询失败："
        notices = [notice for notice in notices if not (
            isinstance(notice, dict) and isinstance(notice.get("text"), str)
            and notice["text"].startswith(prefix))]
        if error_code:
            message = self.error_message(error_code) or error_text(error_code)
            notices.append({"text": prefix + message, "tone": "normal"})
        return {**payload, "notices": notices}

    def quota_presentation(self, source, error_code):
        if source == "codexSession":
            return {"statusText": "会话快照", "sampleStyle": "previous",
                    "errorPrefix": "实时查询失败"}

        return {}

    def credential_changed(self, card, home, env):
        from quota.codex import codex_home

        return credential_modified(card, codex_home(home, env) / "auth.json")

    def profile_state(self, home, env, now=None):
        from quota.codex import profile_fingerprint

        return {"fingerprint": profile_fingerprint(home, env)}

    def cache_profile_valid(self, cached_card, meta_entry, cache_digest, home, env, now=None):
        return (not cached_card or cached_card.get("payload") is None
                or profile_matches(self.profile_state(home, env, now), meta_entry, cache_digest))

    def error_message(self, error_code):
        if error_code in ("missing_credentials", "unsupported_auth"):
            return "需要 ChatGPT 登录"
        if error_code == "non_official_config":
            return "未配置官方 Key"
