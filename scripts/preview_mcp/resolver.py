"""Resolve local, mirrored and remote preview files."""

import json
import os
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from remote_mcp import binding, cache_ops

from .safety import check_sensitive, checked_file, max_file_bytes, user_path


def local_roots(roots):
    candidates = []
    for root in roots or ():
        uri = root.get("uri") if isinstance(root, dict) else os.fspath(root)
        if not isinstance(uri, str):
            continue
        if uri.startswith("file:"):
            address = urlsplit(uri)
            if address.netloc not in ("", "localhost"):
                continue
            uri = unquote(address.path)
        if Path(uri).is_absolute():
            candidates.append(Path(uri))
    return list(dict.fromkeys(candidates))


def _workspace(identifier):
    if identifier.startswith("~"):
        identifier = str(user_path(identifier))
    mirror_root = None
    if not Path(identifier).is_absolute():
        config = Path.home() / "Library/Application Support/Ferret/config.json"
        try:
            settings = json.loads(config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            settings = {}
        if isinstance(settings, dict) and isinstance(settings.get("mirrorRoot"), str):
            mirror_root = settings["mirrorRoot"]
    return binding.resolve_binding(identifier, mirror_root=mirror_root)


def _inferred_workspace(roots, cwd):
    mirrors = {}
    for location in local_roots(roots):
        workspace = binding.find_mirror(location)
        if workspace:
            mirrors[workspace.mirror_dir] = workspace
    if len(mirrors) > 1:
        raise ValueError("Multiple Ferret mirrors match the MCP roots. Pass workspace explicitly")
    return next(iter(mirrors.values())) if mirrors else binding.find_mirror(cwd or os.getcwd())


def _cached_path(workspace, relative):
    rel = PurePosixPath(relative)
    if rel.is_absolute():
        try:
            rel = rel.relative_to(PurePosixPath(workspace.remote_path))
        except ValueError:
            raise ValueError("Remote file must be inside the selected workspace") from None
    if not rel.parts or any(ord(char) < 32 for char in str(rel)):
        raise ValueError("Expected a file path inside the selected workspace")
    check_sensitive(PurePosixPath(workspace.remote_path) / rel)
    return rel.as_posix(), binding.safe_cache_path(workspace.mirror_dir, rel)


def refresh_file(workspace, relative, *, force=True):
    relative, candidate = _cached_path(workspace, relative)
    result = cache_ops.cache_pull(workspace, [relative], max_file_bytes=max_file_bytes(candidate),
                                  force=force, regular_only=True)
    if relative not in result["localPaths"]:
        if result["conflicts"]:
            raise ValueError(f"Cache conflict for {relative}. Use refresh to replace the cached copy")
        raise ValueError(f"Remote file could not be cached within the preview limit: {relative}")
    return checked_file(candidate)


def refresh_command(path, remote_path):
    local = refresh_file(binding.load_binding(path), remote_path)
    return {"ok": True, "localPath": str(local)}


def _absolute_cache(path):
    for candidate in (path, path.resolve(strict=False)):
        workspace = binding.find_mirror(candidate.parent)
        if workspace:
            try:
                return workspace, candidate.relative_to(workspace.cache_dir).as_posix()
            except ValueError:
                continue
    return None, None


def resolve_item(item, roots=None, cwd=None):
    path = user_path(item["path"])
    source = item.get("source", "auto")
    identifier = item.get("workspace")
    refresh = item.get("refresh", False)
    workspace, relative = None, None

    if source == "local":
        if not path.is_absolute():
            path = _local_candidate(path, roots, cwd)
    elif path.is_absolute() and source in ("auto", "cache") and (
            identifier is None or path.exists()):
        workspace, relative = _absolute_cache(path)
        if source == "cache" and workspace is None:
            raise ValueError("File is outside a Ferret mirror cache")
    else:
        workspace = _workspace(identifier) if identifier is not None else _inferred_workspace(roots, cwd)
        if workspace:
            relative, path = _cached_path(workspace, path.as_posix())
        elif source in ("cache", "remote"):
            raise ValueError("Remote preview requires a Ferret mirror. Pass workspace explicitly")
        elif not path.is_absolute():
            path = _local_candidate(path, roots, cwd)

    if workspace:
        # Check both a cache alias and the canonical file before using the cached copy.
        check_sensitive(path)
        relative, cache = _cached_path(workspace, relative)
        if source == "remote" or refresh or not cache.exists():
            local = refresh_file(workspace, relative, force=refresh)
            source = "remote"
        else:
            local = checked_file(cache)
            source = "cache"
    else:
        local = checked_file(path)
        source = "local"

    result = {"localPath": str(local), "path": item["path"], "source": source,
              "title": item.get("title") or local.name}
    for key in ("caption", "page"):
        if key in item:
            result[key] = item[key]
    if workspace:
        result.update(workspace=str(workspace.mirror_dir), remotePath=relative)
    return result


def _local_candidate(path, roots, cwd):
    candidates = [root / path for root in [*local_roots(roots), Path(cwd or os.getcwd())]]
    return next((candidate for candidate in candidates if os.path.lexists(candidate)), candidates[0])
