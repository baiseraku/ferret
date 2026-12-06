"""One bounded JSON request to the local Ferret preview socket."""

import json
import os
from pathlib import Path
import socket
import subprocess
import time

MAX_REQUEST = 512 * 1024
TIMEOUT = 5.0


class IPCError(ValueError):
    pass


def socket_path():
    return os.environ.get("FERRET_PREVIEW_SOCKET") or str(
        Path.home() / "Library/Application Support/Ferret/run/preview.sock")


def _connect():
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(TIMEOUT)
        connection.connect(socket_path())
    except OSError:
        connection.close()
        raise
    return connection


def _connect_or_launch():
    try:
        return _connect(), False
    except OSError as original:
        if os.environ.get("FERRET_PREVIEW_AUTO_LAUNCH") == "0":
            raise IPCError(f"Ferret preview socket is unavailable: {original}") from None
    try:
        subprocess.Popen(
            ["/usr/bin/open", "-g", "-a", "/Applications/Ferret.app", "--args", "--preview-background"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise IPCError(f"Could not launch Ferret.app: {error}") from None
    deadline = time.monotonic() + 3
    delay = 0.05
    while time.monotonic() < deadline:
        time.sleep(min(delay, max(0, deadline - time.monotonic())))
        try:
            return _connect(), True
        except OSError:
            delay = min(0.25, delay * 2)
    raise IPCError("Ferret preview socket did not become available. Open Ferret.app to retry")


def request(payload):
    data = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode() + b"\n"
    if len(data) > MAX_REQUEST + 1:
        raise IPCError("Preview request exceeds 512 KB")
    connection, launched = _connect_or_launch()
    try:
        with connection:
            connection.sendall(data)
            # Bound both total time and bytes even if a peer sends tiny chunks.
            deadline = time.monotonic() + TIMEOUT
            response = bytearray()
            while b"\n" not in response:
                connection.settimeout(max(0.001, deadline - time.monotonic()))
                chunk = connection.recv(65536)
                if not chunk or time.monotonic() >= deadline:
                    raise IPCError("Ferret preview socket returned no complete acknowledgement")
                response.extend(chunk)
                if len(response) > 2 * MAX_REQUEST:
                    raise IPCError("Ferret preview acknowledgement is too large")
        reply = json.loads(response.partition(b"\n")[0])
    except IPCError:
        raise
    except (OSError, ValueError) as error:
        raise IPCError(f"Ferret preview socket failed: {error}") from None
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise IPCError("Ferret preview socket returned an invalid acknowledgement")
    return {**reply, "appLaunched": launched}
