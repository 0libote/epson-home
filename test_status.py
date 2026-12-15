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
