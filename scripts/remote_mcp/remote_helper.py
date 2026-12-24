"""Standalone stdlib filesystem helper, sent verbatim to python3 over SSH."""

import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".cache"}


def guarded(path, root):
    path = Path(path)
    if root is not None:
        resolved = path.resolve()
        base = Path(root).resolve()
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise PermissionError(f"Path {str(path)!r} resolves outside {str(base)!r}") from exc
    return path


def describe(info):
    if stat.S_ISREG(info.st_mode):
        kind = "file"
    elif stat.S_ISDIR(info.st_mode):
        kind = "directory"
    else:
        kind = "other"
    return {"type": kind, "size": info.st_size, "mtime": info.st_mtime,
            "mtimeNs": info.st_mtime_ns, "mode": stat.S_IMODE(info.st_mode)}


def stat_path(path):
    try:
        return describe(path.stat())
    except FileNotFoundError:
        return None


def resolved_inside(path, workspace_root):
    if workspace_root is None:
        return True
    try:
        Path(path).resolve().relative_to(Path(workspace_root).resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def entry(path):
    if path.is_symlink():
        return {"name": path.name, "type": "symlink"}
    return {"name": path.name, **describe(path.lstat())}


def list_dir(path):
    return [entry(child) for child in sorted(path.iterdir())]


def regular_file(path):
    # Open with O_NONBLOCK so a path changed to a FIFO cannot stall a transfer.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    file = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        file.close()
        raise ValueError(f"Expected a regular file: {path}")
    return file


def read_file(path, offset=0, limit=None, max_bytes=120000):
    with regular_file(path) as file:
        budget = 64 * 1024 * 1024
        while offset:
            part = file.readline(65536)
            if not part:
                break
            budget -= len(part)
            if budget < 0:
                raise ValueError("Offset exceeds 64 MiB scan budget")
            if part.endswith(b"\n"):
                offset -= 1
        buffer = bytearray()
        lines = 0
        while limit is None or lines < limit:
            remaining = max_bytes - len(buffer)
            part = file.readline(remaining + 1)
            if len(part) > remaining:
                buffer.extend(part[:remaining])
                return {"text": buffer.decode("utf-8", "replace"), "truncated": True}
            if not part:
                break
            buffer.extend(part)
            lines += 1
        return {"text": buffer.decode("utf-8", "replace"), "truncated": False}


def matches_fingerprint(info, expected):
    if info is None or expected is None:
        return info is None and expected is None
    return info["type"] == "file" and all(info[key] == expected[key] for key in ("size", "mtime"))


def fetch_blob(path, max_bytes, expected=None):
    with regular_file(path) as file:
        before = describe(os.fstat(file.fileno()))
        if before["size"] > max_bytes:
            raise ValueError(f"File exceeds {max_bytes} bytes: {path}")
        if expected is not None and not matches_fingerprint(before, expected):
            raise ValueError(f"Remote file changed before transfer: {path}")
        data = file.read(max_bytes + 1)
        after = describe(os.fstat(file.fileno()))
    if len(data) > max_bytes or before != after or not matches_fingerprint(stat_path(path), before):
        raise ValueError(f"Remote file changed during transfer: {path}")
    return data


def atomic_write(path, data, *, check_expected=False, expected=None, root=None,
                 workspace_root=None, make_parents=False):
    path = guarded(Path(path).resolve(), root)
    inside = resolved_inside(path, workspace_root)
    if make_parents:
        path.parent.mkdir(parents=True, exist_ok=True)
    before = stat_path(path)
    if before is not None and before["type"] != "file":
        raise ValueError(f"Expected a regular file: {path}")
    if check_expected and not matches_fingerprint(before, expected):
        raise ValueError(f"Remote file changed before write: {path}")
    fd, temporary = tempfile.mkstemp(prefix=".ferret-write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            if before is not None:
                os.fchmod(file.fileno(), before["mode"])
            written = describe(os.fstat(file.fileno()))
        if check_expected and not matches_fingerprint(stat_path(path), expected):
            raise ValueError(f"Remote file changed during write: {path}")
        os.replace(temporary, guarded(path, root))
        after = stat_path(path)
        info = after if after is not None else written
        return {**info, "cacheConsistent": after == written, "resolvedInsideWorkspace": inside}
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def edit_file(path, old_string, new_string, replace_all=False, root=None, workspace_root=None):
    if not old_string:
        raise ValueError("old_string must be nonempty")
    with regular_file(path) as file:
        before = describe(os.fstat(file.fileno()))
        original = file.read().decode("utf-8")
    count = original.count(old_string)
    if not count:
        raise ValueError("old_string was not found")
    if count > 1 and not replace_all:
        raise ValueError(f"old_string matches {count} times. Set replace_all to edit every match")
    new_text = original.replace(old_string, new_string, -1 if replace_all else 1)
    info = atomic_write(path, new_text.encode(), check_expected=True, expected=before, root=root,
                        workspace_root=workspace_root)
    return {"replacements": count, **info}


def raise_walk_error(error):
    raise error


def walk_files(path, *, skip_dirs=(), skip_ferret=False):
    for directory, dirs, files in os.walk(path, onerror=raise_walk_error):
        parent = Path(directory)
        dirs[:] = sorted(name for name in dirs if name not in skip_dirs
                         and not (skip_ferret and name.startswith(".ferret"))
                         and not (parent / name).is_symlink())
        for name in sorted(files):
            child = parent / name
            if not child.is_symlink() and not (skip_ferret and name.startswith(".ferret")):
                yield child


def require_unaliased(path, root=None):
    target = Path(path)
    if root is not None:
        raw_root = Path(root)
        try:
            rel = target.relative_to(raw_root)
        except ValueError:
            rel = None
        if rel is not None:
            resolved_root = raw_root.resolve()
            expected = resolved_root / rel
            current = resolved_root
            for part in rel.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError("Preview paths cannot traverse remote symlinks")
            if target.resolve() != expected:
                raise ValueError("Preview paths cannot traverse remote symlinks")
            return
    if target.resolve() != target:
        raise ValueError("Preview paths cannot traverse remote symlinks")


def stat_many(paths, base, expand=False, max_files=200, regular_only=False):
    base = Path(base)
    result = {}
    for item in paths:
        path = guarded(base / item, str(base))
        if regular_only:
            require_unaliased(path, base)
        info = stat_path(path)
        if expand and info is None:
            raise ValueError(f"Remote path does not exist: {item}")
        if expand and info["type"] == "directory":
            for child in walk_files(path, skip_ferret=True):
                child_info = stat_path(guarded(child, str(base)))
                if child_info is not None and child_info["type"] == "file":
                    result[child.relative_to(base).as_posix()] = child_info
                if len(result) > max_files:
                    raise ValueError(f"Selection contains more than {max_files} files")
        else:
            if expand and info["type"] != "file":
                raise ValueError(f"Expected a file or directory: {item}")
            result[item] = info
    if len(result) > max_files:
        raise ValueError(f"Selection contains more than {max_files} files")
    return result


def fs_op(path, operation, root=None, destination=None, recursive=False):
    if operation == "mkdir":
        path.mkdir(parents=recursive, exist_ok=True)
    elif operation == "move":
        if destination is None:
            raise ValueError("move requires a destination")
        target = guarded(destination, root)
        path.rename(target)
    elif operation == "remove":
        if path.is_symlink() or not path.is_dir():
            path.unlink()
        elif recursive:
            shutil.rmtree(path)
        else:
            path.rmdir()
    else:
        raise ValueError(f"Unknown filesystem operation: {operation}")
    return {"operation": operation, "path": str(path), "destination": destination}


def rg_search(executable, path, pattern, literal, max_matches, deadline):
    argv = [executable, "--json", "--hidden", "--max-columns", "2000", "--color", "never"]
    for directory in sorted(SKIP_DIRS):
        argv.extend(("-g", f"!{directory}/"))
    if literal:
        argv.append("-F")
    argv.extend(("-e", pattern, "--", path.name if path.is_file() else "."))
    cwd = path.parent if path.is_file() else path
    matches = []
    with subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                pending = b""
                while len(matches) < max_matches:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        return matches, True, True
                    data = os.read(process.stdout.fileno(), 65536)
                    if not data:
                        if process.wait(timeout=max(0.01, remaining)) not in (0, 1):
                            return None
                        return matches, False, False
                    if len(pending) > 2097152:
                        return matches, True, False
                    lines = (pending + data).split(b"\n")
                    pending = lines.pop()
                    for line in lines:
                        item = json.loads(line)
                        if item["type"] != "match":
                            continue
                        match = item["data"]
                        filename = match["path"].get("text")
                        if filename is None:
                            continue
                        if filename.startswith("./"):
                            filename = filename[2:]
                        matches.append({"path": filename, "line": match["line_number"],
                                        "text": match["lines"].get("text", "").rstrip("\r\n")[:2000]})
                        if len(matches) >= max_matches:
                            return matches, True, False
        except subprocess.TimeoutExpired:
            return matches, True, True
        finally:
            if process.poll() is None:
                process.kill()


def grep_search(executable, path, pattern, literal, max_matches, deadline):
    single_file = path.is_file()
    # BSD grep on macOS uses -Z for decompression and --null for filenames.
    null_filenames = "--null" if sys.platform == "darwin" else "-Z"
    argv = [executable, "-I", "-n", "-H", "--color=never", null_filenames, "--line-buffered"]
    if not single_file:
        argv.append("-r")
        argv.extend(f"--exclude-dir={directory}" for directory in sorted(SKIP_DIRS))
    argv.extend(("-F" if literal else "-E", "-e", pattern, "--", path.name if single_file else "."))
    cwd = path.parent if single_file else path
    matches = []
    pending = bytearray()
    with subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        return matches, True, True
                    data = os.read(process.stdout.fileno(), 65536)
                    if not data:
                        if process.wait(timeout=max(0, deadline - time.monotonic())) not in (0, 1) or pending:
                            return None
                        return matches, False, False
                    if len(pending) > 2097152:
                        return matches, True, False
                    pending.extend(data)
                    start = 0
                    while True:
                        name_end = pending.find(b"\0", start)
                        if name_end == -1:
                            break
                        line_end = pending.find(b"\n", name_end + 1)
                        if line_end == -1:
                            break
                        number, separator, content = pending[name_end + 1:line_end].partition(b":")
                        if not separator or not number.isdigit():
                            return None
                        filename = os.fsdecode(bytes(pending[start:name_end]))
                        if filename.startswith("./"):
                            filename = filename[2:]
                        line = content[:8000].decode("utf-8", "replace").rstrip("\r")[:2000]
                        matches.append({"path": filename, "line": int(number), "text": line})
                        if len(matches) >= max_matches:
                            return matches, True, False
                        start = line_end + 1
                    del pending[:start]
        except subprocess.TimeoutExpired:
            return matches, True, True
        finally:
            if process.poll() is None:
                process.kill()


class SearchTimeout(Exception):
    pass


def _search_timeout(_signum, _frame):
    raise SearchTimeout


def _scan_python(path, pattern, literal, max_matches, deadline, matches):
    compiled = re.compile(re.escape(pattern) if literal else pattern)
    single_file = path.is_file()
    base = path.parent if single_file else path
    for child in (path,) if single_file else walk_files(path, skip_dirs=SKIP_DIRS):
        if time.monotonic() >= deadline:
            return matches, True, True
        if not child.is_file():
            continue
        try:
            with regular_file(child) as file:
                if b"\0" in file.peek(4096)[:4096]:
                    continue
                number = 0
                while True:
                    if time.monotonic() >= deadline:
                        return matches, True, True
                    part = file.readline(65536)
                    if not part:
                        break
                    number += 1
                    if len(part) == 65536 and not part.endswith(b"\n"):
                        while part and not part.endswith(b"\n"):
                            if time.monotonic() >= deadline:
                                return matches, True, True
                            part = file.readline(65536)
                        continue
                    line = part.decode("utf-8", "replace").rstrip("\r\n")
                    if compiled.search(line):
                        matches.append({"path": child.relative_to(base).as_posix(),
                                        "line": number, "text": line[:2000]})
                        if len(matches) >= max_matches:
                            return matches, True, False
        except (PermissionError, FileNotFoundError):
            continue
    return matches, False, False


def python_search(path, pattern, literal, max_matches, deadline):
    # The walk checks its deadline between lines. A timer also bounds time
    # inside a single regular expression evaluation.
    remaining = deadline - time.monotonic()
    matches = []
    if remaining <= 0:
        return matches, True, True
    handler = signal.signal(signal.SIGALRM, _search_timeout)
    signal.setitimer(signal.ITIMER_REAL, remaining)
    try:
        return _scan_python(path, pattern, literal, max_matches, deadline, matches)
    except SearchTimeout:
        return matches, True, True
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)


def search(path, pattern, literal=False, max_matches=100, timeout=10):
    if not path.exists():
        raise FileNotFoundError(path)
    deadline = time.monotonic() + timeout
    executable = shutil.which("rg")
    result = rg_search(executable, path, pattern, literal, max_matches, deadline) if executable else None
    engine = "rg"
    if result is None:
        engine = "grep"
        executable = shutil.which("grep")
        result = grep_search(executable, path, pattern, literal, max_matches, deadline) if executable else None
    if result is None:
        engine = "python"
        result = python_search(path, pattern, literal, max_matches, deadline)
    matches, truncated, timed_out = result
    return {"matches": matches, "truncated": truncated, "timedOut": timed_out, "engine": engine}


def handle(action, args, stdin):
    if action == "documents":
        docs = {}
        for name in args["names"]:
            path = guarded(Path(args["base"]) / name, args["base"])
            info = stat_path(path)
            docs[name] = ""
            if info and info["type"] == "file":
                result = read_file(path, max_bytes=args["max_bytes"])
                if result["truncated"]:
                    raise ValueError(f"Document too large: {name}")
                docs[name] = result["text"]
        return docs
    if action == "stat_many":
        return stat_many(**args)
    root = args.pop("root", None)
    path = guarded(args.pop("path"), root)
    if action == "fetch_blob" and args.pop("regular_only", False):
        require_unaliased(path, root)
    if action == "stat":
        return stat_path(path)
    if action == "write_file":
        return atomic_write(path, stdin.read(), root=root, **args)
    if action in ("edit_file", "fs_op"):
        args["root"] = root
    handlers = {
        "list_dir": list_dir, "read_file": read_file, "edit_file": edit_file, "search": search,
        "fs_op": fs_op, "fetch_blob": fetch_blob,
    }
    return handlers[action](path, **args)


def main():
    try:
        request = json.loads(sys.stdin.buffer.readline())
        payload = handle(request["action"], request["args"], sys.stdin.buffer)
        if isinstance(payload, bytes):
            sys.stdout.buffer.write(payload)
        else:
            print(json.dumps(payload, ensure_ascii=True))
    except (OSError, ValueError, KeyError, re.error) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
