"""Persistent ownership lives in the existing per-project helper records."""
import hashlib
import uuid


def new_team():
    return "team-" + uuid.uuid4().hex[:16]


def owner(params, fallback):
    # Only use conversation-level identifiers. A request/progress token changes per call.
    meta = params.get("_meta")
    if isinstance(meta, dict):
        for field in ("conversationId", "conversation_id", "threadId", "thread_id", "codex/thread-id"):
            value = meta.get(field)
            if isinstance(value, str) and value.strip():
                return "agy-" + hashlib.sha256(value.encode()).hexdigest()[:20]
    return fallback


def roster(project, team, scope):
    rows = project.list()
    groups = {}
    for row in rows:
        key = row.setdefault("team", "legacy")
        group = groups.setdefault(key, dict(team=key, count=0, updated=row["updated"], names=[]))
        group["count"] += 1
        if len(group["names"]) < 3:
            group["names"].append(row.get("name", "Codex"))
    result = dict(project=str(project.root), team=team)
    if scope == "teams":
        return dict(result, teams=list(groups.values()))
    if scope == "mine":
        rows = [row for row in rows if row["team"] == team]
        if not rows and groups:
            result["hint"] = "本组暂无成员。恢复原协作时用 scope=teams 查组，再按 team 查询。"
    return dict(result, chats=rows)
