"""Check launch, deduplication and uncertain delivery without contacting real terminals."""
import importlib.util
import json
import tempfile
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[2] / "docs/skills/herdr-helper/scripts/launch.py"
spec = importlib.util.spec_from_file_location("herdr_launch", path)
launch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.rows = [dict(address="t1", state="live")]
        self.receipt = dict(sent=True, started=False)
        self.resources = path.parents[4] / "scripts"
        self.launcher = path.parents[5] / "herdr-studio/mods/studio/runtime/agent_launcher.py"
        for context in (patch.object(launch, "hc", self.command),
                        patch.object(launch, "RESOURCES", self.resources),
                        patch.object(launch, "managed", return_value=True),
                        patch("codex_switch.studio_client.launcher_path", return_value=self.launcher),
                        patch.dict(launch.os.environ, HC_TERMINAL_ID="t1"),
                        patch.object(launch, "timeline", return_value=True)):
            context.start()
            self.addCleanup(context.stop)

    def command(self, verb, *args, **kwargs):
        self.calls.append((verb, args))
        if verb == "ls":
            return dict(terminals=[dict(address=r["address"], state=r["state"], name=r.get("name"),
                                       agent=r.get("agent", "codex"), status="working") for r in self.rows])
        if verb == "get":
            self.assertEqual(args[1], "--json")
            row = next(r for r in self.rows if r["address"] == args[0])
            return {"parent": None, **row}
        if verb == "templates":
            cmd = f"/usr/bin/python3 -I -B {self.launcher}"
            return dict(templates=[dict(name=a, command=f"{cmd} {a} --herdr-template") for a in ("codex", "agy", "mcode")])
        self.assertEqual(verb, "run")
        name = args[args.index("--name") + 1]
        self.assertEqual(args[args.index("--parent") + 1], "t1")
        self.assertIn("--bg", args)
        self.assertIn("--keep", args)
        if name == "timeout":
            raise subprocess.TimeoutExpired("hc", 80)
        return dict(name=name, parent="t1", template=next(a for a in args if a in ("codex", "agy", "mcode")), address="t2", first_message=self.receipt)

    def test_all_parent_helper_pairs(self):
        agents = ("codex", "agy", "mcode")
        for parent in agents:
            app = "Antigravity" if parent == "agy" else parent
            self.rows[0].update(agent=parent, status={"app": app})
            for child in agents:
                with self.subTest(parent=parent, child=child), patch.dict(launch.os.environ, FERRET_AGENT=parent):
                    self.calls.clear()
                    self.rows = self.rows[:1]
                    job = dict(name="review", template=child)
                    result, = launch.run([dict(job, task="review")])
                    self.assertEqual(result["status"], "sent")
                    self.assertEqual(self.calls[-1][1][-2], child)

                    self.rows.append(dict(name="review", address="t2", state="live", parent="t1",
                                          template=child, cwd=str(Path.cwd())))
                    result, = launch.run([job])
                    self.assertEqual(result["status"], "existing")
                    launch.managed.assert_called_with("t2", "t1", child, {})
                    self.assertEqual(sum(verb == "run" for verb, _ in self.calls), 1)

    def test_agy_default_codex_in_mixed_batch(self):
        self.rows[0].update(agent="agy", status="working")
        jobs = [dict(name="review", model="gpt-6.3-astra", effort="medium"),
                dict(name="other", template="mcode")]
        self.assertEqual([r["status"] for r in launch.run(jobs)], ["created", "created"])
        args, = [args for verb, args in self.calls if verb == "run" and "review" in args]
        self.assertEqual(args[-1], "codex")
        self.assertIn("ferret.model=gpt-6.3-astra", args)
        self.assertIn("ferret.effort=medium", args)

    def test_stale_or_incomplete_detail_aborts(self):
        brief = dict(address="t1", state="live", name="source")
        for changes in (dict(name="changed", parent=None), dict(state="finished", parent=None),
                        dict(address="t2", parent=None), {}):
            with patch.object(launch, "hc", return_value={**brief, **changes}):
                with self.assertRaisesRegex(ValueError, "终端身份"):
                    launch.live_detail(brief)

    def test_batch(self):
        jobs = [dict(name="review", task="read only"), dict(name="idle")]
        results = {r["name"]: r for r in launch.run(jobs)}
        self.assertEqual(results["review"]["status"], "sent")
        self.assertEqual(results["idle"]["status"], "created")
        self.assertEqual([c[0] for c in self.calls], ["ls", "get", "templates", "run", "run"])
        launch.timeline.assert_called_once()
        self.assertIn("hc send t1", launch.timeline.call_args.args[1])

    def test_per_job_options(self):
        jobs = [dict(name="review", model="gpt-6.3-astra", effort="high", task="review"),
                dict(name="build", template="agy", effort="max"),
                dict(name="check", template="mcode", model="provider/model-high")]
        results = list(launch.run(jobs))
        self.assertCountEqual([r["status"] for r in results], ["sent", "created", "created"])
        labels = {args[args.index("--name")+1]: [args[i+1] for i, a in enumerate(args) if a == "--label"]
                  for verb, args in self.calls if verb == "run"}
        self.assertEqual(labels, {"review": ["ferret.model=gpt-6.3-astra", "ferret.effort=high"],
                                  "build": ["ferret.effort=max"], "check": ["ferret.model=provider/model-high"]})

    def test_no_unchecked_options(self):
        for template in ("codex", "agy", "mcode"):
            for fields in (dict(approval="never"), dict(sandbox="read-only"), dict(args=[]),
                           dict(model="--help"), dict(model="x;echo"), dict(effort="invalid")):
                with self.assertRaises(ValueError):
                    list(launch.run([dict(name="ok"), dict(name="bad", template=template, **fields)]))
        with self.assertRaisesRegex(ValueError, "mcode"):
            list(launch.run([dict(name="bad", template="mcode", effort="high")]))
        self.assertEqual(self.calls, [])

    def test_existing_requested_options(self):
        self.rows.append(dict(name="review", state="live", parent="t1", address="t2", cwd=str(Path.cwd())))
        launch.managed.return_value = False
        result, = launch.run([dict(name="review", effort="high")])
        launch.managed.assert_called_once_with("t2", "t1", "codex", {"effort": "high"})
        self.assertEqual(result["status"], "verify_launcher")

    def test_no_nested_helper(self):
        self.rows[0]["parent"] = "t9"
        with self.assertRaisesRegex(ValueError, "主 Agent"):
            list(launch.run([dict(name="nested")]))
        self.assertEqual([verb for verb, _ in self.calls], ["ls", "get"])

    def test_ordinary_workspace_mismatch(self):
        self.rows.append(dict(name="old", state="live", parent="t1", address="t2", cwd="/elsewhere"))
        result, = launch.run([dict(name="old")])
        self.assertEqual(result["status"], "verify_workspace")
        launch.managed.assert_not_called()

    def test_no_duplicate(self):
        self.rows.extend([dict(name="review", state="live", parent="t1", address="t2", cwd=str(Path.cwd())),
                          dict(name="other", state="live", parent="t7", address="t3")])
        results = list(launch.run([dict(name="review", task="a"), dict(name="other")]))
        self.assertEqual([r["status"] for r in results], ["existing", "name_taken"])
        self.assertEqual([verb for verb, _ in self.calls], ["ls", "get", "get", "get"])

    def test_no_blind_retry(self):
        self.receipt = dict(sent=False, reason="blocked")
        results = list(launch.run([dict(name="timeout", task="a"), dict(name="check", task="b")]))
        self.assertEqual({r["status"] for r in results}, {"not_sent", "verify_delivery"})
        self.assertEqual(len(self.calls), 5)
        launch.timeline.assert_not_called()

    def test_missing_registration(self):
        launch.managed.return_value = False
        self.rows.append(dict(name="old", address="t5", state="live", parent="t1", cwd=str(Path.cwd())))
        jobs = [dict(name="old"), dict(name="new", template="agy", task="check")]
        rows = list(launch.run(jobs))
        self.assertEqual([r["status"] for r in rows], ["verify_launcher"] * 2)
        self.assertTrue(rows[1]["sent"])
        self.assertEqual(sum(c[0] == "run" for c in self.calls), 1)

    def test_reject_direct_command(self):
        with patch.object(launch, "hc", return_value={"templates": [{"name": "agy", "command": "agy"}]}):
            with self.assertRaisesRegex(ValueError, "启动器"):
                launch.verify_templates([dict(name="review", template="agy")], {})

    def test_preflight_is_atomic(self):
        for jobs in ([dict(name="check"), dict(name="check")], [dict(name="ok"), dict(name="b", template="x")],
                     [dict(name="ok", task=" ")], [dict(name="--help")]):
            with self.assertRaises(ValueError):
                list(launch.run(jobs))
        with patch.dict(launch.os.environ, HC_TERMINAL_ID=""):
            with self.assertRaises(ValueError):
                list(launch.run([dict(name="check")]))
        self.assertFalse(any(verb == "run" for verb, _ in self.calls))

    def test_missing_service_aborts_entire_batch(self):
        for requested in (["other"], ["ferret-remote"], "ferret-manage"):
            with self.assertRaisesRegex(ValueError, "整批未派发"):
                list(launch.run([dict(name="ready"), dict(name="fail", require_mcp=requested)]))
        self.assertFalse(any(verb == "run" for verb, _ in self.calls))

    def test_project_mcp_from_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cwd = root / "cache/sub folder"
            cwd.mkdir(parents=True)
            (root / ".ferret").mkdir()
            binding = root / ".ferret/binding.json"
            binding.write_text(json.dumps(dict(id="project", version=1, name="mirror", serverName="test",
                                               probeHost="test", remotePath="/tmp", sandbox="read-only", createdAt="now")))
            server = dict(command="/usr/bin/python3", args=["-u", str(self.resources / "remote_mcp/server.py")])
            (root / ".mcp.json").write_text(json.dumps(dict(mcpServers={"ferret-remote": server})))
            (root / ".codex").mkdir()
            (root / ".codex/config.toml").write_text('[mcp_servers.ferret-remote]\ncommand="/usr/bin/python3"\nargs='
                                                     + json.dumps(server["args"]) + '\n')
            config = root / "config.json"
            config.write_text(json.dumps(dict(workspaces=[dict(id="project", localPath=str(root))])))
            with patch.object(launch, "CONFIG", config), patch.object(Path, "cwd", return_value=cwd):
                self.rows.append(dict(name="stale", address="t8", parent="t1", state="live", cwd=str(cwd)))
                results = list(launch.run([dict(name="stale"), dict(name="review", task="read only"),
                                           dict(name="other", task="edit a", template="mcode"), dict(name="idle")]))
                self.assertCountEqual([r["status"] for r in results],
                                      ["verify_workspace", "sent", "sent", "created"])
                idle = next(row for row in results if row["name"] == "idle")
                self.assertIn("MCP_BLOCKED", idle["task_prefix"])
                self.assertEqual(idle["mcp_status"], "pending_helper")
                for verb, args in self.calls:
                    if verb != "run":
                        continue
                    self.assertEqual(args[args.index("--cwd")+1], str(root))
                    self.assertIn("ferret.mcp=ferret-remote", args)
                    self.assertTrue(any(arg.startswith("ferret.scope=") for arg in args))
                    if "idle" in args:
                        self.assertEqual(args[-1], "codex")
                    else:
                        self.assertIn("remote_info", args[-1])
                        self.assertIn(str(cwd), args[-1])
                        self.assertIn(f'workspace="{root}"', args[-1])
                self.calls.clear()
                self.rows.append(dict(name="idle", address="t9", parent="t1", state="live", cwd=str(root)))
                reused, = launch.run([dict(name="idle", require_mcp=[])])
                self.assertEqual(reused["task_prefix"], idle["task_prefix"])
                expected = launch.managed.call_args.args[-1]
                self.assertEqual(expected["require_mcp"], ["ferret-remote"])
                self.assertIn("ferret.scope=" + expected["mcp_scope"], args)
                self.calls.clear()
                binding.write_text(json.dumps(dict(id="different")))
                with self.assertRaisesRegex(ValueError, "绑定"):
                    list(launch.run([dict(name="fail")]))
                self.assertNotIn("run", [verb for verb, _ in self.calls])

    def test_ordinary_project(self):
        list(launch.run([dict(name="local", task="read only")]))
        args = self.calls[-1][1]
        self.assertEqual(args[args.index("--cwd") + 1], str(Path.cwd()))
        self.assertNotIn("remote_info", args[-1])


class ManagedSnapshotTests(unittest.TestCase):
    def setUp(self):
        launch._SNAPSHOT = (0.0, None)

    def tearDown(self):
        launch._SNAPSHOT = (0.0, None)

    def test_managed_shares_snapshot_across_concurrent_calls(self):
        from concurrent.futures import ThreadPoolExecutor
        import time

        rows = {
            f"t{i}": dict(address=f"t{i}", parent="t1", state="live", foreground=dict(pid=100 + i))
            for i in range(2, 6)
        }
        instances = [
            dict(agent="codex", herdrAddress="t2", state="running", launcherPid=102, childPid=202,
                 sleeping=False, helperOptions=dict(effort="high")),
            dict(agent="codex", herdrAddress="t3", state="running", launcherPid=103, childPid=203,
                 sleeping=False, helperOptions=dict(effort="low")),
            dict(agent="codex", herdrAddress="t4", state="paused", launcherPid=104, childPid=0,
                 sleeping=True, helperOptions=dict(effort="high")),
            dict(agent="codex", herdrAddress="t5", state="running", launcherPid=105, childPid=205,
                 sleeping=False, helperOptions=dict(effort="high")),
        ]

        def fake_hc(verb, addr, *args, **kwargs):
            return rows[addr]

        with patch.object(launch, "hc", side_effect=fake_hc), \
             patch("codex_switch.studio_client.list_instances", return_value=instances) as list_mock, \
             patch("codex_switch.studio_client._not_exited", return_value=True):
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [
                    pool.submit(launch.managed, f"t{i}", "t1", "codex", {"effort": "high"}, False)
                    for i in range(2, 6)
                ]
                results = [f.result() for f in futures]
            self.assertEqual(results, [True, False, False, True])
            self.assertEqual(list_mock.call_count, 1)

            # Force snapshot expiry and verify it refreshes on the next call.
            ts, cached = launch._SNAPSHOT
            launch._SNAPSHOT = (time.monotonic() - launch._SNAPSHOT_TTL - 0.1, cached)
            self.assertTrue(launch.managed("t2", "t1", "codex", {"effort": "high"}, False))
            self.assertEqual(list_mock.call_count, 2)
