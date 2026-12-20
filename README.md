# Epson Home

Share a compatible **Epson network printer** over Wi-Fi with AirPrint and IPP. The Linux host handles Epson’s driver, so phones and laptops can use their built-in print menus. The dashboard shows printer availability, queue status and active job count. Turn on ink estimates or browser scanning if you need them.

![Epson Home dashboard showing example ink readings and scan options](assets/dashboard.png)

## Install with Docker

Use an **x86-64 Linux** host on the same private IPv4 LAN as the printer, with Docker Engine and Compose v2. Leave TCP 631 and 8096 free and allow multicast DNS on UDP 5353. Existing CUPS or Avahi services can interfere with discovery.

**Trusted networks only.** Anyone on the allowed subnet can print, rename the shared printer and use enabled features without a password. Scans travel over HTTP. Keep the ports off the public internet and remove sensitive pages from the glass.

Turn the printer on. With one compatible Epson, run these commands from a new directory.

```sh
curl -fsSLO https://github.com/0libote/epson-home/releases/download/v1.1.0/compose.yaml
docker compose up -d --wait --wait-timeout 240
```

Open **[Epson Home](http://epson-home.local:8096/)** or use the Linux host’s IPv4 address on port 8096. Compose pulls the [published image](https://github.com/0libote/epson-home/pkgs/container/epson-home) without a local build or GitHub login. Scanning and ink reporting default to off.

### Guided setup and multiple printers

For an interactive printer picker, install Git, Python 3.9+ and iproute2 alongside Docker Compose. Use this instead of the two commands above.

```sh
git clone --branch v1.1.0 https://github.com/0libote/epson-home.git
cd epson-home
./setup
```

Choose a discovered printer or enter its IPv4 address, choose a shared name, then select the optional features. One bridge serves one printer. If several appear, unattended setup stops until you choose one. To list devices without starting the service, run `docker compose run --rm --no-deps epson discover`.

### Compatibility

Discovery looks for Epson Bonjour IPP services at `/ipp/print` on port 631. The bridge queries the printer over IPP 1.1 and matches its reported model against the included ESC/P-R profiles. It remembers the selected host and profile across restarts. The printer must accept ESC/P-R jobs. USB-only, IPPS-only and ESC/P-R2-only devices are outside this release.

```sh
docker run --rm ghcr.io/0libote/epson-home:v1.1.0 models
```

The list shows available drivers, not verified hardware. The **XP-2200 Series** has been tested on a physical device. An ET-2850 queue was tested without hardware. Ink reporting depends on the printer’s Web Config layout and supports BK, C, M and Y. Scanning needs an Epson Scan 2 compatible network flatbed.

## Print and scan

- **Print** from a device on the same Wi-Fi. Choose your shared printer (by default **Epson Home @ epson-home**), leaving the original Epson entry alone. For manual setup use `ipp://HOST_IP:631/printers/Epson`. The default is single-sided A4 colour.
- **Dashboard** at `http://HOST_IP:8096/`. The dashboard refreshes every minute while visible. **View jobs** opens CUPS. The queue can accept jobs while the printer is offline.
- **Scan** one A4 page face down to PDF or JPEG in colour or greyscale at 100, 200 or 300 dpi. The bridge keeps no scan archive.
- **Ink** shows estimates from Epson Web Config. An unavailable reading means the page could not be read or parsed. This can vary by firmware. The bridge reads the local printer’s self-signed HTTPS endpoint without certificate verification or login.

This is an independent project.

## Configuration and updates

Create a file named `.env` beside `compose.yaml` to override automatic settings. For example, to select a specific printer and enable both optional features, replace the address below with the printer’s IP. Reserve that address in your router.

```dotenv
EPSON_HOST=192.168.50.25
ENABLE_SCAN=true
SHOW_INK=true
```

On a multi-interface host, set the LAN values explicitly. The default follows the IPv4 multicast route. The guided installer reuses an existing `.env`.

| Setting | Purpose |
| --- | --- |
| LAN_IP | Linux host’s LAN IPv4 address |
| LAN_CIDR | Private subnet allowed to access printing and the dashboard |
| LAN_INTERFACE | Physical or virtual LAN interface for Bonjour discovery |
| EPSON_HOST | Printer IPv4 address or single-label .local hostname |
| EPSON_MODEL | Optional exact profile name from the models command for devices that cannot report a model |
| PRINTER_NAME | Shared display name, defaulting to Epson Home |
| EPSON_IMAGE | Optional image override. Remove it to use the version pinned in Compose. |
| ENABLE_SCAN | Set to true to download Epson Scan 2 with its proprietary network plugin and enable scanning |
| SHOW_INK | Set to true to fetch and expose ink estimates on the dashboard and JSON endpoint |

Apply changes with `docker compose up -d --wait`. To upgrade, replace the Compose file with the one from the new release, run `docker compose pull`, then apply changes. To return to a previous version, restore its Compose file and repeat. Preserve your `.env`.

CUPS keeps finished job metadata for 10 minutes so clients can check the final status. It removes the document when the job ends.

Finish pending jobs first. Restarting drops the temporary print spool. `docker compose down` removes the service and preserves the settings volume. To forget the printer and remove the cached scanner installer, use `docker compose down -v` and clear any explicit printer settings before restarting.

### Printer name and dashboard theme

Anyone on the allowed LAN can rename the printer without a password. On the dashboard, select **Rename** beside the current name, enter a new name and select **Save name**. The bridge updates CUPS without restarting or clearing jobs. The settings volume keeps the name across restarts.

You can also choose a name during guided setup or change `PRINTER_NAME` in `.env` on the Docker host. A changed setting overrides the saved dashboard name on startup. For example, to share the printer as **Study Printer**, set the following value.

```dotenv
PRINTER_NAME="Study Printer"
```

After editing `.env`, finish pending jobs and run `docker compose up -d --wait`. The dashboard and network print menus use the new name. Some devices append `@ epson-home` or retain an old name until you remove and add the printer again. The queue address stays `/printers/Epson`. The default is **Epson Home**. Use up to 50 UTF-8 bytes to leave room for the hostname.

The dashboard opens in dark mode. Use the sun or moon button beside **Refresh** to change themes. Each browser remembers its own choice.

### Address recovery and diagnostics

The bridge restarts the dashboard (including scanning), rename service and printer watcher independently if they exit. Repeated failures back off from one to 30 seconds. When a printer UUID is saved, a watcher failure pauses printing and scanning until the watcher verifies the printer again. Jobs stay in memory and are still lost if the container restarts.

The bridge checks the printer once a minute. It uses the IPP printer UUID when available. For printers such as the XP-2200 that omit it, the bridge uses a unique Bonjour UUID at the same IPv4 address and verifies the advertised model against IPP. After an address change it looks for the saved UUID among Epson devices advertised on the configured LAN. Exactly one match updates the CUPS queue, dashboard and scanner. The recovered address survives restarts without editing `.env`. Changing `EPSON_HOST` selects a new target.

Power on the original printer at its known address after upgrading so the bridge can learn its UUID. Run `docker compose exec epson diagnose` to check which source matched. If the printer lacks a stable UUID or Bonjour discovery is unavailable, reserve its IP in your router. When the bridge detects a conflicting identity, it pauses an enabled queue and blocks scans until the original printer returns. There can be a delay before detection. A queue you paused yourself stays paused during recovery.

Run the following check on the Docker host while the service is running.

```sh
docker compose exec epson diagnose
```

It checks CUPS, dashboard health, Bonjour name resolution, printer identity, driver availability and enabled ink or scanner connections. It never prints or scans a page. A failed check returns exit code 1. Warnings alone return 0. The output includes local network addresses.

If the service cannot start, run a separate check with the same image and settings. This skips the running service checks and leaves the saved selection alone.

```sh
docker compose run --rm --no-deps epson diagnose
```

## Optional local build

From a source checkout, finish pending jobs before switching images.

```sh
docker build -t epson-home:local .
EPSON_IMAGE=epson-home:local docker compose up -d --wait --wait-timeout 240
```

Set `EPSON_IMAGE=epson-home:local` in `.env` to keep using that image on future Compose runs.

## Troubleshooting

- **Missing printer** — check Wi-Fi client isolation and multicast, then run `docker compose exec epson avahi-browse -rt _universal._sub._ipp._tcp`.
- **Unavailable printer** — check power and the address in `.env`. Run `docker compose exec epson lpstat -t` and `docker compose logs --tail 50`. The printer needs IPP 1.1 on TCP 631. Scanning uses TCP 1865 and ink readings use HTTPS on 443.
- **Monitoring** — `GET /health` checks the local queue independently of printer power. `GET /api/status` returns printer state, queue state, active job count and scan availability. The optional ink object uses BK, C, M and Y percentages. Missing keys mean unavailable. Results are cached for ten seconds.

Run `python3 -m unittest` for offline tests. The image includes the Debian ESC/P-R driver. When scanning is enabled the container downloads the checksum-pinned Epson Scan 2 bundle directly from Epson and caches it in the settings volume. Vendor software remains subject to its own terms.
