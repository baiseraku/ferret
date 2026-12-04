"""Fixed-host HTTPS GET with strict status, size and redirect handling."""

import json
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Tuple

from . import procguard

TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 512 * 1024
ERROR_CODES = {
    "missing_credentials", "unsupported_auth", "non_official_config",
    "missing_cli", "auth_failed", "timeout", "network", "rate_limited",
    "upstream", "invalid_response", "local_read", "runner_failed",
}

Transport = Callable[[str, Mapping[str, str], float, int], Tuple[int, bytes]]


class HttpError(Exception):
    """Carries only a protocol error code and optional status code."""

    def __init__(self, code: str, status: Optional[int] = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _status_error(status: int) -> HttpError:
    if status == 401:
        return HttpError("auth_failed", status)
    if status == 429:
        return HttpError("rate_limited", status)
    return HttpError("upstream", status)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def default_transport(url: str, headers: Mapping[str, str], timeout: float,
                      max_bytes: int) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.getcode()
            body = response.read(max_bytes + 1)
    except urllib.error.HTTPError as error:
        try:
            error.close()
        except Exception:
            pass
        raise _status_error(int(error.code)) from None
    except (TimeoutError, socket.timeout):
        raise HttpError("timeout") from None
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise HttpError("timeout") from None
        raise HttpError("network") from None
    except OSError:
        raise HttpError("network") from None
    if len(body) > max_bytes:
        raise HttpError("invalid_response")
    return status, body


def _decode(status: int, body: bytes, max_bytes: int) -> Any:
    if len(body) > max_bytes:
        raise HttpError("invalid_response")
    if status != 200:
        raise _status_error(int(status))
    try:
        text = body.decode("utf-8")
    except (UnicodeDecodeError, AttributeError):
        raise HttpError("invalid_response") from None
    try:
        return json.loads(text)
    except ValueError:
        raise HttpError("invalid_response") from None


def _worker_command() -> list:
    return [sys.executable, "-B", "-m", "quota.http_worker"]


def _worker_env() -> dict:
    env = procguard.sanitized_env()
    package = str(Path(__file__).resolve().parents[1])
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = package + (os.pathsep + existing if existing else "")
    return env


def _worker_json(url: str, headers: Mapping[str, str], timeout: float,
                 max_bytes: int, tag: str) -> Any:
    payload = json.dumps({
        "url": url, "headers": dict(headers),
        "timeout": timeout, "max_bytes": max_bytes,
    }, ensure_ascii=False).encode("utf-8")
    try:
        process = procguard.spawn_managed(
            tag, _worker_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=_worker_env(),
            cwd=str(Path(__file__).resolve().parents[1]))
    except (OSError, RuntimeError):
        raise HttpError("runner_failed") from None
    try:
        try:
            stdout, _ = process.communicate(input=payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            procguard.terminate_process(process)
            try:
                process.communicate(timeout=2.0)
            except Exception:
                pass
            raise HttpError("timeout") from None
        except Exception:
            procguard.terminate_process(process)
            raise HttpError("runner_failed") from None
        try:
            result = json.loads(stdout.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise HttpError("invalid_response") from None
        if not isinstance(result, dict):
            raise HttpError("invalid_response")
        if result.get("ok") is True:
            return result.get("value")
        code = result.get("code")
        if code not in ERROR_CODES:
            raise HttpError("invalid_response")
        status = result.get("status")
        raise HttpError(code, status if isinstance(status, int) else None)
    finally:
        procguard.unregister(process)


def get_json(url: str, headers: Mapping[str, str], timeout: Optional[float] = None,
             max_bytes: int = MAX_RESPONSE_BYTES,
             transport: Optional[Transport] = None, tag: str = "http") -> Any:
    if timeout is None:
        timeout = TIMEOUT_SECONDS
    if transport is None:
        return _worker_json(url, headers, timeout, max_bytes, tag)
    try:
        status, body = transport(url, headers, timeout, max_bytes)
    except HttpError:
        raise
    except (TimeoutError, socket.timeout):
        raise HttpError("timeout") from None
    except OSError:
        raise HttpError("network") from None
    return _decode(status, body, max_bytes)
