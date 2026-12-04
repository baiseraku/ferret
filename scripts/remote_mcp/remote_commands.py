"""Standalone helper for bounded foreground commands and detached jobs."""

import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time
import uuid


JOB_HOME = Path.home() / ".cache/ferret-jobs"
JOB_WRAPPER = """
bash -lc "$1"
status=$?
printf '%s\\n' "$status" > "$2.tmp"
mv -f -- "$2.tmp" "$2"
exit "$status"
"""


def foreground(path, command, timeout, max_output):
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    deadline = time.monotonic() + timeout
    remaining_bytes = max_output
    timed_out = truncated = False
    with subprocess.Popen(["bash", "-lc", command], cwd=path, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, "stdout")
                selector.register(process.stderr, selectors.EVENT_READ, "stderr")
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    ready = selector.select(remaining) if remaining > 0 else []
                    if not ready:
                        timed_out = True
                        break
                    for key, _ in ready:
                        data = os.read(key.fileobj.fileno(), 65536)
                        if not data:
                            selector.unregister(key.fileobj)
                            continue
                        retained = data[:remaining_bytes]
                        buffers[key.data].extend(retained)
                        remaining_bytes -= len(retained)
                        truncated |= len(retained) < len(data)
            if not timed_out:
                try:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            if timed_out or process.poll() is None:
                signal_group(process.pid, signal.SIGKILL)
    return {**{key: data.decode("utf-8", "replace") for key, data in buffers.items()},
            "exitCode": process.returncode, "timedOut": timed_out, "truncated": truncated}


def signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        return False
    return True


def process_identity(pid):
    if sys.platform.startswith("linux"):
        try:
            # Fields after the parenthesized command start at field 3.
            fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
            if fields[0] not in (b"Z", b"X") and int(fields[2]) == pid:
                return fields[19].decode("ascii")
            return None
        except (OSError, ValueError, IndexError):
            pass
    try:
        result = subprocess.run(["ps", "-o", "pgid=", "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
                                capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    parts = result.stdout.split(maxsplit=2)
    if len(parts) != 3 or parts[0] != str(pid) or parts[1].startswith("Z"):
        return None
    return parts[2].strip()


def launch(path, command):
    job_id = uuid.uuid4().hex
    JOB_HOME.mkdir(parents=True, mode=0o700, exist_ok=True)
    directory = JOB_HOME / job_id
    directory.mkdir(mode=0o700)
    log_path = directory / "output.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            ["nohup", "bash", "-lc", JOB_WRAPPER, "ferret-job", command, str(directory / "exit")],
            cwd=path, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    info = {"job_id": job_id, "pid": process.pid, "log_path": str(log_path)}
    (directory / "job.json").write_text(json.dumps({**info, "started": process_identity(process.pid)}))
    return info


def read_exit(directory):
    try:
        return int((directory / "exit").read_text())
    except FileNotFoundError:
        return None


def tail(path, lines, max_bytes=120000):
    if not lines:
        return ""
    with path.open("rb") as file:
        size = file.seek(0, os.SEEK_END)
        file.seek(max(0, size - max_bytes))
        chunks = file.read(max_bytes).splitlines(keepends=True)
    return b"".join(chunks[-lines:]).decode("utf-8", "replace")


def job(action, job_id, tail_lines):
    if re.fullmatch(r"[0-9a-f]{32}", job_id) is None:
        raise ValueError("Invalid job ID")
    directory = JOB_HOME / job_id
    if not directory.is_dir():
        raise ValueError(f"Unknown remote job: {job_id}")
    info = json.loads((directory / "job.json").read_text())
    pid = info["pid"]
    exit_code = read_exit(directory)
    running = exit_code is None and info["started"] is not None and process_identity(pid) == info["started"]
    if action == "kill" and running:
        signalled = signal_group(pid, signal.SIGTERM)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and signal_group(pid, 0):
            time.sleep(0.05)
        if signal_group(pid, 0):
            identity = process_identity(pid)
            # The group can outlive its leader. A new leader with a different
            # identity indicates that the original process group has disappeared.
            if identity is None or identity == info["started"]:
                signalled = signal_group(pid, signal.SIGKILL) or signalled
                exit_code = 137
        natural_exit = read_exit(directory)
        if natural_exit is not None:
            exit_code = natural_exit
        if exit_code is None and signalled:
            exit_code = 143
        if exit_code is not None:
            (directory / "exit").write_text(f"{exit_code}\n")
        running = False
    elif action not in ("kill", "status"):
        raise ValueError(f"Unknown job action: {action}")
    elif not running and exit_code is None:
        exit_code = read_exit(directory)
    return {"job_id": job_id, "pid": pid, "log_path": info["log_path"],
            "status": "running" if running else "exited", "exitCode": exit_code,
            "output": tail(Path(info["log_path"]), tail_lines)}


def main():
    try:
        request = json.loads(sys.stdin.buffer.readline())
        actions = {"foreground": foreground, "launch": launch, "job": job}
        result = actions[request["action"]](**request["args"])
        print(json.dumps(result, ensure_ascii=True))
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
