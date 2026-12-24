"""SessionStart command. Ordinary Codex sessions have no Ferret instance."""
import json
import os
from pathlib import Path
import sys


def main():
    instance = os.getenv("FERRET_CODEX_INSTANCE_ID")
    if not instance:
        return 0
    try:
        if not __package__:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from codex_switch import sessions
        else:
            from . import sessions
        event = json.loads(sys.stdin.buffer.read(1024 * 1024).decode("utf-8"))
        cwd = event.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not os.path.isabs(cwd)):
            return 1
        sid = sessions.session_uuid(event.get("session_id") or event.get("thread_id"))
        sessions.register_session(instance, sid, cwd=cwd,
                                  generation=os.getenv("FERRET_CODEX_GENERATION"))
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
