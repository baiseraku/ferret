"""File preview MCP, reusable Agent registration, and isolated IPC behavior."""

import io
import json
import os
from pathlib import Path
import socket
import stat
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import test_agent_integration
from test_remote_mcp import MirrorFixture, REPO
from preview_mcp import ipc_client, resolver, safety, server


def payload(result):
    return json.loads(result["content"][0]["text"])


class PreviewResolutionTests(MirrorFixture):
    def test_local_and_roots(self):
        project = self.state / "project space"
        project.mkdir()
        file = project / "report.md"
        file.write_text("# Preview", encoding="utf-8")
        self.assertEqual(resolver.resolve_item({"path": str(file)})["source"], "local")
        result = resolver.resolve_item({"path": "report.md", "caption": "说明"}, [{"uri": project.as_uri()}], self.home)
        self.assertEqual(result["localPath"], str(file))
        self.assertEqual(result["caption"], "说明")
        self.assertEqual(resolver.resolve_item({"path": "report.md"}, cwd=project)["localPath"], str(file))
        with self.assertRaisesRegex(ValueError, "requires a Ferret mirror"):
            resolver.resolve_item({"path": "report.md", "source": "remote"}, cwd=project)

    def test_mirror_id_cache_and_real_remote_pull(self):
        (self.remote / "a.txt").write_text("old")
        workspace = self.create()
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"mirrorRoot": str(self.root)}), encoding="utf-8")
        result = resolver.resolve_item({"path": "a.txt", "source": "remote", "workspace": workspace.id})
        file = workspace.cache_dir / "a.txt"
        self.assertEqual(result["localPath"], str(file))
        self.assertEqual(result["remotePath"], "a.txt")
        self.assertEqual(result["source"], "remote")
        self.assertEqual(file.read_text(), "old")
        (self.remote / "a.txt").write_text("latest")
        for arguments, roots, cwd in [
            ({"path": str(file)}, [], self.home),
            ({"path": "a.txt", "source": "cache"}, [], workspace.mirror_dir),
            ({"path": "a.txt"}, [{"uri": workspace.cache_dir.as_uri()}], self.home),
        ]:
            cached = resolver.resolve_item(arguments, roots, cwd)
            self.assertEqual(cached["source"], "cache")
            self.assertEqual(cached["workspace"], str(workspace.mirror_dir))
            self.assertEqual(file.read_text(), "old")
        refreshed = resolver.resolve_item({"path": str(file), "refresh": True})
        self.assertEqual(refreshed["source"], "remote")
        self.assertEqual(file.read_text(), "latest")
        (self.remote / "a.txt").write_text("button")
        self.assertEqual(resolver.refresh_command(str(workspace.mirror_dir), "a.txt")["localPath"], str(file))
        self.assertEqual(file.read_text(), "button")

    def test_only_regular_remote_files_are_downloaded(self):
        workspace = self.create()
        folder = self.remote / "folder"
        folder.mkdir()
        (folder / "child.txt").write_text("content")
        (self.remote / "alias.txt").symlink_to(folder / "child.txt")
        for path, message in [("folder", "regular remote file"), ("alias.txt", "remote symlinks"),
                              ("folder/.env", "sensitive"), ("../elsewhere", "inside the mirror cache")]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, message):
                resolver.resolve_item({"path": path, "workspace": str(workspace.mirror_dir), "source": "remote"})
        self.assertFalse((workspace.cache_dir / "folder").exists())

    def test_sensitive_files_aliases_fifo_and_size_limits(self):
        for relative in (".ssh/id_ed25519", ".codex/auth.json", ".dsh/.credentials.yaml", ".env",
                         ".env.production", "credentials.pem", "Library/Keychains/login-db"):
            secret = self.home / relative
            secret.parent.mkdir(parents=True, exist_ok=True)
            secret.write_text("fixture")
            with self.subTest(relative=relative), self.assertRaisesRegex(ValueError, "sensitive"):
                safety.checked_file(secret)
        alias = self.state / "report.txt"
        alias.symlink_to(self.home / ".codex/auth.json")
        with self.assertRaisesRegex(ValueError, "sensitive"):
            safety.checked_file(alias)
        fifo = self.state / "pipe"
        os.mkfifo(fifo)
        for path in (fifo, self.home):
            with self.assertRaisesRegex(ValueError, "regular file"):
                safety.checked_file(path)
        for name, maximum in [("wide.png", 26_214_400), ("large.pdf", 104_857_600), ("opaque.bin", 104_857_600)]:
            path = self.state / name
            with path.open("wb") as file:
                file.truncate(maximum)
                self.assertEqual(safety.checked_file(path), path)
                file.truncate(maximum + 1)
                with self.assertRaisesRegex(ValueError, "size limit"):
                    safety.checked_file(path)


class PreviewProtocolTests(MirrorFixture):
    def test_initialize_roots_and_tool_schema(self):
        out = io.StringIO()
        instance = server.Server(out, cwd=self.home)
        self.addCleanup(instance.close)
        for request in [
            {"id": 1, "method": "initialize", "params": {"capabilities": {"roots": {}}}},
            {"id": 2, "method": "tools/list"},
            {"method": "notifications/initialized"},
        ]:
            instance.receive({"jsonrpc": "2.0", **request})
        initialize, tools, roots = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(initialize["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(initialize["result"]["serverInfo"]["name"], "ferret-preview")
        self.assertEqual(roots["method"], "roots/list")
        listing = {tool["name"]: tool for tool in tools["result"]["tools"]}
        self.assertEqual(set(listing), {"preview_show", "preview_list", "preview_close"})
        self.assertTrue(listing["preview_list"]["annotations"]["readOnlyHint"])
        items = listing["preview_show"]["inputSchema"]["properties"]["items"]
        self.assertEqual((items["minItems"], items["maxItems"]), (1, 24))

        original = self.state / "root-report.md"
        original.write_text("# Test")
        with patch.object(ipc_client, "request", return_value={"ok": True, "count": 1}) as send:
            instance.receive({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                              "params": {"name": "preview_show", "arguments": {"items": [{"path": original.name}]}}})
            self.assertFalse(send.called)
            instance.receive({"jsonrpc": "2.0", "id": roots["id"],
                              "result": {"roots": [{"uri": self.state.as_uri()}]}})
            self.assertTrue(instance.close())
            request = send.call_args.args[0]
            self.assertEqual(request["items"][0]["localPath"], str(original))
            self.assertEqual((request["mode"], request["focus"]), ("append", False))
        response = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(payload(response["result"])["count"], 1)

    def test_show_list_close_over_socket_and_failure_keeps_paths(self):
        original = self.state / "report.md"
        original.write_text("# Fixture")
        show = {"name": "preview_show", "arguments": {"items": [{"path": str(original), "title": "Report"}],
                                                       "mode": "replace", "focus": True}}
        # Darwin limits AF_UNIX paths to 103 bytes including this fixture's prefix.
        with TemporaryDirectory(dir=REPO / ".cache", prefix="pv-") as folder:
            address = Path(folder) / "app.sock"
            with patch.dict(os.environ, {"FERRET_PREVIEW_SOCKET": str(address), "FERRET_PREVIEW_AUTO_LAUNCH": "0"}):
                with socket.socket(socket.AF_UNIX) as listener:
                    listener.bind(str(address))
                    address.chmod(0o600)
                    listener.listen()
                    listener.settimeout(3)
                    self.assertEqual(stat.S_IMODE(address.stat().st_mode), 0o600)
                    seen = []

                    def receive():
                        for _ in range(3):
                            connection, _ = listener.accept()
                            with connection, connection.makefile("rb") as reader:
                                current = json.loads(reader.readline())
                                seen.append(current)
                                reply = {"ok": True, "count": 0 if current.get("clear") else 1,
                                         "activeIndex": None if current.get("clear") else 0}
                                connection.sendall(json.dumps(reply).encode() + b"\n")

                    worker = Thread(target=receive)
                    worker.start()
                    for tool in [show, {"name": "preview_list"},
                                 {"name": "preview_close", "arguments": {"clear": True}}]:
                        result = server.tool_result(tool)
                        self.assertFalse(result["isError"])
                        self.assertFalse(payload(result)["appLaunched"])
                    worker.join(4)
                    self.assertEqual([request["command"] for request in seen], ["show", "list", "close"])
                    self.assertEqual(seen[0]["items"][0]["title"], "Report")
                    self.assertEqual(seen[0]["mode"], "replace")
                    self.assertTrue(seen[0]["focus"])
                address.unlink()
                with patch.object(ipc_client.subprocess, "Popen") as launch:
                    result = server.tool_result(show)
                    self.assertTrue(result["isError"])
                    self.assertEqual(payload(result)["error"]["code"], "PREVIEW_IPC_UNAVAILABLE")
                    self.assertEqual(payload(result)["localPaths"], {str(original): str(original)})
                    launch.assert_not_called()

    def test_rejects_invalid_item_shapes(self):
        for items in ([], [{"path": "test.pdf", "page": True}], [{"path": "test.md", "source": "scp"}],
                      [{"path": "test.txt", "unknown": 4}], [{"path": ""}], [{"path": "test"}] * 25):
            with self.subTest(items=items), self.assertRaises(ValueError):
                server.tool_result({"name": "preview_show", "arguments": {"items": items}})
        with self.assertRaises(ValueError):
            server.tool_result({"name": "preview_show", "arguments": {"items": [{"path": "a.md"}], "group": "   "}})

    def test_session_identity_from_initialize_and_group_override(self):
        project = self.state / "ferret-demo"
        project.mkdir()
        report = project / "note.md"
        report.write_text("# Session test", encoding="utf-8")
        out = io.StringIO()
        srv = server.Server(out, cwd=project)
        srv.receive({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                                "clientInfo": {"name": "codex-mcp-client", "version": "1.0"}}})
        captured = []

        def fake_request(req):
            captured.append(req)
            return {"ok": True, "count": 1, "totalCount": 1, "activeIndex": 0, "appLaunched": False}

        with patch.object(server.ipc_client, "request", side_effect=fake_request):
            srv.execute_tool({"name": "preview_show", "arguments": {"items": [{"path": str(report)}]}}, [])
            srv.execute_tool({"name": "preview_list", "arguments": {"allSessions": True}}, [])
            srv.execute_tool({"name": "preview_show",
                              "arguments": {"items": [{"path": str(report)}], "group": "实验A"}}, [])
            srv.execute_tool({"name": "preview_close",
                              "arguments": {"clear": True, "group": "实验A", "allSessions": False}}, [])

        self.assertEqual(captured[0]["sessionId"], srv.session_id)
        self.assertEqual(captured[0]["sessionLabel"], "ferret-demo · Codex")
        with patch("os.getcwd", return_value=str(project)):
            _, fallback_label = server.resolve_session({}, session_id="s1", client_name="antigravity-cli", cwd=None)
        self.assertEqual(fallback_label, "ferret-demo · Antigravity")
        self.assertEqual(captured[1]["allSessions"], True)
        self.assertEqual((captured[2]["sessionId"], captured[2]["sessionLabel"]), ("group:实验A", "实验A"))
        self.assertEqual((captured[3]["sessionId"], captured[3]["allSessions"]), ("group:实验A", False))

        with patch.dict(os.environ, {"FERRET_PREVIEW_SESSION": "", "CODEX_THREAD_ID": "", "HERDR_TERMINAL_ID": ""},
                        clear=False):
            self.assertNotEqual(server.default_session_id(), server.default_session_id())
        with patch.dict(os.environ, {"FERRET_PREVIEW_SESSION": "", "CODEX_THREAD_ID": "", "HERDR_TERMINAL_ID": "t9z"},
                        clear=False):
            self.assertEqual(server.default_session_id(), "herdr-t9z")


# Reuse the installed-Agent fixture without rediscovering its test methods.
class PreviewAgentTests(MirrorFixture):
    def setUp(self):
        super().setUp()
        directory = self.home / "bin"
        directory.mkdir()
        for name in ("codex", "agy", "dsh", "mcode", "zcode"):
            executable = directory / name
            executable.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
            executable.chmod(0o755)
        old_path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        os.environ["PATH"] = f"{directory}:{old_path}"

    command = test_agent_integration.AgentIntegrationTests.command

    def test_retired_agy_helper_registration(self):
        path = self.home / ".gemini/config/mcp_config.json"
        before = path.read_bytes() if path.exists() else None
        code, _ = self.command("agent-apply", "--enable", "--feature", "codexAgent",
                               "--agent", "antigravity", "--scope", "global")
        self.assertNotEqual(code, 0)
        self.assertEqual(path.read_bytes() if path.exists() else None, before)
        self.assertFalse((path.parent / "skills/ferret-helpers/SKILL.md").exists())

    def test_global_preview_skill_and_conflict_rollback(self):
        path = self.home / ".agents/skills/ferret-preview/SKILL.md"
        command = ("agent-apply", "--feature", "preview")
        code, report = self.command(*command, "--enable")
        self.assertEqual(code, 0, report)
        bundled = (REPO / "docs/skills/ferret-preview/SKILL.md").read_bytes()
        self.assertEqual(path.read_bytes(), bundled)
        original = self.config.read_bytes()
        path.write_text("custom")
        code, report = self.command(*command, "--disable")
        self.assertEqual(code, 1, report)
        self.assertTrue(all(row["previewEnabled"] for row in report["agents"]))
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(path.read_text(), "custom")
        path.write_bytes(bundled)
        (self.home / "bin/mcode").unlink()
        code, report = self.command(*command, "--disable")
        self.assertEqual(code, 0, report)
        self.assertFalse(path.exists())
        self.assertFalse(any(row["previewEnabled"] for row in report["agents"]))

    def test_all_five_agents_share_agent_apply_and_preserve_remote_ownership(self):
        code, report = self.command("agent-apply", "--enable", "--scope", "global")
        self.assertEqual(code, 0, report)
        ids = [row["id"] for row in report["agents"]]
        self.assertEqual(len(ids), 5)
        self.assertTrue(all(row["mcpScope"] == "global" for row in report["agents"]))

        code, report = self.command("agent-apply", "--feature", "preview", "--enable")
        self.assertEqual(code, 0, report)
        for row in report["agents"]:
            self.assertTrue(row["enabled"])
            self.assertTrue(row["previewEnabled"])
            self.assertTrue(row["supportsPreview"])
            self.assertEqual(row["features"]["preview"]["supportedScopes"], ["global"])
            self.assertEqual(row["features"]["preview"]["mcpScope"], "global")
            self.assertEqual(row["features"]["remote"]["mcpScope"], "global")

        code, report = self.command("agent-apply", "--feature", "preview", "--agent", "dsh", "--disable")
        self.assertEqual(code, 0, report)
        self.assertEqual([row["id"] for row in report["agents"] if not row["previewEnabled"]], ["dsh"])
        self.assertTrue(all(row["enabled"] for row in report["agents"]))

        code, report = self.command("agent-apply", "--agent", "minimax", "--disable")
        self.assertEqual(code, 0, report)
        mini = next(row for row in report["agents"] if row["id"] == "minimax")
        self.assertFalse(mini["enabled"])
        self.assertTrue(mini["previewEnabled"])

        options = [part for agent in ids for part in ("--agent", agent)]
        code, report = self.command("agent-apply", "--feature", "preview", "--disable", *options)
        self.assertEqual(code, 0, report)
        self.assertTrue(all(not row["previewEnabled"] for row in report["agents"]))
        self.assertEqual([row["id"] for row in report["agents"] if not row["enabled"]], ["minimax"])
        config = json.loads(self.config.read_text())
        self.assertEqual(config["agentFeatures"]["preview"],
                         {agent: {"enabled": False, "scope": "global"} for agent in ids})

    def test_symlinked_remote_workspace_root_allows_regular_children_and_blocks_child_symlinks(self):
        real_root = self.state / "real-project"
        real_root.mkdir()
        (real_root / "chart.txt").write_text("v1", encoding="utf-8")
        outside = self.state / "secret.txt"
        outside.write_text("nope", encoding="utf-8")
        (real_root / "link.txt").symlink_to(outside)
        linked_root = self.state / "linked-project"
        linked_root.symlink_to(real_root)
        self.remote = linked_root
        workspace = self.create()

        resolved = resolver.resolve_item(
            {"path": "chart.txt", "source": "remote", "workspace": str(workspace.mirror_dir)}
        )
        self.assertEqual(Path(resolved["localPath"]).read_text(encoding="utf-8"), "v1")
        with self.assertRaises(ValueError):
            resolver.resolve_item(
                {"path": "link.txt", "source": "remote", "workspace": str(workspace.mirror_dir)}
            )

        (real_root / "chart.txt").write_text("v2", encoding="utf-8")
        from contextlib import redirect_stdout
        from remote_mcp import workspace_cli
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = workspace_cli.main(
                ["preview-refresh", "--mirror", str(workspace.mirror_dir), "--remote-path", "chart.txt"]
            )
        refreshed = json.loads(stream.getvalue())
        self.assertEqual(code, 0, refreshed)
        self.assertEqual(Path(refreshed["localPath"]).read_text(encoding="utf-8"), "v2")
