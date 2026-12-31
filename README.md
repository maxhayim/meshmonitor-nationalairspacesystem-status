<p align="center">
  <img src="docs/assets/logo.png"
       alt="MeshMonitor National Airspace System Status"
       width="200"/>
</p>

<p align="center">
  <a href="https://www.python.org/">
    <img src="https://img.shields.io/badge/Python-3.8%2B-blue" alt="Python Version">
  </a>
  <a href="https://opensource.org/licenses/MIT">
    <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
  </a>
  <a href="https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/releases">
    <img src="https://img.shields.io/badge/Release-v1.1.0-orange" alt="Release">
  </a>
  <a href="https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/actions/workflows/tests.yml">
    <img src="https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/actions/workflows/tests.yml/badge.svg" alt="Tests">
  </a>
</p>

# 🛫 📡 National Airspace System Status

**MeshMonitor National Airspace System Status** is an independent aviation monitoring integration providing FAA airport delays, ground stops, closures, airspace advisories, operational status, and aviation weather information through [**MeshMonitor**](https://github.com/Yeraze/MeshMonitor).

It is a lightweight, single-file Python script that answers `!nas` commands and sends **emoji-based automatic alerts** over [**Meshtastic**](https://meshtastic.org/), [**MeshCore**](https://meshcore.io), or any other mesh network MeshMonitor supports, using **public FAA NAS Status** and **AviationWeather.gov** data.

MeshMonitor handles **Meshtastic, MeshCore, routing, channels, and delivery**.
National Airspace System Status focuses purely on **airspace status, change detection, filtering, and alert formatting**.

No scraping.
No API keys.
No dependencies beyond the Python standard library.
No direct radio transmission.

> **Disclaimer:** This is an independent community project. It is **not affiliated with, endorsed by, or an official product of the Federal Aviation Administration (FAA)**, the U.S. Department of Transportation, or NOAA. It relays public data for situational awareness only and **must not be used for flight planning or operational decisions**. Always consult official FAA sources.

It is a companion to [Orbit and Launch Alert](https://github.com/maxhayim/meshmonitor-orbitandlaunch-alert) (rockets and satellites) and [Sky and Sea Alert](https://github.com/maxhayim/meshmonitor-skyandsea-alert) (aircraft and vessels). It reports the **status of the airspace and its airports**, not individual aircraft. All three are independent: run any one, or all of them.

---

## Project Overview

| | |
|---|---|
| **What** | FAA ground stops, ground delay programs, arrival/departure delays, closure NOTAMs, deicing, ATCSCC operations plan, and METARs, as short mesh messages |
| **How** | MeshMonitor **Auto Responder** (`!nas` commands) and **Timer Triggers** (automatic alerts) |
| **Script** | [`national_airspace_system_status.py`](national_airspace_system_status.py), Python 3.8+, standard library only |
| **Extras** | Standalone poller, optional MQTT events, optional local web dashboard (`--serve`) |
| **Not** | Aircraft tracking (see Sky and Sea Alert and MeshMonitor), NOTAM search, flight planning |

---

## How It Works

```
FAA NAS Status (airport events JSON + airport status XML + ATCSCC operations plan)
                 +  AviationWeather.gov Data API (METAR)
                                   ↓
                     National Airspace System Status
        (merge + validate, cache, change detection, dedupe ledger, formatting)
                                   ↓
                              MeshMonitor
                                   ↓
                     Meshtastic / MeshCore / other networks
```

- **Airport status** comes from the public FAA NAS Status service. The JSON airport-events feed is the primary source; the classic XML airport status feed fills gaps and acts as a fallback. Duplicates are merged.
- **Changes are detected locally.** Each Timer Trigger run compares the current picture with a persistent ledger and announces only what is new, extended, or ended.
- **Weather** is the latest METAR from NOAA's Aviation Weather Center.
- **MeshMonitor** sends the replies and scheduled alerts over the radio.

---

## Quick Start (5-minute setup)

### 1) Clone or download

```bash
git clone https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status.git
cd meshmonitor-nationalairspacesystem-status
```

Or download `national_airspace_system_status.py` from the [latest release](https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/releases).

---

### 2) Run demo mode (no internet, no APIs, no hardware)

```bash
export NAS_MODE=demo
python3 national_airspace_system_status.py
```

You should immediately see sample 🛑, ⏳, 🕒, 🚧 and 🟢 alerts, each marked `🧪 DEMO`.
This verifies your environment and MeshMonitor formatting. Demo data is **simulated**, never live.

---

### 3) Try a live command

```bash
NAS_MODE=live MESSAGE='!nas' python3 national_airspace_system_status.py
NAS_MODE=live MESSAGE='!nas airport KSFO' python3 national_airspace_system_status.py
NAS_MODE=live MESSAGE='!nas weather KMIA' python3 national_airspace_system_status.py
```

Each prints exactly one JSON object, as MeshMonitor expects.

---

### 4) Choose your airports and alerts

```bash
export NAS_MODE=live
export NAS_AIRPORTS=MIA,FLL,PBI          # watch list (empty = all airports)
export NAS_ALERT_TYPES=groundstop,gdp    # what to announce automatically
export NAS_TIMEZONE=America/New_York
```

---

### 5) Run it

#### Option A — Inside MeshMonitor (recommended)

Copy the script to `/data/scripts/` and add an Auto Responder trigger and a Timer Trigger. Step by step: [docs/meshmonitor.md](docs/meshmonitor.md).

#### Option B — Standalone poller

```bash
python3 national_airspace_system_status.py          # checks every NAS_POLL_INTERVAL seconds
python3 national_airspace_system_status.py --once   # one check (handy for cron)
```

#### Option C — Local web dashboard

```bash
NAS_MODE=live python3 national_airspace_system_status.py --serve
# open http://127.0.0.1:8787/
```

---

## Features

- 🛑 Ground stops with end time and the FAA's probability of extension
- ⏳ Ground delay programs with average and maximum delay and program end time
- 🕒 Arrival and departure delays with range and trend (↑ ↓ →)
- 🚧 Airport closure NOTAMs listed on NAS Status, with NOTAM number and end time
- 🌀 Airspace flow programs and ❄️ deicing events
- 🛬 Runway configuration and airport arrival rate when the FAA lists them
- 📋 ATCSCC operations plan: planned terminal and en-route constraints
- 🌦️ Latest METAR with flight category (🟢 VFR, 🔵 MVFR, 🔴 IFR, 🟣 LIFR)
- 🔔 Automatic alerts for new, extended, and ended events, filtered by airport and event type
- 🧾 Persistent notification ledger: restarts never resend an alert, and flapping events are not re-announced
- 💾 Atomic cache with `CACHED <age>` freshness labels; replies keep working from recent cache when the FAA is unreachable
- 🛡️ No alerts from stale data, and nothing is reported as ended while the feeds are down
- 🔒 Polite refresh (2 min default, 1 min floor), exponential backoff, HTTP 429 `Retry-After` handling
- 🌐 Optional read-only local web dashboard with the project icon
- 📨 Optional MQTT event publishing (off by default)
- 🧪 Complete offline demo mode

---

## Supported Data Sources (v1.x)

| Data | Source | Notes |
|---|---|---|
| Airport events (primary) | FAA NAS Status `api/airport-events` (JSON) | Public, no key. Undocumented API behind nasstatus.faa.gov; validated, with XML fallback |
| Airport status (secondary) | FAA NAS Status `api/airport-status-information` (XML) | Public, no key. Classic FAA airport status feed |
| Operations plan | FAA NAS Status `api/operations-plan` (JSON) | Public, no key. Planned constraints, not active programs |
| Weather | AviationWeather.gov Data API `api/data/metar` | Public, documented, no key. ICAO identifiers |

All four endpoints were requested live during v1.0.0 testing. Details, refresh intervals, and what is **not** supported (NOTAM API, TFRs, scraping of fly.faa.gov): [docs/providers.md](docs/providers.md).

---

## Operating Modes

- **demo** — simulated sample alerts, no network access (default)
- **live** — FAA NAS Status and AviationWeather.gov data

Each mode runs in any of these ways:

| Run mode | Started by | Output |
|---|---|---|
| Auto Responder | MeshMonitor sets `MESSAGE` | one JSON object `{"response": "..."}` |
| Timer Trigger | MeshMonitor sets `TIMER_NAME` | `{"response": ""}` or new alerts |
| Standalone poller | `python3 national_airspace_system_status.py [--once]` | alert lines on stdout (+ optional MQTT) |
| Dashboard | `--serve` | local web page and `/api/status` JSON |

---

## Requirements

- Python 3.8+ (Python 3.9+ recommended for named time zones; on 3.8 install `backports.zoneinfo` or use `NAS_TIMEZONE=UTC`)
- Internet access to `nasstatus.faa.gov` and `aviationweather.gov` for live data (not needed for demo mode)
- Optional: `mosquitto_pub` for MQTT

No pip packages.
No Docker required.
No scraping.
No credentials.
Runs on Linux, Raspberry Pi, macOS, and inside the MeshMonitor Docker container.

---

## Configuration

Core:

```bash
NAS_MODE=live
NAS_AIRPORTS=MIA,FLL,PBI
NAS_DEFAULT_AIRPORT=KMIA
NAS_TIMEZONE=America/New_York
NAS_CACHE_DIR=./nas_cache
```

Alerts:

```bash
NAS_ALERT_TYPES=groundstop,gdp      # groundstop,gdp,delay,closure,afp,deicing,other or all
NAS_ALERT_CLEARED=true
NAS_ALERT_UPDATES=true
NAS_CLEAR_GRACE_MINUTES=10
NAS_REALERT_MINUTES=30
```

Data sources:

```bash
NAS_REFRESH_SECONDS=120
NAS_WEATHER=true
NAS_MAX_CACHE_AGE_MINUTES=30
```

Every variable, with defaults and validation rules, is documented in [docs/configuration.md](docs/configuration.md). A complete template is in [.env.example](.env.example).

Invalid airports, alert types, time zones, modes, or numbers are **reported, never silently replaced** with defaults.

---

## MeshMonitor Integration

National Airspace System Status uses MeshMonitor's **Auto Responder** and **Timer Trigger** script interfaces, the same approach as Orbit and Launch Alert. It reuses MeshMonitor's radio delivery entirely.

- `mm_meta` header (name, emoji, version, author, source) for MeshMonitor's script list and **Check for updates**
- JSON-only stdout; diagnostics on stderr
- Messages ≤ 200 characters, emoji-led
- Time zone falls back to MeshMonitor's `TZ`
- Cache and ledger in `/data/scripts/nas_cache`, separate from the companion scripts
- Running it from two timers (for example one on Meshtastic and one on MeshCore)? Give one of them `--instance=meshtastic` in **Script arguments**. It then keeps its own folder (`nas_cache_meshtastic`), so both timers get every alert

```bash
docker cp national_airspace_system_status.py meshmonitor:/data/scripts/
docker exec meshmonitor chmod +x /data/scripts/national_airspace_system_status.py
```

Trigger and timer setup, docker-compose example, and troubleshooting: [docs/meshmonitor.md](docs/meshmonitor.md).

---

## Commands and Automatic Alerts

| Command | Function |
|---|---|
| `!nas` | National summary (same as `!nas status`) |
| `!nas status` | Ground stops, delay programs, delays, closures |
| `!nas airport KMIA` | One airport: events, runway configuration, arrival rate |
| `!nas delays` | Ground delay programs, flow programs, arrival/departure delays |
| `!nas groundstops` | Active ground stops |
| `!nas closures` | Airports with closure NOTAMs |
| `!nas weather KMIA` | Latest METAR with flight category |
| `!nas advisories` | ATCSCC operations plan |
| `!nas sources` | Version, feed health, watch list, alert types |
| `!nas demo` | Demonstration alerts |
| `!nas help` | Available commands |

`/nas` works as an alias for `!nas`. Airports can be FAA (`MIA`) or ICAO (`KMIA`) identifiers.

Output (exactly one JSON object on stdout):

```json
{"response":"🛫 NAS | 🛑 GS 0 | ⏳ GDP 2 SEA SFO | 🕒 DLY 2 LGA SAN | 🚧 CLSD 5 | 22:05 EST"}
```

Example alerts (formats only, not current events):

```
🛑 GROUND STOP | EWR | thunderstorms | until 16:30 EST | EXT MEDIUM
🛑 EXTENDED GROUND STOP | EWR | thunderstorms | until 17:15 EST | EXT MEDIUM
✅ GROUND STOP ENDED | EWR
⏳ GROUND DELAY | SFO | low ceilings | avg 54m max 3h48m | until 02:59 EST
🕒 DEP DELAY | LGA | WX:Wind | 31m-45m ↑
🚧 CLOSURE | HNL | AD AP CLSD TO F-35 VTOL | until Dec 29 2027 13:00 EST
🟢 VFR | KMIA 010253Z 12005KT 10SM FEW025 SCT200 BKN250 26/24 A3005
📋 OPS PLAN | AFTER 1600 SFO GS/GDP? | AFTER 2300 PHX GS?
```

### Automatic alerts (MeshMonitor Timer Triggers)

MeshMonitor's **Timer Triggers** run a script on a cron schedule and send its output to a channel. When started by a Timer Trigger, National Airspace System Status runs one check and prints:

- `{"response": ""}` when nothing changed (MeshMonitor sends nothing), or
- `{"response": "..."}` / `{"responses": ["...", "..."]}` with new, extended, or ended events (max 5; the fifth summarizes any extra).

A schedule of `*/5 * * * *` works well. FAA data is still fetched at most every 2 minutes. More examples: [docs/examples.md](docs/examples.md).

MeshMonitor handles:
- Meshtastic, MeshCore, and any other mesh network it supports
- Routing
- Channels
- Retries

National Airspace System Status never transmits on radios directly.

---

## Optional MQTT Integration

Disabled unless `NAS_MQTT_HOST` is set. Uses `mosquitto_pub`, the same approach as the companion scripts. Inside MeshMonitor it stays off unless `NAS_MQTT_ALLOW_IN_MESHMONITOR=true`, and it never republishes a command that arrived over an MQTT bridge (`VIA_MQTT=true`), which prevents feedback loops.

```json
{
  "source": "national-airspace-system-status",
  "version": "v1.1.0",
  "ts": "2026-12-01T20:10:00Z",
  "type": "groundstop_new",
  "mode": "live",
  "message": "🛑 GROUND STOP | EWR | thunderstorms | until 16:30 EST",
  "data": {"kind": "groundstop", "airport": "EWR", "end": "2026-12-01T21:30:00Z"}
}
```

(Schema example only, not a real ground stop.) Event types: `<kind>_new`, `<kind>_update`, `<kind>_cleared`, `demo`.

---

## 🌍 Remote Access (VPN)

If you host MeshMonitor, the dashboard, or an MQTT broker at home, reach them securely with a VPN such as **Tailscale**: no port forwarding, encrypted, and it works behind NAT / CGNAT. The dashboard has no login, so keep `NAS_WEB_HOST=127.0.0.1` or bind it to your Tailscale address instead of exposing it to the internet. Tailscale is optional.

---

## Mesh etiquette

This script follows MeshMonitor's [Bot, Script and Add-on Etiquette](https://meshmonitor.org/features/bot-etiquette). **Before you turn it on:**

1. **Check with your local mesh group.** Ask whether they want airport and airspace alerts on the mesh, and which channel they use for them. Someone may already run the same alerts: join their channel instead of adding a second copy.
2. **Set up a channel for these alerts** if your mesh doesn't have one, for example `PublicAlert` on Meshtastic (no `#`, 11 characters at most) or `#PublicAlert` on MeshCore. People who want the alerts add the channel, and everyone else never hears them. One alerts channel can carry IPAWS, airspace and outage alerts together.

- **What it sends:** one message when a watched airport gets a ground stop, ground delay program or closure, and when it ends, and replies to `!nas` commands.
- **Length:** each message fits in one packet: 200 characters or less (`NAS_MAX_LEN`; 120 is a good value for MeshCore).
- **Where:** an agreed alerts channel (for example `PublicAlert` / `#PublicAlert`), or answer `!nas` by DM. Never the default public channel (Meshtastic LongFast primary, MeshCore Public) unless your mesh says it's fine.
- **Timer interval:** every 5 minutes. It checks the FAA feeds that often but sends only on a change at the airports you watch.
- **Cooldown:** set a cooldown on the `!nas` Auto Responder trigger, preferably per node. Timer Triggers have no cooldown; the script's ledger sends each event once.
- **When it has nothing to say** (no new alert, a feed is down, bad input), it sends nothing. Errors go to the log, never to the mesh.

---

## Known Limitations

- **Not an official source and not for flight planning.** Data can lag the FAA's systems and may be incomplete.
- The FAA NAS Status JSON endpoints (`airport-events`, `operations-plan`) are public but undocumented and could change without notice. The XML feed is used as a fallback for airport status; `!nas advisories` has no fallback.
- Ground-stop parsing was tested with synthetic fixtures built from the field names the NAS Status web app uses, because no ground stop was active during live testing.
- Closures are the closure NOTAMs that NAS Status lists, not a full NOTAM search. Many are partial closures (for example "closed to non-scheduled transient GA").
- `!nas advisories` shows the ATCSCC *plan*. Planned items may never happen. Full ATCSCC advisories are not included (HTML only).
- METARs need ICAO identifiers. `MIA` → `KMIA` works for the contiguous U.S.; a short built-in list covers major Alaska, Hawaii, and territory airports. Elsewhere, use the ICAO code.
- Airports outside FAA NAS Status coverage always report "no FAA delays".
- No TFRs, TAFs, PIREPs, SIGMETs, or airline flight status in v1.1.0.
- MeshMonitor stops scripts after 30 seconds. With the default 10 s HTTP timeout, a slow FAA response can still produce an "unavailable" reply from an empty cache.

---

## Testing

```bash
pip install -r requirements-dev.txt
python3 -m pytest -q
```

The test suite runs entirely offline using responses recorded from the live services on 2026-12-01, plus clearly labeled synthetic fixtures for ground stops (see [tests/fixtures/README.md](tests/fixtures/README.md)). GitHub Actions runs it on Python 3.8, 3.12, and 3.13.

---

## License

This project is licensed under the MIT License.

See the [LICENSE](LICENSE) file for details.
Full license text: https://opensource.org/licenses/MIT

No third-party runtime dependencies. `pytest` (MIT) is used for testing only. The icon is original artwork (`docs/assets/logo.svg`).

---

## Contributing

Pull requests are welcome. Open an issue first to discuss ideas or report bugs. See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Related Projects

- [MeshMonitor](https://github.com/Yeraze/MeshMonitor): the mesh network monitoring platform this script runs in
- [Orbit and Launch Alert](https://github.com/maxhayim/meshmonitor-orbitandlaunch-alert): companion MeshMonitor script for rocket launches, satellite passes, and ISS visibility
- [Sky and Sea Alert](https://github.com/maxhayim/meshmonitor-skyandsea-alert): companion MeshMonitor script for aircraft overhead (ADS-B) and vessels nearby

National Airspace System Status is an independent companion integration. It deliberately does **not** track aircraft; ADS-B tracking stays with Sky and Sea Alert and MeshMonitor.

---

## Acknowledgments

* MeshMonitor built by [Yeraze](https://github.com/Yeraze)
* [FAA NAS Status](https://nasstatus.faa.gov/) for public airport status data
* [NOAA / NWS Aviation Weather Center](https://aviationweather.gov/) for the AviationWeather.gov Data API
* Companion to [Orbit and Launch Alert](https://github.com/maxhayim/meshmonitor-orbitandlaunch-alert) and [Sky and Sea Alert](https://github.com/maxhayim/meshmonitor-skyandsea-alert)

Meshtastic® is a registered trademark of Meshtastic LLC. MeshCore and other names are trademarks of their respective owners. This project is not affiliated with or endorsed by them, or by the FAA, the U.S. Department of Transportation, or NOAA. The icon does not use any FAA seal, logo, or government insignia.

Discover other community-contributed scripts for MeshMonitor: https://meshmonitor.org/user-scripts.html
