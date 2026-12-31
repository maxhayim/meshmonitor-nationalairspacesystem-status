#!/usr/bin/env python3
# mm_meta:
#   name: National Airspace System Status
#   emoji: 🛫
#   language: Python
#   version: 1.0.0
#   author: maxhayim
#   source: maxhayim/meshmonitor-nationalairspacesystem-status/national_airspace_system_status.py
"""
National Airspace System Status — v1.0.0

A lightweight MeshMonitor script providing emoji-based FAA airport delays,
ground stops, ground delay programs, airport closures, ATCSCC operations-plan
advisories, and METAR weather over Meshtastic and MeshCore networks.

Independent companion to Orbit and Launch Alert and Sky and Sea Alert
(maxhayim/meshmonitor-orbitandlaunch-alert, maxhayim/meshmonitor-skyandsea-alert).
It does not track aircraft; it reports the operational status of the airspace.

Not affiliated with, endorsed by, or an official product of the FAA.

Data providers (public, no API keys):
- FAA NAS Status, airport events (JSON):   https://nasstatus.faa.gov/api/airport-events
- FAA NAS Status, airport status (XML):    https://nasstatus.faa.gov/api/airport-status-information
- FAA NAS Status, ATCSCC operations plan:  https://nasstatus.faa.gov/api/operations-plan
- AviationWeather.gov Data API (METAR):    https://aviationweather.gov/api/data/metar

Run modes:
- MeshMonitor Auto Responder: if the MESSAGE env var exists, the script parses
  one `!nas` command and prints exactly one JSON object {"response": "..."}.
- MeshMonitor Timer Trigger: if TIMER_NAME exists (and MESSAGE does not), the
  script runs one notification cycle and prints {"response": ""} (nothing new)
  or {"response": "..."} / {"responses": [...]}. A persistent ledger prevents repeats.
- Standalone: polls on an interval and prints alerts to stdout, with optional
  MQTT publish via mosquitto_pub (disabled by default). `--once` runs one cycle.
- Dashboard: `--serve` starts an optional read-only web status page
  (Python standard library only, bound to 127.0.0.1 by default).

No scraping. No API keys. No direct radio transmission.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from zoneinfo import ZoneInfo  # type: ignore  # Python 3.9+
except Exception:  # pragma: no cover - Python 3.8
    try:
        from backports.zoneinfo import ZoneInfo  # type: ignore
    except Exception:
        ZoneInfo = None  # type: ignore

NAS_VERSION = "v1.0.0"
NAS_NAME = "National Airspace System Status"
NAS_SOURCE = "national-airspace-system-status"
NAS_REPO_URL = "https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status"
USER_AGENT = f"{NAS_SOURCE}/{NAS_VERSION} (+{NAS_REPO_URL})"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ASSET_DIR = os.path.join(SCRIPT_DIR, "docs", "assets")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MODES = ("demo", "live")
MODE_ALIASES = {"nas": "live", "faa": "live", "on": "live"}

DEFAULT_FAA_BASE = "https://nasstatus.faa.gov"
DEFAULT_AWC_BASE = "https://aviationweather.gov"

# Event kinds (also the values accepted by NAS_ALERT_TYPES).
KINDS = ("groundstop", "gdp", "delay", "closure", "afp", "deicing", "other")
KIND_ALIASES = {
    "gs": "groundstop", "groundstops": "groundstop", "ground_stop": "groundstop", "stop": "groundstop",
    "gdps": "gdp", "ground_delay": "gdp", "delays": "delay", "closures": "closure", "closed": "closure",
    "afps": "afp", "flow": "afp", "ice": "deicing",
}
DEFAULT_ALERT_TYPES = ("groundstop", "gdp")

KIND_EMOJI = {
    "groundstop": "🛑", "gdp": "⏳", "delay": "🕒", "closure": "🚧",
    "afp": "🌀", "deicing": "❄️", "other": "📣",
}

FLIGHT_CATEGORY_EMOJI = {"VFR": "🟢", "MVFR": "🔵", "IFR": "🔴", "LIFR": "🟣"}

# MeshMonitor truncates script responses to 200 characters.
MESHMONITOR_MAX_LEN = 200
MIN_MAX_LEN = 60
# Timer Trigger: at most this many messages per run (the rest are summarised).
MAX_TIMER_MESSAGES = 5
# Upper bound for one provider response.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
# Polite floor for FAA refreshes (the NAS Status page itself refreshes about once a minute).
MIN_REFRESH_S = 60
METAR_CACHE_FILES_MAX = 50

# FAA location identifier <-> ICAO for airports outside the contiguous US,
# where the ICAO code is not simply "K" + FAA identifier.
NON_K_ICAO = {
    "ANC": "PANC", "FAI": "PAFA", "JNU": "PAJN", "KTN": "PAKT", "SIT": "PASI", "BET": "PABE",
    "HNL": "PHNL", "OGG": "PHOG", "KOA": "PHKO", "LIH": "PHLI", "ITO": "PHTO",
    "GUM": "PGUM", "SPN": "PGSN",
    "SJU": "TJSJ", "BQN": "TJBQ", "PSE": "TJPS", "STT": "TIST", "STX": "TISX",
}
ICAO_TO_FAA = {v: k for k, v in NON_K_ICAO.items()}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"\.\d+(?=[+-]\d\d:\d\d$)", "", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_faa_update_time(value: Any) -> Optional[datetime]:
    """'Tue Dec 1 02:57:12 2026 GMT' -> aware UTC datetime."""
    if not isinstance(value, str):
        return None
    s = re.sub(r"\s+", " ", value.strip()).replace(" GMT", "").replace(" UTC", "")
    try:
        return datetime.strptime(s, "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _log(msg: str) -> None:
    """Diagnostics go to stderr only (stdout must stay JSON in MeshMonitor)."""
    if os.getenv("NAS_DEBUG", "").lower() in ("1", "true", "yes"):
        print(f"[nas] {msg}", file=sys.stderr)


def _status(msg: str) -> None:
    print(msg, file=sys.stderr if running_in_meshmonitor() else sys.stdout, flush=True)


def clamp_text(s: str, max_len: int = MESHMONITOR_MAX_LEN) -> str:
    s = re.sub(r"[ \t]+", " ", (s or "").replace("\r", " ").replace("\n", " ")).strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip(" |,") + "…"


def fit_parts(parts: List[str], max_len: int, sep: str = " | ", more: Optional[Callable[[int], str]] = None) -> str:
    """Join as many parts as fit within max_len, adding a '+N more' tail if given."""
    parts = [p for p in parts if p]
    out: List[str] = []
    for i, p in enumerate(parts):
        candidate = sep.join(out + [p])
        rest = len(parts) - i - 1
        tail = (sep + more(rest)) if (more and rest) else ""
        if len(candidate + tail) > max_len and out:
            remaining = len(parts) - i
            return clamp_text(sep.join(out) + ((sep + more(remaining)) if more else ""), max_len)
        out.append(p)
    return clamp_text(sep.join(out), max_len)


def fmt_minutes(minutes: Optional[float]) -> str:
    if minutes is None:
        return ""
    m = int(round(float(minutes)))
    if m < 60:
        return f"{m}m"
    h, r = divmod(m, 60)
    return f"{h}h{r:02d}m" if r else f"{h}h"


def parse_duration_text(text: Any) -> Optional[int]:
    """'3 hours and 48 minutes' / '54 minutes' / '1 hour' -> minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
    t = text.lower()
    h = re.search(r"(\d+)\s*hour", t)
    m = re.search(r"(\d+)\s*min", t)
    if not h and not m:
        return int(t) if t.strip().isdigit() else None
    return (int(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0)


def _float_or_none(v: Any) -> Optional[float]:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


TREND_ARROWS = {"increasing": "↑", "decreasing": "↓", "steady": "→"}


# ---------------------------------------------------------------------------
# Airport identifiers
# ---------------------------------------------------------------------------

class ConfigError(ValueError):
    pass


_AIRPORT_RE = re.compile(r"^[A-Z0-9]{3,4}$")


def parse_airport(value: Any) -> Tuple[str, str]:
    """Return (faa_id, icao_id) for 'KMIA', 'MIA', 'PHNL', 'HNL', 'TJSJ', ...

    FAA NAS Status uses FAA location identifiers (MIA); METARs use ICAO (KMIA).
    """
    s = str(value or "").strip().upper()
    if not _AIRPORT_RE.match(s):
        raise ConfigError(f"invalid airport '{str(value)[:8]}' (use e.g. KMIA or MIA)")
    if len(s) == 4:
        if s in ICAO_TO_FAA:
            return ICAO_TO_FAA[s], s
        if s[0] == "K" and s[1:].isalpha():
            return s[1:], s
        if s[:2] in ("PA", "PH", "PG") and s[2:].isalpha():
            return s[1:], s
        return s, s
    if s in NON_K_ICAO:
        return s, NON_K_ICAO[s]
    if s.isalpha():
        return s, "K" + s
    return s, s


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _split_csv(value: str) -> List[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def resolve_timezone(name: str) -> tzinfo:
    if not name or name.upper() in ("UTC", "Z", "GMT"):
        return timezone.utc
    if ZoneInfo is None:
        raise ConfigError(f"time zone '{name}' needs Python 3.9+ or backports.zoneinfo (or use UTC)")
    try:
        return ZoneInfo(name)
    except Exception:
        raise ConfigError(f"unknown time zone '{name}'")


@dataclass
class Config:
    mode: str = "demo"
    airports: List[str] = field(default_factory=list)          # FAA ids (watch list; empty = all)
    default_airport: str = ""                                   # FAA id
    alert_types: List[str] = field(default_factory=lambda: list(DEFAULT_ALERT_TYPES))
    alert_cleared: bool = True
    alert_updates: bool = True
    clear_grace_min: int = 10
    realert_min: int = 30
    tz_name: str = "UTC"
    tz: tzinfo = timezone.utc
    faa_base: str = DEFAULT_FAA_BASE
    awc_base: str = DEFAULT_AWC_BASE
    weather: bool = True
    refresh_s: int = 120
    weather_refresh_s: int = 600
    plan_refresh_s: int = 600
    max_cache_age_s: int = 1800
    cache_dir: str = ""
    http_timeout: int = 10
    max_len: int = MESHMONITOR_MAX_LEN
    poll_interval: int = 120
    web_host: str = "127.0.0.1"
    web_port: int = 8787
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_topic: str = "national-airspace-system-status/events"
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_tls: bool = False
    mqtt_allow_in_meshmonitor: bool = False
    errors: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# --instance: one data folder per timer
# ---------------------------------------------------------------------------

INSTANCE_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


def instance_name(argv: Optional[List[str]] = None) -> str:
    """The NAME from `--instance=NAME` (or `--instance NAME`), or "".

    A MeshMonitor timer passes it in its Script arguments. Each instance keeps
    its own data folder, so two timers running this script (for example one on
    Meshtastic and one on MeshCore) never share a record of what was sent.
    Raises ValueError for a name that is not 1-32 letters, digits, - or _.
    """
    args = sys.argv[1:] if argv is None else argv
    for i, arg in enumerate(args):
        if arg.startswith("--instance="):
            name = arg.split("=", 1)[1].strip()
        elif arg == "--instance" and i + 1 < len(args):
            name = args[i + 1].strip()
        else:
            continue
        if not INSTANCE_RE.fullmatch(name):
            raise ValueError(f"--instance must be 1-32 letters, digits, - or _ (got {name!r})")
        return name
    return ""


def with_instance(path: str, argv: Optional[List[str]] = None) -> str:
    """`path` with `_NAME` appended when `--instance=NAME` was given."""
    name = instance_name(argv)
    return f"{path.rstrip(os.sep)}_{name}" if name else path


def load_config(env: Optional[Dict[str, str]] = None) -> Config:
    """Read NAS_* variables. Invalid values are reported in cfg.errors, never silently replaced."""
    env = dict(os.environ) if env is None else env
    cfg = Config()
    errs = cfg.errors

    def get(name: str, default: str = "") -> str:
        v = env.get(name)
        return default if v is None else v.strip()

    def get_int(name: str, default: int, lo: int, hi: int) -> int:
        raw = get(name)
        if raw == "":
            return default
        try:
            v = int(raw)
        except ValueError:
            errs.append(f"{name}: '{raw[:12]}' is not a whole number")
            return default
        if not lo <= v <= hi:
            errs.append(f"{name}: {v} out of range {lo}..{hi}")
            return default
        return v

    def get_bool(name: str, default: bool) -> bool:
        raw = get(name).lower()
        if raw == "":
            return default
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
        errs.append(f"{name}: '{raw[:12]}' is not true/false")
        return default

    mode = get("NAS_MODE", "demo").lower()
    mode = MODE_ALIASES.get(mode, mode)
    if mode not in MODES:
        errs.append(f"NAS_MODE: '{mode[:16]}' (use demo or live)")
        mode = "demo"
    cfg.mode = mode

    for raw in _split_csv(get("NAS_AIRPORTS")):
        try:
            faa, _ = parse_airport(raw)
            if faa not in cfg.airports:
                cfg.airports.append(faa)
        except ConfigError as e:
            errs.append(f"NAS_AIRPORTS: {e}")
    if get("NAS_DEFAULT_AIRPORT"):
        try:
            cfg.default_airport = parse_airport(get("NAS_DEFAULT_AIRPORT"))[0]
        except ConfigError as e:
            errs.append(f"NAS_DEFAULT_AIRPORT: {e}")
    elif len(cfg.airports) == 1:
        cfg.default_airport = cfg.airports[0]

    if get("NAS_ALERT_TYPES") != "" or "NAS_ALERT_TYPES" in env:
        types: List[str] = []
        for t in _split_csv(get("NAS_ALERT_TYPES").lower()):
            if t in ("all", "*"):
                types = list(KINDS)
                break
            t = KIND_ALIASES.get(t, t)
            if t not in KINDS:
                errs.append(f"NAS_ALERT_TYPES: unknown type '{t[:16]}' (use {','.join(KINDS)})")
            elif t not in types:
                types.append(t)
        cfg.alert_types = types
    cfg.alert_cleared = get_bool("NAS_ALERT_CLEARED", True)
    cfg.alert_updates = get_bool("NAS_ALERT_UPDATES", True)
    cfg.clear_grace_min = get_int("NAS_CLEAR_GRACE_MINUTES", 10, 0, 1440)
    cfg.realert_min = get_int("NAS_REALERT_MINUTES", 30, 0, 1440)

    tz_name = get("NAS_TIMEZONE") or get("TZ") or "UTC"
    try:
        cfg.tz = resolve_timezone(tz_name)
        cfg.tz_name = tz_name
    except ConfigError as e:
        errs.append(f"NAS_TIMEZONE: {e}")

    for name, attr, default in (("NAS_FAA_BASE", "faa_base", DEFAULT_FAA_BASE),
                                ("NAS_AWC_BASE", "awc_base", DEFAULT_AWC_BASE)):
        v = (get(name) or default).rstrip("/")
        if not re.match(r"^https?://[A-Za-z0-9.-]+(:\d+)?(/[^\s]*)?$", v):
            errs.append(f"{name}: '{v[:40]}' is not an http(s) URL")
            v = default
        setattr(cfg, attr, v)

    cfg.weather = get_bool("NAS_WEATHER", True)
    cfg.refresh_s = get_int("NAS_REFRESH_SECONDS", 120, MIN_REFRESH_S, 3600)
    cfg.weather_refresh_s = get_int("NAS_WEATHER_REFRESH_SECONDS", 600, 120, 7200)
    cfg.plan_refresh_s = get_int("NAS_PLAN_REFRESH_SECONDS", 600, 120, 7200)
    cfg.max_cache_age_s = get_int("NAS_MAX_CACHE_AGE_MINUTES", 30, 1, 1440) * 60
    cfg.cache_dir = get("NAS_CACHE_DIR") or os.path.join(SCRIPT_DIR, "nas_cache")
    try:
        cfg.cache_dir = with_instance(cfg.cache_dir)
    except ValueError as e:
        errs.append(str(e))
    cfg.http_timeout = get_int("NAS_HTTP_TIMEOUT", 10, 1, 60)
    cfg.max_len = get_int("NAS_MAX_LEN", MESHMONITOR_MAX_LEN, MIN_MAX_LEN, MESHMONITOR_MAX_LEN)
    cfg.poll_interval = get_int("NAS_POLL_INTERVAL", 120, MIN_REFRESH_S, 86400)
    cfg.web_host = get("NAS_WEB_HOST", "127.0.0.1") or "127.0.0.1"
    cfg.web_port = get_int("NAS_WEB_PORT", 8787, 1, 65535)

    cfg.mqtt_host = get("NAS_MQTT_HOST")
    cfg.mqtt_port = get_int("NAS_MQTT_PORT", 1883, 1, 65535)
    cfg.mqtt_topic = get("NAS_MQTT_TOPIC") or cfg.mqtt_topic
    cfg.mqtt_username = get("NAS_MQTT_USERNAME")
    cfg.mqtt_password = get("NAS_MQTT_PASSWORD")
    cfg.mqtt_tls = get_bool("NAS_MQTT_TLS", False)
    cfg.mqtt_allow_in_meshmonitor = get_bool("NAS_MQTT_ALLOW_IN_MESHMONITOR", False)
    return cfg


# ---------------------------------------------------------------------------
# HTTP, cache and persistent state
# ---------------------------------------------------------------------------

class ProviderError(RuntimeError):
    def __init__(self, msg: str, code: Optional[int] = None):
        super().__init__(msg)
        self.code = code


class RateLimited(ProviderError):
    def __init__(self, msg: str, retry_after_s: Optional[int] = None):
        super().__init__(msg, 429)
        self.retry_after_s = retry_after_s


def atomic_write_json(path: str, data: Any) -> None:
    """Write JSON atomically (temp file in the same directory + os.replace)."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: str) -> Optional[Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def http_get(url: str, timeout: int, accept: str = "application/json") -> Tuple[int, bytes]:
    """GET a URL. Returns (status, body). Raises RateLimited / ProviderError."""
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", accept)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ProviderError("response too large")
            return resp.status, body
    except urllib.error.HTTPError as e:
        if e.code == 429:
            ra = e.headers.get("Retry-After") if e.headers else None
            secs = int(ra) if ra and ra.strip().isdigit() else None
            raise RateLimited("HTTP 429 rate limited", secs)
        raise ProviderError(f"HTTP {e.code}", e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ProviderError(f"network error: {getattr(e, 'reason', e)}")


class Store:
    """Persistent cache + state (active events, recently cleared, backoff)."""

    ACTIVE_MAX = 1000
    CLEARED_TTL_S = 2 * 86400

    def __init__(self, cache_dir: str):
        self.dir = cache_dir
        self.state_path = os.path.join(cache_dir, "state.json")
        st = read_json(self.state_path)
        if not isinstance(st, dict):
            st = {}
        self.active: Dict[str, Dict[str, Any]] = st.get("active") if isinstance(st.get("active"), dict) else {}
        self.cleared: Dict[str, float] = st.get("cleared") if isinstance(st.get("cleared"), dict) else {}
        self.backoff: Dict[str, Dict[str, Any]] = st.get("backoff") if isinstance(st.get("backoff"), dict) else {}

    def path(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def load(self, name: str) -> Optional[Dict[str, Any]]:
        data = read_json(self.path(name))
        if not isinstance(data, dict) or "fetched" not in data or "data" not in data:
            return None
        if _parse_iso(data.get("fetched")) is None:
            return None
        return data

    def save(self, name: str, payload: Any, source: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        rec = {"fetched": _iso(now or _utcnow()), "source": source, "version": NAS_VERSION, "data": payload}
        atomic_write_json(self.path(name), rec)
        if name.startswith("metar_"):
            self._prune("metar_", METAR_CACHE_FILES_MAX)
        return rec

    def _prune(self, prefix: str, keep: int) -> None:
        try:
            files = [f for f in os.listdir(self.dir) if f.startswith(prefix) and f.endswith(".json")]
        except OSError:
            return
        if len(files) <= keep:
            return
        files.sort(key=lambda f: os.path.getmtime(self.path(f)))
        for f in files[: len(files) - keep]:
            try:
                os.unlink(self.path(f))
            except OSError:
                pass

    def in_backoff(self, provider: str, now: float) -> bool:
        b = self.backoff.get(provider) or {}
        return float(b.get("until", 0)) > now

    def record_failure(self, provider: str, now: float, retry_after_s: Optional[int] = None) -> None:
        b = self.backoff.get(provider) or {}
        n = int(b.get("failures", 0)) + 1
        delay = retry_after_s if retry_after_s else min(1800, 30 * (2 ** (n - 1)))
        self.backoff[provider] = {"failures": n, "until": now + delay}

    def record_success(self, provider: str) -> None:
        self.backoff.pop(provider, None)

    def prune(self, now: float) -> None:
        for k in [k for k, t in self.cleared.items() if now - float(t) > self.CLEARED_TTL_S]:
            del self.cleared[k]
        if len(self.active) > self.ACTIVE_MAX:
            order = sorted(self.active, key=lambda k: float(self.active[k].get("seen", 0)))
            for k in order[: len(self.active) - self.ACTIVE_MAX]:
                del self.active[k]

    def flush(self, now: Optional[float] = None) -> None:
        self.prune(time.time() if now is None else now)
        atomic_write_json(self.state_path, {"version": NAS_VERSION, "active": self.active,
                                            "cleared": self.cleared, "backoff": self.backoff})


@dataclass
class FetchResult:
    """Data plus provenance, so stale data is never shown as fresh."""

    data: Any
    fetched: datetime
    from_cache: bool
    stale: bool
    error: str = ""

    def age_label(self, now: datetime) -> str:
        mins = max(0, int((now - self.fetched).total_seconds() // 60))
        if mins < 60:
            return f"{mins}M"
        if mins < 2880:
            return f"{mins // 60}H"
        return f"{mins // 1440}D"


def cached_fetch(store: Store, name: str, provider: str, refresh_s: float, max_age_s: float,
                 fetch: Callable[[], Any], now: Optional[datetime] = None) -> FetchResult:
    """Fresh cache, else fetch, else fall back to cache younger than max_age_s.

    `stale` is True whenever the returned data is older than refresh_s.
    Raises ProviderError if nothing usable is available.
    """
    now = now or _utcnow()
    cached = store.load(name)
    cached_at = _parse_iso(cached["fetched"]) if cached else None
    age = (now - cached_at).total_seconds() if cached_at else None
    if cached is not None and age is not None and 0 <= age < refresh_s:
        return FetchResult(cached["data"], cached_at, True, False)

    if store.in_backoff(provider, now.timestamp()):
        error = "backing off"
    else:
        try:
            data = fetch()
            store.record_success(provider)
            rec = store.save(name, data, provider, now)
            return FetchResult(data, _parse_iso(rec["fetched"]) or now, False, False)
        except RateLimited as e:
            store.record_failure(provider, now.timestamp(), e.retry_after_s or 600)
            error = "rate limited"
        except ProviderError as e:
            store.record_failure(provider, now.timestamp())
            error = str(e)
    _log(f"{provider} {name}: {error}")
    if cached is not None and age is not None and age < max_age_s:
        return FetchResult(cached["data"], cached_at, True, True, error)
    raise ProviderError(error or "no data")


# ---------------------------------------------------------------------------
# NAS events model and parsers
# ---------------------------------------------------------------------------

@dataclass
class NasEvent:
    kind: str                       # one of KINDS
    airport: str                    # FAA id, or control element for AFPs
    reason: str = ""
    text: str = ""                  # closure / free text
    direction: str = ""             # "arrival" / "departure" for delays
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    end_text: str = ""              # end time as given in text form (XML feed)
    avg_min: Optional[float] = None
    max_min: Optional[float] = None
    min_text: str = ""
    max_text: str = ""
    trend: str = ""
    ref: str = ""                   # NOTAM number etc. (closures)
    url: str = ""                   # FAA advisory link
    source: str = ""                # "events" or "xml"

    @property
    def key(self) -> str:
        k = f"{self.kind}:{self.airport}"
        if self.direction:
            k += f":{self.direction}"
        if self.kind == "closure":
            k += ":" + (self.ref or re.sub(r"\W+", "", self.text)[:40])
        return k

    @property
    def signature(self) -> str:
        """Changes here produce an UPDATE alert (ground stop / GDP end time changes)."""
        if self.kind in ("groundstop", "gdp"):
            return _iso(self.end) if self.end else self.end_text
        return ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in ("start", "end"):
            d[k] = _iso(d[k]) if d[k] else None
        d["key"] = self.key
        return d


_NOTAM_RE = re.compile(r"^!\S+\s+(\d{1,2}/\d{1,4})\s+\S+\s+(.*?)(?:\s+(\d{10})-(\d{10}|PERM)(?:EST)?)?\s*$")


def notam_time(value: Optional[str]) -> Optional[datetime]:
    """NOTAM date group 'YYMMDDHHMM' (UTC) -> datetime."""
    if not value or not re.match(r"^\d{10}$", value):
        return None
    try:
        return datetime.strptime(value, "%y%m%d%H%M").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def clean_closure_text(simple_text: str, fallback: str = "") -> Tuple[str, str]:
    """'!HNL 11/428 HNL AD AP CLSD TO F-35 VTOL 2611261248-2712291800' -> ('11/428', 'AD AP CLSD TO F-35 VTOL')."""
    s = re.sub(r"\s+", " ", (simple_text or "").strip())
    m = _NOTAM_RE.match(s)
    if m:
        return m.group(1), m.group(2).strip()
    return "", (s or fallback or "").strip()


def closure_window(simple_text: str) -> Tuple[Optional[datetime], Optional[datetime]]:
    m = _NOTAM_RE.match(re.sub(r"\s+", " ", (simple_text or "").strip()))
    return (notam_time(m.group(3)), notam_time(m.group(4))) if m else (None, None)


def _js(d: Any, *path: str) -> Any:
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def _txt(v: Any, n: int = 120) -> str:
    return re.sub(r"\s+", " ", str(v)).strip()[:n] if v not in (None, "") else ""


def parse_airport_events(payload: Any) -> Tuple[List[NasEvent], Dict[str, Dict[str, Any]]]:
    """Parse /api/airport-events JSON. Returns (events, airport_info by FAA id)."""
    if not isinstance(payload, list):
        raise ProviderError("airport-events: unexpected schema (not a list)")
    events: List[NasEvent] = []
    info: Dict[str, Dict[str, Any]] = {}
    for a in payload:
        if not isinstance(a, dict):
            continue
        apt = _txt(a.get("airportId"), 8).upper()
        if not apt:
            continue
        cfgd = a.get("airportConfig") if isinstance(a.get("airportConfig"), dict) else {}
        info[apt] = {
            "name": _txt(a.get("airportLongName"), 60),
            "lat": _float_or_none(a.get("latitude")),
            "lon": _float_or_none(a.get("longitude")),
            "arrival_runways": _txt(cfgd.get("arrivalRunwayConfig"), 40),
            "departure_runways": _txt(cfgd.get("departureRunwayConfig"), 40),
            "arrival_rate": _float_or_none(cfgd.get("arrivalRate")),
        }
        gs = a.get("groundStop")
        if isinstance(gs, dict):
            prob = _txt(gs.get("probabilityOfExtension"), 12)
            events.append(NasEvent("groundstop", apt, reason=_txt(gs.get("impactingCondition"), 60),
                                   start=_parse_iso(gs.get("startTime")), end=_parse_iso(gs.get("endTime")),
                                   text=(f"EXT {prob}" if prob else ""), url=_txt(gs.get("advisoryUrl"), 400),
                                   source="events"))
        gd = a.get("groundDelay")
        if isinstance(gd, dict):
            events.append(NasEvent("gdp", apt, reason=_txt(gd.get("impactingCondition"), 60),
                                   start=_parse_iso(gd.get("startTime")), end=_parse_iso(gd.get("endTime")),
                                   avg_min=_float_or_none(gd.get("avgDelay")), max_min=_float_or_none(gd.get("maxDelay")),
                                   url=_txt(gd.get("advisoryUrl"), 400), source="events"))
        for fld, direction in (("arrivalDelay", "arrival"), ("departureDelay", "departure")):
            dl = a.get(fld)
            if isinstance(dl, dict):
                ad = dl.get("arrivalDeparture") if isinstance(dl.get("arrivalDeparture"), dict) else {}
                events.append(NasEvent("delay", apt, direction=direction, reason=_txt(dl.get("reason"), 60),
                                       min_text=_txt(ad.get("min"), 30), max_text=_txt(ad.get("max"), 30),
                                       avg_min=_float_or_none(dl.get("averageDelay")),
                                       trend=_txt(ad.get("trend") or dl.get("trend"), 12).lower(),
                                       start=_parse_iso(dl.get("updateTime")), source="events"))
        for fld in ("airportClosure", "freeForm"):
            cl = a.get(fld)
            if isinstance(cl, dict):
                ref, text = clean_closure_text(_txt(cl.get("simpleText"), 300), _txt(cl.get("text"), 200))
                if not text:
                    continue
                if ref == "" and cl.get("notamNumber") is not None:
                    ref = _txt(cl.get("notamNumber"), 12)
                events.append(NasEvent("closure", apt, text=text, ref=ref, start=_parse_iso(cl.get("startTime")),
                                       end=_parse_iso(cl.get("endTime")), source="events"))
        de = a.get("deicing")
        if isinstance(de, dict):
            events.append(NasEvent("deicing", apt, start=_parse_iso(de.get("eventTime")), source="events"))
    return events, info


def _kind_from_type_name(name: str) -> str:
    n = name.lower()
    if "ground stop" in n:
        return "groundstop"
    if "ground delay" in n:
        return "gdp"
    if "arrival" in n or "departure" in n:
        return "delay"
    if "closure" in n:
        return "closure"
    if "airspace flow" in n:
        return "afp"
    if "deic" in n:
        return "deicing"
    return "other"


def _flatten(el: ET.Element, skip: Tuple[str, ...] = ()) -> Dict[str, str]:
    """Leaf element text and attributes by tag name, not descending into `skip` subtrees."""
    out: Dict[str, str] = {}
    for sub in el:
        if sub.tag in skip:
            continue
        if len(sub) == 0 and sub.text and sub.text.strip():
            out.setdefault(sub.tag, sub.text.strip())
        for k, v in sub.attrib.items():
            out.setdefault(f"{sub.tag}@{k}", v)
        for k, v in _flatten(sub, skip).items():
            out.setdefault(k, v)
    return out


def parse_status_xml(body: Any) -> Tuple[List[NasEvent], Optional[datetime]]:
    """Parse /api/airport-status-information XML generically.

    Each <Delay_type> has a <Name> and one *_List of items. Items are flattened,
    so element names the feed adds later still yield an event of kind "other".
    """
    if isinstance(body, bytes):
        body = body.decode("utf-8", "replace")
    if not isinstance(body, str) or "<AIRPORT_STATUS_INFORMATION" not in body:
        raise ProviderError("airport-status-information: unexpected schema")
    if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():
        raise ProviderError("airport-status-information: DTD/entities refused")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ProviderError(f"airport-status-information: XML error {e}")
    updated = _parse_faa_update_time((root.findtext("Update_Time") or "").strip())
    events: List[NasEvent] = []
    for dt in root.findall("Delay_type"):
        type_name = (dt.findtext("Name") or "").strip()
        kind = _kind_from_type_name(type_name)
        for lst in list(dt):
            if lst.tag == "Name":
                continue
            for item in list(lst):
                ad_children = [c for c in item if c.tag == "Arrival_Departure"]
                base = _flatten(item, skip=("Arrival_Departure",))
                apt = (base.get("ARPT") or base.get("CTL_Element") or base.get("Name") or "").strip().upper()[:12]
                if not apt:
                    continue
                reason = _txt(base.get("Reason"), 120)
                if kind == "delay" and ad_children:
                    for c in ad_children:
                        direction = (c.attrib.get("Type") or "").strip().lower()
                        events.append(NasEvent("delay", apt, direction=direction if direction in ("arrival", "departure") else "",
                                               reason=reason, min_text=_txt(c.findtext("Min"), 30),
                                               max_text=_txt(c.findtext("Max"), 30),
                                               trend=_txt(c.findtext("Trend"), 12).lower(), source="xml"))
                    continue
                if kind == "closure":
                    ref, text = clean_closure_text(reason)
                    start, end = closure_window(reason)
                    events.append(NasEvent("closure", apt, text=text, ref=ref, start=start, end=end,
                                           end_text="" if end else _txt(base.get("Reopen"), 40).rstrip("."),
                                           source="xml"))
                    continue
                ev = NasEvent(kind, apt, reason=reason if kind != "other" else (reason or type_name), source="xml")
                ev.avg_min = parse_duration_text(base.get("Avg"))
                ev.max_min = parse_duration_text(base.get("Max"))
                ev.end_text = _txt(base.get("End_Time") or base.get("AFP_EndTime") or base.get("FCA_End_DateTime"), 40)
                if kind == "other":
                    ev.text = type_name[:60]
                events.append(ev)
    return events, updated


def merge_events(primary: List[NasEvent], secondary: List[NasEvent]) -> List[NasEvent]:
    """Primary (airport-events JSON) wins; secondary (XML) fills in anything missing."""
    out = list(primary)
    seen = {e.key for e in primary}
    seen_loose = {(e.kind, e.airport) for e in primary if e.kind != "closure"}
    seen_closure_text = {(e.airport, e.text) for e in primary if e.kind == "closure"}
    for e in secondary:
        if e.key in seen:
            continue
        if e.kind == "closure" and (e.airport, e.text) in seen_closure_text:
            continue
        if e.kind in ("groundstop", "gdp", "deicing") and (e.kind, e.airport) in seen_loose:
            continue
        if e.kind == "delay" and not e.direction and (e.kind, e.airport) in seen_loose:
            continue
        seen.add(e.key)
        out.append(e)
    order = {k: i for i, k in enumerate(KINDS)}
    out.sort(key=lambda e: (order.get(e.kind, 99), e.airport, e.direction, e.ref))
    return out


def parse_operations_plan(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ProviderError("operations-plan: unexpected schema")

    def items(name: str) -> List[str]:
        out = []
        for it in payload.get(name) or []:
            if isinstance(it, dict):
                t = " ".join(x for x in (_txt(it.get("time"), 20), _txt(it.get("event"), 200)) if x)
                if t:
                    out.append(t)
        return out

    return {"link": _txt(payload.get("link"), 400), "terminal": items("terminalPlanned"),
            "enroute": items("enRoutePlanned")}


def parse_metar(payload: Any) -> Optional[Dict[str, Any]]:
    if payload in (None, "", []):
        return None
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise ProviderError("metar: unexpected schema")
    m = payload[0]
    raw = _txt(m.get("rawOb"), 300)
    if not raw:
        raise ProviderError("metar: no rawOb")
    obs = m.get("obsTime")
    obs_dt = datetime.fromtimestamp(int(obs), timezone.utc) if isinstance(obs, (int, float)) else _parse_iso(m.get("reportTime"))
    return {"icao": _txt(m.get("icaoId"), 6).upper(), "raw": raw, "category": _txt(m.get("fltCat"), 6).upper(),
            "name": _txt(m.get("name"), 60), "obs": _iso(obs_dt) if obs_dt else None}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def fmt_time(cfg: Config, dt: Optional[datetime], now: datetime) -> str:
    if not dt:
        return ""
    local = dt.astimezone(cfg.tz)
    tzn = local.tzname() or "UTC"
    if tzn == "UTC":
        tzn = "Z"
    hm = local.strftime("%H:%M") + ("Z" if tzn == "Z" else f" {tzn}")
    today = now.astimezone(cfg.tz)
    if abs((dt - now).total_seconds()) < 20 * 3600 and local.date() == today.date():
        return hm
    year = f" {local.year}" if local.year != today.year and abs((dt - now).days) > 60 else ""
    return f"{local.strftime('%b')} {local.day}{year} {hm}"


def short_reason(r: str) -> str:
    return re.sub(r"^(WX|VOL|EQ|RWY|OTHER|TM):\s*", lambda m: m.group(0).upper().replace(" ", ""), (r or "").strip())


def fmt_delay_range(e: NasEvent) -> str:
    lo = parse_duration_text(e.min_text)
    hi = parse_duration_text(e.max_text)
    rng = ""
    if lo is not None and hi is not None:
        rng = f"{fmt_minutes(lo)}-{fmt_minutes(hi)}"
    elif hi is not None or lo is not None:
        rng = fmt_minutes(hi if hi is not None else lo)
    elif e.avg_min is not None:
        rng = f"avg {fmt_minutes(e.avg_min)}"
    arrow = TREND_ARROWS.get(e.trend, "")
    return (rng + (f" {arrow}" if arrow else "")).strip()


def fmt_event(cfg: Config, e: NasEvent, now: datetime, prefix: str = "") -> str:
    """One full alert line for an event (≤ max_len)."""
    emoji = KIND_EMOJI.get(e.kind, "📣")
    until = fmt_time(cfg, e.end, now) or e.end_text
    if e.kind == "groundstop":
        parts = [f"{emoji} {prefix}GROUND STOP", e.airport, e.reason, f"until {until}" if until else "", e.text]
    elif e.kind == "gdp":
        dl = " ".join(x for x in (f"avg {fmt_minutes(e.avg_min)}" if e.avg_min is not None else "",
                                  f"max {fmt_minutes(e.max_min)}" if e.max_min is not None else "") if x)
        parts = [f"{emoji} {prefix}GROUND DELAY", e.airport, e.reason, dl, f"until {until}" if until else ""]
    elif e.kind == "delay":
        label = {"arrival": "ARR DELAY", "departure": "DEP DELAY"}.get(e.direction, "DELAY")
        parts = [f"{emoji} {prefix}{label}", e.airport, short_reason(e.reason), fmt_delay_range(e)]
    elif e.kind == "closure":
        parts = [f"{emoji} {prefix}CLOSURE", e.airport, e.text, f"until {until}" if until else ""]
    elif e.kind == "afp":
        dl = f"avg {fmt_minutes(e.avg_min)}" if e.avg_min is not None else ""
        parts = [f"{emoji} {prefix}AIRSPACE FLOW", e.airport, e.reason, dl, f"until {until}" if until else ""]
    elif e.kind == "deicing":
        since = fmt_time(cfg, e.start, now)
        parts = [f"{emoji} {prefix}DEICING", e.airport, f"since {since}" if since else ""]
    else:
        parts = [f"{emoji} {prefix}{(e.text or 'NAS EVENT').upper()}", e.airport, e.reason]
    return clamp_text(" | ".join(p for p in parts if p), cfg.max_len)


def fmt_event_short(cfg: Config, e: NasEvent, now: datetime) -> str:
    """Compact fragment used in lists and airport summaries."""
    until = fmt_time(cfg, e.end, now) or e.end_text
    if e.kind == "groundstop":
        return " ".join(x for x in (f"🛑 GS {e.airport}", f"til {until}" if until else "", f"({e.reason})" if e.reason else ""))
    if e.kind == "gdp":
        return " ".join(x for x in (f"⏳ GDP {e.airport}", f"avg {fmt_minutes(e.avg_min)}" if e.avg_min is not None else "",
                                    f"({e.reason})" if e.reason else ""))
    if e.kind == "delay":
        d = {"arrival": "ARR", "departure": "DEP"}.get(e.direction, "DLY")
        return f"🕒 {e.airport} {d} {fmt_delay_range(e)}".strip()
    if e.kind == "closure":
        return f"🚧 {e.airport} {e.text}"
    if e.kind == "afp":
        return f"🌀 AFP {e.airport}" + (f" avg {fmt_minutes(e.avg_min)}" if e.avg_min is not None else "")
    if e.kind == "deicing":
        return f"❄️ DEICE {e.airport}"
    return f"📣 {e.airport} {e.text or e.reason}".strip()


def plan_item_short(text: str) -> str:
    """'AFTER 0400\t-SEA GROUND STOP/DELAY PROGRAM POSSIBLE' -> 'AFTER 0400 SEA GS/GDP?'"""
    t = re.sub(r"\s+-(?=\S)", " ", text.replace("\t", " "), count=1)
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace("GROUND STOP", "GS").replace("DELAY PROGRAM", "GDP")
    return re.sub(r"\s+POSSIBLE\b", "?", t)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

@dataclass
class Snapshot:
    events: List[NasEvent]
    info: Dict[str, Dict[str, Any]]
    updated: Optional[datetime]
    fetched: datetime
    stale: bool
    age_label: str
    sources: Dict[str, str]           # provider -> "ok" / "cached 3M" / "error ..."

    @property
    def ok(self) -> bool:
        return not self.stale


@dataclass
class Alert:
    type: str
    message: str
    data: Dict[str, Any] = field(default_factory=dict)


class Engine:
    def __init__(self, cfg: Config, now_fn: Callable[[], datetime] = _utcnow,
                 http: Callable[..., Tuple[int, bytes]] = http_get, in_meshmonitor: bool = False):
        self.cfg = cfg
        self.now_fn = now_fn
        self.http = http
        self.in_meshmonitor = in_meshmonitor
        self.store = Store(cfg.cache_dir)
        self._snapshot: Optional[Snapshot] = None

    # -- fetchers ------------------------------------------------------------

    def _get_text(self, url: str, accept: str) -> str:
        status, body = self.http(url, self.cfg.http_timeout, accept)
        if status != 200:
            raise ProviderError(f"HTTP {status}", status)
        return body.decode("utf-8", "replace")

    def _fetch_events(self) -> Any:
        payload = json.loads(self._get_text(f"{self.cfg.faa_base}/api/airport-events", "application/json"))
        parse_airport_events(payload)  # validate before caching
        return payload

    def _fetch_xml(self) -> str:
        text = self._get_text(f"{self.cfg.faa_base}/api/airport-status-information", "application/xml")
        parse_status_xml(text)
        return text

    def _fetch_plan(self) -> Any:
        payload = json.loads(self._get_text(f"{self.cfg.faa_base}/api/operations-plan", "application/json"))
        parse_operations_plan(payload)
        return payload

    def snapshot(self) -> Snapshot:
        """Merged NAS picture from both FAA feeds. Raises ProviderError if neither is usable."""
        if self._snapshot is not None:
            return self._snapshot
        now = self.now_fn()
        cfg = self.cfg
        results: Dict[str, FetchResult] = {}
        sources: Dict[str, str] = {}
        for name, provider, fn in (("faa_events.json", "faa-events", self._fetch_events),
                                   ("faa_status_xml.json", "faa-xml", self._fetch_xml)):
            try:
                r = cached_fetch(self.store, name, provider, cfg.refresh_s, cfg.max_cache_age_s, fn, now)
                results[provider] = r
                sources[provider] = f"cached {r.age_label(now)}" if r.stale else "ok"
            except (ProviderError, ValueError) as e:
                sources[provider] = f"error {e}"[:60]
        if not results:
            raise ProviderError("; ".join(f"{k}: {v}" for k, v in sources.items()))
        events_json: List[NasEvent] = []
        info: Dict[str, Dict[str, Any]] = {}
        events_xml: List[NasEvent] = []
        updated: Optional[datetime] = None
        if "faa-events" in results:
            try:
                events_json, info = parse_airport_events(results["faa-events"].data)
            except ProviderError as e:
                sources["faa-events"] = f"error {e}"[:60]
                del results["faa-events"]
        if "faa-xml" in results:
            try:
                events_xml, updated = parse_status_xml(results["faa-xml"].data)
            except ProviderError as e:
                sources["faa-xml"] = f"error {e}"[:60]
                del results["faa-xml"]
        if not results:
            raise ProviderError("FAA data unreadable")
        oldest = min(results.values(), key=lambda r: r.fetched)
        stale = all(r.stale for r in results.values())
        self._snapshot = Snapshot(
            events=merge_events(events_json, events_xml), info=info, updated=updated,
            fetched=oldest.fetched, stale=stale, age_label=oldest.age_label(now), sources=sources)
        return self._snapshot

    def operations_plan(self) -> Tuple[Dict[str, Any], FetchResult]:
        r = cached_fetch(self.store, "faa_operations_plan.json", "faa-plan", self.cfg.plan_refresh_s,
                         max(self.cfg.max_cache_age_s, 6 * 3600), self._fetch_plan, self.now_fn())
        return parse_operations_plan(r.data), r

    def metar(self, icao: str) -> Tuple[Optional[Dict[str, Any]], FetchResult]:
        def fetch() -> Any:
            status, body = self.http(f"{self.cfg.awc_base}/api/data/metar?ids={icao}&format=json",
                                     self.cfg.http_timeout, "application/json")
            if status == 204 or not body.strip():
                return []
            if status != 200:
                raise ProviderError(f"HTTP {status}", status)
            payload = json.loads(body.decode("utf-8", "replace"))
            parse_metar(payload)
            return payload
        r = cached_fetch(self.store, f"metar_{icao}.json", "awc-metar", self.cfg.weather_refresh_s,
                         3 * 3600, fetch, self.now_fn())
        return parse_metar(r.data), r

    # -- helpers ---------------------------------------------------------------

    def _stamp(self, snap: Snapshot) -> str:
        now = self.now_fn()
        if snap.stale:
            return f"CACHED {snap.age_label}"
        return fmt_time(self.cfg, snap.updated or snap.fetched, now)

    def _unavailable(self, e: Exception) -> str:
        return clamp_text(f"⚠️ FAA NAS data unavailable ({str(e)[:60]})", self.cfg.max_len)

    # -- commands ------------------------------------------------------------

    def cmd_status(self) -> str:
        try:
            snap = self.snapshot()
        except ProviderError as e:
            return self._unavailable(e)
        ev = snap.events
        gs = [e.airport for e in ev if e.kind == "groundstop"]
        gdp = [e.airport for e in ev if e.kind == "gdp"]
        dly = sorted({e.airport for e in ev if e.kind == "delay"})
        cls = [e.airport for e in ev if e.kind == "closure"]
        afp = [e.airport for e in ev if e.kind == "afp"]
        stamp = self._stamp(snap)
        if not (gs or gdp or dly or afp):
            parts = ["✅ NAS normal", "no ground stops, delay programs or delays"]
            if cls:
                parts.append(f"🚧 {len(cls)} closure NOTAMs")
            return clamp_text(" | ".join(parts + [stamp]), self.cfg.max_len)

        def grp(emoji: str, label: str, items: List[str]) -> str:
            if not items:
                return f"{emoji} {label} 0"
            names = " ".join(items[:4]) + ("…" if len(items) > 4 else "")
            return f"{emoji} {label} {len(items)} {names}"

        parts = ["🛫 NAS", grp("🛑", "GS", gs), grp("⏳", "GDP", gdp), grp("🕒", "DLY", dly)]
        if afp:
            parts.append(grp("🌀", "AFP", afp))
        parts.append(f"🚧 CLSD {len(cls)}")
        return fit_parts(parts + [stamp], self.cfg.max_len)

    def cmd_airport(self, ident: str) -> str:
        try:
            faa, _ = parse_airport(ident)
        except ConfigError as e:
            return clamp_text(f"⚠️ {e}", self.cfg.max_len)
        try:
            snap = self.snapshot()
        except ProviderError as e:
            return self._unavailable(e)
        now = self.now_fn()
        evs = [e for e in snap.events if e.airport == faa]
        inf = snap.info.get(faa, {})
        cfg_part = ""
        if inf.get("arrival_runways") or inf.get("departure_runways"):
            rate = f" AAR {int(inf['arrival_rate'])}" if inf.get("arrival_rate") else ""
            cfg_part = f"🛬 {inf.get('arrival_runways') or '-'} 🛫 {inf.get('departure_runways') or '-'}{rate}"
        stamp = self._stamp(snap)
        if not evs:
            return clamp_text(" | ".join(p for p in (f"✅ {faa}", "no FAA delays reported", cfg_part, stamp) if p),
                              self.cfg.max_len)
        frags = []
        for e in evs:
            f = fmt_event_short(self.cfg, e, now).replace(f" {faa}", "", 1)
            if e.kind == "gdp" and e.max_min is not None:
                f += f" max {fmt_minutes(e.max_min)}"
            if e.kind in ("gdp", "closure") and (e.end or e.end_text):
                f += f" til {fmt_time(self.cfg, e.end, now) or e.end_text}"
            frags.append(f)
        return fit_parts([f"🛫 {faa}"] + frags + ([cfg_part] if cfg_part else []) + [stamp], self.cfg.max_len,
                         more=lambda n: f"+{n} more")

    def _list(self, kinds: Tuple[str, ...], title: str, empty: str) -> str:
        try:
            snap = self.snapshot()
        except ProviderError as e:
            return self._unavailable(e)
        now = self.now_fn()
        evs = [e for e in snap.events if e.kind in kinds]
        if self.cfg.airports:
            watched = [e for e in evs if e.airport in self.cfg.airports]
            others = [e for e in evs if e.airport not in self.cfg.airports]
            evs = watched + others
        stamp = self._stamp(snap)
        if not evs:
            return clamp_text(f"✅ {empty} | {stamp}", self.cfg.max_len)
        return fit_parts([f"{title} {len(evs)}"] + [fmt_event_short(self.cfg, e, now) for e in evs] + [stamp],
                         self.cfg.max_len, more=lambda n: f"+{n} more")

    def cmd_delays(self) -> str:
        return self._list(("gdp", "delay", "afp"), "⏳ DELAYS", "No FAA delays or delay programs")

    def cmd_groundstops(self) -> str:
        return self._list(("groundstop",), "🛑 GROUND STOPS", "No FAA ground stops")

    def cmd_closures(self) -> str:
        try:
            snap = self.snapshot()
        except ProviderError as e:
            return self._unavailable(e)
        cls = [e for e in snap.events if e.kind == "closure"]
        stamp = self._stamp(snap)
        if not cls:
            return clamp_text(f"✅ No FAA airport closures listed | {stamp}", self.cfg.max_len)
        counts: Dict[str, int] = {}
        for e in cls:
            counts[e.airport] = counts.get(e.airport, 0) + 1
        names = [f"{a}({n})" if n > 1 else a for a, n in sorted(counts.items())]
        return fit_parts([f"🚧 CLOSURES {len(cls)}", " ".join(names), "!nas airport <ID> for details", stamp],
                         self.cfg.max_len)

    def cmd_advisories(self) -> str:
        try:
            plan, r = self.operations_plan()
        except ProviderError as e:
            return clamp_text(f"⚠️ ATCSCC operations plan unavailable ({str(e)[:50]})", self.cfg.max_len)
        items = [plan_item_short(t) for t in plan["terminal"]] + [plan_item_short(t) for t in plan["enroute"]]
        tail = f"CACHED {r.age_label(self.now_fn())}" if r.stale else ""
        if not items:
            return clamp_text(" | ".join(p for p in ("📋 OPS PLAN", "no planned constraints listed", tail) if p),
                              self.cfg.max_len)
        return fit_parts(["📋 OPS PLAN"] + items + ([tail] if tail else []), self.cfg.max_len,
                         more=lambda n: f"+{n} more")

    def cmd_weather(self, ident: str) -> str:
        if not self.cfg.weather:
            return "⚠️ Weather disabled (NAS_WEATHER=false)"
        try:
            _, icao = parse_airport(ident)
        except ConfigError as e:
            return clamp_text(f"⚠️ {e}", self.cfg.max_len)
        try:
            m, r = self.metar(icao)
        except ProviderError as e:
            return clamp_text(f"⚠️ METAR unavailable for {icao} ({str(e)[:50]})", self.cfg.max_len)
        if not m:
            return clamp_text(f"❓ No METAR for {icao} (use the ICAO ID, e.g. KMIA)", self.cfg.max_len)
        cat = m["category"]
        emoji = FLIGHT_CATEGORY_EMOJI.get(cat, "🌤️")
        raw = re.sub(r"^(METAR|SPECI)\s+", "", m["raw"])
        raw = re.sub(r"\s+RMK\s.*$", "", raw)
        tail = f" | CACHED {r.age_label(self.now_fn())}" if r.stale else ""
        return clamp_text(f"{emoji} {cat or 'WX'} | {raw}{tail}", self.cfg.max_len)

    def cmd_sources(self) -> str:
        now = self.now_fn()
        parts = [f"🛫 NAS {NAS_VERSION}", self.cfg.mode]
        if self.cfg.mode == "live":
            try:
                snap = self.snapshot()
                srcs = snap.sources
            except ProviderError:
                srcs = {}
            for prov, short in (("faa-events", "events"), ("faa-xml", "xml")):
                st = srcs.get(prov, "error")
                if self.store.in_backoff(prov, now.timestamp()) and st == "ok":
                    st = "backoff"
                parts.append(f"{short} {st}")
            parts.append(f"wx {'on' if self.cfg.weather else 'off'}")
        parts.append(f"watch {','.join(self.cfg.airports) or 'all'}")
        parts.append(f"alerts {','.join(self.cfg.alert_types) or 'none'}")
        return fit_parts(parts, self.cfg.max_len)

    # -- Timer Trigger / poller ------------------------------------------------

    def _watched(self, e: NasEvent) -> bool:
        if e.kind not in self.cfg.alert_types:
            return False
        return not self.cfg.airports or e.airport in self.cfg.airports

    def cycle(self) -> List[Alert]:
        """One notification check. Never alerts on stale or unavailable data."""
        try:
            snap = self.snapshot()
        except ProviderError as e:
            _log(f"cycle: {e}")
            return []
        if snap.stale:
            _log("cycle: data stale; no alerts")
            return []
        cfg = self.cfg
        now = self.now_fn()
        ts = now.timestamp()
        alerts: List[Alert] = []
        current = {e.key: e for e in snap.events if self._watched(e)}

        for key, e in current.items():
            rec = self.store.active.get(key)
            if rec is None:
                recently = self.store.cleared.pop(key, None)
                self.store.active[key] = {"seen": ts, "first": ts, "sig": e.signature}
                if recently is not None and ts - float(recently) < cfg.realert_min * 60:
                    continue
                alerts.append(Alert(f"{e.kind}_new", fmt_event(cfg, e, now), e.to_dict()))
                continue
            rec["seen"] = ts
            if cfg.alert_updates and e.signature and rec.get("sig") and e.signature != rec.get("sig"):
                # ISO-8601 UTC strings compare chronologically.
                later = bool(e.end) and str(rec.get("sig")) < e.signature
                label = "EXTENDED " if later else "UPDATED "
                alerts.append(Alert(f"{e.kind}_update", fmt_event(cfg, e, now, prefix=label), e.to_dict()))
            rec["sig"] = e.signature

        grace = cfg.clear_grace_min * 60
        for key in [k for k in self.store.active if k not in current]:
            rec = self.store.active[key]
            if ts - float(rec.get("seen", 0)) < grace:
                continue
            del self.store.active[key]
            self.store.cleared[key] = ts
            kind, _, rest = key.partition(":")
            apt = rest.split(":")[0]
            if cfg.alert_cleared and kind in cfg.alert_types and (not cfg.airports or apt in cfg.airports):
                label = {"groundstop": "GROUND STOP", "gdp": "GROUND DELAY", "delay": "DELAY",
                         "closure": "CLOSURE", "afp": "AIRSPACE FLOW", "deicing": "DEICING"}.get(kind, "EVENT")
                if kind == "delay" and rest.endswith((":arrival", ":departure")):
                    label = ("ARR " if rest.endswith(":arrival") else "DEP ") + label
                alerts.append(Alert(f"{kind}_cleared", clamp_text(f"✅ {label} ENDED | {apt}", cfg.max_len),
                                    {"key": key}))
        return alerts


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

def demo_lines(cfg: Config, compact: bool = True) -> List[str]:
    """Simulated alerts, clearly marked. Never real events."""
    lines = [
        "🛑 GROUND STOP | SFO | low ceilings | until 18:30 PST",
        "⏳ GROUND DELAY | EWR | wind | avg 54m max 2h10m | until 23:59 EST",
        "🕒 DEP DELAY | ORD | WX:Thunderstorms | 31m-45m ↑",
        "🚧 CLOSURE | DEN | RWY 16R/34L CLSD | until Dec 2 14:00 MST",
        "🟢 VFR | KMIA 011453Z 12008KT 10SM FEW030 27/22 A3002",
        "📋 OPS PLAN | AFTER 1800 ATL GS/GDP? | AFTER 2000 GULF RTE CLOSURES?",
        "✅ GROUND STOP ENDED | SFO",
    ]
    return [clamp_text(f"🧪 DEMO {l}", cfg.max_len if compact else 500) for l in lines]


def demo_response(cfg: Config, arg: str) -> str:
    lines = demo_lines(cfg)
    pick = {"groundstops": 0, "delays": 1, "closures": 3, "weather": 4, "advisories": 5,
            "airport": 1}.get(arg)
    if pick is None:
        return clamp_text("🧪 DEMO 🛫 NAS | 🛑 GS 1 SFO | ⏳ GDP 1 EWR | 🕒 DLY 1 ORD | 🚧 CLSD 1 (simulated)", cfg.max_len)
    return lines[pick]


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

COMMAND_ALIASES = {
    "": "status", "status": "status", "summary": "status",
    "airport": "airport", "apt": "airport", "ap": "airport",
    "delays": "delays", "delay": "delays", "gdp": "delays", "programs": "delays",
    "groundstops": "groundstops", "groundstop": "groundstops", "gs": "groundstops", "stops": "groundstops",
    "closures": "closures", "closure": "closures", "closed": "closures",
    "weather": "weather", "wx": "weather", "metar": "weather",
    "advisories": "advisories", "advisory": "advisories", "ops": "advisories", "plan": "advisories",
    "sources": "sources", "source": "sources", "version": "sources",
    "demo": "demo", "help": "help", "h": "help", "?": "help",
}


def parse_command(message: str) -> Tuple[str, List[str]]:
    """Return ("nas", [args...]) for `!nas ...` / `/nas ...`, else ("", [])."""
    parts = (message or "").strip().split()
    if not parts or parts[0].lower() not in ("!nas", "/nas"):
        return ("", [])
    return ("nas", [p.lower() for p in parts[1:]])


def help_text(compact: bool = True) -> str:
    if compact:
        return "!nas [status|airport <ID>|delays|groundstops|closures|weather <ID>|advisories|sources|demo|help]"
    return (
        f"{NAS_NAME} {NAS_VERSION}\n"
        "Independent project; not affiliated with the FAA.\n"
        "\n"
        "Providers:\n"
        "  NAS status -> FAA NAS Status (airport-events JSON + airport-status-information XML)\n"
        "  advisories -> FAA NAS Status ATCSCC operations plan\n"
        "  weather    -> AviationWeather.gov Data API (METAR)\n"
        "\n"
        "MeshMonitor commands:\n"
        "  !nas                 national summary (same as !nas status)\n"
        "  !nas airport KMIA    status of one airport (FAA or ICAO ID)\n"
        "  !nas delays          ground delay programs and arrival/departure delays\n"
        "  !nas groundstops     active ground stops\n"
        "  !nas closures        airports with closure NOTAMs on NAS Status\n"
        "  !nas weather KMIA    latest METAR with flight category\n"
        "  !nas advisories      ATCSCC operations plan (planned constraints)\n"
        "  !nas sources         version, data sources and alert settings\n"
        "  !nas demo            simulated sample alerts\n"
        "  !nas help            this help\n"
        "\n"
        "Options: --once (one check), --serve (local web dashboard), --version, --help\n"
    )


def handle_command(engine: Engine, args: List[str]) -> str:
    """Dispatch one `!nas` command to a single response string."""
    cfg = engine.cfg
    arg = args[0] if args else ""
    cmd = COMMAND_ALIASES.get(arg)
    if cmd is None:
        return clamp_text(f"❓ Unknown '{arg[:20]}' | try !nas help", cfg.max_len)
    if cmd == "help":
        return help_text(True)
    if cmd == "demo":
        lines = demo_lines(cfg)
        return clamp_text(" | ".join([lines[0], lines[1].replace("🧪 DEMO ", "")]), cfg.max_len)
    if cmd == "sources":
        return engine.cmd_sources()
    ident = args[1] if len(args) > 1 else cfg.default_airport
    if cmd in ("airport", "weather") and not ident:
        return f"⚠️ Usage: !nas {cmd} <airport ID, e.g. KMIA>"
    if cmd in ("airport", "weather"):
        try:
            parse_airport(ident)
        except ConfigError as e:
            return clamp_text(f"⚠️ {e}", cfg.max_len)
    if cfg.mode == "demo":
        return demo_response(cfg, cmd)
    if cmd == "airport":
        return engine.cmd_airport(ident)
    if cmd == "weather":
        return engine.cmd_weather(ident)
    if cmd == "delays":
        return engine.cmd_delays()
    if cmd == "groundstops":
        return engine.cmd_groundstops()
    if cmd == "closures":
        return engine.cmd_closures()
    if cmd == "advisories":
        return engine.cmd_advisories()
    return engine.cmd_status()


# ---------------------------------------------------------------------------
# Output: JSON (MeshMonitor), stdout (standalone), MQTT (optional)
# ---------------------------------------------------------------------------

def mm_out(response_text: str, max_len: int = MESHMONITOR_MAX_LEN, stream: Any = None) -> None:
    """Print exactly one MeshMonitor JSON object."""
    stream = stream or sys.stdout
    stream.write(json.dumps({"response": clamp_text(response_text, max_len)}, ensure_ascii=False) + "\n")
    stream.flush()


def mm_out_many(lines: List[str], max_len: int = MESHMONITOR_MAX_LEN, stream: Any = None) -> None:
    """Timer Trigger output: {"response": ""} when nothing is new (MeshMonitor
    sends nothing), else {"response": "..."} or {"responses": [...]}."""
    stream = stream or sys.stdout
    lines = [clamp_text(l, max_len) for l in lines if l and l.strip()]
    if len(lines) > MAX_TIMER_MESSAGES:
        extra = len(lines) - (MAX_TIMER_MESSAGES - 1)
        lines = lines[: MAX_TIMER_MESSAGES - 1] + [f"➕ {extra} more NAS alerts | !nas status"]
    if not lines:
        payload: Dict[str, Any] = {"response": ""}
    elif len(lines) == 1:
        payload = {"response": lines[0]}
    else:
        payload = {"responses": lines}
    stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
    stream.flush()


def running_in_meshmonitor(env: Optional[Dict[str, str]] = None) -> bool:
    env = os.environ if env is None else env
    return env.get("MESSAGE") is not None or env.get("TIMER_NAME") is not None


def mqtt_enabled(cfg: Config, env: Optional[Dict[str, str]] = None) -> bool:
    env = os.environ if env is None else env
    if not cfg.mqtt_host:
        return False
    if running_in_meshmonitor(env) and not cfg.mqtt_allow_in_meshmonitor:
        return False
    # Never republish something that itself arrived over an MQTT bridge.
    if str(env.get("VIA_MQTT", "")).lower() == "true":
        return False
    return True


def build_event(cfg: Config, event_type: str, message: str, data: Optional[Dict[str, Any]] = None,
                now: Optional[datetime] = None) -> Dict[str, Any]:
    return {
        "source": NAS_SOURCE,
        "version": NAS_VERSION,
        "ts": _iso(now or _utcnow()),
        "type": event_type,
        "mode": cfg.mode,
        "message": message,
        "data": data or {},
    }


def mqtt_publish(cfg: Config, event: Dict[str, Any], env: Optional[Dict[str, str]] = None) -> bool:
    """Publish via mosquitto_pub (same approach as the companion scripts)."""
    if not mqtt_enabled(cfg, env):
        return False
    mosq = shutil.which("mosquitto_pub")
    if not mosq:
        if not running_in_meshmonitor(env):
            _status("⚠️ MQTT enabled but mosquitto_pub not found; skipping MQTT publish")
        return False
    cmd = [mosq, "-h", cfg.mqtt_host, "-p", str(cfg.mqtt_port), "-t", cfg.mqtt_topic,
           "-m", json.dumps(event, ensure_ascii=False)]
    if cfg.mqtt_username:
        cmd += ["-u", cfg.mqtt_username]
    if cfg.mqtt_password:
        cmd += ["-P", cfg.mqtt_password]
    if cfg.mqtt_tls:
        cmd += ["--tls-version", "tlsv1.2"]
    try:
        subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        return True
    except Exception:
        return False


def emit(cfg: Config, event_type: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
    if not running_in_meshmonitor():
        print(message, flush=True)
    mqtt_publish(cfg, build_event(cfg, event_type, message, data))


# ---------------------------------------------------------------------------
# Optional web dashboard (--serve)
# ---------------------------------------------------------------------------

DASHBOARD_ASSETS = {
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/assets/logo.svg": ("logo.svg", "image/svg+xml"),
    "/assets/icon-192.png": ("icon-192.png", "image/png"),
    "/assets/icon-512.png": ("icon-512.png", "image/png"),
}

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" href="/assets/logo.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/assets/icon-192.png">
<link rel="manifest" href="/manifest.webmanifest">
<meta name="theme-color" content="#123f72">
<style>
:root{color-scheme:light dark;--bg:#f4f7fb;--fg:#0b1d33;--muted:#5b6b80;--card:#fff;--line:#dbe3ee;--accent:#123f72}
@media (prefers-color-scheme:dark){:root{--bg:#07121f;--fg:#e6eef8;--muted:#93a4b8;--card:#0d1d31;--line:#1d324c;--accent:#46e6a8}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
header{display:flex;gap:14px;align-items:center;padding:18px 22px;border-bottom:1px solid var(--line)}
header img{width:48px;height:48px}h1{font-size:20px;margin:0}header p{margin:2px 0 0;color:var(--muted);font-size:13px}
main{max-width:1100px;margin:0 auto;padding:18px 22px 40px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:18px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.tile b{display:block;font-size:26px}.tile span{color:var(--muted);font-size:13px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:16px}
h2{font-size:16px;margin:0 0 10px}table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:6px 8px;border-top:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600;border-top:0}
.empty{color:var(--muted)}footer{color:var(--muted);font-size:12px;text-align:center;padding:10px}
.warn{color:#c2410c}
</style>
</head>
<body>
<header>
  <img src="/assets/logo.svg" alt="" width="48" height="48">
  <div><h1>__TITLE__</h1><p id="meta">Loading…</p></div>
</header>
<main>
  <div class="tiles" id="tiles"></div>
  <section><h2>Active events</h2><table><thead><tr><th>Type</th><th>Airport</th><th>Details</th><th>Until</th></tr></thead><tbody id="events"></tbody></table></section>
  <section><h2>ATCSCC operations plan</h2><ul id="plan"></ul></section>
</main>
<footer>Data: FAA NAS Status (nasstatus.faa.gov), refreshed every minute. Independent project, not affiliated with or endorsed by the FAA. Not for flight planning.</footer>
<script>
"use strict";
const LABELS={groundstop:"🛑 Ground stop",gdp:"⏳ Ground delay program",delay:"🕒 Delay",closure:"🚧 Closure",afp:"🌀 Airspace flow program",deicing:"❄️ Deicing",other:"📣 Other"};
function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
async function load(){
  try{
    const r=await fetch("/api/status",{cache:"no-store"});const d=await r.json();
    const meta=document.getElementById("meta");
    meta.textContent=(d.error?("⚠️ "+d.error+" · "):"")+"FAA update "+(d.updated_local||"?")+(d.stale?" · CACHED "+d.age:"")+" · "+d.version;
    meta.className=d.error||d.stale?"warn":"";
    const tiles=document.getElementById("tiles");tiles.replaceChildren();
    for(const [k,label] of [["groundstop","Ground stops"],["gdp","Delay programs"],["delay","Delays"],["closure","Closures"],["afp","Flow programs"],["deicing","Deicing"]]){
      const t=el("div",undefined,"tile");t.append(el("b",String((d.counts||{})[k]||0)),el("span",label));tiles.append(t);}
    const tb=document.getElementById("events");tb.replaceChildren();
    for(const e of d.events||[]){const tr=el("tr");
      tr.append(el("td",LABELS[e.kind]||e.kind),el("td",e.airport+(e.name?" · "+e.name:"")),el("td",e.summary),el("td",e.until||""));tb.append(tr);}
    if(!(d.events||[]).length){const tr=el("tr");const td=el("td","No FAA ground stops, delays or closures listed.","empty");td.colSpan=4;tr.append(td);tb.append(tr);}
    const pl=document.getElementById("plan");pl.replaceChildren();
    for(const p of d.plan||[])pl.append(el("li",p));
    if(!(d.plan||[]).length)pl.append(el("li","No planned constraints listed.","empty"));
  }catch(err){document.getElementById("meta").textContent="⚠️ Dashboard could not reach the local service";}
}
load();setInterval(load,60000);
</script>
</body>
</html>
"""


def dashboard_payload(engine: Engine) -> Dict[str, Any]:
    now = engine.now_fn()
    engine._snapshot = None
    out: Dict[str, Any] = {"version": NAS_VERSION, "generated": _iso(now), "events": [], "counts": {}, "plan": []}
    try:
        snap = engine.snapshot()
        out.update({"stale": snap.stale, "age": snap.age_label, "sources": snap.sources,
                    "updated": _iso(snap.updated) if snap.updated else None,
                    "updated_local": fmt_time(engine.cfg, snap.updated or snap.fetched, now)})
        for e in snap.events:
            d = e.to_dict()
            d["summary"] = re.sub(r"^\S+ ", "", fmt_event(engine.cfg, e, now)).split(" | ", 2)[-1] \
                if e.kind != "deicing" else "Deicing in progress"
            d["until"] = fmt_time(engine.cfg, e.end, now) or e.end_text
            d["name"] = (snap.info.get(e.airport) or {}).get("name", "")
            out["events"].append(d)
            out["counts"][e.kind] = out["counts"].get(e.kind, 0) + 1
    except ProviderError as e:
        out["error"] = f"FAA NAS data unavailable ({str(e)[:80]})"
    try:
        plan, _ = engine.operations_plan()
        out["plan"] = plan["terminal"] + plan["enroute"]
    except ProviderError:
        pass
    try:
        engine.store.flush(now.timestamp())
    except OSError:
        pass
    return out


def run_server(cfg: Config) -> int:  # pragma: no cover - exercised manually
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    engine = Engine(cfg)
    lock = threading.Lock()
    page = DASHBOARD_HTML.replace("__TITLE__", html.escape(NAS_NAME)).encode("utf-8")
    manifest = json.dumps({
        "name": f"MeshMonitor {NAS_NAME}", "short_name": "NAS Status", "start_url": "/", "display": "standalone",
        "background_color": "#0a2547", "theme_color": "#123f72",
        "icons": [{"src": "/assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/assets/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = f"{NAS_SOURCE}/{NAS_VERSION}"

        def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                return self._send(200, page, "text/html; charset=utf-8")
            if path == "/api/status":
                with lock:
                    body = json.dumps(dashboard_payload(engine), ensure_ascii=False).encode("utf-8")
                return self._send(200, body, "application/json; charset=utf-8")
            if path == "/manifest.webmanifest":
                return self._send(200, manifest, "application/manifest+json")
            if path in DASHBOARD_ASSETS:
                fname, ctype = DASHBOARD_ASSETS[path]
                try:
                    with open(os.path.join(ASSET_DIR, fname), "rb") as f:
                        return self._send(200, f.read(), ctype, "public, max-age=86400")
                except OSError:
                    pass
            return self._send(404, b"not found", "text/plain; charset=utf-8")

        def log_message(self, fmt: str, *args: Any) -> None:
            _log("http " + (fmt % args))

    httpd = ThreadingHTTPServer((cfg.web_host, cfg.web_port), Handler)
    _status(f"🌐 Dashboard on http://{cfg.web_host}:{cfg.web_port}/ (Ctrl+C to stop)")
    if cfg.web_host not in ("127.0.0.1", "localhost", "::1"):
        _status("⚠️ Dashboard is reachable from other machines (no authentication). Prefer a VPN such as Tailscale.")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
    return 0


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def run_meshmonitor_command(message: str, env: Optional[Dict[str, str]] = None, engine: Optional[Engine] = None,
                            stream: Any = None) -> int:
    cfg = engine.cfg if engine else load_config(env)
    cmd, args = parse_command(message)
    if cmd != "nas":
        mm_out("", stream=stream)
        return 0
    if cfg.errors and (not args or args[0] not in ("help", "demo")):
        mm_out(f"⚠️ Config: {cfg.errors[0]}", cfg.max_len, stream)
        return 0
    try:
        engine = engine or Engine(cfg, in_meshmonitor=True)
        text = handle_command(engine, args)
        if cfg.mode == "live":
            try:
                engine.store.flush(engine.now_fn().timestamp())
            except OSError as e:
                _log(f"state write failed: {e}")
    except Exception as e:  # never leak a traceback onto stdout
        _log(f"command failed: {e!r}")
        text = "⚠️ NAS Status error (see MeshMonitor logs)"
        print(f"national_airspace_system_status: {e!r}", file=sys.stderr)
    mm_out(text or "⏸ No data", cfg.max_len, stream)
    return 0


def run_timer(env: Optional[Dict[str, str]] = None, engine: Optional[Engine] = None, stream: Any = None) -> int:
    """MeshMonitor Timer Trigger: one notification cycle, JSON out."""
    cfg = engine.cfg if engine else load_config(env)
    if cfg.errors:
        print(f"national_airspace_system_status config: {'; '.join(cfg.errors)}", file=sys.stderr)
        mm_out_many([], stream=stream)
        return 0
    if cfg.mode == "demo":
        mm_out_many([demo_lines(cfg)[0]], cfg.max_len, stream)
        return 0
    try:
        engine = engine or Engine(cfg, in_meshmonitor=True)
        alerts = engine.cycle()
        engine.store.flush(engine.now_fn().timestamp())
        for a in alerts:
            mqtt_publish(cfg, build_event(cfg, a.type, a.message, a.data), env)
        mm_out_many([a.message for a in alerts], cfg.max_len, stream)
    except Exception as e:
        print(f"national_airspace_system_status: {e!r}", file=sys.stderr)
        mm_out_many([], stream=stream)
    return 0


def run_standalone(argv: List[str]) -> int:
    cfg = load_config()
    once = "--once" in argv
    _status(f"🟢 {NAS_NAME} started ({NAS_VERSION})")
    if cfg.errors:
        for e in cfg.errors:
            _status(f"⚠️ Config error: {e}")
        return 2
    _status(f"Mode: {cfg.mode}")
    _status(f"Watch list: {', '.join(cfg.airports) or 'all airports'}")
    _status(f"Alert types: {', '.join(cfg.alert_types) or 'none'}")
    _status(f"Timezone: {cfg.tz_name}")
    _status(f"FAA source: {cfg.faa_base} | Weather: {cfg.awc_base if cfg.weather else 'off'}")
    _status(f"Cache: {cfg.cache_dir}")
    _status(f"MQTT: {'enabled' if mqtt_enabled(cfg) else 'disabled'}")

    if "--serve" in argv:
        if cfg.mode == "demo":
            _status("⚠️ The dashboard shows live FAA data; set NAS_MODE=live")
            return 2
        return run_server(cfg)

    if cfg.mode == "demo":
        for line in demo_lines(cfg, compact=False):
            emit(cfg, "demo", line)
        return 0

    engine = Engine(cfg)
    _status(f"Polling every {cfg.poll_interval}s")
    while True:
        engine._snapshot = None
        _status("🔄 Checking FAA NAS status…")
        for a in engine.cycle():
            emit(cfg, a.type, a.message, a.data)
        try:
            engine.store.flush(engine.now_fn().timestamp())
        except OSError as e:
            _status(f"⚠️ Could not write state: {e}")
        if once:
            return 0
        time.sleep(cfg.poll_interval)


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--version" in argv:
        print(f"{NAS_NAME} {NAS_VERSION}")
        return 0
    if "--help" in argv or "-h" in argv:
        print(help_text(False))
        return 0
    msg = os.getenv("MESSAGE")
    if msg is not None:
        return run_meshmonitor_command(msg)
    if os.getenv("TIMER_NAME") is not None:
        return run_timer()
    return run_standalone(argv)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        if not running_in_meshmonitor():
            _status("⏹ Stopped")
        sys.exit(0)
