"""Verify the public stdio entry points, helpers, and Magpie CLI contract."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp import magpie_bridge, remote_commands, remote_helper, remote_ops, ssh_pool


class StdioTests(MirrorFixture):
    def mcp(self, *messages, cwd=None):
        process = subprocess.run(
            [sys.executable, "-B", str(REPO / "scripts/remote_mcp/server.py")],
            cwd=cwd or self.state, input="".join(json.dumps(msg) + "\n" for msg in messages),
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(process.stderr, "")
        return [json.loads(line) for line in process.stdout.splitlines()]

    def request(self, method, params=None, id=1):
        return {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}

    def notification(self, method):
        return {"jsonrpc": "2.0", "method": method}

    def test_initialize_tools_and_anchor(self):
        workspace = self.create()
        args = {"name": "remote_info", "arguments": {"workspace": str(workspace.mirror_dir)}}
        initialized, listed, successful, rejected, ping = sorted(self.mcp(
            self.request("initialize", {"protocolVersion": "2024-11-05"}),
            self.notification("notifications/initialized"),
            self.request("tools/list", id=2),
            self.request("tools/call", args, id=3),
            self.request("tools/call", {"name": "remote_info"}, id=4),
            self.request("ping", id=5),
        ), key=lambda message: message["id"])
        self.assertEqual(initialized["result"]["protocolVersion"], "2024-11-05")
        tools = listed["result"]["tools"]
        hints = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        read_only = (True, False, True, False)
        overwrite = (False, True, True, False)
        mutate = (False, True, False, False)
        expected = {
            "remote_info": read_only,
            "remote_list_dir": read_only,
            "remote_stat": read_only,
            "remote_read": read_only,
            "remote_search": read_only,
            "remote_cache_pull": (False, False, True, False),
            "remote_write": overwrite,
            "remote_cache_push": overwrite,
            "remote_edit": mutate,
            "remote_job": mutate,
            "remote_fs_op": mutate,
            "remote_exec": (False, True, False, True),
        }
        self.assertEqual(len(tools), len(expected))
        self.assertEqual({tool["name"] for tool in tools}, set(expected))
        for tool in tools:
            name = tool["name"]
            with self.subTest(tool=name):
                annotations = tool["annotations"]
                self.assertEqual(set(annotations), set(hints))
                for hint, value in zip(hints, expected[name]):
                    self.assertIs(annotations[hint], value, hint)
            self.assertEqual(tool["inputSchema"]["properties"]["workspace"]["type"], "string")
            self.assertNotIn("workspace", tool["inputSchema"].get("required", []))
        pull_tool = next(tool for tool in tools if tool["name"] == "remote_cache_pull")
        self.assertIn("localPaths", pull_tool["description"])
        text = successful["result"]["content"][0]["text"]
        footer = f"[ferret-remote | probe:{self.remote} | cache: {workspace.cache_dir}]"
        self.assertTrue(text.endswith("\n" + footer))
        self.assertEqual(text.count(footer), 1)
        self.assertTrue(rejected["result"]["isError"])
        self.assertIn("local directory", rejected["result"]["content"][0]["text"])
        self.assertEqual(ping["result"], {})

    def test_mcp_roots_take_priority_during_handshake(self):
        from_root = self.create(host="root-probe")
        from_cwd = self.create(host="cwd-probe")
        init, roots, info = self.mcp(
            self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {"roots": {}}}),
            self.notification("notifications/initialized"),
            self.request("tools/call", {"name": "remote_info"}, id=2),
            {"jsonrpc": "2.0", "id": "ferret-roots-1",
             "result": {"roots": [{"uri": from_root.mirror_dir.as_uri()}]}},
            cwd=from_cwd.cache_dir,
        )
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(roots["method"], "roots/list")
        self.assertIn("root-probe:", info["result"]["content"][0]["text"])


class HookTests(MirrorFixture):
    def hook(self, cwd, event, name=None, **tool_input):
        payload = {"cwd": str(cwd), "hook_event_name": event, "tool_name": name, "tool_input": tool_input}
        process = subprocess.run(
            [sys.executable, "-B", str(REPO / "scripts/remote_plugin/hooks/hook_guard.py")],
            input=json.dumps(payload), capture_output=True, text=True, check=True,
        )
        self.assertEqual(process.stderr, "")
        return json.loads(process.stdout)["hookSpecificOutput"] if process.stdout else None

    def test_local_projects_silent(self):
        self.assertIsNone(self.hook(self.state, "UserPromptSubmit"))
        self.assertIsNone(self.hook(self.state, "PreToolUse", "Bash", command="pwd"))

    def test_mirror_reminder_and_pre_tool_policy(self):
        workspace = self.create()
        mirror = workspace.mirror_dir
        cached = workspace.cache_dir
        for event in ("UserPromptSubmit", "SessionStart"):
            result = self.hook(cached, event)
            self.assertIn(str(cached), result["additionalContext"])
            self.assertIn(f'workspace="{mirror}"', result["additionalContext"])
        for command in ("ls -la", "ls cache; pwd", "cat cache/../../x", "cat cache/$(pwd)"):
            with self.subTest(command=command):
                result = self.hook(mirror, "PreToolUse", "Bash", command=command)
                self.assertEqual(result["permissionDecision"], "deny")
                self.assertIn("remote_exec", result["permissionDecisionReason"])
        self.assertIsNone(self.hook(mirror, "PreToolUse", "Bash", command="ls -la cache"))
        self.assertIsNone(self.hook(mirror, "PreToolUse", "Bash", command="# ferret-local-ok\npwd"))
        for tool, remote in (("Write", "remote_write"), ("Edit", "remote_edit")):
            decision = self.hook(mirror, "PreToolUse", tool, file_path=str(mirror / "new.txt"))
            self.assertEqual(decision["permissionDecision"], "deny")
            self.assertIn(remote, decision["permissionDecisionReason"])
            self.assertIsNone(self.hook(mirror, "PreToolUse", tool, file_path=str(cached / "new.txt")))
        (cached / "link").symlink_to(self.state)
        self.assertIsNotNone(self.hook(mirror, "PreToolUse", "Write", file_path=str(cached / "link" / "new")))


class TransportTests(MirrorFixture):
    def test_python_search_fallback_skips_ignored_directories(self):
        ignored = self.remote / "node_modules"
        ignored.mkdir()
        (ignored / "ignored.txt").write_text("needle")
        (self.remote / "included.txt").write_text("first\nneedle\n")
        with patch.object(remote_helper.shutil, "which", return_value=None):
            result = remote_helper.search(self.remote, "needle", literal=True)
        self.assertEqual(result["engine"], "python")
        self.assertEqual(result["matches"], [{"path": "included.txt", "line": 2, "text": "needle"}])

    def test_remote_files_and_foreground_commands(self):
        workspace = self.create()
        remote_ops.remote_fs_op(workspace, "mkdir", "lib")
        remote_ops.remote_write(workspace, "lib/file.txt", "first\nneedle needle\nlast\n")
        path = self.remote / "lib/file.txt"
        path.chmod(0o640)
        self.assertEqual(remote_ops.remote_read(workspace, "lib/file.txt", 1, 1)["text"], "needle needle\n")
        self.assertTrue(remote_ops.remote_read(workspace, "lib/file.txt", max_bytes=3)["truncated"])
        with self.assertRaisesRegex(ValueError, "matches 2 times"):
            remote_ops.remote_edit(workspace, "lib/file.txt", "needle", "replacement")
        reply = remote_ops.remote_edit(workspace, "lib/file.txt", "needle", "replacement", replace_all=True)
        self.assertEqual(reply["replacements"], 2)
        self.assertTrue(reply["localPath"].startswith(str(workspace.cache_dir)))
        self.assertEqual(remote_ops.remote_stat(workspace, "lib/file.txt")["mode"], 0o640)
        matches = remote_ops.remote_search(workspace, "replacement", path="lib")
        self.assertEqual(matches["matches"], [{"path": "file.txt", "line": 2, "text": "replacement replacement"}])
        entries = remote_ops.remote_list_dir(workspace, "lib")
        self.assertEqual([entry["name"] for entry in entries], ["file.txt"])

        result = remote_ops.remote_exec(workspace, "printf abcdef", subdir="lib", max_output=3)
        self.assertEqual(result["stdout"], "abc")
        self.assertTrue(result["truncated"])
        self.assertEqual(result["exitCode"], 0)
        self.assertEqual(remote_ops.remote_exec(workspace, "pwd -P", subdir="lib")["stdout"].strip(), str(path.parent))
        self.assertTrue(remote_ops.remote_exec(workspace, "sleep 5", timeout=1)["timedOut"])
        remote_ops.remote_fs_op(workspace, "move", "lib/file.txt", "lib/moved")
        remote_ops.remote_fs_op(workspace, "remove", "lib/moved")
        self.assertEqual(list(path.parent.iterdir()), [])
        audit = workspace.mirror_dir / ".ferret" / "audit.log"
        self.assertIn("remote_edit", {json.loads(record)["tool"] for record in audit.read_text().splitlines()})

    def test_ssh_mux_retries_stale_socket_only_once(self):
        self.ssh.stop()
        stale = subprocess.CompletedProcess([], 255, b"", b"Control socket connect: Connection refused")
        okay = subprocess.CompletedProcess([], 0, b"ok", b"")
        denied = subprocess.CompletedProcess([], 255, b"", b"Permission denied (publickey).")
        with patch.object(ssh_pool, "SOCKET_DIR", self.state / "mux"):
            socket_path = ssh_pool._socket_path("probe")
            socket_path.touch()

            def socket_lstat(path):
                report = os.lstat(path)
                if path == socket_path:
                    return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_dev=report.st_dev,
                                           st_ino=report.st_ino)
                return report

            with patch.object(Path, "lstat", socket_lstat), \
                    patch.object(ssh_pool.subprocess, "run", side_effect=[stale, okay]) as run:
                self.assertIs(ssh_pool.run_ssh("probe", "true"), okay)
                self.assertEqual(run.call_count, 2)
                argv = run.call_args.args[0]
                self.assertEqual(argv[0], "/usr/bin/ssh")
                self.assertIn("ControlMaster=auto", argv)
                self.assertIn("ControlPersist=10m", argv)
                self.assertFalse(socket_path.exists())
            with patch.object(ssh_pool.subprocess, "run", return_value=denied) as run:
                self.assertIs(ssh_pool.run_ssh("probe", "true"), denied)
                self.assertEqual(run.call_count, 1)


class JobTests(MirrorFixture):
    def test_detached_job_exit_and_tail(self):
        workspace = self.create()
        program = remote_ops._program("remote_commands.py").replace(
            'JOB_HOME = Path.home() / ".cache/ferret-jobs"', f"JOB_HOME = Path({str(self.state / 'jobs')!r})")
        with patch.object(remote_ops, "_program", return_value=program):
            started = remote_ops.remote_exec(workspace, "printf 'first\\nsecond\\n'; exit 7", background=True)
            deadline = time.monotonic() + 5
            status = remote_ops.remote_job(workspace, "status", started["job_id"], 1)
            while status["exitCode"] is None and time.monotonic() < deadline:
                time.sleep(0.05)
                status = remote_ops.remote_job(workspace, "status", started["job_id"], 1)
            self.assertEqual(status["status"], "exited")
            self.assertEqual(status["exitCode"], 7)
            self.assertEqual(status["output"], "second\n")

    def test_job_kill_validates_identity_and_escalates(self):
        job_id = "a" * 32
        job_dir = self.state / job_id
        job_dir.mkdir()
        log = job_dir / "output.log"
        log.write_text("running\n")
        (job_dir / "job.json").write_text(json.dumps({"pid": 42, "started": "123", "log_path": str(log)}))
        with patch.object(remote_commands, "JOB_HOME", self.state), \
                patch.object(remote_commands, "process_identity", return_value="123"), \
                patch.object(remote_commands, "signal_group", return_value=True) as send_signal, \
                patch.object(remote_commands.time, "monotonic", side_effect=[0, 3]):
            self.assertEqual(remote_commands.job("status", job_id, 1)["status"], "running")
            killed = remote_commands.job("kill", job_id, 1)
        self.assertEqual(killed["status"], "exited")
        self.assertEqual(killed["exitCode"], 137)
        self.assertEqual([item.args[1] for item in send_signal.call_args_list if item.args[1]],
                         [remote_commands.signal.SIGTERM, remote_commands.signal.SIGKILL])


class MagpieTests(MirrorFixture):
    def test_global_registration_updates_existing_local_mcp(self):
        script = REPO / "scripts/remote_mcp/server.py"
        plugin = REPO / "scripts/remote_plugin"
        agents = ["antigravity", "codex", "dsh", "zcode"]
        exists = subprocess.CompletedProcess([], 1, "", "the library already has a server called ferret-remote")
        okay = subprocess.CompletedProcess([], 0, "", "")
        plugins = {"plugins": [{"name": "ferret-remote-guard", "agents": agents}]}
        old = {"command": "/usr/bin/python3", "args": [str(script)], "local": True, "agents": []}
        for actual in (agents, []):
            responses = [okay, self.json_response(plugins), exists, self.json_response(old), okay, okay,
                         self.json_response(dict(old, agents=actual))]
            with self.subTest(actual=actual), patch.object(magpie_bridge, "_binary", return_value="magpie"), \
                    patch.object(magpie_bridge.subprocess, "run", side_effect=responses) as run:
                result = magpie_bridge.magpie_register(script, plugin)
                self.assertEqual(result["ok"], actual == agents)
                self.assertEqual([sent.args[0][1:] for sent in run.call_args_list], [
                    ["library", "plugin", "import", str(plugin)],
                    ["library", "plugin", "list", "--json"],
                    ["library", "mcp", "add", "ferret-remote", "/usr/bin/python3", "--local",
                     "agents=antigravity,codex,dsh,zcode", "--", str(script)],
                    ["library", "mcp", "show", "ferret-remote"],
                    ["library", "mcp", "router", "ferret-remote", "direct"],
                    ["library", "mcp", "agents", "ferret-remote", "antigravity,codex,dsh,zcode"],
                    ["library", "mcp", "show", "ferret-remote"],
                ])

    @staticmethod
    def json_response(value):
        return subprocess.CompletedProcess([], 0, json.dumps(value), "")

    def test_global_registration_adds_mcp_for_detected_agents(self):
        script = REPO / "scripts/remote_mcp/server.py"
        plugin = REPO / "scripts/remote_plugin"
        okay = subprocess.CompletedProcess([], 0, "", "")
        for agents in (["codex"], []):
            plugins = [{"name": "ferret-remote-guard", "agents": agents}]
            responses = [okay, self.json_response(plugins), okay, okay, self.json_response({"agents": agents})]
            with self.subTest(agents=agents), patch.object(magpie_bridge, "_binary", return_value="magpie"), \
                    patch.object(magpie_bridge.subprocess, "run", side_effect=responses) as run:
                self.assertTrue(magpie_bridge.magpie_register(script, plugin)["ok"])
                selection = ",".join(agents) or "none"
                self.assertIn(f"agents={selection}", run.call_args_list[2].args[0])

    def test_registration_attach_and_detach_commands(self):
        script = REPO / "scripts/remote_mcp/server.py"
        plugin = REPO / "scripts/remote_plugin"
        bin_path = "/example/bin/magpie"
        okay = subprocess.CompletedProcess([], 0, "", "")
        with patch.object(magpie_bridge, "_binary", return_value=bin_path):
            with patch.object(magpie_bridge.subprocess, "run", return_value=okay) as run:
                self.assertTrue(magpie_bridge.magpie_register(script, plugin, "project")["ok"])
                self.assertEqual([item.args[0] for item in run.call_args_list], [
                    [bin_path, "library", "plugin", "import", str(plugin), "agents=none"],
                    [bin_path, "library", "mcp", "add", "ferret-remote", "/usr/bin/python3",
                     "--local", "agents=none", "--", str(script)],
                    [bin_path, "library", "mcp", "router", "ferret-remote", "direct"],
                ])
            with patch.object(magpie_bridge.subprocess, "run", return_value=okay) as run:
                self.assertTrue(magpie_bridge.magpie_project_attach(self.state)["ok"])
                self.assertTrue(magpie_bridge.magpie_project_detach(self.state)["ok"])
                self.assertEqual([item.args[0] for item in run.call_args_list], [
                    [bin_path, "library", "project", "add", str(self.state)],
                    [bin_path, "library", "project", "server", "add", str(self.state), "ferret-remote"],
                    [bin_path, "library", "project", "plugin", "on", str(self.state), "ferret-remote-guard"],
                    [bin_path, "library", "project", "rm", str(self.state)],
                ])

    def test_status_and_unsupported_plugin_removal(self):
        responses = [
            self.json_response({"name": "ferret-remote", "agents": ["antigravity", "codex"], "hub": "direct"}),
            subprocess.CompletedProcess([], 0, '[{"name":"ferret-remote-guard"}]', ""),
            subprocess.CompletedProcess([], 0, "magpie test", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "magpie library plugin list", ""),
        ]
        with patch.object(magpie_bridge, "_binary", return_value="magpie"), \
                patch.object(magpie_bridge.subprocess, "run", side_effect=responses) as run:
            status = magpie_bridge.magpie_status()
            self.assertTrue(status["available"] and status["mcpRegistered"] and status["pluginRegistered"])
            self.assertEqual(status["version"], "magpie test")
            self.assertEqual(status["mcpAgents"], ["antigravity", "codex"])
            self.assertEqual(status["mcpHub"], "direct")
            removed = magpie_bridge.magpie_unregister()
            self.assertTrue(removed["mcpRemoved"])
            self.assertIsNone(removed["pluginRemoved"])
            self.assertIn("no plugin removal", removed["detail"]["plugin"]["detail"])
        self.assertEqual([command.args[0][1:] for command in run.call_args_list], [
            ["library", "mcp", "show", "ferret-remote"],
            ["library", "plugin", "list", "--json"],
            ["--version"],
            ["library", "mcp", "rm", "ferret-remote"],
            ["library", "plugin", "help"],
        ])
