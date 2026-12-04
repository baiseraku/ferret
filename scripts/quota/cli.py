"""Quota CLI: cache decisions, four-way scheduling, streaming snapshots."""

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
    from quota import agy, cache, codex, deepseek, minimax, procguard
else:
    from . import agy, cache, codex, deepseek, minimax, procguard

SERVICE_TIMEOUT = {"deepseek": 13.0, "codex": 18.0, "agy": 28.0, "minimax": 13.0}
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
        "cards": [cards[card_id] for card_id in cache.CARD_IDS],
    }


def _mark_cache_flags(snapshot: dict, from_cache: Dict[str, bool]) -> dict:
    result = dict(snapshot)
    result["cards"] = []
    for card in snapshot["cards"]:
        item = dict(card)
        item["fromCache"] = bool(from_cache.get(card["id"], False))
        result["cards"].append(item)
    return result


def _credential_file_changed(card_id: str, card: dict, home: Path, env: Dict[str, str]) -> bool:
    if card is None:
        return False
    if card_id == "deepseek":
        current = deepseek.select_credential(home, env)
        if current.error_code is None and current.source != card.get("credentialSource"):
            return True
    sampled = cache.parse_time(card.get("sampledAt"))
    if sampled is None:
        return False
    if card_id == "deepseek":
        source = card.get("credentialSource")
        paths = {
            "dsh": home / ".dsh" / ".credentials.yaml",
            "localConfig": home / ".config" / "deepseek-balance" / "config.json",
            "magpie": home / ".config" / "magpie" / "providers.json",
        }
        path = paths.get(source)
        if path is None:
            return False
    elif card_id == "codex":
        path = codex.codex_home(home, env) / "auth.json"
    else:
        return False
    try:
        changed = path.stat().st_mtime
    except OSError:
        return True
    return changed > sampled.timestamp()


def _production_collectors(home: Path, env: Dict[str, str]) -> Dict[str, Callable[[], cache.Outcome]]:
    return {
        "deepseek": lambda: deepseek.collect(home=home, env=env),
        "codex": lambda: codex.collect(home=home, env=env),
        "agy": lambda: agy.collect(home=home, env=env),
        "minimax": lambda: minimax.collect(home=home, env=env),
    }


def _merge(cards: Dict[str, dict], cached: Dict[str, dict], service: str,
           outcome: cache.Outcome, moment: Any) -> None:
    cards[service] = cache.merge_outcome(service, cached.get(service), outcome, moment)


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
    loaded = cache.load_snapshot_bytes(raw_bytes) if raw_bytes is not None else None
    cached: Dict[str, dict] = {}
    if loaded is not None:
        cached = {card["id"]: card for card in loaded["cards"]}
    meta = cache.load_meta(path) or {}
    codex_meta = meta.get("codex") if isinstance(meta, dict) else None
    cache_digest = cache.digest_bytes(raw_bytes) if raw_bytes is not None else None
    profile = codex.profile_fingerprint(home_path, environment)
    profile_changed = bool(cached.get("codex", {}).get("data") and (
        not isinstance(codex_meta, dict)
        or codex_meta.get("fingerprint") != profile
        or cache_digest is None
        or codex_meta.get("snapshotDigest") != cache_digest))
    minimax_credential, minimax_error = minimax.select_credential(
        home_path, environment, now=clock())
    minimax_meta = minimax.meta_profile(meta)
    minimax_meta_ok = bool(minimax_credential is not None and minimax_meta is not None
                           and minimax_meta[0] == minimax_credential.profile
                           and minimax_meta[1] == cache_digest)
    minimax_changed = bool(cached.get("minimax", {}).get("data") and (
        minimax_error is not None or not minimax_meta_ok))
    if profile_changed or minimax_changed:
        cached = dict(cached)
    if profile_changed:
        cached.pop("codex", None)
    if minimax_changed:
        cached.pop("minimax", None)
    refresh = [card_id for card_id in cache.CARD_IDS
               if force or not cache.is_cache_valid(cached.get(card_id), clock())
               or _credential_file_changed(card_id, cached.get(card_id), home_path, environment)
               or (card_id == "codex" and profile_changed)]
    if minimax_credential is not None and not minimax_meta_ok and "minimax" not in refresh:
        refresh.append("minimax")
    if not refresh:
        assert loaded is not None
        flags = {card_id: True for card_id in cache.CARD_IDS}
        _write(stdout, cache.serialize(_mark_cache_flags(loaded, flags)))
        return 0

    cards = {card_id: cached.get(card_id) or cache.empty_card(card_id)
             for card_id in cache.CARD_IDS}
    completed = set()

    def frame_flags() -> Dict[str, bool]:
        flags = {}
        for card_id in cache.CARD_IDS:
            if card_id not in refresh:
                flags[card_id] = True
            elif card_id in completed:
                flags[card_id] = False
            else:
                old = cached.get(card_id)
                flags[card_id] = bool(old is not None and (
                    old.get("data") is not None or old.get("checkedAt") is not None))
        return flags
    tasks = _production_collectors(home_path, environment)
    if collectors:
        tasks.update(collectors)
    if "minimax" not in (collectors or {}):
        tasks["minimax"] = lambda: minimax.collect(
            home=home_path, env=environment, now=clock(),
            selection=(minimax_credential, minimax_error))

    overdue = False
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)
    try:
        futures = {}
        for service in refresh:
            futures[executor.submit(tasks[service])] = service
        pending = set(futures)
        deadlines = {future: time.monotonic() + SERVICE_TIMEOUT.get(futures[future], 10.0)
                     for future in futures}
        while pending:
            next_deadline = min(deadlines[future] for future in pending)
            wait_for = max(0.0, next_deadline - time.monotonic())
            done, _ = concurrent.futures.wait(
                pending, timeout=wait_for, return_when=concurrent.futures.FIRST_COMPLETED)
            if not done:
                expired = [future for future in pending
                           if time.monotonic() >= deadlines[future]]
                if not expired:
                    continue
                for future in expired:
                    overdue = True
                    pending.discard(future)
                    service = futures[future]
                    procguard.terminate_tag(service)
                    _merge(cards, cached, service,
                           cache.Outcome(status="error", error_code="timeout"), clock())
                    completed.add(service)
                    future.cancel()
            else:
                for future in done:
                    pending.discard(future)
                    service = futures[future]
                    try:
                        outcome = future.result(timeout=0)
                    except Exception:
                        outcome = cache.Outcome(status="error", error_code="runner_failed")
                    if not isinstance(outcome, cache.Outcome):
                        outcome = cache.Outcome(status="error", error_code="runner_failed")
                    _merge(cards, cached, service, outcome, clock())
                    completed.add(service)
            if stream and pending:
                partial = cache.validate_snapshot(_snapshot(cards, clock()))
                if partial is not None:
                    _write(stdout, cache.serialize(_mark_cache_flags(partial, frame_flags())))
    finally:
        executor.shutdown(wait=not overdue)

    final = cache.validate_snapshot(_snapshot(cards, clock()))
    if final is None:
        _write(stderr, b"runner_failed\n")
        _LAST_OVERDUE = overdue
        return 1
    data = cache.serialize(final)
    try:
        cache.write_bytes(path, data)
        meta_out = {"codex": {
            "fingerprint": profile,
            "snapshotDigest": cache.digest_bytes(data)}}
        if minimax_credential is not None:
            meta_out["minimax"] = {
                "profile": minimax_credential.profile,
                "fingerprint": minimax_credential.profile,
                "snapshotDigest": cache.digest_bytes(data)}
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
