"""Antigravity Hook process protocol and mirror policy."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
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

    def test_create_and_refresh_leave_unconfigured_hooks_alone(self):
        with patch.object(mirror_docs, "refresh_docs", side_effect=OSError("offline")):
            status, result = self.workspace_cli("create", "--mirror-root", self.root, "--server-name",
                                                "Research", "--host", "probe", "--remote-path", self.remote)
        self.assertEqual(status, 0, result)
        self.assertEqual(result.get("docsError"), "offline")
        mirror = Path(result["mirrorPath"])
        path = mirror / ".agents" / "hooks.json"
        self.assertFalse(path.exists())

        status, result = self.workspace_cli("refresh-docs", "--mirror", mirror)
        self.assertEqual(status, 0, result)
        self.assertFalse(path.exists())

    def test_document_refresh_does_not_modify_existing_hooks(self):
        workspace = self.create()
        path = workspace.mirror_dir / ".agents" / "hooks.json"
        path.parent.mkdir(exist_ok=True)
        extra = {"other": {"SessionStart": [{"type": "command", "command": "true", "timeout": 2}]}}
        current = json.dumps({**extra, GROUP: {"obsolete": True}})
        path.write_text(current)
        mirror_docs.refresh_docs(workspace)
        self.assertEqual(path.read_text(), current)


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
                self.assertEqual(self.hook(self.state, "PreToolUse", client=client,
                                           tool=("write_file", {"Path": str(self.state / "a.txt")})),
                                 {"decision": "allow"})

    def test_session_start_uses_payload_workspace(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        process_dir = mirror / ".agents"
        process_dir.mkdir(exist_ok=True)
        for fields in ({"cwd": str(mirror), "workspacePaths": [str(self.state)]},
                       {"cwd": "", "workspacePaths": [str(mirror)]}):
            result = self.hook(process_dir, "SessionStart", client=True, **fields)
            message = result["injectSteps"][0]["systemMessage"]["systemMessage"]
            for expected in (f"probe:{self.remote}", workspace.sandbox,
                             f'workspace="{mirror}"', str(workspace.cache_dir), "remote_exec",
                             "提及文件无需下载"):
                self.assertNotIn("remote_cache_pull", message)
                self.assertIn(expected, message)
        self.assertEqual(self.hook(process_dir, "SessionStart", client=True, workspacePaths=[]), {})
        self.assertEqual(self.hook(process_dir, "SessionStart", cwd=str(self.state),
                                   workspacePaths=[str(mirror)]), {})

    def test_local_shell_commands_are_not_blocked_in_mirror(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        (mirror / ".agents").mkdir(exist_ok=True)
        commands = (
            "pytest",
            "ls -lt cache",
            "hc ls --table",
            'hc run --bg --name review --cwd /tmp/work reviewer "check $HC_TERMINAL_ID"',
            "hc ls | grep review",
            "open cache/report.pdf",
            "python3 -V",
        )
        for command in commands:
            with self.subTest(command=command, client="antigravity"):
                result = self.hook(mirror / ".agents", "PreToolUse", client=True,
                                   workspacePaths=[str(mirror)],
                                   tool=("run_command", {"CommandLine": command}))
                self.assertEqual(result, {"decision": "allow"})
            with self.subTest(command=command, client="claude-compatible"):
                payload = {"cwd": str(mirror), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                           "tool_input": {"command": command}}
                result = subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(payload),
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.stdout, "")

    def test_write_and_edit_protect_lexical_and_resolved_mirror_paths(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        (mirror / ".agents").mkdir(exist_ok=True)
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
