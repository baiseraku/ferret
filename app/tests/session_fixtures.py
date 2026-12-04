"""Isolated temp-home fixtures for the session manager tests. Never touch real homes."""

import json
import os
import sqlite3
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(os.path.dirname(HERE))
CLI = os.path.join(PROJECT, "scripts", "session_manager", "cli.py")
U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"
U3 = "33333333-3333-4333-8333-333333333333"


def run_cli(*arguments, expect=0):
    environment = os.environ.copy()
    for key in ("CODEX_HOME", "DSH_HOME", "DSH_TUI_HOME", "DSH_TUI_SESSION_ROOT"):
        environment.pop(key, None)
    result = subprocess.run([sys.executable, "-B", CLI] + list(arguments),
                            capture_output=True, text=True, env=environment, timeout=180)
    if expect is not None and result.returncode != expect:
        raise AssertionError("CLI %s -> %s\nstdout=%s\nstderr=%s"
                             % (arguments, result.returncode, result.stdout, result.stderr))
    return result.returncode, (json.loads(result.stdout) if result.stdout.strip() else {})


def sqlite(path, statements=(), rows=()):
    connection = sqlite3.connect(path)
    try:
        for statement in statements:
            connection.execute(statement)
        for statement, values in rows:
            connection.execute(statement, values)
        connection.commit()
    finally:
        connection.close()


def make_codex(base):
    home = os.path.join(base, "codex")
    folder = os.path.join(home, "sessions", "2026", "12", "03")
    os.makedirs(folder)
    os.makedirs(os.path.join(home, "shell_snapshots"))
    os.makedirs(os.path.join(home, "tui-thread-reference-capabilities"))
    os.makedirs(os.path.join(home, "thread-writer-locks"))
    os.makedirs(os.path.join(home, "attachments", "shared"))
    with open(os.path.join(home, "attachments", "shared", "payload"), "w") as handle:
        handle.write("shared attachment")
    rollouts = {}
    for uuid, label in ((U1, "one"), (U2, "two")):
        name = "rollout-2026-12-03T00-00-00-%s.jsonl" % uuid
        path = os.path.join(folder, name)
        with open(path, "w") as handle:
            handle.write(json.dumps({"type": "session_meta", "payload": {"id": uuid}}) + "\n")
            handle.write(json.dumps({"type": "response_item", "payload": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "question " + label}]}}) + "\n")
            handle.write(json.dumps({"type": "response_item", "payload": {
                "type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": "answer " + label}]}}) + "\n")
        rollouts[uuid] = path
    sqlite(os.path.join(home, "state_5.sqlite"), [
        "CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, created_at INTEGER, "
        "updated_at INTEGER, source TEXT, model_provider TEXT, cwd TEXT, title TEXT, archived INTEGER, "
        "tokens_used INTEGER, model TEXT, first_user_message TEXT, preview TEXT, name TEXT, "
        "created_at_ms INTEGER, updated_at_ms INTEGER, attached_thread_parent_id TEXT)",
        "CREATE TABLE thread_read_receipts (thread_id TEXT)",
        "CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT)",
        "CREATE TABLE session_model_ids (session_id TEXT)",
    ], [("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (uuid, rollouts[uuid], 1000, 2000, "cli", "openai", "/tmp/project",
          "thread " + ("one" if uuid == U1 else "two"), 0, 42, "gpt-test",
          "first " + ("one" if uuid == U1 else "two"), "preview",
          "title " + ("one" if uuid == U1 else "two"), 1000000, 2000000, None))
        for uuid in (U1, U2)] + [
        ("INSERT INTO thread_read_receipts VALUES (?)", (uuid,)) for uuid in (U1, U2)] + [
        ("INSERT INTO thread_spawn_edges VALUES (?,?)", (U1, U2))])
    sqlite(os.path.join(home, "thread_history_1.sqlite"), [
        "CREATE TABLE thread_turns (thread_id TEXT, turn_id TEXT)",
        "CREATE TABLE thread_items (thread_id TEXT, item_id TEXT)",
        "CREATE TABLE thread_realtime_items (thread_id TEXT, item_id TEXT)",
        "CREATE TABLE thread_history_projection_state (thread_id TEXT)",
    ], [(("INSERT INTO thread_turns VALUES (?,?)"), (uuid, "turn")) for uuid in (U1, U2)]
       + [(("INSERT INTO thread_items VALUES (?,?)"), (uuid, "item")) for uuid in (U1, U2)])
    sqlite(os.path.join(home, "logs_2.sqlite"), [
        "CREATE TABLE logs (id INTEGER PRIMARY KEY, thread_id TEXT, body TEXT)",
    ], [("INSERT INTO logs (thread_id, body) VALUES (?,?)", (uuid, "log")) for uuid in (U1, U2)]
       + [("INSERT INTO logs (thread_id, body) VALUES (NULL, ?)", ("shared",))])
    sqlite(os.path.join(home, "goals_1.sqlite"), [
        "CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY)",
        "CREATE TABLE thread_goal_continuation_deferrals (thread_id TEXT)",
    ], [("INSERT INTO thread_goals VALUES (?)", (uuid,)) for uuid in (U1, U2)])
    sqlite(os.path.join(home, "memories_1.sqlite"), [
        "CREATE TABLE stage1_outputs (thread_id TEXT PRIMARY KEY)",
    ], [("INSERT INTO stage1_outputs VALUES (?)", (uuid,)) for uuid in (U1, U2)])
    sqlite(os.path.join(home, "queue_1.sqlite"), [
        "CREATE TABLE queued_items (id TEXT PRIMARY KEY, thread_id TEXT)",
        "CREATE TABLE queued_thread_revisions (revision INTEGER PRIMARY KEY, thread_id TEXT)",
    ], [("INSERT INTO queued_items VALUES (?,?)", (uuid, uuid)) for uuid in (U1, U2)])
    for uuid in (U1, U2):
        with open(os.path.join(home, "shell_snapshots", uuid + ".123.sh"), "w") as handle:
            handle.write("export TEST=1\n")
        with open(os.path.join(home, "tui-thread-reference-capabilities", uuid + ".json"), "w") as handle:
            handle.write("{\"ok\":true}\n")
    with open(os.path.join(home, "session_index.jsonl"), "w") as handle:
        for uuid in (U1, U2):
            handle.write(json.dumps({"id": uuid, "thread_name": "index " + uuid}) + "\n")
    with open(os.path.join(home, "history.jsonl"), "w") as handle:
        for uuid in (U1, U2):
            handle.write(json.dumps({"session_id": uuid, "text": "typed " + uuid}) + "\n")
    return {"home": home, "rollouts": rollouts, "folder": folder}


def make_agy(base, name="cli-root"):
    root = os.path.join(base, name)
    for folder in ("conversations", "conversations_precompact", "brain", "annotations",
                   "presence", "implicit", "cache"):
        os.makedirs(os.path.join(root, folder), exist_ok=True)
    for uuid in (U1, U2):
        sqlite(os.path.join(root, "conversations", uuid + ".db"), [
            "CREATE TABLE trajectory_meta (trajectory_id TEXT, cascade_id TEXT)",
        ], [("INSERT INTO trajectory_meta VALUES (?,?)", (uuid + "-traj", uuid))])
        sqlite(os.path.join(root, "conversations_precompact", uuid + ".db"), [
            "CREATE TABLE trajectory_meta (trajectory_id TEXT, cascade_id TEXT)",
        ])
        with open(os.path.join(root, "annotations", uuid + ".pbtxt"), "w") as handle:
            handle.write("annotation " + uuid)
        with open(os.path.join(root, "presence", uuid + ".lock"), "w"):
            pass
        for folder in (".system_generated/logs", "scratch"):
            os.makedirs(os.path.join(root, "brain", uuid, folder), exist_ok=True)
        with open(os.path.join(root, "brain", uuid, ".system_generated", "logs",
                               "transcript.jsonl"), "w") as handle:
            handle.write(json.dumps({"text": "preview for " + uuid}) + "\n")
        with open(os.path.join(root, "brain", uuid, "scratch", "note.txt"), "w") as handle:
            handle.write("user artifact " + uuid)
    with open(os.path.join(root, "implicit", "keep.pb"), "w") as handle:
        handle.write("implicit")
    with open(os.path.join(root, "cache", "keep.json"), "w") as handle:
        handle.write("{}")
    summaries = os.path.join(root, "conversation_summaries.db")
    sqlite(summaries, [
        "CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, "
        "preview TEXT, workspace_uris TEXT, last_modified_time TEXT, parent_conversation_id TEXT)",
        "CREATE VIRTUAL TABLE conversations_fts USING fts5(conversation_id UNINDEXED, title)",
        "CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id TEXT)",
    ], [("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
         (U1, "agy one", "preview", "[\"file:///tmp/project\"]", "2026-12-03 00:00:00+00:00", "")),
        ("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
         (U2, "agy two", "", "[]", "2026-12-03 00:00:00+00:00", "")),
        ("INSERT INTO conversations_fts (conversation_id, title) VALUES (?,?)", (U1, "agy one")),
        ("INSERT INTO conversations_fts (conversation_id, title) VALUES (?,?)", (U2, "agy two")),
        ("INSERT INTO conversation_parents VALUES (?,?)", (U2, U1))])
    with open(os.path.join(root, "history.jsonl"), "w") as handle:
        for uuid in (U1, U2):
            handle.write(json.dumps({"conversationId": uuid, "display": "history " + uuid}) + "\n")
    return {"root": root, "summaries": summaries}


def make_dsh(base):
    dsh = os.path.join(base, "dsh")
    tui = os.path.join(base, "dsh-tui")
    root = os.path.join(dsh, "sessions")
    workspace = "--tmp-project--"
    for uuid in (U1, U2):
        directory = os.path.join(root, workspace, uuid)
        os.makedirs(directory)
        with open(os.path.join(directory, "session.v4.jsonl.zstd"), "wb") as handle:
            handle.write(b"fake-zstd " + uuid.encode())
        with open(os.path.join(directory, "session.lock"), "w"):
            pass
        os.makedirs(os.path.join(dsh, "storages", "session_projcache", "sessions"), exist_ok=True)
        with open(os.path.join(dsh, "storages", "session_projcache", "sessions", uuid + ".json"), "w") as handle:
            json.dump({"version": 7, "record": {
                "identity": {"createdAt": 1760000000000 if uuid == U1 else 1760000100000},
                "rows": {
                    "title": {"val": "dsh " + uuid[-4:]},
                    "workingDirectory": {"val": "/tmp/project"},
                    "modelSelection": {"val": {"lastUsed": {"model": "deepseek-flash"}}},
                    "tokenUsage": {"val": {"totals": {"uncachedInputTokens": 3, "outputTokens": 4}}},
                    "sessionListMetadata": {"val": {"lastPromptAt": 1760000200000}},
                    "goal": {"val": {"current": None}},
                }}}, handle)
    with open(os.path.join(dsh, "storages", "workspace.json"), "w") as handle:
        json.dump({"global": {"archivedSessionIds": [U1], "pinnedSessionIds": []},
                   "tables": {"workspaces": {"w1": {"path": "/tmp/project",
                                                     "sessionIds": [U1, U2]}}}}, handle)
    os.makedirs(os.path.join(tui, "session-lists"))
    os.makedirs(os.path.join(tui, "inject"))
    with open(os.path.join(tui, "session-index.json"), "w") as handle:
        json.dump({"version": 4, "entries": {
            uuid: {"derived": {"title": "index " + uuid[-4:]}} for uuid in (U1, U2)}}, handle)
    with open(os.path.join(tui, "session-lists", "list.json"), "w") as handle:
        json.dump({"version": 1, "source": json.dumps(
            ["session-persistence-jsonl", root, "zstd"]),
            "rows": [{"id": uuid, "cwd": "/tmp/project"} for uuid in (U1, U2)]}, handle)
    for name in ("agent-view-sessions.json", "last-used.json"):
        with open(os.path.join(tui, name), "w") as handle:
            json.dump({U1: 1, U2: 2}, handle)
    with open(os.path.join(tui, "resume.txt"), "w") as handle:
        handle.write(U1)
    with open(os.path.join(tui, "session-mounts.json"), "w") as handle:
        json.dump({"version": 1, "owners": []}, handle)
    with open(os.path.join(tui, "inject", "servers.json"), "w") as handle:
        json.dump([], handle)
    os.makedirs(os.path.join(dsh, "attachments", "v1", "objects", "aa"))
    with open(os.path.join(dsh, "attachments", "v1", "objects", "aa", "blob"), "w") as handle:
        handle.write("shared attachment")
    return {"dsh": dsh, "tui": tui, "root": root, "workspace": workspace,
            "dir": lambda uuid: os.path.join(root, workspace, uuid)}


def identity_map(inspect_payload):
    return {entry["path"]: entry["identity"] for entry in inspect_payload["files"]
            if entry.get("identity")}
