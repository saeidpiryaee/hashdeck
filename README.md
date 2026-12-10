# HashDeck

[![Build](https://github.com/saeidpiryaee/hashdeck/actions/workflows/build.yml/badge.svg)](https://github.com/saeidpiryaee/hashdeck/actions/workflows/build.yml)
[![Release](https://img.shields.io/github/v/release/saeidpiryaee/hashdeck)](https://github.com/saeidpiryaee/hashdeck/releases/latest)
[![License](https://img.shields.io/github/license/saeidpiryaee/hashdeck)](LICENSE)

**Find every miner on your LAN, watch its hash boards, and change pool settings on the whole fleet at once — from one friendly local web app.**

HashDeck is a local, browser-based control panel for mixed mining farms. It scans your subnet, detects **Antminer**, **Whatsminer**, **AvalonMiner** and **Innosilicon** rigs, shows live hashboard temperatures, fans, power and hashrate, and pushes the same pool URL and a unique worker name to every selected miner.

I built HashDeck after spending too many evenings opening miner web pages one by one: copying the same pool URL, typing a different worker name, saving, waiting, and repeating twenty or thirty times. A single typo could leave a rig hashing to the wrong account for days. HashDeck turns that chore into one scan, one form and one confirmation list, then keeps the whole fleet visible so a hot board or a stopped fan does not go unnoticed.

![HashDeck dashboard](docs/screenshot.jpg)

## Why it exists

- **No more one-by-one configuration.** Select the miners, type the pool and worker base once, press one button. HashDeck fills all three pool slots on every rig.
- **No more guessing which rig is which.** The inventory shows IP, vendor, model, firmware, current pool, worker and write capability.
- **No more silent failures.** Every write is read back from the miner where the firmware allows it. A “success” that did not change the pool is reported as a failure.
- **No more surprise hot boards.** Live telemetry shows per-board temperatures, chip temperatures, fan speeds, power, uptime and efficiency, with colour-coded alerts.
- **No cloud, no account, no telemetry.** Credentials stay in your browser session; the server keeps them only in memory while a job runs.

## Features

- **Automatic subnet discovery** across the ports miners actually use: `80`, `4028`, `4433` and `8443`.
- **Four vendor families** in one inventory, with separate configuration cards so you cannot mix Antminer and Whatsminer credentials or profiles.
- **Bulk pool and worker updates**:
  - all 3 pool slots per miner
  - same pool URL and password
  - sequential, unique worker names such as `saeed.001`, `saeed.002`, …
  - custom starting number by typing `saeed.011` or setting **Start at**
  - templates for per-rig names: `{ip}`, `{last}`, `{octet3}`, `{model}`, `{index}`, `{vendor}`
- **Live telemetry** every 30 seconds:
  - total hashrate
  - per-hashboard board and chip temperatures
  - per-board hash rate, chip count and hardware errors when reported
  - fan RPM
  - power draw and J/TH efficiency
  - uptime
  - automatic warnings for hot boards, stopped fans, zero hashrate and dead boards
- **Miner detail view** with boards, fans, power, pools and alerts. Click any row or its **↗** button to open that miner's own web page in a new tab.
- **Vendor filters, search and sorting** by IP, model, hashrate or status.
- **Confirmation before changes** with the exact IP → worker mapping and a per-miner result list afterwards.
- **JSON export** of the current fleet snapshot for asset tracking or spreadsheets.
- **No terminal required** in the packaged builds; double-click launchers are included for Linux, Windows and macOS.

## Supported miners

| Brand | Reads | Pool writes | Write verification |
| --- | --- | --- | --- |
| **Antminer** (Bitmain) | Stock HTTP Digest CGI + cgminer `4028` fallback | `POST /cgi-bin/set_miner_conf.cgi` | Re-reads the miner configuration |
| **Whatsminer** (MicroBT) | API v2 `4028`, API v3 `4433` | Encrypted API v2/v3; LuCI web-UI fallback | Re-reads live pools; silent no-ops are failures |
| **AvalonMiner** (Canaan) | cgminer `4028` (`summary`, `estats`, `pools`) | HTTPS `8443` REST, legacy `setpool` fallback | Verifies saved pools, then reboots |
| **Innosilicon** | Web REST `/api/getAll`; cgminer fallback | `/api/updatePools` + `restartCgMiner` | Re-reads the pool list |

### A note on AvalonMiner and Innosilicon support

Antminer and Whatsminer support was developed and confirmed against real hardware on a live LAN. AvalonMiner and Innosilicon support is implemented from the vendors' documented local APIs and is covered by automated mock tests, but it has **not yet been verified on physical Avalon or Innosilicon units**. The code reads before it writes, verifies after it writes, and never reports a change that the miner did not confirm. If a firmware variant behaves differently, open an issue with the model, firmware version and the error shown in HashDeck.

## Download and run

The easiest option is a packaged build from the **[latest release](https://github.com/saeidpiryaee/hashdeck/releases/latest)**. Each build embeds Python and its dependencies, so the user does not need to install anything.

### Windows

1. Download `HashDeck-windows.zip` and unzip it anywhere.
2. Double-click **`Start HashDeck.vbs`** for a silent launch, or **`HashDeck.exe`**.
3. Your browser opens `http://127.0.0.1:8787` automatically.

Windows SmartScreen may warn about an unsigned build. Choose **More info → Run anyway**, or build it yourself from source.

### macOS

1. Download `HashDeck-macos.zip` and unzip it.
2. Double-click **`Start HashDeck.command`** (or the `HashDeck` binary).
3. If macOS blocks the first launch, right-click the file, choose **Open**, then confirm.

### Linux

1. Download `HashDeck-linux.tar.gz` and extract it.
2. Run `./HashDeck`, or double-click **`HashDeck.desktop`** after allowing it to launch.
3. To add HashDeck to your application menu and desktop, run `./install-linux-shortcut.sh` once.
4. If your desktop refuses the shortcut, run `./start.sh` once from a terminal.

The app binds to `127.0.0.1:8787` only. It is a local management tool, not a public web service.

## Run from source

Requires **Python 3.10 or newer**.

### Linux

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip
cd hashdeck
chmod +x start.sh
./start.sh
```

`start.sh` creates `.venv`, installs the dependencies and opens the browser. It also runs a packaged `HashDeck` binary if one sits next to it.

### macOS

```bash
cd hashdeck
chmod +x "Start HashDeck.command"
./"Start HashDeck.command"
```

### Windows

Double-click **`Start HashDeck.bat`**. It creates `.venv`, installs the dependencies and starts HashDeck without leaving a console window when `pythonw.exe` is available.

If Python is missing, install it from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH** during setup.

### Manual start (any OS)

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:8787> if the browser does not open by itself.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `HASHDECK_PORT` | `8787` | Local web-UI port |
| `HASHDECK_HOST` | `127.0.0.1` | Bind address. Keep it on localhost unless you really need remote access |
| `HASHDECK_NO_BROWSER` | unset | Set to `1` to skip auto-opening the browser |
| `PYTHON` | `python3` | Interpreter used by the shell launchers |

If the port is already in use, HashDeck refuses to start and tells you how to find the old process. A packaged build simply opens the copy that is already running.

## Using HashDeck

1. **Open Credentials** (gear icon, top right).
   - **Antminer:** user `root`; password `root` or `toor`. HashDeck tries the entered password plus both common defaults.
   - **Whatsminer:** `admin` / `admin` by default. API v3 also tries the `super` account as a fallback.
   - **AvalonMiner:** web login, factory default `admin` / `admin`.
   - **Innosilicon:** web login, factory default `admin` / `admin`.
2. **Pick the subnet.** HashDeck pre-fills the recommended physical LAN CIDR. The pill in the header shows the interface and address it detected.
3. **Scan network.** The inventory fills as hosts answer.
4. **Select miners** with the checkboxes or **Select all**. Use the vendor filters and search box to narrow the list. Click a row or **↗** to open the miner's own page.
5. **Fill in the vendor card** you want to update:
   - Pool URL, for example `stratum+tcp://pool.example.com:3333`
   - Worker base, for example `saeed`
   - Optional **Start at** number
   - Pool password (defaults to `x`)
6. **Update selected** or **All \<brand\>**.
7. Review the confirmation list — it shows the exact IP → worker mapping and confirms that all 3 slots will be written.
8. Watch the per-miner results. Green means the miner confirmed the change. The result list is the source of truth.

### Worker numbering

- Targets are always ordered by IP address, so the mapping is predictable.
- A plain name is numbered: `saeed` → `saeed.001`, `saeed.002`, … (three digits, growing past 999).
- A name ending in a number sets the start: `saeed.011` starts at 11.
- The same generated worker is written to **all 3 pool slots** on that miner, together with the same pool URL and password. The next miner gets the next number.
- Templates are rendered per miner. If a template would produce the same name twice, HashDeck refuses the deployment and asks for a unique token such as `{last}`.

### Worker template tokens

| Token | Value | Example |
| --- | --- | --- |
| `{ip}` | Full IPv4 address | `192.168.1.21` |
| `{last}` | Last IPv4 octet | `21` |
| `{octet3}` | Third IPv4 octet | `1` |
| `{model}` | Slugged model name | `s19k-pro` |
| `{index}` | Sequence number, starting at **Start at** | `1` |
| `{vendor}` | Vendor key | `antminer`, `whatsminer`, `avalon`, `innosilicon` |

## Monitoring and alerts

HashDeck reads telemetry only; it does not change fan curves, overclocking, voltage or operation mode.

- **Live mode** refreshes all online miners every 30 seconds. Toggle it with the **Live · 30s** pill in the header.
- The **Health** column shows total hashrate, maximum board/chip temperature and fan/alert status.
- Click the small bar-chart button on any row to open the **Telemetry** dialog:
  - boards with chip temperature, hash rate, chip count and hardware errors
  - fan RPM
  - power, uptime and J/TH efficiency
  - all three pool slots
  - warnings such as “Board 2 is 83.0 °C — above the safe limit.”
- **Refresh telemetry** in the dialog re-reads only that miner.
- Thresholds are deliberately conservative: chip temperatures warn at 80 °C and become critical at 90 °C; board temperatures warn at 70 °C and become critical at 82 °C. A fan reporting 0 RPM and a board reporting 0 chips raise alerts.

## Vendor notes

### Antminer

HashDeck uses the stock Bitmain HTTP CGI API with Digest authentication:

- `GET /cgi-bin/miner_type.cgi`
- `GET /cgi-bin/get_system_info.cgi`
- `GET /cgi-bin/get_miner_conf.cgi`
- `POST /cgi-bin/set_miner_conf.cgi`

Only the `pools` array is posted. Operation mode, fan control, hash-rate percentage and other non-pool settings are preserved. A cgminer fallback on port `4028` identifies miners whose web login is hidden behind a generic `401` page.

### Whatsminer

Two protocol generations are supported:

- **API v2 on TCP 4028** — `get_token` + MD5-crypt token, AES-256-ECB encrypted `update_pools`.
- **API v3 on TCP 4433** — salt from `get.device.info`, per-command SHA-256 token, encrypted `set.miner.pools`.

Important Whatsminer prerequisites:

- **Write access should be enabled.** On many firmwares this is an API/write-permission setting managed with **WhatsminerTool**.
- **The stock `admin/admin` password may not be enough.** Privileged Whatsminer commands often require the admin password to be changed through WhatsminerTool. Follow MicroBT's current tool guidance for your firmware.
- HashDeck verifies every Whatsminer write by re-reading the live pool list. A code-0 response that did not change the pools is reported as a failure.
- If the API write switch is off, HashDeck falls back to the miner's own LuCI web UI, saves the pool form and restarts mining. The fallback is confirmed by re-reading the pools over the API. Expect a brief hashing interruption.
- If both the API and the web UI are denied, the miner's real error is shown in the result list.

### AvalonMiner

- Reads use the cgminer-style API on port `4028` (`version`, `summary`, `estats`, `pools`).
- Writes prefer the authenticated HTTPS REST API on port `8443` (`/api/v1/token`, `/api/v1/pools`).
- Older firmware falls back to the legacy `setpool|user,pass,slot,url,worker,password` command.
- Avalon saves pool changes and applies them on the next start, so HashDeck verifies the saved values first and then reboots the miner. **Mining stops for a short time during that reboot.**

### Innosilicon

- Reads prefer the web REST API on port `80`: `/api/auth`, then Bearer-authenticated `/api/getAll`.
- Writes use `/api/updatePools` with `Pool1`/`UserName1`/`Password1` … for all three slots.
- If the firmware needs it, HashDeck calls `/api/restartCgMiner` and re-reads the pools.
- Very old Innosilicon firmware that only exposes cgminer on `4028` is detected read-only with a clear explanation.

## Safety and privacy

- Pool changes take effect immediately on Whatsminer and after an apply cycle on Antminer. Avalon reboots. Expect a brief hashing interruption.
- **Always test on one miner before pressing All.**
- The web UI has no login of its own. It binds to `127.0.0.1` by default for that reason. Do not expose it to an untrusted network with `HASHDECK_HOST=0.0.0.0`.
- Credentials are kept in the browser tab's `sessionStorage`; the server keeps them only in memory while a job runs and never writes them to disk.
- Miner management traffic is unencrypted HTTP/TCP on your LAN, except for the encrypted Whatsminer payloads and Avalon/Innosilicon HTTPS where used. Use a trusted management network or VLAN.
- HashDeck only changes pool and worker settings. It does not flash firmware, factory reset or change network configuration.

## Troubleshooting

### No miners found

- **Scan the subnet this machine is actually on.** The CIDR field is filled from the detected physical interface, but if the laptop changed networks after the page opened it can show the old subnet. Check the pill in the top-right corner and scan that `/24`.
- Some Wi-Fi networks enable client isolation; wired Ethernet or a dedicated miner switch may be required.
- Check that the local firewall allows outbound HTTP/`4028`/`4433`/`8443` on the LAN.
- Only devices that accept a TCP connection on ports `80`, `4028`, `4433` or `8443` can be discovered. A miner behind another VLAN or router will not appear.
- Antminer discovery falls back to the cgminer API, so a generic `401 - Unauthorized` page does not hide a miner.

### Antminer shows read-only or login failed

- User is normally `root`.
- Try password `root`, then `toor`.
- If the password was changed, enter it under **Credentials**.

### Whatsminer shows read-only or write denied

- HashDeck tries API v3, API v2 and finally the LuCI web UI. A failure means all three paths were refused or did not stick.
- Enable API write access in WhatsminerTool for the fast path.
- Change the admin password through the vendor tool, then retry.
- The web-UI fallback logs in with the Whatsminer credentials you entered (default `admin`/`admin`) and restarts mining.
- Avoid polling the API aggressively from more than one tool; newer firmware can rate-limit token requests.

### Avalon write fails or verification times out

- Confirm the web/REST password under **Credentials**. Factory default is `admin` / `admin`.
- Some firmware only accepts writes over HTTPS `8443`; others only over the legacy `4028` command. HashDeck tries both.
- Avalon may need longer than the default verification window on very old firmware. Check the miner's own web page and the saved pools.
- The miner reboots after a confirmed write. If it does not come back, power-cycle it and check the pool values in its web UI.

### Innosilicon write fails

- Confirm the web login under **Credentials** (factory default `admin` / `admin`).
- Some firmware needs a cgminer restart before new pools appear. HashDeck calls it automatically when verification fails.
- Older units with only the legacy cgminer API are intentionally read-only; use the vendor's web UI for those.

### Scan says the subnet is too large

- The limit is 4,096 addresses per sweep. Use a smaller range such as a `/20` or `/24`.

### Port already in use

```bash
HASHDECK_PORT=8788 ./start.sh
```

### A stale copy is still running

HashDeck refuses to start when `8787` is taken and names the port. Find the old process with:

```bash
ss -ltnp 'sport = :8787'
```

Stop it, or use another port.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

The suite has **59 tests** and uses local mock miners: Antminer HTTP Digest, Whatsminer API v2/v3 with token + AES, plus parser and write-flow tests for Avalon and Innosilicon. It covers digest auth, credential fallback, pool preservation, encrypted writes, permission errors, silent no-ops, API validation and job state.

### Project layout

```
app.py                     Flask app, scan/monitor/apply jobs, API routes
minerlib/
  antminer.py              Antminer HTTP Digest CGI client + telemetry
  whatsminer.py            Whatsminer API v2/v3 clients, probes, telemetry
  whatsminer_web.py        Whatsminer LuCI web-UI fallback writer
  avalon.py                AvalonMiner cgminer + HTTPS REST client
  innosilicon.py           Innosilicon web REST client
  cgminer.py               Shared cgminer JSON/pipe API client
  health.py                Normalised telemetry schema and alert thresholds
  crypto.py                MD5-crypt, AES-256-ECB helpers
  scan.py                  Interface detection, port probes, subnet scanning
  common.py                Validation, worker templates, secret stripping
templates/index.html       Dashboard markup
static/style.css           UI styling
static/app.js              UI state, jobs, dialogs, live telemetry
tests/                     Mock miner servers and pytest suite
hashdeck.spec              PyInstaller desktop build recipe
.github/workflows/build.yml  Test + cross-platform release builds
start.sh / run.sh          Linux and macOS launchers
Start HashDeck.bat / .vbs  Windows launchers
Start HashDeck.command     macOS double-click launcher
HashDeck.desktop           Linux desktop shortcut
install-linux-shortcut.sh  Adds HashDeck to the Linux app menu and desktop
static/icon.svg            App icon
```

### Build a desktop binary

```bash
pip install pyinstaller
pyinstaller --clean --noconfirm hashdeck.spec
```

The result is `dist/HashDeck` (`dist/HashDeck.exe` on Windows). The GitHub Actions workflow runs the same recipe on Linux, Windows and macOS, and attaches the archives to a release when you push a `v*` tag.

## Limitations

- Stock/miner APIs only; custom firmware with different endpoints may not work.
- The scanner uses TCP connect probes, not ARP. A miner that blocks those ports will not be discovered even if it responds to ping.
- Antminer support targets the documented stock Bitmain CGI endpoints. Some very old firmware may expose a different subset.
- AvalonMiner and Innosilicon support is based on documented APIs and mock tests, not yet on physical hardware.
- IPv4 only.
- No scheduled or unattended operation: every deployment is started from the open browser session.

## Author

Built by **Saeed Piryaee**.

If HashDeck saves you an afternoon of clicking through miner web pages, a star on the repository is appreciated.

## License

MIT — see [LICENSE](LICENSE).
