import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import device
import status
from test_device import LIST

MODEL = "XP-2200 Series"
UUID = "12345678-1234-5678-9abc-123456789abc"
DISABLED = "printer Epson disabled since Sun Dec 20 21:04:53 2026 -\n\t"
OWNED = DISABLED + device.PAUSE_REASON
UNKNOWN = DISABLED + "reason unknown"
OLD = "192.168.50.25"
NEW = "192.168.50.26"
IDLE = "printer Epson is idle.  enabled since Sunday"
PRINTING = "printer Epson now printing Epson-1.  enabled since Sunday"
MOVE = call("lpadmin", "-p", "Epson", "-v", f"ipp://{NEW}:631/ipp/print?version=1.1")


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "printer.json"
        self.saved = dict(host=OLD, model=MODEL, uuid=UUID)
        device.save_printer(self.saved, self.state)
        env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines())
        for mock in (patch.dict(os.environ, env), patch("builtins.print")):
            mock.start()
            self.addCleanup(mock.stop)

    @patch("device.command", return_value="enabled since")
    def test_watcher_exit_blocks_only_verifiable_targets(self, command):
        with patch("device.STATE", self.state), patch("device.saved_printer", return_value=self.saved):
            device.main("pause")
            self.assertTrue(status.saved_printer(self.state)["blocked"])
            command.assert_any_call("cupsdisable", "-r", device.PAUSE_REASON, "Epson")
            command.reset_mock()
            self.saved.pop("uuid")
            device.main("pause")
            command.assert_not_called()

    @patch("device.command")
    def test_ipp_identity(self, command):
        model = "printer-make-and-model (textWithoutLanguage) = EPSON XP-2200 Series\n"
        for value, expected in [(UUID.upper(), UUID), ("0" * 8 + "-0000-0000-0000-000000000000", None),
                                ("broken", None), ("", None)]:
            command.return_value = model + ("printer-uuid (uri) = urn:uuid:" + value if value else "")
            self.assertEqual(device.identify(OLD), ("EPSON " + MODEL, expected))

    @patch("device.command")
    @patch("device.discover", return_value=[{"ip": OLD}])
    @patch("device.identify", side_effect=[TimeoutError, (MODEL, UUID)] * 2)
    def test_timeout_at_same_endpoint_leaves_queue_and_host_alone(self, identify, discover, command):
        for host in (OLD, "epson.local"):
            saved = dict(self.saved, host=host)
            device.save_printer(saved, self.state)
            with patch("device.printer_ip", return_value=OLD):
                device.recover(self.state)
            self.assertEqual(status.saved_printer(self.state), saved)
        command.assert_not_called()

    @patch("device.command")
    @patch("device.discover", return_value=[{"ip": NEW}])
    @patch("device.identify", side_effect=[TimeoutError, (MODEL, UUID)] * 2)
    def test_move_waits_for_print_to_finish(self, identify, discover, command):
        command.side_effect = [PRINTING + "\n\tWaiting for job to complete.", IDLE, ""]
        device.recover(self.state)
        command.assert_called_once_with("lpstat", "-p", "Epson")
        self.assertEqual(status.saved_printer(self.state), self.saved)
        device.recover(self.state)
        self.assertEqual(command.call_args, MOVE)
        self.assertEqual(status.saved_printer(self.state)["host"], NEW)

    @patch("device.command", return_value=PRINTING + "\n\tThe printer is unreachable at this time.")
    @patch("device.discover", return_value=[{"ip": NEW}])
    @patch("device.identify", side_effect=[TimeoutError, (MODEL, UUID)])
    def test_move_recovers_job_waiting_for_connection(self, identify, discover, command):
        device.recover(self.state)
        self.assertEqual(command.call_args, MOVE)
        self.assertEqual(status.saved_printer(self.state)["host"], NEW)

    @patch("device.command", return_value=IDLE)
    @patch("device.discover", return_value=[{"ip": "192.168.50.27"}, {"ip": NEW}])
    @patch("device.identify", side_effect=[TimeoutError, (MODEL, "other"), (MODEL, UUID)])
    def test_move_survives_restart_and_updates_scanner(self, identify, discover, command):
        device.recover(self.state)
        self.assertEqual(command.call_args_list, [call("lpstat", "-p", "Epson"), MOVE])
        self.assertEqual(device.select(OLD, "", device.profiles(LIST), self.state)[0], NEW)
        with patch("status.saved_printer", return_value=status.saved_printer(self.state)):
            self.assertEqual(status.printer_ip(), NEW)
        self.assertEqual(identify.call_count, 3)

    @patch("device.command")
    @patch("device.discover", return_value=[{"ip": NEW}, {"ip": "192.168.50.27"}])
    @patch("device.identify")
    def test_no_unique_match(self, identify, discover, command):
        for candidate in [UUID, "other", None]:
            identify.side_effect = [TimeoutError, (MODEL, candidate), (MODEL, candidate)]
            device.recover(self.state)
            self.assertEqual(status.saved_printer(self.state), self.saved)
        command.assert_not_called()

    @patch("device.command", side_effect=[IDLE, OSError])
    @patch("device.discover", return_value=[{"ip": NEW}])
    @patch("device.identify", side_effect=[TimeoutError, (MODEL, UUID)])
    def test_queue_failure_keeps_previous_address(self, identify, discover, command):
        with self.assertRaises(OSError):
            device.recover(self.state)
        self.assertEqual(status.saved_printer(self.state), self.saved)

    @patch("device.command")
    @patch("device.discover", return_value=[])
    @patch("device.identify")
    def test_identity_conflict_and_return(self, identify, discover, command):
        for responses, pauses, resumes in [
            (["enabled since", "", OWNED, OWNED, ""], 1, True),
            (["enabled since", "", UNKNOWN, "", OWNED, ""], 2, True),
            ([UNKNOWN, UNKNOWN], 0, False),
            ([DISABLED + "manual", DISABLED + "manual"], 0, False),
            (["enabled since", "", OWNED, DISABLED + "manual " + device.PAUSE_REASON], 1, False),
        ]:
            command.reset_mock()
            command.side_effect = responses
            identify.side_effect = [(MODEL, "other"), (MODEL, UUID)]
            device.recover(self.state)
            self.assertNotIn(call("cupsenable", "Epson"), command.mock_calls)
            with patch("status.saved_printer", return_value=status.saved_printer(self.state)):
                with self.assertRaises(OSError):
                    status.printer_ip()
            device.recover(self.state)
            self.assertEqual(status.saved_printer(self.state), self.saved)
            pause = call("cupsdisable", "-r", device.PAUSE_REASON, "Epson")
            self.assertEqual(command.mock_calls.count(pause), pauses)
            self.assertEqual(call("cupsenable", "Epson") in command.mock_calls, resumes)

    @patch("device.discover", return_value=[])
    @patch("device.identify", side_effect=[(MODEL, None), ("ET-2850", UUID), (MODEL, UUID)])
    def test_legacy_selection_only_learns_matching_identity(self, identify, discover):
        device.save_printer(dict(host=OLD, model=MODEL), self.state)
        for expected in [None, None, UUID]:
            device.recover(self.state)
            self.assertEqual(status.saved_printer(self.state).get("uuid"), expected)
        discover.assert_called_once()

    @patch("device.command")
    @patch("device.discover")
    @patch("device.identify")
    def test_learn_bonjour_then_recover(self, identify, discover, command):
        device.save_printer(dict(host=OLD, model=MODEL), self.state)
        command.return_value = IDLE
        record = {"model": MODEL, "uuid": UUID}
        discover.side_effect = [[dict(record, ip=OLD)], [], [dict(record, ip=NEW)]]
        identify.side_effect = [(MODEL, None), (MODEL, None), TimeoutError, ("EPSON " + MODEL, None)]
        device.recover(self.state)
        expected = dict(self.saved, uuid_source="bonjour")
        self.assertEqual(status.saved_printer(self.state), expected)
        device.recover(self.state)
        command.assert_not_called()
        self.assertEqual(status.saved_printer(self.state), expected)
        device.recover(self.state)
        self.assertEqual(command.call_args_list, [call("lpstat", "-p", "Epson"), MOVE])
        self.assertEqual(status.saved_printer(self.state), dict(expected, configured=OLD, host=NEW))
        self.assertEqual(discover.call_count, 3)

    @patch("device.command")
    @patch("device.discover")
    @patch("device.identify")
    def test_unverified_or_conflicting_bonjour_target(self, identify, discover, command):
        record = {"ip": NEW, "model": MODEL, "uuid": UUID}
        for records, probe in [([record], (MODEL, "other")), ([record], TimeoutError),
                               ([record], ("ET-2850", None)), ([dict(record, model="ET-2850")], (MODEL, None)),
                               ([record, dict(record, ip="192.168.50.27")], (MODEL, None))]:
            with self.subTest(records=records, probe=probe):
                discover.return_value = records
                identify.side_effect = [TimeoutError] + [probe] * len(records)
                device.recover(self.state)
                self.assertEqual(status.saved_printer(self.state), self.saved)
                command.assert_not_called()

    @patch("device.discover")
    @patch("device.identify", return_value=(MODEL, UUID))
    def test_ipp_match_skips_bonjour(self, identify, discover):
        device.recover(self.state)
        discover.assert_not_called()
