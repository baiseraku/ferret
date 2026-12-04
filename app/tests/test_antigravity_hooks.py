"""Antigravity config generation and hook process protocol."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp import mirror_docs, workspace_cli


HOOK = REPO / "scripts/remote_plugin/hooks/hook_guard.py"
GROUP = "ferret-remote-guard"


class HookConfigTests(MirrorFixture):
    def workspace_cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            status = workspace_cli.main(list(map(str, args)))
        return status, json.loads(output.getvalue())

    def assert_config(self, path, script, extra=None):
        command = {"type": "command",
                   "command": f"/usr/bin/python3 {shlex.quote(str(script))} --client antigravity",
                   "timeout": 10}
        self.assertEqual(json.loads(path.read_text()), {
            **(extra or {}),
            GROUP: {
                "SessionStart": [command],
                "PreToolUse": [{"matcher": "run_command|write_file|edit_file", "hooks": [command]}],
            },
        })

    def test_create_and_refresh_write_native_hooks(self):
        installed = Path("/Applications/Ferret.app/Contents/Resources/remote_plugin/hooks/hook_guard.py")
        script = installed if installed.is_file() else HOOK
        with patch.object(mirror_docs, "refresh_docs", side_effect=OSError("offline")):
            status, result = self.workspace_cli("create", "--mirror-root", self.root, "--server-name",
                                                "Research", "--host", "probe", "--remote-path", self.remote)
        self.assertEqual(status, 0, result)
        self.assertEqual(result.get("docsError"), "offline")
        mirror = Path(result["mirrorPath"])
        path = mirror / ".agents" / "hooks.json"
        self.assert_config(path, script)
        path.unlink()
        path.parent.rmdir()

        status, result = self.workspace_cli("refresh-docs", "--mirror", mirror)
        self.assertEqual(status, 0, result)
        self.assert_config(path, script)

    def test_refresh_preserves_other_hooks_and_quotes_script_path(self):
        workspace = self.create()
        path = workspace.mirror_dir / ".agents" / "hooks.json"
        extra = {"other": {"SessionStart": [{"type": "command", "command": "true", "timeout": 2}]}}
        path.write_text(json.dumps({**extra, GROUP: {"obsolete": True}}))
        script = self.state / "Ferret's copy" / "hook_guard.py"
        with patch.object(mirror_docs, "hook_guard_script_path", return_value=script):
            mirror_docs.refresh_docs(workspace)
        self.assert_config(path, script, extra)
        command = json.loads(path.read_text())[GROUP]["SessionStart"][0]["command"]
        self.assertEqual(shlex.split(command), ["/usr/bin/python3", str(script), "--client", "antigravity"])

    def test_refresh_rejects_symlinked_config_and_directory(self):
        workspace = self.create()
        agents = workspace.mirror_dir / ".agents"
        path = agents / "hooks.json"
        outside = self.state / "hooks.json"
        outside.write_text("{}")
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlink"):
            mirror_docs.refresh_docs(workspace)
        path.unlink()
        agents.rmdir()
        agents.symlink_to(self.state, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "real mirror directory"):
            mirror_docs.refresh_docs(workspace)
        self.assertEqual(outside.read_text(), "{}")


class HookProtocolTests(MirrorFixture):
    def hook(self, process_cwd, event, *, client=False, tool=None, **fields):
        payload = {"hookEventName": event, **fields}
        if tool:
            name, args = tool
            payload["toolCall"] = {"id": "toolu_01", "name": name, "args": args}
        command = [sys.executable, "-B", str(HOOK)]
        if client:
            command.extend(("--client", "antigravity"))
        result = subprocess.run(command, cwd=process_cwd, input=json.dumps(payload),
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_local_projects_allow_and_have_no_session_steps(self):
        for client in (True, False):
            with self.subTest(client=client):
                self.assertEqual(self.hook(self.state, "SessionStart", client=client), {})
                self.assertEqual(self.hook(self.state, "PreToolUse", client=client,
                                           tool=("run_command", {"CommandLine": "pytest"})),
                                 {"decision": "allow"})

    def test_session_start_uses_payload_workspace(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        for fields in ({"cwd": str(mirror), "workspacePaths": [str(self.state)]},
                       {"cwd": "", "workspacePaths": [str(mirror)]}, {"workspacePaths": []}):
            result = self.hook(mirror / ".agents", "SessionStart", client=True, **fields)
            message = result["injectSteps"][0]["systemMessage"]["systemMessage"]
            for expected in (f"probe:{self.remote}", workspace.sandbox,
                             f'workspace="{mirror}"', str(workspace.cache_dir), "acp-mcp-call",
                             "remote_cache_pull", "localPaths", "localPath",
                             "remote_write", "remote_edit"):
                self.assertIn(expected, message)
        self.assertEqual(self.hook(mirror / ".agents", "SessionStart", cwd=str(self.state),
                                   workspacePaths=[str(mirror)]), {})

    def test_run_command_uses_agent_cwd_and_cache_policy(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        for key, command, expected in (
            ("CommandLine", "pytest", "deny"), ("CommandLine", "ls ..", "deny"),
            ("CommandLine", "ls cache", "allow"), ("command", "ls cache", "allow"),
            ("CommandLine", "# ferret-local-ok\npwd", "allow"),
        ):
            with self.subTest(command=command, key=key):
                result = self.hook(mirror / ".agents", "PreToolUse", workspacePaths=[str(mirror)],
                                   tool=("run_command", {key: command}))
                self.assertEqual(result["decision"], expected)
                if expected == "deny":
                    self.assertIn(f'remote_exec（workspace="{mirror}"）', result["reason"])
                    self.assertIn(str(workspace.cache_dir), result["reason"])
                    self.assertIn("acp-mcp-call", result["reason"])
                else:
                    self.assertEqual(result, {"decision": "allow"})

    def assert_command_policy(self, mirror, command, allowed):
        with self.subTest(command=command, client="antigravity"):
            result = self.hook(mirror, "PreToolUse", client=True,
                               tool=("run_command", {"CommandLine": command}))
            if allowed:
                self.assertEqual(result, {"decision": "allow"})
            else:
                self.assertEqual(result["decision"], "deny")
                self.assertIn("acp-mcp-call", result["reason"])

        with self.subTest(command=command, client="claude-compatible"):
            payload = {"cwd": str(mirror), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                       "tool_input": {"command": command}}
            result = subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(payload),
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stderr, "")
            if allowed:
                self.assertEqual(result.stdout, "")
            else:
                output = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertIn("acp-mcp-call", output["permissionDecisionReason"])
                self.assertIn(str(mirror / "cache"), output["permissionDecisionReason"])

    def test_cache_cleanup_and_mkdir_policy(self):
        workspace = self.create()
        mirror, cache = workspace.mirror_dir, workspace.cache_dir
        folder = cache / "folder"
        folder.mkdir()
        (cache / "a").touch()
        (cache / "link").symlink_to(folder, target_is_directory=True)
        (cache / "outside").symlink_to(self.state, target_is_directory=True)
        for command in ("rm cache/a", "rm -rf cache/folder", "rm -f cache/missing",
                        "rm -Rdv -- cache/folder cache/a", "mkdir -pv -- cache/new/nested",
                        f"rm -rf {shlex.quote(str(cache / 'folder'))}"):
            self.assert_command_policy(mirror, command, True)
        for command in ("rm -rf cache", "rm -rf .", "rm -rf cache/..", "rm -rf cache/../AGENTS.md",
                        "rm -rf cache/link", "rm -rf cache/link/nested", "rm cache/link/../a",
                        "rm -rf cache/outside/file", "rm -rf cache/a; pwd", "rm -rf cache/*",
                        "rm -rf cache/a .ferret", "rm -rf --", "rm -- ''", "rm -- -",
                        "rm -i cache/a", "mkdir -p cache", "mkdir cache/link/nested",
                        "mkdir -p cache/../outside"):
            self.assert_command_policy(mirror, command, False)
        symlink_cache = cache.with_name("cache-original")
        cache.rename(symlink_cache)
        cache.symlink_to(symlink_cache, target_is_directory=True)
        self.assert_command_policy(mirror, "rm -rf cache/a", False)

    def test_run_command_checks_explicit_working_directory(self):
        workspace = self.create()
        mirror, cache = workspace.mirror_dir, workspace.cache_dir
        for workdir, command, decision in ((cache, "rm -f missing", "allow"),
                                          (self.state, "rm -f cache/missing", "deny")):
            with self.subTest(workdir=workdir):
                result = self.hook(mirror, "PreToolUse", client=True,
                                   tool=("run_command", {"CommandLine": command, "Cwd": str(workdir)}))
                self.assertEqual(result["decision"], decision)

    def test_t3_fallback_accepts_safe_shell_words(self):
        mirror = self.create().mirror_dir
        payload = shlex.quote(json.dumps({"task": "中文 '引号' $(id) \x60id\x60 $VAR ; | >"},
                                         ensure_ascii=False))
        with patch.dict(os.environ, {"T3_ACP_MCP_NODE": "/opt/T3 Code/node",
                                     "T3_ACP_MCP_ENTRYPOINT": "/opt/T3 Code/cli.js"}):
            for command in (
                'ELECTRON_RUN_AS_NODE=1 "$T3_ACP_MCP_NODE" '
                '${T3_ACP_MCP_ENTRYPOINT:+"$T3_ACP_MCP_ENTRYPOINT"} acp-mcp-call delegate_task '
                + payload,
                '"$T3_ACP_MCP_NODE" acp-mcp-call delegate_task ' + payload.replace("\"'\"", "\\'"),
                "$T3_ACP_MCP_NODE acp-mcp-call orchestrator_capabilities {}",
                '"${T3_ACP_MCP_NODE}" ${T3_ACP_MCP_ENTRYPOINT:+$T3_ACP_MCP_ENTRYPOINT}'
                ' acp-mcp-call delegate_task "{}"',
                '${T3_ACP_MCP_NODE} "${T3_ACP_MCP_ENTRYPOINT}"'
                r' acp-mcp-call delegate_task "{\"task\":\"ok\"}"',
                '"$T3_ACP_MCP_NODE" $T3_ACP_MCP_ENTRYPOINT acp-mcp-call delegate_task {}',
                '"$T3_ACP_MCP_NODE" "$T3_ACP_MCP_ENTRYPOINT" acp-mcp-call delegate_task {}',
                '"$T3_ACP_MCP_NODE" ${T3_ACP_MCP_ENTRYPOINT} acp-mcp-call delegate_task {}',
                """'/opt/T3 Code/node' "/opt/T3 Code/cli.js" acp-mcp-call delegate_task '{}'""",
            ):
                self.assert_command_policy(mirror, command, True)
        with patch.dict(os.environ, {"T3_ACP_MCP_NODE": "/opt/t3/node",
                                     "T3_ACP_MCP_ENTRYPOINT": "/opt/t3/cli.js"}):
            self.assert_command_policy(mirror, "/opt/t3/node /opt/t3/cli.js acp-mcp-call delegate_task {}", True)

    def test_t3_fallback_rejects_shell_syntax_and_invalid_arguments(self):
        mirror = self.create().mirror_dir
        prefix = '"$T3_ACP_MCP_NODE" acp-mcp-call delegate_task '
        commands = [prefix + "'{}'" + suffix for suffix in (
            "; pwd", " && ls", " || true", "|cat", " > /tmp/x", "\nid", " extra",
            " # comment", " &", "\r\nid",
        )]
        commands.extend(prefix + argument for argument in (
            r'"{\"task\":\"$(id)\"}"', r'"{\"task\":\"`id`\"}"',
            r'"{\"task\":\"!x\"}"', '"{}"\n', "'not-json'", "'[]'", '"[]"',
            """'{}'"$(id)" """, r"'{}'\$(id)", '"{"task":"ok"}"',
        ))
        commands.extend((
            "ELECTRON_RUN_AS_NODE=1 /bin/sh acp-mcp-call delegate_task '{}'",
            '"$T3_ACP_MCP_NODE" /tmp/other.js acp-mcp-call delegate_task {}',
            '"$T3_ACP_MCP_NODE" acp-mcp-call delegate_task;pwd {}',
            '"$T3_ACP_MCP_NODE" acp-mcp-call delegate$(id) {}',
            '"$T3_ACP_MCP_NODE"\nacp-mcp-call delegate_task {}',
            '"$T3_ACP_MCP_NODE" acp-mcp-call 1tool {}',
            '"$T3_ACP_MCP_NODE" acp-mcp-call "delegate_task" {}',
            'ELECTRON_RUN_AS_NODE=0 "$T3_ACP_MCP_NODE" acp-mcp-call delegate_task {}',
            '"/opt/$(id)/node" acp-mcp-call delegate_task {}',
        ))
        with patch.dict(os.environ, {"T3_ACP_MCP_NODE": "/opt/$(id)/node",
                                     "T3_ACP_MCP_ENTRYPOINT": "/opt/t3/cli.js"}):
            for command in commands:
                self.assert_command_policy(mirror, command, False)
        for path in ("=node", "/opt/^node"):
            with patch.dict(os.environ, {"T3_ACP_MCP_NODE": path}):
                self.assert_command_policy(mirror, f"{path} acp-mcp-call delegate_task {{}}", False)

    def test_write_and_edit_protect_lexical_and_resolved_mirror_paths(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        cache = workspace.cache_dir
        (cache / "outside").symlink_to(self.state, target_is_directory=True)
        alias = self.state / "mirror-alias"
        alias.symlink_to(mirror, target_is_directory=True)
        for tool, remote in (("write_file", "remote_write"), ("edit_file", "remote_edit")):
            for key, path in (("Path", mirror / "main.py"), ("path", "AGENTS.md"),
                              ("file_path", mirror / ".agents" / "hooks.json"), ("TargetFile", cache),
                              ("Path", cache / "outside" / "new.md"), ("Path", alias / "AGENTS.md")):
                with self.subTest(tool=tool, path=path):
                    result = self.hook(mirror / ".agents", "PreToolUse", cwd=str(mirror),
                                       tool=(tool, {key: str(path)}))
                    self.assertEqual(result["decision"], "deny")
                    self.assertIn(f'{remote}（workspace="{mirror}"）', result["reason"])
                    self.assertIn(str(cache), result["reason"])
            for path in (cache / "report.md", "/tmp/outside.txt"):
                result = self.hook(mirror / ".agents", "PreToolUse", cwd=str(mirror),
                                   tool=(tool, {"Path": str(path)}))
                self.assertEqual(result, {"decision": "allow"})
