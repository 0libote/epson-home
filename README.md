# Epson Home

Share an **Epson XP-2200** over Wi-Fi with AirPrint and IPP. The Linux host handles Epson’s driver, so phones and laptops can use their built-in print menus. The dashboard shows printer availability, queue status and active job count. Turn on ink estimates or browser scanning if you need them.

![Epson Home dashboard showing example ink readings and scan options](assets/dashboard.png)

## Install

Use a dedicated **x86-64 Linux** host or VM on the same private IPv4 subnet as the printer. Install Git, Python 3.9+, iproute2 and Docker Engine with Compose v2 supporting `up --wait`. Your account needs permission to run Docker. Leave TCP 631 and 8096 free and allow multicast DNS on UDP 5353. An existing CUPS or Avahi service can conflict.

```sh
git clone https://github.com/0libote/epson-home.git
cd epson-home
./setup
```

Enter the printer’s IPv4 address from your router. Setup detects the host address, interface and subnet, then asks about scanning and ink reporting. Both default to off. Confirm the network before starting. The first build downloads the drivers. Setup prints the dashboard URL when the service is ready.

**Use a trusted LAN only.** Anyone on that subnet can print and use enabled features without a password. Scans travel over plain HTTP. Anyone with access can scan whatever is on the glass. Keep the ports off the public internet and remove sensitive pages promptly.

## Print and scan

- **Print** from a device on the same Wi-Fi. Choose **Epson Home @ epson-home**, leaving the original Epson entry alone. For manual setup use `ipp://HOST_IP:631/printers/Epson`. The default is single-sided A4 colour.
- **Dashboard** at `http://HOST_IP:8096/`. The dashboard refreshes every minute while visible. **View jobs** opens CUPS. The queue can accept jobs while the printer is offline.
- **Scan** one A4 page face down to PDF or JPEG in colour or greyscale at 100, 200 or 300 dpi. The bridge keeps no scan archive.
- **Ink** shows estimates from Epson Web Config. An unavailable reading means the page could not be read or parsed. This can vary by firmware. The bridge reads the local printer’s self-signed HTTPS endpoint without certificate verification or login.

Only the XP-2200 series has been tested. Other models may need a different print driver, scanner backend or ink parser. This is an independent project.

## Configuration and updates

For manual installation copy `.env.example` to `.env`, replace the example network values and run `docker compose up -d --build --wait`. Setup reuses an existing `.env`. Reserve both addresses in your router or use the printer’s mDNS name for `EPSON_HOST`.

| Setting | Purpose |
| --- | --- |
| LAN_IP | Linux host’s LAN IPv4 address |
| LAN_CIDR | Private subnet allowed to access printing and the dashboard |
| LAN_INTERFACE | Physical or virtual LAN interface for Bonjour discovery |
| EPSON_HOST | XP-2200 IPv4 address or single-label .local hostname |
| ENABLE_SCAN | Set to true to download Epson Scan 2 with its proprietary network plugin and enable scanning |
| SHOW_INK | Set to true to fetch and expose ink estimates on the dashboard and JSON endpoint |

After editing settings run `./setup`. To update run `git pull --ff-only` then `./setup`. To remove the service run `docker compose down`. Finish any pending jobs first. The print spool is temporary and restarting drops pending jobs.

## Troubleshooting

- **Missing printer** — check Wi-Fi client isolation and multicast, then run `docker compose exec epson avahi-browse -rt _universal._sub._ipp._tcp`.
- **Unavailable printer** — check power and the address in `.env`. Run `docker compose exec epson lpstat -t` and `docker compose logs --tail 50`. The printer needs IPP 1.1 on TCP 631. Scanning uses TCP 1865 and ink readings use HTTPS on 443.
- **Monitoring** — `GET /health` checks the local queue independently of printer power. `GET /api/status` returns printer state, queue state, active job count and scan availability. The optional ink object uses BK, C, M and Y percentages. Missing keys mean unavailable. Results are cached for ten seconds.

Run `python3 -m unittest` for offline tests. The Docker build fetches the ESC/P-R package from Debian and optional scanner software from Epson with pinned checksums. Vendor software remains subject to its own terms.
