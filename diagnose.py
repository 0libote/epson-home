#!/usr/bin/env python3
import os
import socket
import sys
from http.client import HTTPConnection, HTTPException

from device import PROBE_ERRORS, bonjour_uuid, discover, identify, model_key, network_settings, profiles, target
from status import command, printer_ip, read_ink


def dashboard():
    connection = HTTPConnection(os.environ["LAN_IP"], 8096, timeout=5)
    try:
        connection.request("GET", "/health")
        return connection.getresponse().status == 200
    finally:
        connection.close()


def diagnose(preflight=False):
    failures = []

    def check(label, probe, hint):
        try:
            result = probe()
        except (*PROBE_ERRORS, HTTPException):
            result = None
        if result:
            print(f"OK    {label}" + (f" — {result}" if isinstance(result, str) else ""))
        else:
            failures.append(label)
            print(f"FAIL  {label} — {hint}")
        return result

    env = network_settings()
    os.environ.update(env)
    print(f"LAN   {env['LAN_IP']} on {env['LAN_INTERFACE']} ({env['LAN_CIDR']})")
    if not preflight:
        check("CUPS queue", lambda: "Epson accepting requests" in command("lpstat", "-a", "Epson")
              and "enabled since" in command("lpstat", "-p", "Epson"),
              "Check lpstat -p Epson and the printer identity before resuming jobs.")
        check("Dashboard", dashboard, "Check the container logs and port 8096.")
        check("Bonjour", lambda: env["LAN_IP"] in command("avahi-resolve", "-4", "-n", "epson-home.local").split(),
              "Check Avahi, UDP 5353 and conflicting hostnames.")

    host, saved = target(env.get("EPSON_HOST"))
    ip = check(f"Address for {host}", lambda: printer_ip(host), "Check EPSON_HOST and LAN_CIDR.")
    if not ip:
        return 1
    identity = check("Printer IPP", lambda: identify(ip), "Check power, TCP 631 and EPSON_HOST.")
    if not identity:
        return 1
    model, uuid = identity
    source = "IPP"
    if not uuid:
        source = "Bonjour"
        uuid = bonjour_uuid(discover(), ip, model)
    if saved.get("uuid") and uuid != saved["uuid"]:
        print("FAIL  Printer UUID differs or is missing. Check the selected printer before printing.")
        return 1
    if saved.get("uuid"):
        print(f"OK    {source} printer UUID matches the saved device")
    elif uuid:
        print("WARN  Printer UUID available but not yet saved. Check the selected model.")
    else:
        print("WARN  No printer UUID. Reserve its IP in the router.")
    profile = env.get("EPSON_MODEL") or saved.get("model") or model
    check(f"ESC/P-R profile {profile!r}",
          lambda: model_key(profile) in profiles(command("/usr/lib/cups/driver/escpr", "list")),
          "Run the models command and check EPSON_MODEL.")
    if env["SHOW_INK"] == "true":
        check("Ink readings", lambda: read_ink(ip), "Check Epson Web Config on HTTPS port 443.")
    if env["ENABLE_SCAN"] == "true":
        def scanner():
            with socket.create_connection((ip, 1865), timeout=3):
                return True
        check("Scanner port", scanner, "Check network scanning and TCP 1865.")
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(diagnose("--preflight" in sys.argv))
    except (*PROBE_ERRORS, KeyError, StopIteration, IndexError) as error:
        sys.exit(f"FAIL  Check LAN settings, saved printer and discovery. {error}")
