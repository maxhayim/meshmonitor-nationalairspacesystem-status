# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in National Airspace System Status, please report it privately through [GitHub's private vulnerability reporting](https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/security/advisories/new) or contact the maintainer directly.

Do not publish exploit details publicly before coordination.

## Supported Versions

| Version | Supported |
|---|---|
| v1.0.x | ✅ |

## RF Network Warning

Mesh traffic (Meshtastic, MeshCore, or any other mesh network MeshMonitor supports) may be observable depending on network configuration.

Do not transmit API keys, secrets, or sensitive information over public mesh channels.

Use Direct Messages when possible.

## Not for Flight Operations

This project relays public FAA and NOAA information for situational awareness only. It is not an official source, can be delayed or incomplete, and must not be used for flight planning or operational decisions. Use official FAA sources and briefings.

## Secure Development Practices

- No credentials are needed for the data sources. The only optional secret, `NAS_MQTT_PASSWORD`, comes only from the environment and is never included in mesh messages, MQTT events, logs, or status replies.
- `.env` files are git-ignored. `.env.example` contains no real secrets.
- Network access is limited to the configured FAA NAS Status and AviationWeather.gov endpoints (and an optional MQTT broker). No scraping.
- All provider responses are schema-validated before use and before caching. Malformed data is dropped, not trusted.
- The FAA XML feed is parsed with the standard library after refusing any document that contains a DTD or entity declaration, and responses are size-capped (4 MiB).
- Airport identifiers from mesh messages are validated (`^[A-Z0-9]{3,4}$`) before they are used in a request URL or file name.
- Cache and state files are written atomically and are size-bounded.
- In MeshMonitor mode stdout carries only the JSON response. Errors go to stderr, so tracebacks never reach the mesh.
- MQTT is off by default, off inside MeshMonitor unless explicitly allowed, and never republishes bridge traffic (`VIA_MQTT=true`).
- `mosquitto_pub -P` places the MQTT password on the local process command line. Use a dedicated, low-privilege broker account.

## Optional Dashboard (`--serve`)

- Read-only: it serves one page, a JSON status endpoint, and a fixed allow-list of icon files. It never accepts input that changes state.
- Binds to `127.0.0.1` by default. It has **no authentication**; if you set `NAS_WEB_HOST=0.0.0.0`, put it behind a VPN such as Tailscale rather than exposing it to the internet.
- The page renders feed text with `textContent` only (no HTML injection from feed data) and is sent with a restrictive Content-Security-Policy.
