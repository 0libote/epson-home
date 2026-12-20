import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Exercise the entrypoint without network discovery, system configuration or printer access.
        start = Path("start").read_text()
        script = start[start.index("declare -A children"):start.index("for _ in {1..30}")]
        script += start[start.index("launch()"):]
        helper = self.root / "helper"
        helper.write_text("""#!/bin/bash
case "$*" in
    *pause) touch paused; exit ;;
    *watch) name=watch ;;
    *scan.py) name=scan ;;
    *rename.py) name=rename ;;
    *) name=cupsd ;;
esac
echo $$ >> "$name.pid"
exec /bin/sleep 60
""")
        helper.chmod(0o755)
        for cmd in ("cupsd", "setpriv", "python3"):
            (self.root / cmd).symlink_to(helper)
        timer = self.root / "sleep"
        timer.write_text('#!/bin/bash\necho "$1" >> delays\nexec /bin/sleep 0.1\n')
        timer.chmod(0o755)
        self.proc = subprocess.Popen(["bash", "-eu", "-c", script], cwd=self.root,
                                     env={"PATH": f"{self.root}:/usr/bin:/bin"},
                                     stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop)
        self.pids = {name: self.pid(name) for name in ("cupsd", "watch", "scan", "rename")}

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=3)

    def pid(self, name, previous=None):
        path = self.root / f"{name}.pid"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.assertIsNone(self.proc.poll())
            if path.exists() and (lines := path.read_text().splitlines()):
                pid = int(lines[-1])
                if pid != previous:
                    return pid
            time.sleep(0.01)
        self.fail(f"{name} did not start")

    def test_independent_restarts_and_scheduler_exit(self):
        for name in ["scan"] * 7 + ["rename", "watch"]:
            old = self.pids[name]
            os.kill(old, signal.SIGKILL)
            self.pids[name] = self.pid(name, old)
            for child, pid in self.pids.items():
                self.assertEqual(self.pid(child), pid)
                os.kill(pid, 0)
        self.assertTrue((self.root / "paused").exists())
        self.assertEqual((self.root / "delays").read_text().split(), "1 2 4 8 16 30 30 1 1".split())
        os.kill(self.pids["cupsd"], signal.SIGKILL)
        self.assertEqual(self.proc.wait(timeout=3), 137)
        self.assert_stopped()

    def test_simultaneous_exits(self):
        helpers = ("watch", "scan", "rename")
        self.proc.send_signal(signal.SIGSTOP)
        try:
            for name in helpers:
                os.kill(self.pids[name], signal.SIGKILL)
        finally:
            self.proc.send_signal(signal.SIGCONT)
        for name in helpers:
            self.pid(name, self.pids[name])
        self.assertEqual(self.pid("cupsd"), self.pids["cupsd"])

    def test_shutdown_during_backoff(self):
        (self.root / "sleep").write_text('#!/bin/bash\necho $$ > timer.pid\nexec /bin/sleep 60\n')
        os.kill(self.pids["scan"], signal.SIGKILL)
        self.pids["timer"] = self.pid("timer")
        self.stop()
        self.assertEqual(self.proc.returncode, 0)
        self.assert_stopped()

    def assert_stopped(self):
        for pid in self.pids.values():
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
