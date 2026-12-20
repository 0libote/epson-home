import os
import json
from ipaddress import IPv4Address
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs

from rename import current_name, request_rename
from status import printer_ip, status, validate, validate_name

network = validate(os.environ)

address = os.environ["LAN_IP"]
hosts = {f"{address}:8096", "epson-home.local:8096"}
home = Path.home() / ".epsonscan2" / "Network"
home.mkdir(parents=True, exist_ok=True)
busy = Lock()
page = Path(__file__).with_name("index.html").read_bytes()


def configure_scanner():
    ip = printer_ip()
    (home / "epsonscan2.conf").write_text(f"[Network]\n{ip}\n")
    return ip


def scan(ip, mode, dpi):
    return subprocess.check_output([
        "scanimage", "-d", f"epsonscan2:networkscanner:esci2:network:{ip}",
        "--resolution", dpi, "--scan-area", "A4", "--mode", mode, "--format=jpeg",
    ], timeout=150)


def prepare_file(data, dpi, extension):
    from PIL import Image

    with Image.open(BytesIO(data)) as image:
        image.load()
        if extension == "jpg":
            return data
        output = BytesIO()
        image.save(output, "PDF", resolution=int(dpi), quality=92)
        return output.getvalue()


class Handler(BaseHTTPRequestHandler):
    def allowed(self):
        return IPv4Address(self.client_address[0]) in network and self.headers.get("Host") in hosts

    def reply(self, data, mime="text/plain", filename=None):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def scan_error(self, code, outcome):
        self.send_response(code)
        self.send_header("X-Scan-Outcome", outcome)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path == "/":
            return self.reply(page, "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self.reply(json.dumps({**status(), "name": current_name()}).encode(), "application/json")
        if self.path == "/health":
            try:
                subprocess.run(["lpstat", "-p", "Epson"], stdout=subprocess.DEVNULL,
                               check=True, timeout=3)
            except (OSError, subprocess.SubprocessError):
                return self.send_error(503)
            return self.reply(b"OK")
        self.send_error(404)

    def do_POST(self):
        if not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.send_error(403)
        if self.path == "/api/name":
            if self.headers.get("X-Rename") != "1":
                return self.send_error(403)
        elif self.path != "/scan" or os.environ["ENABLE_SCAN"] != "true" or self.headers.get("X-Scan") != "1":
            return self.send_error(403)
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or len(length) > 3:
            return self.send_error(400)
        body = self.rfile.read(int(length))
        if self.path == "/api/name":
            try:
                options = parse_qs(body.decode(), errors="strict")
                name = options["name"][0].strip()
                validate_name(name)
                result = request_rename(name)
            except (ValueError, KeyError):
                return self.send_error(400)
            except OSError:
                return self.send_error(503)
            if result != 200:
                return self.send_error(result)
            return self.reply(json.dumps({"name": name}).encode(), "application/json")
        options = parse_qs(body.decode(errors="replace"))
        mode, dpi, fmt = (options.get(k, [""])[0] for k in ("mode", "dpi", "format"))
        if mode not in ("Color", "Grayscale") or dpi not in ("100", "200", "300") or fmt not in ("pdf", "jpg"):
            return self.send_error(400)
        if not busy.acquire(False):
            return self.send_error(409)
        try:
            try:
                ip = configure_scanner()
            except (OSError, ValueError):
                return self.scan_error(503, "not-started")
            try:
                data = scan(ip, mode, dpi)
            except (OSError, subprocess.SubprocessError):
                return self.scan_error(502, "unknown")
            try:
                data = prepare_file(data, dpi, fmt)
            except (OSError, ValueError):
                return self.scan_error(500, "file-failed")
        finally:
            busy.release()
        self.reply(data, "application/pdf" if fmt == "pdf" else "image/jpeg", "scan." + fmt)


if __name__ == "__main__":
    ThreadingHTTPServer((address, 8096), Handler).serve_forever()
