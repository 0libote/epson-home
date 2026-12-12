import json
import os
import re
import subprocess
import sys
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

from status import command, validate

STATE = Path("/var/lib/epson-home/printer.json")


def network_settings():
    env = os.environ.copy()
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
    for key in ("LAN_IP", "LAN_CIDR", "LAN_INTERFACE"):
        print(env[key])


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
        found[ip] = {"host": host, "ip": ip, "model": tags.get("usb_MDL") or title}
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
    output = command("ipptool", "-tv", "-T", "3", f"ipp://{host}:631/ipp/print",
                     str(Path(__file__).with_name("model.test")))
    match = re.search(r"printer-make-and-model \([^)]+\) = (EPSON [^\r\n]+)", output, re.I)
    if not match:
        raise ValueError("No Epson model reported by IPP. Check EPSON_HOST.")
    return match[1]


def select(host, override, drivers, state=STATE):
    saved = json.loads(state.read_text()) if state.exists() else {}
    if not host:
        host = saved.get("host")
        if not host:
            devices = discover()
            if len(devices) != 1:
                raise ValueError(f"Found {len(devices)} Epson printers. Set EPSON_HOST or run ./setup.")
            host = devices[0]["host"]
    validate({**os.environ, "EPSON_HOST": host})
    model = override or (saved.get("model") if host == saved.get("host") else None) or identify(host)
    profile = drivers.get(model_key(model))
    if not profile:
        raise ValueError(f"No matching ESC/P-R profile for {model!r}. Run the image with 'models'.")
    name, driver = profile
    state.parent.mkdir(parents=True, exist_ok=True)
    temp = state.with_suffix(".tmp")
    temp.write_text(json.dumps({"host": host, "model": name}))
    temp.replace(state)
    return host, name, driver


def main(action):
    if action == "network":
        return network_settings()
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
    else:
        raise ValueError("Expected network, models, discover or select")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (ValueError, OSError, subprocess.SubprocessError, StopIteration, IndexError) as error:
        sys.exit(f"Printer setup failed: {error}. Check LAN settings and printer power.")
