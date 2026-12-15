import grp
import json
import os
import socket
import socketserver
import subprocess
import sys
from pathlib import Path

from status import STATE, command, validate_name

NAME = STATE.with_name("name.json")
SOCKET = Path("/run/epson-rename.sock")


def current_name():
    configured = os.environ.get("PRINTER_NAME", "Epson Home")
    if NAME.exists():
        saved = json.loads(NAME.read_text())
        if saved["configured"] == configured:
            validate_name(saved["name"])
            return saved["name"]
    return configured


def rename(name):
    if not isinstance(name, str):
        return 400
    validate_name(name)
    previous = current_name()
    temp = NAME.with_suffix(".tmp")
    temp.write_text(json.dumps({"configured": os.environ["PRINTER_NAME"], "name": name}))
    command("lpadmin", "-p", "Epson", "-D", name)
    try:
        temp.replace(NAME)
    except OSError:
        command("lpadmin", "-p", "Epson", "-D", previous)
        raise
    return 200


class Handler(socketserver.StreamRequestHandler):
    timeout = 3

    def handle(self):
        try:
            data = json.loads(self.rfile.readline(1024))
            result = rename(data["name"])
        except (ValueError, KeyError, TypeError):
            result = 400
        except (OSError, subprocess.SubprocessError):
            result = 503
        self.wfile.write(str(result).encode())


def request_rename(name):
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(8)
        channel.connect(str(SOCKET))
        channel.sendall(json.dumps({"name": name}).encode() + b"\n")
        with channel.makefile("rb") as response:
            return int(response.read(3))


if __name__ == "__main__":
    if sys.argv[1:] == ["current"]:
        name = current_name()
        if name == os.environ["PRINTER_NAME"]:
            NAME.unlink(missing_ok=True)
        print(name)
    else:
        SOCKET.unlink(missing_ok=True)
        with socketserver.UnixStreamServer(str(SOCKET), Handler) as server:
            os.chown(SOCKET, 0, grp.getgrnam("nogroup").gr_gid)
            SOCKET.chmod(0o660)
            server.serve_forever()
