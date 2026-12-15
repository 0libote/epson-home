import os
import tempfile
import unittest
from ipaddress import IPv4Network
from pathlib import Path
from unittest.mock import patch

from device import parse_devices, profiles, select

LIST = '''"escpr:xp" en "Epson" "XP" "MFG:Epson;MDL:XP-2200 Series;DES:XP;"
"escpr:et" en "Epson" "ET" "MFG:Epson;MDL:ET-2850 Series;DES:ET;"'''
RECORD = ('=;eth0;IPv4;Epson;Internet Printer;local;printer.local;192.168.50.8;631;'
          '"rp=ipp/print" "ty=EPSON ET-2850 Series" "usb_MFG=EPSON"')


class DiscoveryTests(unittest.TestCase):
    def test_only_local_physical_epson_devices(self):
        records = [RECORD, RECORD, RECORD.replace("eth0", "eth1"),
                   RECORD.replace("50.8", "51.8"), RECORD.replace("50.8", "50.10"),
                   RECORD.replace("EPSON", "Other"), RECORD.replace("ipp/print", "printers/Epson")]
        self.assertEqual(parse_devices("\n".join(records), "eth0", IPv4Network("192.168.50.0/24"),
                                       "192.168.50.10"),
                         [{"host": "printer.local", "ip": "192.168.50.8", "model": "EPSON ET-2850 Series"}])

    def setUp(self):
        self.env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "printer.json"

    @patch("device.identify", return_value=("EPSON ET-2850 Series", None))
    @patch("device.discover", return_value=[{"host": "printer.local"}])
    def test_pin_and_offline_restart(self, discover, identify):
        with patch.dict(os.environ, self.env):
            for _ in range(2):
                self.assertEqual(select("", "", profiles(LIST), self.state),
                                 ("printer.local", "ET-2850 Series", "escpr:et"))
        discover.assert_called_once()
        identify.assert_called_once()

    def test_no_guessing(self):
        with patch.dict(os.environ, self.env):
            for devices in ([], [{}, {}]):
                with patch("device.discover", return_value=devices), self.assertRaises(ValueError):
                    select("", "", profiles(LIST), self.state)
            with self.assertRaises(ValueError):
                select("printer.local", "XP-220", profiles(LIST), self.state)
            self.assertEqual(select("printer.local", "Epson XP2200", profiles(LIST), self.state)[2],
                             "escpr:xp")

    def test_bonjour_uuid(self):
        uuid = "cfe92100-67c4-11d4-a45f-d4808baabbcc"
        record = RECORD + f' "uuid={uuid.upper()}"'

        def parsed(output):
            return parse_devices(output, "eth0", IPv4Network("192.168.50.0/24"), "192.168.50.10")[0].get("uuid")

        self.assertEqual(parsed(record + "\n" + record), uuid)
        self.assertIsNone(parsed(record + "\n" + record.replace("AABBCC", "CCBBAA")))
        self.assertIsNone(parsed(RECORD + ' "UUID=invalid"'))
        self.assertIsNone(parsed(RECORD + ' "UUID=00000000-0000-0000-0000-000000000000"'))
