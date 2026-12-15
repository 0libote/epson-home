import os
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import rename


class RenameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for mock in (patch.dict(os.environ, PRINTER_NAME="Original"),
                     patch.multiple(rename, NAME=root / "name.json", SOCKET=root / "sock")):
            mock.start()
            self.addCleanup(mock.stop)
        server = socketserver.UnixStreamServer(str(rename.SOCKET), rename.Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    @patch("rename.command")
    def test_rename_and_config_override(self, command):
        self.assertEqual(rename.current_name(), "Original")
        name = "Mia's Office #2"
        self.assertEqual(rename.request_rename(name), 200)
        command.assert_called_once_with("lpadmin", "-p", "Epson", "-D", name)
        self.assertEqual(rename.current_name(), name)
        self.assertEqual(rename.request_rename("Study"), 200)
        self.assertEqual(rename.current_name(), "Study")
        os.environ["PRINTER_NAME"] = "New setting"
        self.assertEqual(rename.current_name(), "New setting")

    @patch("rename.command")
    def test_rejected_changes(self, command):
        self.assertEqual(rename.request_rename("é" * 26), 400)
        self.assertEqual(rename.request_rename("Name\nOther"), 400)
        self.assertEqual(rename.current_name(), "Original")
        command.assert_not_called()

    @patch("rename.command", side_effect=TimeoutError)
    def test_cups_failure_does_not_save(self, command):
        self.assertEqual(rename.request_rename("Study"), 503)
        self.assertEqual(rename.current_name(), "Original")
