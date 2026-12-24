"""Isolated ChatGPT sign-in over Codex app-server stdio. No browser launch."""
import json
import math
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple, Optional
from urllib.parse import urlsplit

from . import vault


CONFIG = b'''cli_auth_credentials_store = "file"
check_for_update_on_startup = false
[analytics]
enabled = false
'''
ERRORS = {
    "canceled": "已取消登录",
    "invalid_label": "请输入有效的账号名称",
    "invalid_timeout": "登录超时时间无效",
    "server_failed": "无法启动或连接 Codex 登录服务",
    "login_failed": "Codex 登录失败，请重新获取登录链接",
    "invalid_login_url": "登录链接无效",
    "pending_other_home": "原账号目录存在未完成切换，请先在原目录恢复后重新登录",
    "restart_pending": "上次切换尚未提交，请先恢复后台服务",
    "recovery_conflict": "上次切换的账号凭据发生变化，请先核对账号",
    "enroll_failed": "登录凭据未能保存到账号档案库",
    "vault_busy": "账号档案库正在使用，请稍后重新登录",
    "account_not_found": "原账号已移除，请刷新账号列表",
    "account_mismatch": "授权账号或工作区不匹配，请选择原账号",
    "credentials_changed": "登录期间凭据已变化，请刷新账号列表",
    "recovery_pending": "请先完成上次账号切换",
}


def emit(event):
    data = json.dumps(event, ensure_ascii=False, allow_nan=False).encode("utf-8")
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def failure(code):
    if code not in ERRORS:
        code = "login_failed"
    return dict(event="completed", ok=False, errorCode=code, error=ERRORS[code])


def binary_path():
    return os.getenv("FERRET_CODEX_BIN") or shutil.which("codex") or (
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/"
        "CodexCLI.app/Contents/MacOS/codex")


def valid_link(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return (url.scheme == "https" and url.netloc.lower() == "auth.openai.com"
            and url.path.startswith("/") and not url.fragment)


class TargetState(NamedTuple):
    key: str
    snapshot: Optional[str]
    live: Optional[str]


def target_state(store, ident):
    """Bind the request to one saved identity without locking during OAuth."""
    row = store.find(ident)
    saved = vault.read(store.slot(ident), optional=True, private=True)
    live = store.live(optional=True)
    active = store.current(live) == row
    return TargetState(row["accountKey"], vault.digest(saved) if saved is not None else None,
                       vault.digest(live) if active else None)


def renew(ident, expected, raw):
    with vault.open_vault() as store:
        if target_state(store, ident) != expected:
            raise vault.SwitchError("credentials_changed")
        row = store.find(ident)
        if store.current(raw) != row:
            raise vault.SwitchError("account_mismatch")
        slot = store.slot(ident)
        previous = vault.read(slot, optional=True, private=True)
        index = vault.read(store.index, private=True)
        try:
            store.capture(raw, activate=False)
            # Switching away would overwrite the snapshot with the stale live
            # credentials. Publish live last, only if Codex hasn't rotated them.
            if expected.live is not None:
                if vault.digest(store.live()) != expected.live:
                    raise vault.SwitchError("credentials_changed")
                vault.write(store.home / "auth.json", raw)
            return row
        except Exception:
            # Roll back only our own writes while still holding the vault lock.
            if vault.read(slot, optional=True, private=True) == raw:
                if previous is None:
                    slot.unlink()
                    vault.sync_dir(store.slots)
                else:
                    vault.write(slot, previous)
            if vault.read(store.index, private=True) != index:
                vault.write(store.index, index)
            raise


class Login:
    def __init__(self, timeout):
        self.deadline = time.monotonic() + timeout
        self.cancelled = False
        self.login_id = None
        self.buffer = bytearray()
        self.proc = None

    def stop(self, *_):
        self.cancelled = True

    def check(self):
        if self.cancelled or time.monotonic() >= self.deadline:
            raise vault.SwitchError("canceled")

    def send(self, method, params=None, request_id=None):
        msg = {"method": method}
        if params is not None:
            msg["params"] = params
        if request_id is not None:
            msg["id"] = request_id
        self.proc.stdin.write(json.dumps(msg).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def next_message(self, deadline, interruptible=True):
        while True:
            if interruptible:
                self.check()
            end = self.buffer.find(b"\n")
            if end >= 0:
                raw = self.buffer[:end]
                del self.buffer[:end + 1]
                if not raw.strip():
                    continue
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise vault.SwitchError("server_failed")
                return result
            left = deadline - time.monotonic()
            if left <= 0:
                raise vault.SwitchError("canceled")
            if not self.selector.select(min(0.1, left)):
                continue
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk or len(self.buffer) + len(chunk) > 2 * 1024 * 1024:
                raise vault.SwitchError("server_failed")
            self.buffer.extend(chunk)

    def response(self, request_id):
        while True:
            msg = self.next_message(self.deadline)
            if msg.get("id") != request_id:
                continue
            if "error" in msg or not isinstance(msg.get("result"), dict):
                raise vault.SwitchError("login_failed")
            return msg["result"]

    def cancel(self):
        # Keep cancel handshake short so cleanup finishes before host SIGKILL.
        deadline = time.monotonic() + 0.5
        try:
            while not self.login_id:
                reply = self.next_message(deadline, interruptible=False)
                if reply.get("id") == 2:
                    self.login_id = reply.get("result", {}).get("loginId")
                    if not self.login_id:
                        return
            self.send("account/login/cancel", {"loginId": self.login_id}, 3)
            while self.next_message(deadline, interruptible=False).get("id") != 3:
                pass
        except (OSError, ValueError, AttributeError, vault.SwitchError):
            pass

    def shutdown(self):
        proc = self.proc
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=0.5)
        finally:
            proc.stdout.close()

    def authorize(self, home, label, ident, expected):
        env = dict(os.environ, HOME=str(home), CODEX_HOME=str(home), TMPDIR=str(home),
                   XDG_CONFIG_HOME=str(home), XDG_CACHE_HOME=str(home),
                   XDG_DATA_HOME=str(home), XDG_STATE_HOME=str(home))
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN",
                    "CODEX_AUTH_JSON", "CODEX_APP_SERVER_URL", "CODEX_THREAD_ID"):
            env.pop(key, None)
        cmd = [binary_path(), "app-server", "--listen", "stdio://"]
        self.check()
        self.proc = subprocess.Popen(cmd, cwd=home, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        started = False
        with selectors.DefaultSelector() as self.selector:
            self.selector.register(self.proc.stdout, selectors.EVENT_READ)
            try:
                self.send("initialize", {"clientInfo": {"name": "ferret", "version": "1.0.1"}}, 1)
                self.response(1)
                self.send("initialized")
                self.check()
                self.send("account/login/start", {"type": "chatgpt"}, 2)
                started = True
                result = self.response(2)
                self.login_id = result.get("loginId")
                if (result.get("type") != "chatgpt" or not isinstance(self.login_id, str)
                        or not self.login_id or not valid_link(result.get("authUrl"))):
                    raise vault.SwitchError("invalid_login_url")
                self.check()
                emit(dict(event="auth_url", loginId=self.login_id, authUrl=result["authUrl"]))
                while True:
                    msg = self.next_message(self.deadline)
                    if msg.get("method") != "account/login/completed":
                        continue
                    params = msg.get("params") or {}
                    if params.get("loginId") not in (None, self.login_id):
                        continue
                    started = False
                    self.check()
                    if params.get("success") is not True:
                        raise vault.SwitchError("login_failed")
                    try:
                        raw = vault.read(home / "auth.json")
                        vault.credentials(raw)
                        self.check()
                        if ident is None:
                            account = vault.enroll_current(label, codex_home=home, activate=False)["account"]
                        else:
                            account = renew(ident, expected, raw)
                    except Exception as exc:
                        if isinstance(exc, vault.SwitchError) and exc.code in ERRORS:
                            raise
                        raise vault.SwitchError("enroll_failed") from None
                    return dict(event="completed", ok=True, account=account)
            finally:
                if started:
                    self.cancel()


def login(label, timeout=300, ident=None):
    """Emit the URL immediately. Return the terminal event after secret cleanup."""
    if not math.isfinite(timeout) or timeout <= 0:
        return failure("invalid_timeout")
    flow = Login(timeout)
    handlers = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, flow.stop)
        expected = None
        if ident is None:
            label = vault.label_text(label)
        else:
            with vault.probe_vault() as store:
                expected = target_state(store, ident)
        with tempfile.TemporaryDirectory(prefix="ferret-login-") as folder:
            home = Path(folder).resolve()
            home.chmod(0o700)
            vault.write(home / "config.toml", CONFIG)
            try:
                return flow.authorize(home, label, ident, expected)
            finally:
                flow.shutdown()
    except vault.SwitchError as exc:
        return failure("canceled" if flow.cancelled else exc.code)
    except Exception:
        return failure("canceled" if flow.cancelled else "server_failed")
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
