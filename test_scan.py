import os
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch


class ScanTests(unittest.TestCase):
    def test_failure_outcomes(self):
        env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines())
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, env, HOME=home, ENABLE_SCAN="true"):
            import scan

            body = b"mode=Color&dpi=200&format=pdf"
            for stage, error, outcome in (
                ("setup", OSError(), "not-started"),
                ("scan", subprocess.TimeoutExpired("scanimage", 150), "unknown"),
                ("scan", subprocess.CalledProcessError(1, "scanimage"), "unknown"),
                ("pdf", OSError(), "file-failed"),
            ):
                with self.subTest(stage=stage), patch.object(scan, "printer_ip", return_value=env["EPSON_HOST"]) as ip, \
                        patch.object(subprocess, "check_output") as acquire, patch.object(scan, "prepare_file") as convert:
                    {"setup": ip, "scan": acquire, "pdf": convert}[stage].side_effect = error
                    handler = Mock(path="/scan", rfile=BytesIO(body), headers={
                        "Host": "test", "Origin": "http://test", "X-Scan": "1", "Content-Length": str(len(body)),
                    })
                    scan.Handler.do_POST(handler)
                    self.assertEqual(handler.scan_error.call_args.args[1], outcome)
                    self.assertEqual(acquire.call_count, int(stage != "setup"))
                    self.assertFalse(scan.busy.locked())
