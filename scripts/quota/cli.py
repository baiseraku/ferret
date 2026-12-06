"""Quota CLI: cache decisions, adapter scheduling, streaming snapshots."""

import argparse
import concurrent.futures
import io
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quota import cache, procguard

_LAST_OVERDUE = False


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _UsageError(message)


def _write(stream: Any, data: bytes) -> None:
    if hasattr(stream, "buffer"):
        stream.buffer.write(data)
    elif isinstance(stream, (io.BufferedIOBase, io.RawIOBase, io.BytesIO)):
        stream.write(data)
    else:
        stream.write(data.decode("utf-8"))
    stream.flush()


def _snapshot(cards: Dict[str, dict], moment: Any) -> dict:
    return {
        "schemaVersion": cache.SCHEMA_VERSION,
        "generatedAt": cache.rfc3339(moment),
        "cards": list(cards.values()),
    }


def _mark_cache_flags(snapshot: dict, from_cache: Dict[str, bool]) -> dict:
    result = dict(snapshot)
    result["cards"] = []
    for card in snapshot["cards"]:
        item = dict(card)
        item["fromCache"] = bool(from_cache.get(card["id"], False))
        result["cards"].append(item)
    return result


def run_read(force: bool = False, stream: bool = False, cache_path: Any = None,
             now: Any = None, collectors: Optional[Dict[str, Callable[[], cache.Outcome]]] = None,
             stdout: Any = None, stderr: Any = None, home: Any = None,
             env: Optional[Dict[str, str]] = None) -> int:
    global _LAST_OVERDUE
    _LAST_OVERDUE = False
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    home_path = Path(home) if home is not None else Path.home()
    environment = dict(os.environ if env is None else env)
    path = Path(cache_path).expanduser() if cache_path is not None else cache.default_cache_path(home_path)
    clock = (lambda: now) if now is not None else cache.utcnow

    try:
        raw_bytes = path.read_bytes()
    except OSError:
        raw_bytes = None
    adapters = cache.quota_adapters(home_path, environment)
    loaded = cache.load_snapshot_bytes(raw_bytes, adapters) if raw_bytes is not None else None
    cached: Dict[str, dict] = {}
    if loaded is not None:
        cached = {card["id"]: card for card in loaded["cards"]}
    meta = cache.load_meta(path) or {}
    cache_digest = cache.digest_bytes(raw_bytes) if raw_bytes is not None else None
    moment = clock()
    profiles = {}
    refresh = []
    for card_id, adapter in adapters.items():
        card = cached.get(card_id)
        profiles[card_id] = adapter.profile_state(home_path, environment, now=moment)
        profile_valid = adapter.cache_profile_valid(
            card, meta.get(card_id), cache_digest, home_path, environment, now=moment)
        if not profile_valid:
            cached.pop(card_id, None)
        if (force or not profile_valid or not cache.is_cache_valid(card, moment, ttl=adapter.quota_cache_ttl)
                or adapter.credential_changed(card, home_path, environment)):
            refresh.append(card_id)

    if not refresh:
        snapshot = loaded if loaded is not None else _snapshot({}, moment)
        _write(stdout, cache.serialize(_mark_cache_flags(snapshot, dict.fromkeys(adapters, True))))
        return 0

    cards = {card_id: cached.get(card_id) or cache.empty_card(adapter)
             for card_id, adapter in adapters.items()}
    completed = set()

    def frame_flags() -> Dict[str, bool]:
        flags = {}
        for card_id in adapters:
            if card_id not in refresh:
                flags[card_id] = True
            elif card_id in completed:
                flags[card_id] = False
            else:
                old = cached.get(card_id)
                flags[card_id] = bool(old is not None and (
                    old.get("payload") is not None or old.get("checkedAt") is not None))
        return flags

    def collect(service):
        adapter = adapters[service]
        task = (collectors or {}).get(service)
        if task is not None:
            return adapter.normalize_quota(task())
        return adapter.collect_quota(home_path, environment, now=now)

    def merge(service, outcome):
        if not isinstance(outcome, cache.Outcome):
            outcome = cache.Outcome(status="error", error_code="runner_failed")
        cards[service] = cache.merge_outcome(adapters[service], cached.get(service), outcome, clock())
        completed.add(service)

    overdue = False
    worker_count = min(8, len(refresh))
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=worker_count)
    remaining = iter(refresh)
    pending = {}

    def submit_next():
        service = next(remaining, None)
        if service is not None:
            deadline = time.monotonic() + adapters[service].quota_timeout
            pending[executor.submit(collect, service)] = (service, deadline)

    try:
        for _ in range(worker_count):
            submit_next()
        while pending:
            next_deadline = min(deadline for _, deadline in pending.values())
            wait_for = max(0.0, next_deadline - time.monotonic())
            done, _ = concurrent.futures.wait(
                pending, timeout=wait_for, return_when=concurrent.futures.FIRST_COMPLETED)
            if not done:
                now_monotonic = time.monotonic()
                expired = [future for future, (_, deadline) in pending.items() if now_monotonic >= deadline]
                for future in expired:
                    overdue = True
                    service, _ = pending.pop(future)
                    procguard.terminate_tag(service)
                    merge(service, cache.Outcome(status="error", error_code="timeout"))
                    future.cancel()
                    submit_next()
                if not expired:
                    continue
            else:
                for future in done:
                    service, _ = pending.pop(future)
                    try:
                        outcome = future.result(timeout=0)
                    except Exception:
                        outcome = cache.Outcome(status="error", error_code="runner_failed")
                    merge(service, outcome)
                    submit_next()
            if stream and pending:
                partial = cache.validate_snapshot(_snapshot(cards, clock()), adapters)
                if partial is not None:
                    _write(stdout, cache.serialize(_mark_cache_flags(partial, frame_flags())))
    finally:
        executor.shutdown(wait=not overdue)

    final = cache.validate_snapshot(_snapshot(cards, clock()), adapters)
    if final is None:
        _write(stderr, b"runner_failed\n")
        _LAST_OVERDUE = overdue
        return 1
    data = cache.serialize(final)
    try:
        cache.write_bytes(path, data)
        digest = cache.digest_bytes(data)
        meta_out = {key: {**state, "snapshotDigest": digest}
                    for key, state in profiles.items() if state is not None}
        cache.write_meta(path, meta_out)
    except OSError:
        _write(stderr, b"local_read\n")
    _write(stdout, cache.serialize(_mark_cache_flags(final, frame_flags())))
    _LAST_OVERDUE = overdue
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="cli.py")
    subparsers = parser.add_subparsers(dest="command", required=True)
    read = subparsers.add_parser("read")
    read.add_argument("--force", action="store_true")
    read.add_argument("--stream", action="store_true")
    read.add_argument("--cache-path", default=None)
    return parser


def main(argv: Optional[list] = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except _UsageError:
        _write(sys.stderr, b"usage_error\n")
        return 2
    except SystemExit as error:
        return int(error.code or 0)
    previous = procguard.install_signal_handlers()
    try:
        code = run_read(force=args.force, stream=args.stream, cache_path=args.cache_path)
        if _LAST_OVERDUE:
            procguard.terminate_all()
            os._exit(code)
        return code
    except Exception:
        _write(sys.stderr, b"runner_failed\n")
        return 1
    finally:
        procguard.restore_signal_handlers(previous)


if __name__ == "__main__":
    sys.exit(main())
