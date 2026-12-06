"""Validate preview paths and apply limits before loading file contents."""

import os
from pathlib import Path
import stat

IMAGE = frozenset("png jpg jpeg webp gif tif tiff bmp heic icns".split())
HTML = frozenset("html htm svg".split())
MARKDOWN = frozenset("md markdown".split())
TEXT = frozenset(
    "txt text log json jsonl yaml yml csv tsv toml xml ini cfg conf "
    "py rb pl php js jsx ts tsx css scss swift go rs java kt c h cpp hpp cs "
    "sh bash zsh fish r sql lua m mm diff patch tex rst".split()
)
SECRET_FOLDERS = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
SECRET_PATHS = (
    (".codex", "auth.json"), (".dsh", ".credentials.yaml"), (".minimax", "auth"),
    (".config", "gh", "hosts.yml"), ("library", "keychains"),
)
SECRET_NAMES = frozenset({".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", ".env"})


def max_file_bytes(path):
    extension = path.suffix.lower().lstrip(".")
    return (25 if extension in IMAGE | HTML | MARKDOWN | TEXT else 100) * 1024 * 1024


def check_sensitive(path):
    parts = tuple(part.lower() for part in path.parts)
    if (SECRET_FOLDERS.intersection(parts)
            or any(part in SECRET_NAMES or part.startswith(".env.")
                   or part.endswith((".pem", ".key", ".p12")) for part in parts)
            or any(parts[start:start + len(prefix)] == prefix
                   for prefix in SECRET_PATHS for start in range(len(parts)))):
        raise ValueError("Preview refused a sensitive file path")


def checked_file(path):
    check_sensitive(path)
    actual = path.resolve(strict=True)
    check_sensitive(actual)
    info = os.stat(actual, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file: {path}")
    if info.st_size > min(max_file_bytes(path), max_file_bytes(actual)):
        raise ValueError(f"File exceeds the preview size limit: {path}")
    return actual


def user_path(path):
    if not path or any(ord(char) < 32 for char in path):
        raise ValueError("Expected a nonempty file path without control characters")
    return Path(path).expanduser()
