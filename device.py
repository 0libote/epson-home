import json
import os
import re
import subprocess
import sys
import time
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

from status import STATE, command, printer_ip, saved_printer, validate


def network_settings():
    env = {"ENABLE_SCAN": "false", "SHOW_INK": "false", **os.environ}
    if not all(env.get(k) for k in ("LAN_IP", "LAN_CIDR", "LAN_INTERFACE")):
        route = json.loads(command("ip", "-j", "-4", "route", "get", "224.0.0.251"))[0]
        interface = env.get("LAN_INTERFACE") or route["dev"]
        records = json.loads(command("ip", "-j", "-4", "addr", "show", "dev", interface))[0]
        address = env.get("LAN_IP") or (route["prefsrc"] if interface == route["dev"] else None)
        entry = next(a for a in records["addr_info"] if not address or a["local"] == address)
        lan = IPv4Interface(f"{entry['local']}/{entry['prefixlen']}")
        env.update(LAN_INTERFACE=interface, LAN_IP=str(lan.ip),
                   LAN_CIDR=env.get("LAN_CIDR") or str(lan.network))
    validate(env)
    return env


def model_key(model):
    name = re.sub(r"^epson\s+|\s+series$", "", model.strip().lower())
    return re.sub(r"[\s_-]", "", name)


def profiles(listing):
    drivers = {}
    for line in listing.splitlines():
        match = re.match(r'^"(escpr:[^"]+)" .*?;MDL:([^;]+);', line)
        if match:
            drivers[model_key(match[2])] = (match[2], match[1])
    return drivers


def normalize_uuid(value):
    if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value, re.I) and value.strip("0-"):
        return value.lower()


def parse_devices(output, interface, network, local):
    found = {}
    for line in output.splitlines():
        fields = line.split(";", 9)
        if len(fields) != 10 or fields[:3] != ["=", interface, "IPv4"]:
            continue
        hostname, ip, port, txt = fields[6:]
        tags = dict(re.findall(r'"([^"=]+)=([^"]*)"', txt))
        if port != "631" or tags.get("rp", "").strip("/") != "ipp/print":
            continue
        if ip == local or IPv4Address(ip) not in network or "printer-type" in tags:
            continue
        title = tags.get("ty", "")
        if not title.upper().startswith("EPSON ") and tags.get("usb_MFG", "").upper() != "EPSON":
            continue
        host = hostname if re.fullmatch(r"[a-zA-Z0-9-]{1,63}\.local", hostname, re.I) else ip
        device = found.setdefault(ip, {"host": host, "ip": ip, "model": tags.get("usb_MDL") or title})
        for value in re.findall(r'"UUID=([^"]*)"', txt, re.I):
            uuid = normalize_uuid(value)
            if uuid:
                device["uuid"] = uuid if device.get("uuid", uuid) == uuid else None
    return list(found.values())


def discover():
    # Avahi's --terminate can finish before a sleeping printer answers the first query.
    browse = subprocess.run(["timeout", "-s", "INT", "6", "avahi-browse", "-rp", "_ipp._tcp"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", timeout=10)
    if browse.returncode not in (0, 124):
        raise ValueError(browse.stderr.strip() or "Avahi discovery failed")
    return parse_devices(browse.stdout, os.environ["LAN_INTERFACE"], IPv4Network(os.environ["LAN_CIDR"]),
                         os.environ["LAN_IP"])


def identify(host):
    ip = printer_ip(host)
    output = command("ipptool", "-tv", "-T", "3", f"ipp://{ip}:631/ipp/print",
                     str(Path(__file__).with_name("model.test")))
    match = re.search(r"printer-make-and-model \([^)]+\) = (EPSON [^\r\n]+)", output, re.I)
    if not match:
        raise ValueError("No Epson model reported by IPP. Check EPSON_HOST.")
    uuid = re.search(r"printer-uuid \(uri\) = urn:uuid:(\S+)", output, re.I)
    return match[1], normalize_uuid(uuid[1]) if uuid else None


def bonjour_uuid(devices, ip, model):
    for device in devices:
        uuid = device.get("uuid")
        if device["ip"] == ip and uuid and model_key(device["model"]) == model_key(model):
            if sum(other.get("uuid") == uuid for other in devices) == 1:
                return uuid


def save_printer(saved, state):
    state.parent.mkdir(parents=True, exist_ok=True)
    temp = state.with_suffix(".tmp")
    temp.write_text(json.dumps(saved))
    temp.replace(state)


def target(host, state=STATE):
    saved = saved_printer(state)
    if host and host != saved.get("configured", saved.get("host")):
        saved = {}
    host = saved.get("host") or host
    if not host:
        devices = discover()
        if len(devices) != 1:
            raise ValueError(f"Found {len(devices)} Epson printers. Set EPSON_HOST or run ./setup.")
        host = devices[0]["host"]
    validate({**os.environ, "EPSON_HOST": host})
    return host, saved


def select(host, override, drivers, state=STATE):
    host, saved = target(host, state)
    model = override or saved.get("model")
    if not model:
        model, saved["uuid"] = identify(host)
    profile = drivers.get(model_key(model))
    if not profile:
        raise ValueError(f"No matching ESC/P-R profile for {model!r}. Run the image with 'models'.")
    name, driver = profile
    saved.update(host=host, model=name)
    save_printer(saved, state)
    return host, name, driver


PROBE_ERRORS = (OSError, ValueError, subprocess.SubprocessError)
PAUSE_REASON = "Epson Home printer identity changed"


def find_printer(identity, expected_model, devices):
    matches = []
    for candidate in devices:
        try:
            model, uuid = identify(candidate["ip"])
        except PROBE_ERRORS:
            continue
        if not uuid and model_key(model) == model_key(expected_model):
            uuid = bonjour_uuid(devices, candidate["ip"], model)
        if uuid == identity:
            matches.append(candidate["ip"])
    return matches[0] if len(matches) == 1 else None


def pause_reason():
    queue = command("lpstat", "-p", "Epson", "-l")
    header, _, reason = queue.partition("\n")
    if header.startswith("printer Epson disabled since "):
        return reason.strip()


def block_printer(saved, state):
    if not saved.get("blocked"):
        saved["blocked"] = True
        save_printer(saved, state)
        print("Waiting to verify the saved printer identity.", flush=True)
    if "enabled since" in command("lpstat", "-p", "Epson").partition("\n")[0]:
        command("cupsdisable", "-r", PAUSE_REASON, "Epson")
        # Stopping an active job can erase the reason. Only repair our own fresh pause.
        if pause_reason() == "reason unknown":
            command("cupsdisable", "-r", PAUSE_REASON, "Epson")


def can_retarget():
    queue = command("lpstat", "-p", "Epson")
    if queue.startswith(("printer Epson is idle.", "printer Epson disabled since")):
        return True
    # CUPS reports a processing job even while the IPP backend is still trying to connect.
    return queue.partition("\n")[2].strip() in {
        "Unable to locate printer.",
        "Connecting to printer.",
        "The printer may not exist or is unavailable at this time.",
        "The printer is unreachable at this time.",
    }


def recover(state=STATE):
    saved = saved_printer(state)
    host = saved["host"]
    identity = saved.get("uuid")
    devices = None
    ip = None
    conflict = True
    try:
        ip = printer_ip(host)
        model, current = identify(ip)
    except PROBE_ERRORS as error:
        model, current = None, None
        conflict = isinstance(error, ValueError)

    if model and not current and model_key(model) == model_key(saved["model"]):
        devices = discover()
        current = bonjour_uuid(devices, ip, model)
        if not current and saved.get("uuid_source") == "bonjour":
            # A missed multicast reply alone does not establish an identity conflict.
            conflict = False
        if current and not identity:
            saved["uuid_source"] = "bonjour"

    if not identity:
        if current and model_key(model) == model_key(saved["model"]):
            save_printer({**saved, "uuid": current}, state)
        return
    if current != identity:
        if conflict or saved.get("blocked"):
            block_printer(saved, state)
        if devices is None:
            devices = discover()
        address = find_printer(identity, saved["model"], devices)
        if not address:
            return
        if address != ip:
            if not can_retarget():
                return
            command("lpadmin", "-p", "Epson", "-v", f"ipp://{address}:631/ipp/print?version=1.1")
            saved.setdefault("configured", host)
            saved["host"] = address
            save_printer(saved, state)
            print(f"Recovered Epson printer at {address}", flush=True)
    if saved.pop("blocked", False):
        if pause_reason() == PAUSE_REASON:
            command("cupsenable", "Epson")
        save_printer(saved, state)


def watch():
    while True:
        try:
            recover()
        except PROBE_ERRORS as error:
            print(f"Printer recovery failed. Retrying in one minute. {error}", file=sys.stderr)
        time.sleep(60)


def main(action):
    if action == "network":
        env = network_settings()
        for key in ("LAN_IP", "LAN_CIDR", "LAN_INTERFACE"):
            print(env[key])
        return
    if action == "pause":
        saved = saved_printer()
        if saved.get("uuid"):
            block_printer(saved, STATE)
        return
    if action == "watch":
        return watch()
    drivers = profiles(command("/usr/lib/cups/driver/escpr", "list"))
    if action == "models":
        for name, _ in sorted(drivers.values()):
            print(name)
    elif action == "discover":
        devices = discover()
        for device in devices:
            device["profile"] = drivers.get(model_key(device["model"]), (None,))[0]
        print(json.dumps(devices))
    elif action == "select":
        print(*select(os.getenv("EPSON_HOST"), os.getenv("EPSON_MODEL"), drivers), sep="\n")
        if saved_printer().get("blocked"):
            print(PAUSE_REASON)
    else:
        raise ValueError("Expected network, models, discover, select, pause or watch")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (ValueError, OSError, subprocess.SubprocessError, StopIteration, IndexError) as error:
        sys.exit(f"Printer setup failed: {error}. Check LAN settings and printer power.")
