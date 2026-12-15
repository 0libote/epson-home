import os
import unittest
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from diagnose import diagnose
from test_device import LIST


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines())
        self.output = StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, env))
        stack.enter_context(patch("diagnose.target", return_value=(env["EPSON_HOST"], {"uuid": "saved"})))
        stack.enter_context(redirect_stdout(self.output))

    @patch("diagnose.dashboard", return_value=True)
    @patch("diagnose.command", side_effect=["Epson accepting requests", "enabled since", "192.168.50.10", LIST])
    @patch("diagnose.identify", return_value=("EPSON XP-2200 Series", "saved"))
    def test_healthy(self, identify, command, dashboard):
        self.assertEqual(diagnose(), 0)
        self.assertNotIn("FAIL", self.output.getvalue())

    @patch("diagnose.command", return_value=LIST)
    @patch("diagnose.identify", return_value=("EPSON XP-2200 Series", "saved"))
    @patch("diagnose.read_ink", side_effect=TimeoutError)
    @patch("diagnose.socket.create_connection", side_effect=OSError)
    def test_preflight_checks_optional_features_without_cups(self, scanner, ink, identify, command):
        os.environ.update(ENABLE_SCAN="true", SHOW_INK="true")
        self.assertEqual(diagnose(preflight=True), 1)
        command.assert_called_once_with("/usr/lib/cups/driver/escpr", "list")
        self.assertIn("443", self.output.getvalue())
        self.assertIn("1865", self.output.getvalue())

    @patch("diagnose.identify", return_value=("EPSON XP-2200 Series", "different"))
    @patch("diagnose.read_ink")
    def test_mismatch_stops_optional_checks(self, ink, identify):
        os.environ["SHOW_INK"] = "true"
        self.assertEqual(diagnose(preflight=True), 1)
        self.assertIn("UUID differs", self.output.getvalue())
        ink.assert_not_called()

    @patch("diagnose.command", return_value=LIST)
    @patch("diagnose.identify", return_value=("EPSON XP-2200 Series", None))
    @patch("diagnose.discover", return_value=[{"ip": "192.168.50.25", "model": "XP-2200", "uuid": "saved"}])
    def test_bonjour_identity(self, discover, identify, command):
        self.assertEqual(diagnose(preflight=True), 0)
        self.assertIn("Bonjour printer UUID matches", self.output.getvalue())
