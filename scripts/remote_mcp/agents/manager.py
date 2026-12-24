"""Coordinate Agent scope and Ferret's registered mirror lifecycle."""

import os
from pathlib import Path

from .. import binding
from . import features
from .base import Context, HOOK_REL, REPO_SCRIPTS, SCOPES, SERVER_REL
from .config_io import AgentError, Transaction, absolute, json_bytes, json_object, lock
from .registry import adapters


DEFAULT_SCOPE = "project"


def detail(code="OK", message="", runtime_state="unknown"):
    return {"code": code, "message": message, "runtimeState": runtime_state}


def result(agent_id, outcome, message=None, mirror_path=None):
    return {"agentId": agent_id, "mirrorPath": str(mirror_path) if mirror_path else None,
            "outcome": outcome, "detail": message or detail()}


def failure(error):
    return detail(error.code, str(error))


def _preference(config):
    for key in ("agentScope", "magpieScope"):
        if config.get(key) in SCOPES:
            return config[key]
    return DEFAULT_SCOPE


def _binding(path, transaction):
    path = absolute(path)
    control = path / ".ferret"
    # Record and validate both candidates before the shared binding reader opens them.
    native = transaction.read(control / "binding.json")
    legacy = transaction.read(control / "meta.json")
    if native is None and legacy is None:
        raise AgentError("INVALID_MIRROR", "该目录没有 Ferret 镜像绑定。")
    try:
        return binding.load_binding(path)
    except binding.NotRemoteMirrorError:
        raise AgentError("INVALID_MIRROR", "Ferret 镜像绑定不完整或不一致。") from None


def _prepare_binding(workspace, transaction):
    control = workspace.mirror_dir / ".ferret"
    path = control / "binding.json"
    if transaction.read(path) is None:
        transaction.write(path, json_bytes(workspace.metadata()))


def _records(config):
    records = config.get("workspaces")
    if records is None:
        return []
    if not isinstance(records, list):
        raise AgentError("INVALID_CONFIG", "Ferret 工作区登记必须是数组。")
    return records


def _record_path(value):
    if not isinstance(value, str) or not value:
        raise AgentError("INVALID_MIRROR", "Ferret 工作区登记缺少本机路径。")
    return absolute(Path.home() / value[2:] if value.startswith("~/") else value)


def _validate_identity(workspace, record):
    if (workspace.id != record.get("id", workspace.id)
            or workspace.remote_path != record.get("remotePath", workspace.remote_path)
            or workspace.probe_host != record.get("probeHost", workspace.probe_host)):
        raise AgentError("INVALID_MIRROR", "登记的工作区身份与镜像绑定不一致。")


def _check_identity(workspace, config):
    for record in _records(config):
        try:
            path = _record_path(record.get("localPath") if isinstance(record, dict) else None)
        except AgentError:
            continue
        if path == workspace.mirror_dir:
            _validate_identity(workspace, record)


def _registered(config, transaction):
    paths, issues = {}, []
    for record in _records(config):
        path = None
        try:
            path = _record_path(record.get("localPath") if isinstance(record, dict) else None)
            workspace = _binding(path, transaction)
            _validate_identity(workspace, record)
            paths[workspace.mirror_dir] = None
        except AgentError as error:
            issues.append(result(None, "skipped", failure(error), path))
    return list(paths), issues


def _explicit(mirrors, transaction, config):
    paths = {}
    for path in mirrors:
        workspace = _binding(path, transaction)
        _check_identity(workspace, config)
        paths[workspace.mirror_dir] = None
    return list(paths)


def _one_scope(status):
    active = [scope for scope, enabled in status.items() if enabled]
    return active[0] if len(active) == 1 else None


class Manager:
    def __init__(self, config_path=None):
        home = absolute(Path.home())
        self.config_path = absolute(config_path or home / "Library/Application Support/Ferret/config.json")
        if self.config_path.name != "config.json":
            raise AgentError("INVALID_PATH", "Ferret 配置必须是 config.json。")
        self.lock_path = self.config_path.with_name(".agent-integrations.lock")
        roots = ("CODEX_HOME", "DSH_HOME", "MINIMAX_DATA_DIR", "MAVIS_DATA_DIR")
        self.context = Context(home, {key: os.environ[key] for key in roots if key in os.environ},
                               REPO_SCRIPTS / SERVER_REL,
                               REPO_SCRIPTS / HOOK_REL)
        self.adapters = adapters(self.context)

    def _ids(self, requested):
        if requested is None:
            return None
        if any(agent not in self.adapters for agent in requested):
            raise AgentError("UNKNOWN_AGENT", "请求含未注册的 Agent。")
        return list(dict.fromkeys(requested))

    def _inputs(self, mirrors, transaction):
        config = json_object(transaction.read(self.config_path))
        registered, issues = _registered(config, transaction)
        selected = registered if mirrors is None else _explicit(mirrors, transaction, config)
        return config, registered, selected, issues

    def inspect_mirror(self, path):
        transaction = Transaction()
        config = json_object(transaction.read(self.config_path))
        _records(config)
        try:
            workspace = _binding(_record_path(path), transaction)
            _check_identity(workspace, config)
        except AgentError as error:
            return None, failure(error)
        return workspace, None

    def _legacy(self, mirrors):
        from . import legacy_magpie

        try:
            return legacy_magpie.scan(self.context.home, mirrors, self.context.mcp_script,
                                     self.context.hook_script)
        except AgentError as error:
            return {"detected": False, "agentIds": [], "incomplete": True, "detail": failure(error)}

    @staticmethod
    def _require_clear_legacy(agent, legacy):
        if agent in legacy.get("agentIds", ()):
            raise AgentError("LEGACY_MAGPIE", "请先解绑此 Agent 的旧 Magpie 注册。")

    def _status_row(self, adapter, mirrors, config, legacy):
        detected = adapter.detect()
        enabled = False
        supported = adapter.supported_scopes()
        mcp_scope = hook_scope = None
        synced = 0
        message = detail()
        try:
            enabled = features.preference(config, adapter.id).get("enabled", False)
            mcp, hooks, synced = adapter.status(mirrors)
            mcp_scope, hook_scope = _one_scope(mcp), _one_scope(hooks)
            if sum(mcp.values()) > 1 or sum(hooks.values()) > 1:
                message = detail("CONFLICT", "发现跨范围的重复 Ferret 注册。")
            elif enabled and not detected:
                message = detail("AGENT_NOT_INSTALLED", "未找到 Agent 入口。")
            elif hook_scope in adapter.hook_trust_scopes:
                message = detail("TRUST_REQUIRED", "请在 Agent 内核对 Hook 的信任状态。", "pendingTrust")
            elif mcp_scope and not hook_scope:
                message = detail("MCP_ONLY", "当前配置仅包含 MCP。")
            elif mcp_scope:
                message = detail("CONFIGURED", "配置已同步。")
            elif enabled:
                message = detail("MIRRORS_PENDING", "等待镜像配置同步。")
        except AgentError as error:
            message = failure(error)
        legacy_detected = adapter.id in legacy.get("agentIds", ())
        row = {
            "id": adapter.id, "name": adapter.display_name, "installed": detected,
            "supportedScopes": supported, "defaultScope": DEFAULT_SCOPE if DEFAULT_SCOPE in supported else None,
            "mcpScope": mcp_scope, "hookScope": hook_scope, "enabled": enabled,
            "syncedMirrors": synced, "totalMirrors": len(mirrors), "detail": message,
            "legacyMagpieDetected": legacy_detected,
        }

        row["features"] = features.statuses(adapter, mirrors, config, row)
        preview = row["features"].get("preview")
        row["supportsPreview"] = preview is not None
        row["previewEnabled"] = bool(preview and preview["enabled"])
        return row

    def _reply(self, config, mirrors, agents=None, results=(), *, ok=True, legacy=None, mirror_issues=()):
        legacy = self._legacy(mirrors) if legacy is None else legacy
        rows = [self._status_row(self.adapters[agent], mirrors, config, legacy)
                for agent in (self.adapters if agents is None else agents)]
        payload = {
            "schemaVersion": 1, "ok": ok, "defaultScope": DEFAULT_SCOPE,
            "legacyMagpieDetected": bool(legacy.get("detected")), "agents": rows, "results": list(results),
            "mirrorIssues": list(mirror_issues),
        }
        if legacy.get("detail"):
            payload["detail"] = legacy["detail"]
        return payload

    def status(self, agents=None, mirrors=None):
        selected = self._ids(agents)
        config, registered, paths, issues = self._inputs(mirrors, Transaction())
        legacy = self._legacy(list(dict.fromkeys([*registered, *paths])))
        return self._reply(config, paths, selected, legacy=legacy, mirror_issues=issues)

    def _plan(self, adapter, scope, enabled, paths, transaction, feature):
        if not enabled or scope == "project":
            adapter.revise(transaction, "global", self.context.home, False, feature)
        if enabled and scope == "global":
            for mirror in paths:
                adapter.revise(transaction, "project", mirror, False, feature)
            adapter.revise(transaction, "global", self.context.home, True, feature)
        elif "project" in adapter.supported_scopes(feature):
            for mirror in paths:
                if enabled:
                    _prepare_binding(_binding(mirror, transaction), transaction)
                adapter.revise(transaction, "project", mirror, enabled, feature)

    def apply(self, enabled, scope=None, agents=None, mirrors=None, feature="remote"):
        supported = [adapter for adapter in self.adapters.values()
                     if feature == "remote" or feature in adapter.managed_components()]
        if not supported:
            raise AgentError("UNKNOWN_FEATURE", "请求含未注册的 Agent 能力。")
        selected = self._ids(agents)
        with lock(self.lock_path):
            config, registered, paths, issues = self._inputs(mirrors, Transaction())
            if any("project" in adapter.supported_scopes(feature) for adapter in supported) and not set(registered).issubset(paths):
                raise AgentError("INCOMPLETE_MIRRORS", "操作列表必须包含已登记的镜像。")
            ids = selected if selected is not None else [
                adapter.id for adapter in supported if adapter.detect()
            ]
            legacy = self._legacy(paths)
            if feature == "preview":
                from .preview_component import apply_preview
                if scope not in (None, "global"):
                    raise AgentError("UNSUPPORTED_SCOPE", "文件预览只支持全局范围。")
                try:
                    targets, changed = apply_preview(self, enabled, selected, config)
                    results = [result(key, "applied" if changed else "unchanged") for key in targets]
                except AgentError as error:
                    results = [result("preview", "failed", failure(error))]
                config = json_object(Transaction().read(self.config_path))
                return self._reply(config, paths, results=results, legacy=legacy, mirror_issues=issues,
                                   ok=all(item["outcome"] != "failed" for item in results))
            results = []
            for agent in ids:
                adapter = self.adapters[agent]
                transaction = Transaction()
                config = json_object(transaction.read(self.config_path))
                try:
                    scopes = adapter.supported_scopes(feature)
                    default = DEFAULT_SCOPE if feature == "remote" else adapter.default_scope(feature)
                    preference = features.preference(config, agent, feature, default)
                    selected_scope = scope or preference.get("scope") or default
                    if not scopes or (selected_scope not in scopes and (enabled or feature != "remote")):
                        error = detail("UNSUPPORTED_SCOPE", f"{adapter.display_name} 不支持此范围。")
                        results.append(result(agent, "failed" if len(ids) == 1 and agents else "skipped", error))
                        continue
                    if enabled and not adapter.detect():
                        raise AgentError("AGENT_NOT_INSTALLED", f"未找到 {adapter.display_name} 入口。")
                    if enabled and feature == "remote":
                        self._require_clear_legacy(agent, legacy)
                    self._plan(adapter, selected_scope, enabled, paths, transaction, feature)
                    updated = dict(config)
                    if not {"sshHost", "desktopHost"}.intersection(updated):
                        updated.setdefault("servers", [])
                    features.update(updated, feature, agent,
                                    {**preference, "enabled": enabled, "scope": selected_scope})
                    if feature == "remote":
                        updated["agentScope"] = _preference(config)
                        updated.pop("magpieScope", None)
                    if updated != config:
                        previous = transaction.read(self.config_path)
                        backup = self.config_path.with_name("config.json.bak")
                        if previous is not None and transaction.read(backup) is None:
                            transaction.write(backup, previous)
                        transaction.write(self.config_path, json_bytes(updated))
                    changed = transaction.commit()
                    results.append(result(agent, "applied" if changed else "unchanged"))
                except AgentError as error:
                    results.append(result(agent, "failed", failure(error)))
            config = json_object(Transaction().read(self.config_path))
            return self._reply(config, paths, results=results,
                               ok=all(item["outcome"] != "failed" for item in results), legacy=legacy,
                               mirror_issues=issues)

    def _sync(self, path, config, legacy):
        results = []
        for agent, adapter in self.adapters.items():
            if "project" not in adapter.supported_scopes():
                continue
            transaction = Transaction()
            try:
                record = features.preference(config, agent)
                if not record.get("enabled") or record.get("scope") != "project":
                    continue
                if not adapter.detect():
                    results.append(result(agent, "skipped", detail("AGENT_NOT_INSTALLED",
                                                                    "未找到 Agent 入口。"), path))
                    continue
                self._require_clear_legacy(agent, legacy)
                _prepare_binding(_binding(path, transaction), transaction)
                adapter.revise(transaction, "project", path, True)
                changed = transaction.commit()
                results.append(result(agent, "applied" if changed else "unchanged", mirror_path=path))
            except AgentError as error:
                results.append(result(agent, "failed", failure(error), path))
        return results

    def _detach(self, path, legacy, transaction):
        known_project = str(path) in {str(item) for item in legacy.get("mirrorPaths", ())}
        if known_project:
            return [result(None, "failed", detail("LEGACY_MAGPIE", "请先解绑此镜像的旧 Magpie 注册。"), path)]
        if legacy.get("incomplete"):
            return [result(None, "failed", detail("LEGACY_SCAN_FAILED", "无法核实旧镜像注册。"), path)]
        planned = []
        failure_agent = None
        try:
            for agent, adapter in self.adapters.items():
                if "project" not in adapter.supported_scopes():
                    continue
                failure_agent = agent
                previous = transaction.changes.copy()
                adapter.revise(transaction, "project", path, False)
                outcome = "applied" if transaction.changes != previous else "unchanged"
                planned.append(result(agent, outcome, mirror_path=path))
            failure_agent = None
            transaction.commit()
        except AgentError as error:
            skipped = detail("DETACH_ABORTED", "镜像解绑未提交。")
            planned = [result(item["agentId"], "skipped", skipped, path) if item["outcome"] == "applied"
                       else item for item in planned]
            planned.append(result(failure_agent, "failed", failure(error), path))
        return planned

    def lifecycle(self, mirror, *, detach=False, finalize=None):
        with lock(self.lock_path):
            state = Transaction()
            config = json_object(state.read(self.config_path))
            workspace = _binding(mirror, state)
            _check_identity(workspace, config)
            path = workspace.mirror_dir
            registered, issues = _registered(config, Transaction())
            paths = list(dict.fromkeys([*registered, path]))
            legacy = self._legacy(paths)
            results = self._detach(path, legacy, state) if detach else self._sync(path, config, legacy)
            ok = all(item["outcome"] != "failed" for item in results)
            reply = self._reply(config, paths, results=results, legacy=legacy, ok=ok, mirror_issues=issues)
            if detach and ok and finalize is not None:
                finalize()
            return reply

    def cleanup(self, mirrors=None, *, dry_run=False):
        from . import legacy_magpie

        with lock(self.lock_path):
            config, registered, paths, issues = self._inputs(mirrors, Transaction())
            if not set(registered).issubset(paths):
                raise AgentError("INCOMPLETE_MIRRORS", "清理列表必须包含已登记且绑定有效的镜像。")
            operation = legacy_magpie.cleanup(self.context.home, paths, self.context.mcp_script,
                                               self.context.hook_script, dry_run=dry_run)
            payload = self._reply(config, paths, results=operation.get("results", ()),
                                  ok=operation.get("ok", False), mirror_issues=issues)
            if operation.get("detail"):
                payload["detail"] = operation["detail"]
            return payload
