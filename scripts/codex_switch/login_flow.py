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

    def authorize(self, home, label):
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
                        vault.credentials(vault.read(home / "auth.json"))
                        account = vault.enroll_current(label, codex_home=home, activate=False)["account"]
                    except Exception as exc:
                        if isinstance(exc, vault.SwitchError) and exc.code in (
                                "vault_busy", "pending_other_home", "restart_pending", "recovery_conflict"):
                            raise
                        raise vault.SwitchError("enroll_failed") from None
                    return dict(event="completed", ok=True, account=account)
            finally:
                if started:
                    self.cancel()


def login(label, timeout=300):
    """Emit the URL immediately. Return the terminal event after secret cleanup."""
    if not math.isfinite(timeout) or timeout <= 0:
        return failure("invalid_timeout")
    flow = Login(timeout)
    handlers = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, flow.stop)
        label = vault.label_text(label)
        with tempfile.TemporaryDirectory(prefix="ferret-login-") as folder:
            home = Path(folder).resolve()
            home.chmod(0o700)
            vault.write(home / "config.toml", CONFIG)
            try:
                return flow.authorize(home, label)
            finally:
                flow.shutdown()
    except vault.SwitchError as exc:
        return failure("canceled" if flow.cancelled else exc.code)
    except Exception:
        return failure("canceled" if flow.cancelled else "server_failed")
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
