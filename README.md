# HashDeck — ASIC Miner Fleet Manager

[![Build](https://github.com/saeidpiryaee/hashdeck/actions/workflows/build.yml/badge.svg)](https://github.com/saeidpiryaee/hashdeck/actions/workflows/build.yml)
[![Release](https://img.shields.io/github/v/release/saeidpiryaee/hashdeck)](https://github.com/saeidpiryaee/hashdeck/releases/latest)
[![License](https://img.shields.io/github/license/saeidpiryaee/hashdeck)](LICENSE)

**Scan, monitor and bulk-configure Antminer, Whatsminer, AvalonMiner and Innosilicon rigs from one local browser dashboard.**

HashDeck is a free, open-source **ASIC miner management tool** for home miners and small-to-medium ASIC mining farms. It scans your LAN, detects **Antminer**, **Whatsminer**, **AvalonMiner** and **Innosilicon** rigs, shows live hashboard temperatures, fans, power and hashrate, and pushes the same pool URL and a unique worker name to every selected miner.

<p align="center">
  <img src="docs/screenshot.jpg" alt="HashDeck ASIC miner fleet dashboard showing Antminer, Whatsminer, AvalonMiner and Innosilicon miners with live hashboard temperatures and pool configuration cards" width="560">
</p>

I built HashDeck after spending too many evenings opening miner web pages one by one: copying the same pool URL, typing a different worker name, saving, waiting, and repeating twenty or thirty times. A single typo could leave a rig hashing to the wrong account for days. HashDeck turns that chore into one scan, one form and one confirmation list, then keeps the whole fleet visible so a hot board or a stopped fan does not go unnoticed.

---

## What it does

- **Scans your LAN** automatically and finds miners on ports `80`, `4028`, `4433` and `8443`.
- **Updates all three pool slots** on many miners at once with one pool URL and unique worker names.
- **Monitors the fleet** every 30 seconds: hashboards, chip temperatures, fans, power, uptime and efficiency.
- **Shows clear alerts** for hot boards, stopped fans, dead boards and zero hashrate.
- **Verifies every write**; a silent no-op is reported as a failure, not a success.
- **Stays local**: no cloud account, no telemetry, no credentials written to disk.

---

## Install HashDeck

Pick your operating system. The packaged builds include Python and everything else, so **you do not need to install Python**.

| System | Download | Python needed? |
| --- | --- | --- |
| **Windows 10/11** | [`HashDeck-windows.zip`](https://github.com/saeidpiryaee/hashdeck/releases/latest/download/HashDeck-windows.zip) | No |
| **macOS (Apple Silicon)** | [`HashDeck-macos.zip`](https://github.com/saeidpiryaee/hashdeck/releases/latest/download/HashDeck-macos.zip) | No |
| **Linux (64-bit Intel/AMD)** | [`HashDeck-linux.tar.gz`](https://github.com/saeidpiryaee/hashdeck/releases/latest/download/HashDeck-linux.tar.gz) | No |

All downloads are also listed on the **[latest release page](https://github.com/saeidpiryaee/hashdeck/releases/latest)**.

> HashDeck is a local web app. It starts a small server on your own computer and opens the dashboard in your browser at `http://127.0.0.1:8787`. Nothing is sent to the internet.

---

## Windows 10 and 11

This is the simplest path. Everything happens with the mouse; you do not need a terminal, Python, or an installer.

### 1. Download the ZIP

Click this link: **[Download HashDeck-windows.zip](https://github.com/saeidpiryaee/hashdeck/releases/latest/download/HashDeck-windows.zip)**

If your browser asks, choose **Save File**. The file usually lands in `C:\Users\<your-name>\Downloads`.

### 2. Extract the ZIP into a normal folder

Windows can run the app from inside a ZIP preview only in a limited way, so extract it first:

1. Open **File Explorer** and go to **Downloads**.
2. Right-click **`HashDeck-windows.zip`** and choose **Extract All…**
3. Set the destination to a folder you will keep, for example:
   `C:\Users\<your-name>\Documents\HashDeck`
4. Click **Extract**.

Do **not** put HashDeck in `C:\Program Files`. Windows protects that folder and the app expects to live in a normal user folder.

### 3. Start it

Open the new `HashDeck` folder. You should see:

```
HashDeck.exe
QUICKSTART-Windows.txt
Start HashDeck.bat
Start HashDeck.vbs
README.md
```

Double-click **`HashDeck.exe`**.

Your browser opens the dashboard automatically. If it does not, open Chrome, Edge or Firefox and go to **<http://127.0.0.1:8787>**.

### 4. If Windows shows a blue warning

The first time, Windows SmartScreen may say **“Windows protected your PC”** because the free build is not code-signed.

1. Click **More info**.
2. Click **Run anyway**.

HashDeck is open source; you can inspect every line or build it yourself.

Some antivirus products also flag new unsigned PyInstaller executables as “unknown”. If that happens, allow the file for this folder, or use the source install below. There is no installer and no background service; it is a single local program.

### 5. Make a desktop shortcut (optional)

1. Right-click **`HashDeck.exe`**.
2. Choose **Show more options → Send to → Desktop (create shortcut)**.
3. Rename the shortcut to **HashDeck**.

### 6. Stop HashDeck when you are done

Click the **gear icon** in the top-right corner of the dashboard, then click **Quit HashDeck**. Your miners keep mining with their current settings.

That is the whole installation. There is no setup wizard, no account, and no browser extension.

---

## macOS (Apple Silicon)

The packaged app supports **M1, M2, M3 and M4** Macs. Intel Macs should use the [source instructions](#run-from-source).

### Option A — one command (recommended)

1. Open **Terminal** (press `⌘ Space`, type `Terminal`, press Return).
2. Paste this line and press Return:

```bash
curl -fsSL https://raw.githubusercontent.com/saeidpiryaee/hashdeck/main/install-macos.sh | bash
```

The installer downloads the latest release, puts **HashDeck.app** in your personal `Applications` folder, removes the download quarantine flag, and opens the app. You can close Terminal afterwards; HashDeck keeps running.

Later, open it from `~/Applications/HashDeck/HashDeck.app` (Finder → **Go** → **Home** → **Applications**).

### Option B — download by hand

1. Download **[HashDeck-macos.zip](https://github.com/saeidpiryaee/hashdeck/releases/latest/download/HashDeck-macos.zip)**.
2. Double-click the ZIP to unpack it.
3. Drag **`HashDeck.app`** into your **Applications** folder (or keep it anywhere you like).
4. **First launch:** right-click (or Control-click) **`HashDeck.app`**, choose **Open**, then click **Open** again.

macOS shows the “developer cannot be verified” message because the app is unsigned. The right-click → **Open** step is only needed once; afterwards a normal double-click works.

5. Your browser opens the dashboard. If it does not, open <http://127.0.0.1:8787>.

**To stop:** gear icon → **Quit HashDeck**.

If you prefer a visible Terminal window, the ZIP also includes `Start HashDeck.command`. Closing that window stops HashDeck.

---

## Linux

The packaged build is for **64-bit Intel/AMD** Linux. No `sudo` is needed to run HashDeck, and the app should not be run as root.

The build is made on Ubuntu 22.04, so it needs **glibc 2.35 or newer** (Ubuntu 22.04+, Debian 12+, current Kali, Fedora 36+). On an older distribution, use the [source instructions](#run-from-source).

### Option A — one command (recommended)

Open a terminal and run:

```bash
curl -fsSL https://raw.githubusercontent.com/saeidpiryaee/hashdeck/main/install.sh | bash
```

The installer:

- downloads the latest Linux release;
- installs it in `~/.local/share/hashdeck`;
- adds a **HashDeck** entry to your application menu and a desktop shortcut;
- creates a `hashdeck` command in `~/.local/bin`;
- starts HashDeck in the background and opens your browser.

If your desktop does not refresh its menu immediately, log out and back in, or run `~/.local/share/hashdeck/install-linux-shortcut.sh`.

### Option B — download by hand

> **The `.tar.gz` file is an archive, not a folder.** If `ls` shows only `HashDeck-linux.tar.gz`, you have not extracted it yet.

```bash
mkdir -p ~/Applications/HashDeck
tar -xzf ~/Downloads/HashDeck-linux.tar.gz -C ~/Applications/HashDeck
cd ~/Applications/HashDeck
./start.sh
```

The first launch opens <http://127.0.0.1:8787>.

You can also double-click **`HashDeck.desktop`** in that folder; if your desktop asks, choose **Allow launching** or mark it as trusted.

To add the application-menu entry later:

```bash
~/Applications/HashDeck/install-linux-shortcut.sh
```

**To stop:** gear icon → **Quit HashDeck**. Closing the browser tab alone does not stop the local server.

### Why the old release crashed on some CPUs

The first `v1.1.0` Linux build was compiled with AVX2 instructions and crashed with `Illegal instruction` on older Intel/AMD processors. **`v1.1.1` and later are built for baseline 64-bit CPUs** and work on the same machines. If you downloaded the app before, grab the current release again.

---

## First run: scan and update your ASIC fleet

1. **Open Credentials** (gear icon, top right).
   - **Antminer:** user `root`; password `root` or `toor`.
   - **Whatsminer:** `admin` / `admin` by default.
   - **AvalonMiner:** web login, factory default `admin` / `admin`.
   - **Innosilicon:** web login, factory default `admin` / `admin`.

2. **Check the subnet.** HashDeck pre-fills the CIDR of the network interface it detected. The pill in the header shows the interface and address.

3. **Click Scan network.** Miners appear as they answer.

4. **Select miners** with the checkboxes or **Select all**. Vendor filters and the search box narrow the list. Click any row or its **↗** button to open that miner's own web page in a new tab.

5. **Fill in the vendor card** you want to update:
   - Pool URL, for example `stratum+tcp://pool.example.com:3333`
   - Worker base, for example `saeed`
   - Optional **Start at** number
   - Pool password (defaults to `x`)

6. **Click Update selected** or **All \<brand\>**.

7. **Review the confirmation list.** It shows the exact IP → worker mapping and confirms that all 3 slots will be written.

8. **Watch the per-miner results.** Green means the miner confirmed the change. The result list is the source of truth.

### Worker numbering

- Targets are ordered by IP address, so the mapping is predictable.
- A plain name is numbered: `saeed` → `saeed.001`, `saeed.002`, …
- A name ending in a number sets the start: `saeed.011` starts at 11.
- The same worker is written to **all 3 pool slots** on that miner, with the same pool URL and password. The next miner gets the next number.
- If a template would produce the same name twice, HashDeck refuses the deployment and asks for a unique token such as `{last}`.

### Worker template tokens

| Token | Value | Example |
| --- | --- | --- |
| `{ip}` | Full IPv4 address | `192.168.1.21` |
| `{last}` | Last IPv4 octet | `21` |
| `{octet3}` | Third IPv4 octet | `1` |
| `{model}` | Slugged model name | `s19k-pro` |
| `{index}` | Sequence number, starting at **Start at** | `1` |
| `{vendor}` | Vendor key | `antminer`, `whatsminer`, `avalon`, `innosilicon` |

---

## ASIC miner monitoring and alerts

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

---

## Supported ASIC miners

| Brand | Reads | Pool writes | Write verification |
| --- | --- | --- | --- |
| **Antminer** (Bitmain) | Stock HTTP Digest CGI + cgminer `4028` fallback | `POST /cgi-bin/set_miner_conf.cgi` | Re-reads the miner configuration |
| **Whatsminer** (MicroBT) | API v2 `4028`, API v3 `4433` | Encrypted API v2/v3; LuCI web-UI fallback | Re-reads live pools; silent no-ops are failures |
| **AvalonMiner** (Canaan) | cgminer `4028` (`summary`, `estats`, `pools`) | HTTPS `8443` REST, legacy `setpool` fallback | Verifies saved pools, then reboots |
| **Innosilicon** | Web REST `/api/getAll`; cgminer fallback | `/api/updatePools` + `restartCgMiner` | Re-reads the pool list |

### A note on AvalonMiner and Innosilicon support

Antminer and Whatsminer support was developed and confirmed against real hardware on a live LAN. AvalonMiner and Innosilicon support is implemented from the vendors' documented local APIs and is covered by automated mock tests, but it has **not yet been verified on physical Avalon or Innosilicon units**. The code reads before it writes, verifies after it writes, and never reports a change that the miner did not confirm. If a firmware variant behaves differently, open an issue with the model, firmware version and the error shown in HashDeck.

---

## Common questions

### How do I change the pool URL on many ASIC miners at once?

Select the miners, enter the pool URL and worker base in the vendor card, and confirm. HashDeck writes all three pool slots on each miner, gives every rig a unique worker name, and verifies the saved values after writing.

### Can HashDeck monitor hashboard temperatures and fan speeds?

Yes. With **Live · 30s** turned on, it refreshes the fleet every 30 seconds and shows per-board chip temperatures, fan RPM, power, uptime and alerts for hot boards, stopped fans or dead hashboards.

### Which ASIC miner brands are supported?

**Antminer**, **Whatsminer**, **AvalonMiner** and **Innosilicon**. Antminer and Whatsminer are confirmed on real hardware; AvalonMiner and Innosilicon are implemented from their documented local APIs and covered by mock tests.

### Is HashDeck an alternative to WhatsminerTool or the Antminer web page?

For pool and worker changes across many rigs, yes. On some Whatsminer firmware you still need **WhatsminerTool** once to enable API write access or change the admin password; HashDeck then handles the bulk work. For Antminer it uses the same stock web API as the miner's own page, without opening every page by hand.

### Does HashDeck need internet access, a cloud account or a subscription?

No. It runs entirely on your computer and talks directly to miners on your local network. There is no account, no cloud service, no telemetry and no subscription. HashDeck is free and open source under the MIT license.

### Does it run on Windows, macOS and Linux?

Yes. Windows 10/11 and Apple Silicon macOS have packaged builds that do not need Python. Linux has a one-line installer for 64-bit Intel/AMD. Intel Macs and other systems can run it from source.

### Is it safe to use on a live mining farm?

HashDeck only changes pool and worker settings; it does not flash firmware or reset miners. Test on one miner first: Whatsminer applies changes immediately, Antminer applies them on its normal cycle, and AvalonMiner reboots briefly.

---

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

---

## Safety and privacy

- Pool changes take effect immediately on Whatsminer and after an apply cycle on Antminer. Avalon reboots. Expect a brief hashing interruption.
- **Always test on one miner before pressing All.**
- The web UI has no login of its own. It binds to `127.0.0.1` by default for that reason. Do not expose it to an untrusted network with `HASHDECK_HOST=0.0.0.0`.
- Credentials are kept in the browser tab's `sessionStorage`; the server keeps them only in memory while a job runs and never writes them to disk.
- Miner management traffic is unencrypted HTTP/TCP on your LAN, except for the encrypted Whatsminer payloads and Avalon/Innosilicon HTTPS where used. Use a trusted management network or VLAN.
- HashDeck only changes pool and worker settings. It does not flash firmware, factory reset or change network configuration.

---

## Troubleshooting

### Windows: “Windows protected your PC”

Click **More info → Run anyway**. The build is unsigned, not malicious. If company policy blocks it, build from source or run the Linux/macOS build.

### Windows: antivirus flags HashDeck.exe

PyInstaller executables are sometimes treated as “unknown” by antivirus heuristics. Add the HashDeck folder to your antivirus exclusions, or build from source. Do not download HashDeck from anywhere except this repository's Releases page.

### Windows: nothing opens after double-clicking

- Make sure you extracted the ZIP first. Running inside the ZIP preview can fail silently.
- Keep `HashDeck.exe` in its folder; do not move it alone.
- Wait 5–10 seconds: the first launch unpacks the embedded Python runtime.
- Open <http://127.0.0.1:8787> manually.
- If a firewall prompt appears, allow it on **private networks** only.

### macOS: “cannot be opened because the developer cannot be verified”

Right-click (Control-click) **HashDeck.app**, choose **Open**, then **Open** again. Or use the one-line installer, which removes the quarantine flag for you.

### Linux: the command does nothing or `hashdeck` is not found

Run the full path:

```bash
~/.local/share/hashdeck/start.sh
```

If you installed by hand, run `./start.sh` from the extracted folder. If your desktop refuses to launch the shortcut, mark it trusted in your file manager or run it once from a terminal.

### Linux: “Illegal instruction” or the app closes immediately

You are running the old `v1.1.0` Linux build, which required AVX2. Download the current release (`v1.1.1` or newer) or use the one-line installer. The new build targets baseline 64-bit CPUs.

### Port 8787 is already in use

The packaged app simply opens the copy that is already running and exits. For a source install, find the old process:

```bash
ss -ltnp 'sport = :8787'
```

Stop it, or use another port:

```bash
HASHDECK_PORT=8788 ./start.sh
```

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

### The scan says the subnet is too large

The limit is 4,096 addresses per sweep. Use a smaller range such as a `/20` or `/24`.

---

## Run from source

Use this for development or on a Mac with an Intel processor. Requires **Python 3.10 or newer**.

```bash
git clone https://github.com/saeidpiryaee/hashdeck.git
cd hashdeck
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:8787> if the browser does not open by itself.

On Linux and macOS you can also run `./start.sh`, which creates the virtual environment and installs the dependencies on first use. On Windows, double-click **`Start HashDeck.bat`**; if Python is missing, install it from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `HASHDECK_PORT` | `8787` | Local web-UI port |
| `HASHDECK_HOST` | `127.0.0.1` | Bind address. Keep it on localhost unless you really need remote access |
| `HASHDECK_NO_BROWSER` | unset | Set to `1` to skip auto-opening the browser |
| `PYTHON` | `python3` | Interpreter used by the shell launchers |

---

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

The suite has **61 tests** and uses local mock miners: Antminer HTTP Digest, Whatsminer API v2/v3 with token + AES, plus parser and write-flow tests for Avalon and Innosilicon. It covers digest auth, credential fallback, pool preservation, encrypted writes, permission errors, silent no-ops, API validation and job state.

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
static/icon.svg            App icon (also icon.ico and icon.icns)
tests/                     Mock miner servers and pytest suite
hashdeck.spec              PyInstaller desktop build recipe
.github/workflows/build.yml  Test + cross-platform release builds
install.sh                 Linux one-line installer
install-macos.sh           macOS one-line installer
start.sh / run.sh          Linux and macOS launchers
Start HashDeck.bat / .vbs  Windows launchers
Start HashDeck.command     macOS double-click launcher
HashDeck.desktop           Linux desktop shortcut
install-linux-shortcut.sh  Adds HashDeck to the Linux app menu and desktop
docs/                      Screenshots and per-platform quick-start files
```

### Build a desktop binary

```bash
pip install pyinstaller
pyinstaller --clean --noconfirm hashdeck.spec
```

The result is `dist/HashDeck` (`dist/HashDeck.exe` on Windows, `dist/HashDeck.app` on macOS). The GitHub Actions workflow runs the same recipe on Linux, Windows and macOS, and attaches the archives to a release when you push a `v*` tag.

---

## Limitations

- Stock/miner APIs only; custom firmware with different endpoints may not work.
- The scanner uses TCP connect probes, not ARP. A miner that blocks those ports will not be discovered even if it responds to ping.
- Antminer support targets the documented stock Bitmain CGI endpoints. Some very old firmware may expose a different subset.
- AvalonMiner and Innosilicon support is based on documented APIs and mock tests, not yet on physical hardware.
- IPv4 only.
- No scheduled or unattended operation: every deployment is started from the open browser session.

---

## Author

Built by **Saeed Piryaee**.

If HashDeck saves you an afternoon of clicking through miner web pages, a star on the repository is appreciated.

## License

MIT — see [LICENSE](LICENSE).
