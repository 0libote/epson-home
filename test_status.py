import os
import unittest
from pathlib import Path
from unittest.mock import patch

import status


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines())

    def test_configuration(self):
        status.validate(self.env)
        for key, value in (("LAN_CIDR", "0.0.0.0/0"), ("EPSON_HOST", "example.org"),
                           ("LAN_INTERFACE", "eth0\nother"), ("SHOW_INK", "yes")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                status.validate({**self.env, key: value})

    def test_printer_name(self):
        status.validate_name("é" * 25)
        for name in ("", " ", " Office", "Office\nPrinter", "é" * 26):
            with self.subTest(name=name), self.assertRaises(ValueError):
                status.validate({**self.env, "PRINTER_NAME": name})

    @patch("status.command")
    def test_printer_reasons(self, command):
        for reasons, expected in (("(keyword) = media-empty-warning", "Out of paper"),
                                  ("(keyword) = media-needed", "Load paper"),
                                  ("(1setOf keyword) = media-low-warning,media-jam-error", "Paper jam"),
                                  ("(keyword) = cover-open-report", "Cover open"),
                                  ("(keyword) = none", "Idle"),
                                  ("(keyword) = vendor-private", "Idle")):
            with self.subTest(reasons=reasons):
                command.return_value = f"printer-state (enum) = idle\nprinter-state-reasons {reasons}"
                self.assertEqual(status.printer_status("fixture"), expected)
        command.return_value = "printer-state (enum) = stopped\nprinter-is-accepting-jobs (boolean) = false"
        self.assertEqual(status.printer_status("fixture"), "Not accepting jobs")

    @patch("status.cached", None)
    @patch("status.expires", 0)
    @patch("status.snapshot", side_effect=[{}, {}])
    @patch("status.time")
    def test_checked_at_tracks_snapshot(self, clock, snapshot):
        clock.monotonic.return_value = 10
        clock.time.return_value = 1000
        self.assertEqual(status.status()["checked_at"], 1000)
        clock.monotonic.return_value = 16
        clock.time.return_value = 1006
        self.assertEqual(status.status()["checked_at"], 1000)
        clock.monotonic.return_value = 20
        clock.time.return_value = 1010
        self.assertEqual(status.status()["checked_at"], 1010)
        self.assertEqual(snapshot.call_count, 2)

    def test_ink(self):
        def tank(color, amount):
            return (f"<li class='tank'><div style='background:linear-gradient(to top, "
                    f"#000000 0%, #000000 {amount}%, #FFFFFF 100%)'></div>"
                    f"<div class='clrname'>{color}</div></li>")

        page = tank("Y", 0) + tank("BK", 100) + tank("C", 101) + tank("other", 45)
        self.assertEqual(status.parse_ink(page), {"Y": 0, "BK": 100})
        self.assertEqual(status.parse_ink("<html>Unavailable</html>"), {})

    @patch("status.read_ink")
    @patch("status.printer_status", return_value="Idle")
    @patch("status.command", return_value="Epson accepting requests\nenabled since\nEpson-4 private")
    def test_optional_features_and_private_job_details(self, command, printer, ink):
        with patch.dict(os.environ, self.env):
            self.assertEqual(status.snapshot(), {"model": "", "printer": "Idle",
                                                 "queue": "Accepting jobs",
                                                 "jobs": 1, "scan": False})
            ink.assert_not_called()
            os.environ["SHOW_INK"] = "true"
            ink.side_effect = TimeoutError
            result = status.snapshot()
            self.assertEqual(result["ink"], {})
            self.assertEqual(result["printer"], "Idle")
            printer.side_effect = TimeoutError
            self.assertEqual(status.snapshot()["printer"], "Unreachable")
