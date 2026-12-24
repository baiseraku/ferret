"""Observe Codex archives without changing the Codex database or rollouts."""
from contextlib import closing
import sqlite3
import threading
import uuid


class Detached(ValueError):
    def __init__(self):
        super().__init__("该 helper 已归档并与主 agent 解除关联，请勿重新派发或唤醒。")


def archived(home, ids):
    """Require positive evidence. Missing rows and busy databases are not archives."""
    if not ids:
        return set()
    databases = sorted(home.glob("state_*.sqlite"), key=lambda p: int(p.stem[6:])
                       if p.stem[6:].isdigit() else -1)
    if databases:
        try:
            with closing(sqlite3.connect(databases[-1].as_uri() + "?mode=ro", uri=True,
                                         timeout=0.1)) as db:
                result = set()
                items = list(ids)
                for i in range(0, len(items), 500):
                    batch = items[i:i+500]
                    params = ",".join("?" for _ in batch)
                    rows = db.execute(f"SELECT id FROM threads WHERE archived=1 AND id IN ({params})", batch)
                    result.update(row[0] for row in rows)
                return result
        except sqlite3.Error:
            pass
    return {p.stem[-36:] for p in (home / "archived_sessions").glob("rollout-*.jsonl")
            if p.stem[-36:] in ids}


def detach(project, tid):
    # Keep the last Ferret record outside the active index. This is also a durable
    # tombstone if a different worker is finishing a turn during archival.
    path = project.file(tid)
    target = project.path / "detached" / path.name
    target.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        path.replace(target)
    except FileNotFoundError:
        if not target.exists():
            raise


def check(project, tid):
    target = project.path / "detached" / project.file(tid).name
    if target.exists():
        raise Detached()
    if archived(project.home, {tid}):
        detach(project, tid)
        raise Detached()


class ArchiveWatch:
    """Each MCP owns only its own job cancellations and idle writers."""
    def __init__(self, jobs):
        self.jobs = jobs
        self.projects = {}
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.worker = None

    def track(self, project):
        with self.lock:
            self.projects[project.path] = project
            if self.worker is None and not self.done.is_set():
                self.worker = threading.Thread(target=self.run, daemon=True)
                self.worker.start()

    def scan(self, project):
        files = {p.stem for p in project.path.glob("*.json")}
        with self.jobs.lock:
            active = set(self.jobs.active)
        with self.jobs.warm.lock:
            idle = {tid for path, tid in self.jobs.warm.idle if path == project.path}
        removed = {tid for tid in active | idle | files
                   if (project.path / "detached" / (tid + ".json")).exists()}
        for tid in archived(project.home, files) | removed:
            if str(uuid.UUID(tid)) != tid:
                continue
            if tid in files:
                detach(project, tid)
            with self.jobs.lock:
                job = self.jobs.active.get(tid)
                if job:
                    job[0].set()
            self.jobs.warm.release((project.path, tid))

    def run(self):
        while not self.done.wait(3):
            with self.lock:
                projects = list(self.projects.values())
            for project in projects:
                try:
                    self.scan(project)
                except (OSError, ValueError):
                    continue
