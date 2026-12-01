# MeshMonitor Integration

National Airspace System Status runs as a [MeshMonitor](https://github.com/Yeraze/MeshMonitor) user script. MeshMonitor delivers replies and alerts over **Meshtastic**, **MeshCore**, and any other mesh network it supports. National Airspace System Status never transmits on a radio itself.

It uses the same two MeshMonitor features as its companion script [Orbit and Launch Alert](https://github.com/maxhayim/meshmonitor-orbitandlaunch-alert):

| Feature | Started when | What the script prints |
|---|---|---|
| **Auto Responder** (on-demand `!nas` commands) | MeshMonitor sets `MESSAGE` | Exactly one JSON object: `{"response": "..."}` |
| **Timer Triggers** (automatic alerts on a cron schedule) | MeshMonitor sets `TIMER_NAME` (no `MESSAGE`) | `{"response": ""}` when nothing is new, otherwise `{"response": "..."}` or `{"responses": ["...", ...]}` (max 5) |

Diagnostics go to stderr only, so stdout always holds valid JSON. Each message is at most 200 characters (`NAS_MAX_LEN`), the limit MeshMonitor applies.

The script needs **only the Python standard library**, so there is nothing to install inside the container.

---

## 1. Copy the script

**Using the UI (recommended):** Settings → Automation → Auto Responder → Script Management → **Import Script** → select `national_airspace_system_status.py`.

**Manual:**

```bash
docker cp national_airspace_system_status.py meshmonitor:/data/scripts/
docker exec meshmonitor chmod +x /data/scripts/national_airspace_system_status.py
```

The `mm_meta` header gives it the name **🛫 National Airspace System Status** in MeshMonitor's script lists, plus `version` and `source` so **Settings → Scripts → Check for updates** can find new releases.

## 2. Configure environment variables

Add `NAS_*` variables to the MeshMonitor service in `docker-compose.yml`:

```yaml
services:
  meshmonitor:
    image: yeraze/meshmonitor:latest
    volumes:
      - ./scripts:/data/scripts
      - ./data:/data
    environment:
      - TZ=America/New_York
      - NAS_MODE=live
      - NAS_AIRPORTS=MIA,FLL,PBI
      - NAS_DEFAULT_AIRPORT=KMIA
      - NAS_ALERT_TYPES=groundstop,gdp,delay
```

Without `NAS_TIMEZONE`, MeshMonitor's `TZ` is used. The cache and alert ledger live in `/data/scripts/nas_cache` by default, a separate folder from the companion scripts' caches.

## 3. Auto Responder trigger

Settings → Automation → Auto Responder → **Add Trigger**:

| Field | Value |
|---|---|
| Trigger | `!nas, !nas {cmd}, !nas {cmd} {arg}` (or one trigger per command) |
| Type | Script |
| Response | `/data/scripts/national_airspace_system_status.py` |

The script reads the full message from `MESSAGE` and parses it itself, so `!nas`, `/nas`, `!nas airport KSFO`, `!nas weather KMIA`, etc. all work through the same script.

### Commands

| Command | Reply |
|---|---|
| `!nas` / `!nas status` | National summary: ground stops, delay programs, delays, closures |
| `!nas airport KMIA` | One airport: active events, runway configuration and arrival rate when the FAA lists them |
| `!nas delays` | Ground delay programs, airspace flow programs, and arrival/departure delays |
| `!nas groundstops` | Active ground stops |
| `!nas closures` | Airports with closure NOTAMs on NAS Status |
| `!nas weather KMIA` | Latest METAR with flight category (VFR / MVFR / IFR / LIFR) |
| `!nas advisories` | ATCSCC operations plan: planned terminal and en-route constraints |
| `!nas sources` | Version, mode, feed health, watch list and alert types |
| `!nas demo` | Simulated sample alerts |
| `!nas help` | Command list |

Airports can be given as FAA (`MIA`) or ICAO (`KMIA`) identifiers.

## 4. Timer Trigger (automatic alerts)

Open the source's **Automation** tab → **Timer Triggers**:

| Field | Value |
|---|---|
| Name | National Airspace System Status (auto-filled from `mm_meta`) |
| Schedule | `*/5 * * * *` |
| Type | Script |
| Script | `/data/scripts/national_airspace_system_status.py` |
| Channel | the channel that should receive alerts |

Each run compares the current FAA picture with the persistent ledger in the cache folder:

- **New** event of a type in `NAS_ALERT_TYPES` at a watched airport → one alert.
- A ground stop or ground delay program whose **end time changes** → one `EXTENDED` / `UPDATED` alert (`NAS_ALERT_UPDATES`).
- An event that has been **gone for `NAS_CLEAR_GRACE_MINUTES`** (default 10) → one `✅ … ENDED` alert (`NAS_ALERT_CLEARED`).
- An event that reappears within `NAS_REALERT_MINUTES` (default 30) of ending is not announced again.

No alert is ever sent from stale cached data, and nothing is marked as ended while the FAA feeds are unreachable. FAA data is fetched at most every `NAS_REFRESH_SECONDS` (default 120), however often the timer runs.

If more than 5 alerts are due at once (for example on the very first run with `NAS_ALERT_TYPES=all`), the fifth message summarizes the rest.

## MQTT inside MeshMonitor

MQTT publishing is **off** inside MeshMonitor unless `NAS_MQTT_ALLOW_IN_MESHMONITOR=true`, so a standalone instance and MeshMonitor don't publish the same event twice. Commands that arrived through an MQTT bridge (`VIA_MQTT=true`) never publish, which prevents bridge loops.

## Troubleshooting

| Reply | Fix |
|---|---|
| `⚠️ Config: NAS_AIRPORTS: invalid airport 'K!!'` | Correct the variable shown |
| `⚠️ FAA NAS data unavailable (…)` | Both FAA feeds failed and no cache younger than `NAS_MAX_CACHE_AGE_MINUTES` exists. Check network access from the container. |
| `… \| CACHED 12M` | The FAA is unreachable; the reply uses cached data of that age |
| `❓ No METAR for KXYZ` | Use the airport's ICAO identifier; not every airport reports METARs |
| `{"response": ""}` from the timer | Nothing new. Use `!nas sources` to check the watch list and alert types. |

Run with `NAS_DEBUG=true` to write diagnostics to MeshMonitor's logs (stderr).
