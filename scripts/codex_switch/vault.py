"""Single-writer, file-backed Codex credentials. Never log credential data."""
import base64
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone


class SwitchError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def home_path(home=None):
    return Path(home or os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser()


def directory(path, private=True):
    path = path.absolute()
    if ".." in path.parts:
        raise SwitchError("unsafe_path")
    for part in (*reversed(path.parents), path):
        # macOS exposes these system directories as links to /private.
        if part.is_symlink() and str(part) not in ("/tmp", "/var", "/etc"):
            raise SwitchError("unsafe_path")
    if private:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise SwitchError("unsafe_directory")
    if private and stat.S_IMODE(info.st_mode) != 0o700:
        path.chmod(0o700)
    return path


def _regular(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1):
        raise SwitchError("unsafe_file")


def read(path, optional=False, private=False):
    try:
        _regular(path.lstat())
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        if optional:
            return None
        raise SwitchError("missing_file") from None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _regular(info)
        if private and stat.S_IMODE(info.st_mode) != 0o600:
            raise SwitchError("unsafe_permissions")
        return stream.read()


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, value):
    if path.is_symlink():
        raise SwitchError("unsafe_path")
    if path.exists():
        _regular(path.lstat())
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".stage-")
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(fd, 0o600)
            stream.write(value)
            stream.flush()
            os.fsync(fd)
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def locked(path, wait=False):
    if path.is_symlink():
        raise SwitchError("unsafe_path")
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CREAT | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "r+b") as stream:
        _regular(os.fstat(fd))
        os.fchmod(fd, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise SwitchError("vault_busy") from None
        yield


def label_text(label):
    if not isinstance(label, str) or not re.fullmatch(r"[\w .()（）-]{1,48}", label.strip()):
        raise SwitchError("invalid_label")
    if re.search(r"(?i)(?:sk-|eyJ|bearer\s|[a-z0-9_-]{24})", label):
        raise SwitchError("invalid_label")
    return label.strip()


def credentials(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
        tokens = data["tokens"]
        account = tokens["account_id"]
        access = tokens["access_token"]
        if not all(isinstance(v, str) and v.strip() for v in (account, access)):
            raise ValueError
        if data.get("auth_mode", "chatgpt") != "chatgpt" or data.get("OPENAI_API_KEY"):
            raise ValueError
        return account, access
    except (ValueError, KeyError, TypeError):
        raise SwitchError("invalid_auth") from None


def checked_label(label, raw):
    label = label_text(label)
    tokens = json.loads(raw.decode("utf-8"))["tokens"]
    for field in ("account_id", "access_token", "refresh_token", "id_token"):
        value = tokens.get(field)
        if isinstance(value, str) and value and value.casefold() in label.casefold():
            raise SwitchError("invalid_label")
    return label


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(home):
    return digest(os.fsencode(home.resolve()))


def _absent(home):
    for path in (home / "app-server-daemon/daemon.pid", home / "daemon.pid"):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return False
        return False
    return True


def _restart(home, runner):
    binary = shutil.which("codex") or (
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/"
        "CodexCLI.app/Contents/MacOS/codex")
    args = [binary, "app-server", "daemon", "restart"]
    try:
        result = runner(args) if runner else subprocess.run(
            args, capture_output=True, text=True, errors="replace", timeout=20,
            env=dict(os.environ, CODEX_HOME=str(home)), stdin=subprocess.DEVNULL)
        output = (str(result.stdout) + " " + str(result.stderr)).lower()
        if _absent(home) and any(s in output for s in ("not running", "isn't running", "no running daemon",
                                     "daemon is not currently running", "未运行")):
            return "not_running"
        if result.returncode == 0:
            return "restarted"
    except Exception:
        pass
    return "failed"


class Vault:
    def __init__(self, root, home, readonly=False):
        self.root = root
        self.home = home
        self.index = root / "accounts.json"
        self.intent = root / "switch-intent.json"
        self.slots = root / "snapshots"
        if not readonly or self.slots.exists() or self.slots.is_symlink():
            directory(self.slots, private=not readonly)
        keyfile = root / "vault.key"
        self.key = read(keyfile, True, private=True)
        if self.key is None:
            if self.index.exists() or self.intent.exists() or (self.slots.exists() and any(self.slots.iterdir())):
                raise SwitchError("missing_vault_key")
            self.key = os.urandom(32)
            if not readonly:
                write(keyfile, self.key)
        if len(self.key) != 32:
            raise SwitchError("invalid_vault_key")
        raw = read(self.index, True, private=True)
        if raw is None:
            if self.intent.exists() or (self.slots.exists() and any(self.slots.iterdir())):
                raise SwitchError("missing_index")
            self.meta = dict(version=1, activeId=None, accounts=[])
            if not readonly:
                self.save()
        else:
            self.meta = json.loads(raw.decode("utf-8"))
        if self.meta["version"] != 1:
            raise SwitchError("invalid_index")
        self.rows = self.meta["accounts"]
        for row in self.rows:
            self.slot(row["id"])
            label_text(row["label"])

    def save(self):
        write(self.index, self.meta)

    def slot(self, ident):
        if not re.fullmatch("[a-f0-9]{32}", ident):
            raise SwitchError("invalid_id")
        return self.slots / (ident + ".auth.json")

    def snapshot(self, ident):
        return read(self.slot(ident), private=True)

    def key_for(self, raw):
        account, _ = credentials(raw)
        token = json.loads(raw.decode("utf-8"))["tokens"].get("id_token")
        subject = ""
        if isinstance(token, str):
            try:
                payload = token.split(".")[1]
                claims = json.loads(base64.urlsafe_b64decode(payload + "==="))
                if isinstance(claims, dict) and isinstance(claims.get("sub"), str):
                    subject = claims["sub"]
            except (ValueError, IndexError):
                pass
        # Preserve account-only keys for profiles without a JWT subject.
        material = json.dumps([subject, account]) if subject else account
        return hmac.new(self.key, material.encode("utf-8"), "sha256").hexdigest()[:24]

    def find(self, ident):
        for row in self.rows:
            if row["id"] == ident:
                return row
        raise SwitchError("account_not_found")

    def live(self, optional=False):
        if optional and not self.home.exists() and not self.home.is_symlink():
            return None
        directory(self.home, private=False)
        return read(self.home / "auth.json", optional)

    def current(self, raw):
        if raw is not None:
            key = self.key_for(raw)
            return next((row for row in self.rows if row["accountKey"] == key), None)

    def capture(self, raw, label=None, activate=True):
        row = self.current(raw)
        stamp = now()
        if row is None:
            row = dict(id=uuid.uuid4().hex, label="当前账号", accountKey=self.key_for(raw),
                       plan=None, createdAt=stamp, lastSwitchedAt=None)
            self.rows.append(row)
        if label is not None:
            row["label"] = checked_label(label, raw)
        row["updatedAt"] = stamp
        write(self.slot(row["id"]), raw)
        if activate:
            self.meta["activeId"] = row["id"]
        self.save()
        return row

    def stage(self, txn, phase):
        txn["phase"] = phase
        write(self.intent, txn)

    def clear(self):
        self.intent.unlink()
        sync_dir(self.root)

    def result(self, source, target, status):
        result = dict(ok=status != "failed", fromId=source, toId=target, activeId=target,
                      daemonRestarted=status == "restarted", daemonStatus=status,
                      daemonDetail=status, codexHomeFingerprint=fingerprint(self.home))
        if status == "failed":
            result.update(errorCode="daemon_restart_failed", error="守护进程重启失败，切换尚未提交")
        return result

    def protect_target(self, txn):
        live = self.live()
        row = self.find(txn["targetId"])
        if self.key_for(live) != row["accountKey"]:
            raise SwitchError("recovery_conflict")
        if digest(live) != txn["targetHash"]:
            write(self.slot(row["id"]), live)
            txn["targetHash"] = digest(live)
            self.stage(txn, "swapped")

    def finish(self, txn, runner, retry=False):
        target = self.find(txn["targetId"])
        if retry:
            self.protect_target(txn)
        cache_file = self.home / "models_cache.json"
        if cache_file.exists() and not cache_file.is_symlink():
            cache_file.unlink(missing_ok=True)
        status = _restart(self.home, runner) if txn["restartDaemon"] else "skipped"
        result = self.result(txn["sourceId"], txn["targetId"], status)
        # A daemon restart may rotate credentials. Adopt only the same target
        # and only while the saved source is unchanged.
        if retry or digest(self.live()) != txn["targetHash"]:
            if digest(self.snapshot(txn["sourceId"])) != txn["sourceHash"]:
                raise SwitchError("recovery_conflict")
            self.protect_target(txn)
        if digest(self.live()) != txn["targetHash"]:
            raise SwitchError("live_changed")
        if status == "failed":
            return result
        self.stage(txn, "committed")
        target["lastSwitchedAt"] = target["updatedAt"] = now()
        self.meta["activeId"] = target["id"]
        self.save()
        self.clear()
        return result

    def cancel_unswapped(self, txn, live):
        # A rotated token can still belong to the saved source. Never overwrite live auth.
        if txn["phase"] != "saved_source":
            return False
        if digest(live) != txn["sourceHash"]:
            source = self.find(txn["sourceId"])
            if (self.key_for(live) != source["accountKey"]
                    or digest(self.snapshot(source["id"])) != txn["sourceHash"]):
                return False
        self.clear()
        return True

    def recover(self):
        raw = read(self.intent, True, private=True)
        if raw is None:
            return
        txn = json.loads(raw.decode("utf-8"))
        if txn["homeHash"] != fingerprint(self.home):
            raise SwitchError("pending_other_home")
        live = self.live()
        phase = txn["phase"]
        if self.cancel_unswapped(txn, live):
            return "rolled_back"
        if (phase not in ("saved_source", "swapped", "committed")
                or digest(live) != txn["targetHash"]
                or digest(self.snapshot(txn["sourceId"])) != txn["sourceHash"]):
            raise SwitchError("recovery_conflict")
        target = self.find(txn["targetId"])
        if self.key_for(live) != target["accountKey"]:
            raise SwitchError("recovery_conflict")
        if phase == "committed":
            target["lastSwitchedAt"] = target["updatedAt"] = now()
            self.meta["activeId"] = target["id"]
            self.save()
            self.clear()
        elif txn["restartDaemon"]:
            if phase == "saved_source":
                self.stage(txn, "swapped")
            raise SwitchError("restart_pending")
        else:
            self.finish(txn, None)


def vault_path():
    default = Path.home() / "Library/Application Support/Ferret/codex-accounts"
    return Path(os.getenv("FERRET_CODEX_VAULT_DIR") or default).expanduser().absolute()


def pending_status(codex_home=None):
    root = vault_path()
    raw = None
    if root.exists() or root.is_symlink():
        directory(root, private=False)
        raw = read(root / "switch-intent.json", optional=True, private=True)
    txn = json.loads(raw.decode("utf-8")) if raw is not None else {}
    detail = None
    if txn:
        detail = ("restart_pending" if txn["phase"] == "swapped" and txn["restartDaemon"]
                  else "recovery_pending")
        if txn["homeHash"] != fingerprint(home_path(codex_home)):
            detail = "pending_other_home"
    return dict(ok=True, hasPending=bool(txn), txId=txn.get("txId"),
                fromId=txn.get("sourceId"), toId=txn.get("targetId"),
                stage=txn.get("phase"), detail=detail)


def retry_pending(codex_home=None, daemon_runner=None):
    root = directory(vault_path(), private=False)
    with locked(root / "vault.lock"):
        raw = read(root / "switch-intent.json", optional=True, private=True)
        if not raw:
            raise SwitchError("no_pending")
        txn = json.loads(raw.decode("utf-8"))
        home = home_path(codex_home).absolute()
        if txn["homeHash"] != fingerprint(home):
            raise SwitchError("pending_other_home")
        store = Vault(root, home)
        if txn["phase"] == "swapped" and txn["restartDaemon"]:
            if digest(store.snapshot(txn["sourceId"])) != txn["sourceHash"]:
                raise SwitchError("recovery_conflict")
            return store.finish(txn, daemon_runner, retry=True)
        status = store.recover() or "recovered"
        active = store.current(store.live(True))
        active_id = active["id"] if active else store.meta.get("activeId")
        return dict(ok=True, fromId=txn.get("sourceId"), toId=active_id, activeId=active_id,
                    daemonRestarted=False, daemonStatus=status, daemonDetail=status,
                    codexHomeFingerprint=fingerprint(home))


@contextmanager
def probe_vault(codex_home=None):
    """Take a read-only view. An uninitialized vault has no persistent HMAC key."""
    root = vault_path()
    home = home_path(codex_home).absolute()
    if not root.exists() and not root.is_symlink():
        yield Vault(root, home, readonly=True)
        return
    directory(root, private=False)
    lock = root / "vault.lock"
    if not lock.exists() and not lock.is_symlink():
        if (root / "accounts.json").exists() or (root / "switch-intent.json").exists():
            raise SwitchError("missing_lock")
        yield Vault(root, home, readonly=True)
        return
    _regular(lock.lstat())
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SwitchError("vault_busy") from None
        if pending_status(home)["hasPending"]:
            raise SwitchError("recovery_pending")
        yield Vault(root, home, readonly=True)


@contextmanager
def open_vault(codex_home=None):
    root = directory(vault_path())
    with locked(root / "vault.lock"):
        store = Vault(root, home_path(codex_home).absolute())
        store.recover()
        yield store


def enroll_current(label, codex_home=None, activate=True):
    with open_vault(codex_home) as store:
        row = store.capture(store.live(), label, activate=activate)
        return dict(ok=True, account=row, activeId=store.meta["activeId"])


def list_accounts(codex_home=None):
    with open_vault(codex_home) as store:
        live = store.live(True)
        current = store.current(live)
        active = current["id"] if current else None
        return dict(ok=True, activeId=active,
                    activeAccountKey=store.key_for(live) if live else None,
                    accounts=[dict(r, isActive=r["id"] == active) for r in store.rows])


def rename_account(id, label):
    with open_vault() as store:
        row = store.find(id)
        row.update(label=checked_label(label, store.snapshot(id)), updatedAt=now())
        store.save()
        return dict(ok=True, account=row)


def remove_account(id):
    with open_vault() as store:
        row = store.find(id)
        current = store.current(store.live(True))
        # A login outside Ferret can leave activeId pointing at the previous account.
        if row == current or (current is None and id == store.meta["activeId"]):
            raise SwitchError("active_account")
        slot = store.slot(id)
        read(slot)
        slot.unlink()
        sync_dir(store.slots)
        store.rows.remove(row)
        if current is not None:
            store.meta["activeId"] = current["id"]
        store.save()
        return dict(ok=True, removedId=id)


def switch_account(target_id, codex_home=None, restart_daemon=True, daemon_runner=None, expected_source=None):
    with open_vault(codex_home) as store:
        target = store.find(target_id)
        live = store.live()
        if expected_source and store.key_for(live) != expected_source:
            raise SwitchError("credentials_changed")
        source = store.capture(live)
        if source == target:
            return store.result(target_id, target_id, "skipped")
        incoming = store.snapshot(target_id)
        if store.key_for(incoming) != target["accountKey"]:
            raise SwitchError("target_mismatch")
        txn = dict(txId=uuid.uuid4().hex, sourceId=source["id"], targetId=target_id,
                   homeHash=fingerprint(store.home), restartDaemon=restart_daemon,
                   sourceHash=digest(live), targetHash=digest(incoming))
        store.stage(txn, "saved_source")
        current = store.live()
        if current != live or store.snapshot(target_id) != incoming:
            store.cancel_unswapped(txn, current)
            raise SwitchError("credentials_changed")
        write(store.home / "auth.json", incoming)
        store.stage(txn, "swapped")
        return store.finish(txn, daemon_runner)
