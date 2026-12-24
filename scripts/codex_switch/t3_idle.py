"""Retire only our own idle stdio server so T3 can resume with the new login."""
import base64
import json
import os
import queue
import signal
import subprocess
import sys
import threading

from . import vault


def identity(path):
    try:
        raw = vault.read(path)
        account, _ = vault.credentials(raw)
        token = json.loads(raw)["tokens"].get("id_token")
        subject = ""
        if token:
            body = token.split(".")[1]
            subject = json.loads(base64.urlsafe_b64decode(body + "===")).get("sub", "")
        return account, subject
    except (OSError, ValueError, TypeError, AttributeError, IndexError, vault.SwitchError):
        return None


class Activity:
    def __init__(self):
        self.turns = set()
        self.active = set()
        self.pending = {}
        self.requests = set()
        self.initialized = False
        self.finished = False
        self.uncertain = False

    def observe(self, incoming, line):
        try:
            msg = json.loads(line)
            method = msg.get("method")
            params = msg.get("params") or {}
            if incoming:
                if method == "initialized":
                    self.initialized = True
                if method and "id" in msg:
                    self.pending[msg["id"]] = (method, params.get("threadId"))
                elif method is None:
                    self.requests.discard(msg.get("id"))
                return
            if method is None:
                request = self.pending.pop(msg.get("id"), None)
                # A start response can precede the turn/started notification.
                if request and request[0] == "turn/start":
                    if "result" in msg:
                        turn = msg["result"]["turn"]
                        if turn["status"] == "inProgress":
                            self.turns.add((request[1], turn["id"]))
                        else:
                            self.finished = True
                    elif "error" in msg:
                        self.finished = True
            elif "id" in msg:
                self.requests.add(msg["id"])
            elif method == "serverRequest/resolved":
                self.requests.discard(params["requestId"])
            elif method == "thread/status/changed":
                thread = params["threadId"]
                if params["status"]["type"] == "active":
                    self.active.add(thread)
                else:
                    self.active.discard(thread)
            elif method in ("turn/started", "turn/completed"):
                key = params["threadId"], params["turn"]["id"]
                if method == "turn/started":
                    self.turns.add(key)
                else:
                    self.turns.discard(key)
                    self.finished = True
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
            # Unknown framing must never trigger a speculative shutdown.
            self.uncertain = True

    @property
    def idle(self):
        return (self.initialized and self.finished and not self.uncertain
                and not self.turns and not self.active and not self.pending and not self.requests)


def relay(command, env, path, original):
    child = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    events = queue.Queue(maxsize=128)
    state = Activity()

    def pump(incoming, stream):
        try:
            for line in stream:
                events.put((incoming, line))
        finally:
            events.put((incoming, None))

    def terminate(*_):
        if child.poll() is None:
            child.terminate()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, terminate)
    # A private descriptor avoids leaving Python's buffered stdin locked on exit.
    source = os.fdopen(os.dup(0), "rb")
    for incoming, stream in ((True, source), (False, child.stdout)):
        threading.Thread(target=pump, args=(incoming, stream), daemon=True).start()
    stamp = None
    closing = False
    try:
        while True:
            try:
                incoming, line = events.get(timeout=.2)
            except queue.Empty:
                line = b""
            if line is None:
                if not incoming:
                    break
                child.stdin.close()
                closing = True
            elif line:
                if incoming and closing:
                    continue
                state.observe(incoming, line)
                dest = child.stdin if incoming else sys.stdout.buffer
                dest.write(line)
                dest.flush()
            if closing or not state.idle or not events.empty():
                continue
            try:
                info = path.stat()
            except OSError:
                continue
            version = info.st_ino, info.st_mtime_ns
            if version != stamp:
                stamp = version
                current = identity(path)
                if current is None or current == original:
                    continue
                if not events.empty():
                    stamp = None
                    continue
                # EOF lets Codex flush the rollout before T3 resumes it.
                child.stdin.close()
                closing = True
    except BrokenPipeError:
        terminate()
    finally:
        if child.poll() is None and not closing:
            terminate()
    return child.wait()
