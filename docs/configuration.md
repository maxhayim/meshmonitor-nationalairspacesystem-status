# Configuration Reference

All settings are environment variables with the `NAS_` prefix. A complete template is in [`.env.example`](../.env.example).

Invalid values are **reported, never silently replaced**: the standalone poller exits with the error, Auto Responder replies `⚠️ Config: …`, and the Timer Trigger sends nothing and logs the error to stderr.

---

## Core

| Variable | Default | Valid values | Description |
|---|---|---|---|
| `NAS_MODE` | `demo` | `demo`, `live` | `demo` returns simulated, clearly labeled sample alerts and never touches the network |
| `NAS_AIRPORTS` | *(empty = all)* | comma list of FAA or ICAO IDs | Watch list. Limits automatic alerts to these airports and lists them first in replies |
| `NAS_DEFAULT_AIRPORT` | *(only watch-list airport)* | FAA or ICAO ID | Used by `!nas airport` and `!nas weather` when no ID is given |
| `NAS_TIMEZONE` | `TZ`, else `UTC` | IANA name, e.g. `America/New_York` | Time zone for times in replies. Named zones need Python 3.9+ (or `backports.zoneinfo` on 3.8) |
| `NAS_MAX_LEN` | `200` | `60`–`200` | Maximum characters per mesh message |

Airport IDs must match `^[A-Z0-9]{3,4}$` (case-insensitive). `KMIA` and `MIA` are the same airport.

## Automatic alerts

| Variable | Default | Valid values | Description |
|---|---|---|---|
| `NAS_ALERT_TYPES` | `groundstop,gdp` | any of `groundstop`, `gdp`, `delay`, `closure`, `afp`, `deicing`, `other`, or `all`; empty disables alerts | Event types announced by the Timer Trigger / poller |
| `NAS_ALERT_CLEARED` | `true` | `true` / `false` | Send `✅ … ENDED` when an alerted event disappears |
| `NAS_ALERT_UPDATES` | `true` | `true` / `false` | Send `EXTENDED` / `UPDATED` when a ground stop or GDP end time changes |
| `NAS_CLEAR_GRACE_MINUTES` | `10` | `0`–`1440` | How long an event must be missing before it counts as ended |
| `NAS_REALERT_MINUTES` | `30` | `0`–`1440` | An event that returns within this time after ending is not re-announced |

Aliases accepted in `NAS_ALERT_TYPES`: `gs`, `groundstops` → `groundstop`; `gdps` → `gdp`; `delays` → `delay`; `closures`, `closed` → `closure`; `afps`, `flow` → `afp`; `ice` → `deicing`.

`closure` is off by default because NAS Status lists long-running partial-closure NOTAMs (for example "closed to non-scheduled transient GA") that would otherwise alert at every major airport on the first run.

## Data sources

| Variable | Default | Valid values | Description |
|---|---|---|---|
| `NAS_FAA_BASE` | `https://nasstatus.faa.gov` | http(s) URL | FAA NAS Status base URL |
| `NAS_AWC_BASE` | `https://aviationweather.gov` | http(s) URL | AviationWeather.gov base URL |
| `NAS_WEATHER` | `true` | `true` / `false` | Enable `!nas weather` |
| `NAS_REFRESH_SECONDS` | `120` | `60`–`3600` | FAA airport data refresh interval |
| `NAS_WEATHER_REFRESH_SECONDS` | `600` | `120`–`7200` | METAR cache lifetime per station |
| `NAS_PLAN_REFRESH_SECONDS` | `600` | `120`–`7200` | Operations plan refresh interval |
| `NAS_MAX_CACHE_AGE_MINUTES` | `30` | `1`–`1440` | Oldest FAA data shown (as `CACHED <age>`) when the FAA is unreachable |

## Runtime

| Variable | Default | Valid values | Description |
|---|---|---|---|
| `NAS_POLL_INTERVAL` | `120` | `60`–`86400` | Seconds between checks in standalone mode |
| `NAS_CACHE_DIR` | `<script dir>/nas_cache` | path | Cache files and the alert ledger (`state.json`) |
| `NAS_HTTP_TIMEOUT` | `10` | `1`–`60` | Seconds per HTTP request (MeshMonitor stops scripts after 30 s) |
| `NAS_DEBUG` | `false` | `true` / `false` | Diagnostics to stderr |

## Optional dashboard (`--serve`)

| Variable | Default | Description |
|---|---|---|
| `NAS_WEB_HOST` | `127.0.0.1` | Bind address. The dashboard has no authentication; keep it local or behind a VPN |
| `NAS_WEB_PORT` | `8787` | Port |

## MQTT (optional)

| Variable | Default | Description |
|---|---|---|
| `NAS_MQTT_HOST` | *(empty = off)* | Broker host; MQTT is disabled while empty |
| `NAS_MQTT_PORT` | `1883` | Broker port |
| `NAS_MQTT_TOPIC` | `national-airspace-system-status/events` | Topic |
| `NAS_MQTT_USERNAME` / `NAS_MQTT_PASSWORD` | *(empty)* | Credentials (environment only) |
| `NAS_MQTT_TLS` | `false` | Pass `--tls-version tlsv1.2` to `mosquitto_pub` |
| `NAS_MQTT_ALLOW_IN_MESHMONITOR` | `false` | Allow publishing when run by MeshMonitor |

## Variables read from MeshMonitor

| Variable | Use |
|---|---|
| `MESSAGE` | Presence selects Auto Responder mode; holds the received message |
| `TIMER_NAME` | Presence (without `MESSAGE`) selects Timer Trigger mode |
| `TZ` | Time zone fallback |
| `VIA_MQTT` | `true` suppresses MQTT publishing (loop prevention) |
