"""DSH's native global Cordis MCP and DeepSeek balance."""

import os
import stat

from .base import AgentAdapter
from .config_io import AgentError, directory
from .formats.yaml_config import YamlMCP
from .native_components import MCPComponent
from .quota_component import QuotaComponent, credential_modified
from .preview_component import PreviewComponent
from .manage_component import ManageComponent


class DSHAdapter(AgentAdapter):
    id = "dsh"
    display_name = "DSH"
    executables = ("dsh", "dsh-tui")

    def mount_components(self):
        self.attach("preview", PreviewComponent(self, self._target))
        self.attach("manage", ManageComponent(self, self._target))
        self.attach("mcp", MCPComponent(self, self._target, scopes=("global",), prepare=self._clear_profiles))
        self.attach("quota", DeepSeekQuota(self))

    def _home(self):
        return self.context.user_dir(".dsh", "DSH_HOME")

    def _entry(self, patch, component=None):
        mcp = component or self.mcp_component
        return YamlMCP(patch, mcp.value(), mcp.owns, mcp.name)

    def _target(self, scope, root, transaction, *, component=None):
        return self._entry(self._home() / "cordis.patch.yml", component)

    def _clear_profiles(self, transaction, scope, root, enabled, target):
        profiles = self._home() / "profiles"
        try:
            with directory(profiles) as fd:
                names = sorted(name for name in os.listdir(fd)
                               if not name.startswith(".") and stat.S_ISDIR(
                                   os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode))
        except FileNotFoundError:
            names = []
        except OSError:
            raise AgentError("UNSAFE_PATH", "无法安全扫描 DSH profile 配置。") from None
        for name in names:
            self._entry(profiles / name / "cordis.patch.yml").revise(transaction, False)


class DeepSeekQuota(QuotaComponent):
    quota_id = "deepseek"
    quota_title = "DeepSeek"
    quota_order = 10
    quota_timeout = 13.0
    quota_cache_ttl = 900
    empty_message = "暂无余额数据"
    legacy_quota_sources = ("deepseekOfficial",)
    legacy_credential_sources = ("dsh", "environment", "localConfig", "magpie")

    def collect_quota(self, home, env, now=None):
        from quota import deepseek

        return self.normalize_quota(deepseek.collect(home=home, env=env, now=now))

    def convert_legacy_quota(self, data, source, error_code):
        from quota.legacy import balance_payload

        return balance_payload(data)

    def credential_changed(self, card, home, env):
        from quota.deepseek import select_credential

        if card is None:
            return False
        current = select_credential(home, env)
        source = card.get("credentialSource")
        if current.error_code is None and current.source != source:
            return True
        paths = {"dsh": home / ".dsh/.credentials.yaml",
                 "localConfig": home / ".config/deepseek-balance/config.json",
                 "magpie": home / ".config/magpie/providers.json"}
        return credential_modified(card, paths.get(source))

    def error_message(self, error_code):
        if error_code in ("missing_credentials", "unsupported_auth", "non_official_config"):
            return "未配置官方 Key"
