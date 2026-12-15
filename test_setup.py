import json
import runpy
import unittest
from unittest.mock import mock_open, patch

configure = runpy.run_path("setup")["configure"]
PRINTER = {"profile": "XP-2200 Series", "host": "printer.local", "ip": "192.168.1.25"}


@patch("builtins.print")
class SetupTests(unittest.TestCase):
    def run_picker(self, devices, answers, local="192.168.1.10"):
        responses = [devices, [{"dev": "eth0", "prefsrc": local}],
                     [{"addr_info": [{"local": local, "prefixlen": 24}]}]]
        with patch("subprocess.check_output", side_effect=map(json.dumps, responses)) as command, \
                patch("builtins.input", side_effect=answers), patch("builtins.open", mock_open()) as file:
            self.file = file
            configure()
            self.assertEqual(command.call_count, 3)
            file.assert_called_once_with(".env", "x")
            return "".join(call.args[0] for call in file().write.call_args_list)

    def test_single_default(self, _):
        settings = self.run_picker([PRINTER], ["", "", "", "", "y"])
        self.assertIn("EPSON_HOST=printer.local\n", settings)
        self.assertIn("ENABLE_SCAN=false\nSHOW_INK=false\n", settings)
        self.assertIn('PRINTER_NAME="Epson Home"\n', settings)

    def test_custom_name(self, _):
        settings = self.run_picker([PRINTER], ["", "é" * 26, "Mia's Office #2", "", "", "y"])
        self.assertIn("PRINTER_NAME=\"Mia's Office #2\"\n", settings)

    def test_retry_without_rediscovery(self, _):
        other = dict(PRINTER, ip="192.168.1.26", host="other.local")
        settings = self.run_picker([PRINTER, other], ["", "0", "3", "2", "Office", "y", "n", "yes"])
        self.assertIn("EPSON_HOST=other.local\n", settings)
        self.assertIn("ENABLE_SCAN=true\nSHOW_INK=false\n", settings)

    def test_manual_address(self, _):
        settings = self.run_picker([], ["192.168.1.999", "192.168.1.27", "", "", "yes", "y"])
        self.assertIn("EPSON_HOST=192.168.1.27\n", settings)
        self.assertIn("SHOW_INK=true\n", settings)

    def test_cancel(self, _):
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            self.run_picker([PRINTER], ["", "", "", "", "n"])
        self.file.assert_not_called()

    def test_unsupported_network(self, _):
        with self.assertRaisesRegex(ValueError, "LAN_CIDR"):
            self.run_picker([], ["192.0.2.25"], local="192.0.2.10")
        self.file.assert_not_called()
