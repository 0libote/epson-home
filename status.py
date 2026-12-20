import json
import os
import re
import socket
import ssl
import subprocess
import time
from http.client import HTTPException, HTTPSConnection
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from threading import Lock


def validate_name(name):
    # Leave room for the CUPS suffix " @ epson-home" in the 63-byte Bonjour label.
    if not name.isprintable() or not name.strip() or name != name.strip() or len(name.encode()) > 50:
        raise ValueError("PRINTER_NAME must be printable, without surrounding spaces, and at most 50 UTF-8 bytes.")


def validate(env):
    validate_name(env.get("PRINTER_NAME", "Epson Home"))
    network = IPv4Network(env["LAN_CIDR"])
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not any(network.subnet_of(IPv4Network(block)) for block in private):
        raise ValueError("LAN_CIDR must be a private IPv4 network")
    if IPv4Address(env["LAN_IP"]) not in network:
        raise ValueError("LAN_IP must be inside LAN_CIDR")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", env["LAN_INTERFACE"]):
        raise ValueError("Invalid LAN_INTERFACE")
    host = env.get("EPSON_HOST") or env["LAN_IP"]
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,63}\.local", host, re.I):
        if IPv4Address(host) not in network:
            raise ValueError("Printer must be on the configured LAN")
    for flag in ("SHOW_INK", "ENABLE_SCAN"):
        if env[flag] not in ("true", "false"):
            raise ValueError(f"{flag} must be true or false")
    return network


STATE = Path("/var/lib/epson-home/printer.json")


def saved_printer(state=STATE):
    return json.loads(state.read_text()) if state.exists() else {}


def printer_ip(host=None):
    if not host:
        saved = saved_printer()
        if saved.get("blocked"):
            raise OSError("Printer identity changed")
        host = saved.get("host") or os.environ["EPSON_HOST"]
    ip = socket.gethostbyname(host)
    if ip == os.environ["LAN_IP"] or IPv4Address(ip) not in IPv4Network(os.environ["LAN_CIDR"]):
        raise OSError("Printer resolved outside LAN")
    return ip


def parse_ink(html):
    levels = {}
    for tank in re.findall(r"""<li class=['"]tank['"]>(.*?)</li>""", html, re.S):
        color = re.search(r"""class=['"]clrname['"]>\s*(BK|C|M|Y)\s*<""", tank)
        level = re.search(r"0%,\s*#[a-fA-F0-9]{6}\s+(\d{1,3})%", tank)
        if color and level and int(level[1]) <= 100:
            levels[color[1]] = int(level[1])
    return levels


def read_ink(ip):
    # Web Config uses a self-signed certificate. Fetch one fixed page without credentials or redirects.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = HTTPSConnection(ip, timeout=3, context=context)
    try:
        connection.request("GET", "/PRESENTATION/ADVANCED/INFO_PRTINFO/TOP")
        response = connection.getresponse()
        if response.status == 200:
            return parse_ink(response.read(65536).decode(errors="replace"))
    finally:
        connection.close()
    return {}


def command(*args):
    return subprocess.check_output(args, timeout=5, text=True, errors="replace",
                                   env={**os.environ, "LC_ALL": "C"})


PRINTER_REASONS = {
    "media-jam": "Paper jam",
    "cover-open": "Cover open",
    "door-open": "Door open",
    "media-empty": "Out of paper",
    "media-needed": "Load paper",
    "input-tray-missing": "Paper tray missing",
    "marker-supply-empty": "Out of ink",
    "output-area-full": "Output tray full",
}


def printer_status(ip):
    output = command("ipptool", "-tv", "-T", "3", f"ipp://{ip}/ipp/print",
                     str(Path(__file__).with_name("printer.test")))
    reasons = re.search(r"printer-state-reasons \((?:1setOf )?keyword\) = (.+)", output)
    if reasons:
        active = {re.sub(r"-(error|warning|report)$", "", value.strip())
                  for value in reasons[1].split(",")}
        for reason, label in PRINTER_REASONS.items():
            if reason in active:
                return label
    match = re.search(r"printer-state \(enum\) = (idle|processing|stopped)", output)
    if "printer-is-accepting-jobs (boolean) = false" in output:
        return "Not accepting jobs"
    return {"idle": "Idle", "processing": "Printing", "stopped": "Stopped"}[match[1]] if match else "Online"


def snapshot():
    result = {"model": os.environ.get("EPSON_MODEL"),
              "printer": "Unreachable", "queue": "Unavailable", "jobs": None,
              "scan": os.environ["ENABLE_SCAN"] == "true"}
    try:
        queue = command("lpstat", "-p", "Epson", "-a", "Epson", "-o", "Epson")
        accepting = "Epson accepting requests" in queue and "enabled since" in queue
        result["queue"] = "Accepting jobs" if accepting else "Paused"
        result["jobs"] = sum(line.startswith("Epson-") for line in queue.splitlines())
    except (OSError, subprocess.SubprocessError):
        pass
    if os.environ["SHOW_INK"] == "true":
        result["ink"] = {}
    try:
        ip = printer_ip()
        result["printer"] = printer_status(ip)
        if "ink" in result:
            result["ink"] = read_ink(ip)
    except (OSError, HTTPException, subprocess.SubprocessError):
        pass
    return result


lock = Lock()
cached = None
expires = 0


def status():
    global cached, expires
    with lock:
        if time.monotonic() >= expires:
            cached = snapshot()
            cached["checked_at"] = time.time()
            expires = time.monotonic() + 10
        return cached


if __name__ == "__main__":
    validate(os.environ)
