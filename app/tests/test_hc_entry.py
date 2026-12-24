"""Exercise CLI passthrough in a temporary directory without sending to Herdr."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class EntryTests(unittest.TestCase):
    def test_record_only_on_success(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd() / ".cache") as directory:
            base = Path(directory)
            native = base / "original"
            native.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit "$CODE"\n')
            native.chmod(0o700)
            receiver = base / "capture.py"
            receiver.write_text('import sys\nfrom pathlib import Path\n'
                                'Path(__file__).with_suffix(".log").write_text(repr(sys.argv[1:]))\n')
            entry = base / "hc"
            source = (Path.cwd() / "scripts/codex_mcp/hc").read_text()
            source = source.replace("$HOME/.local/share/herdr-core/current/Contents/MacOS/herdr-core", str(native))
            source = source.replace("/Applications/Ferret.app/Contents/Resources/codex_mcp/hc_delivery.py", str(receiver))
            entry.write_text(source)
            log = receiver.with_suffix(".log")
            for code, operation, sender, opt, logged in [(0, "send", "t1", "1", True),
                                                       (10, "send", "t1", "1", False),
                                                       (0, "send", "", "1", False),
                                                       (0, "keys", "t1", "1", False),
                                                       (0, "send", "t1", "0", False)]:
                log.unlink(missing_ok=True)
                args = [operation, "t2", "text $test; literal"]
                env = dict(os.environ, HC_TERMINAL_ID=sender, CODE=str(code), FERRET_HC_LOG=opt)
                proc = subprocess.run(["/bin/sh", str(entry), *args], env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, code)
                self.assertEqual(proc.stdout.splitlines(), args)
                self.assertEqual(log.exists(), logged)
                if logged:
                    self.assertEqual(log.read_text(), repr(args))
