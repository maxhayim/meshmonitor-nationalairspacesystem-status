# Data Providers

National Airspace System Status uses public U.S. government data only. No API keys, no accounts, no scraping. Every endpoint below was requested live on 2026-12-01 and returned the format described.

---

## 🛫 FAA NAS Status: airport events (JSON)

- Endpoint: `https://nasstatus.faa.gov/api/airport-events` (base overridable with `NAS_FAA_BASE`)
- Used for: ground stops, ground delay programs, arrival and departure delays, closure NOTAMs, deicing, runway configuration and airport arrival rate
- One entry per airport that currently has something to report. An airport that is not listed has no FAA-reported events.
- **Primary source.** It carries exact start and end times (UTC) and is what the FAA NAS Status web page itself displays.
- ⚠️ This is the JSON API behind the public [nasstatus.faa.gov](https://nasstatus.faa.gov/) page. It is public but **not formally documented**, so its fields could change without notice. The script validates the schema and falls back to the XML feed below if it breaks.

## 🛫 FAA NAS Status: airport status information (XML)

- Endpoint: `https://nasstatus.faa.gov/api/airport-status-information`
- The long-standing FAA airport status feed (`AIRPORT_STATUS_INFORMATION`), grouped into delay types: ground stop programs, ground delay programs, general arrival/departure delays, airport closures, airspace flow programs
- **Secondary source.** Events it lists that the JSON feed does not (for example a second closure NOTAM at the same airport, or airspace flow programs) are added; duplicates are dropped.
- It also supplies the "FAA update" time shown at the end of replies.
- The XML is parsed generically, so a delay type the parser does not know still appears as an `other` event.
- Documents containing a DTD or entity declarations are refused.

## 📋 FAA NAS Status: ATCSCC operations plan (JSON)

- Endpoint: `https://nasstatus.faa.gov/api/operations-plan`
- Used for: `!nas advisories`, the planned terminal and en-route constraints from the Air Traffic Control System Command Center's daily operations plan (for example `AFTER 1600 SFO GS/GDP?`)
- These are **plans**, not active programs. A planned item may never happen.
- Same caveat as the airport events JSON: public but not formally documented.

## 🌦️ AviationWeather.gov Data API (METAR)

- Endpoint: `https://aviationweather.gov/api/data/metar?ids=<ICAO>&format=json` (base overridable with `NAS_AWC_BASE`)
- Operated by NOAA's National Weather Service Aviation Weather Center; documented at [aviationweather.gov/data/api](https://aviationweather.gov/data/api/)
- Used for: `!nas weather <ID>`, the latest METAR and its flight category
- Needs ICAO identifiers. `MIA` is mapped to `KMIA`, and common Alaska, Hawaii, Guam, Puerto Rico and U.S. Virgin Islands airports are mapped to their `P…`/`T…` codes. An unknown station returns HTTP 204, reported as "No METAR".
- Cached for 10 minutes per station (`NAS_WEATHER_REFRESH_SECONDS`).

---

## Refresh, cache and backoff

| Data | Default refresh | Cached fallback |
|---|---|---|
| Airport events + status XML | 120 s (`NAS_REFRESH_SECONDS`, minimum 60) | up to 30 min (`NAS_MAX_CACHE_AGE_MINUTES`), labeled `CACHED <age>` |
| Operations plan | 10 min | up to 6 h |
| METAR | 10 min per station | up to 3 h |

On HTTP errors the script backs off exponentially (30 s doubling to 30 min); on HTTP 429 it honors `Retry-After` (default 10 min). Responses that fail validation are never cached.

The FAA publishes no rate limit for these endpoints. The defaults stay close to the NAS Status page's own refresh rate (about once a minute).

---

## Not Supported (Documented Only)

| Source | Why not |
|---|---|
| FAA NOTAM API / NOTAM Search | Requires registration and API credentials; full NOTAMs are out of scope. Closure NOTAMs that NAS Status lists are shown. |
| ATCSCC advisories database (fly.faa.gov/adv) | HTML pages only; would require scraping. Advisory links from the JSON feed are kept in MQTT/dashboard data. |
| TFRs (tfr.faa.gov) | No validated machine-readable endpoint was confirmed for this release. |
| TAFs, PIREPs, SIGMETs | Available from AviationWeather.gov but not implemented in v1.0.0. |
| Airline flight status / aircraft positions | Commercial data, and aircraft tracking belongs to MeshMonitor and Sky and Sea Alert. |
