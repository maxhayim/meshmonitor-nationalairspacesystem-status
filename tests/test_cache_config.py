"""Cache, backoff, rate limits, configuration validation, formatting, MQTT gating."""

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from conftest import FIXTURE_NOW, nas, recorded_routes

needs_zoneinfo = pytest.mark.skipif(nas.ZoneInfo is None, reason="Python 3.8 without backports.zoneinfo")


def test_refresh_interval_limits_requests(make_engine):
    engine, http, clock = make_engine()
    engine.snapshot()
    for _ in range(3):
        engine._snapshot = None
        clock.now += timedelta(seconds=30)
        engine.snapshot()
    assert http.count("/api/airport-events") == 1
    engine._snapshot = None
    clock.now += timedelta(seconds=60)
    engine.snapshot()
    assert http.count("/api/airport-events") == 2


def test_cached_fallback_is_labelled(make_engine):
    engine, http, clock = make_engine()
    engine.snapshot()
    http.routes = {}
    engine._snapshot = None
    clock.now += timedelta(minutes=12)
    snap = engine.snapshot()
    assert snap.stale and snap.age_label == "12M"
    engine._snapshot = None
    assert "CACHED" in engine.cmd_status()
    engine._snapshot = None
    clock.now += timedelta(minutes=30)       # beyond NAS_MAX_CACHE_AGE_MINUTES
    with pytest.raises(nas.ProviderError):
        engine.snapshot()


def test_one_feed_down_other_still_serves(make_engine):
    routes = recorded_routes()
    routes["/api/airport-events"] = nas.ProviderError("HTTP 503", 503)
    engine, _, _ = make_engine(routes=routes)
    snap = engine.snapshot()
    assert not snap.stale
    assert snap.sources["faa-events"].startswith("error HTTP 503")
    assert {e.airport for e in snap.events if e.kind == "gdp"} == {"SFO", "SEA"}


def test_backoff_after_failure_and_rate_limit(make_engine):
    routes = recorded_routes()
    routes["/api/airport-events"] = nas.RateLimited("HTTP 429 rate limited", 900)
    engine, http, clock = make_engine(routes=routes)
    engine.snapshot()
    assert engine.store.in_backoff("faa-events", clock.now.timestamp())
    engine._snapshot = None
    clock.now += timedelta(minutes=5)
    engine.snapshot()
    assert http.count("/api/airport-events") == 1   # no retry while backing off


def test_invalid_payload_not_cached(make_engine):
    routes = recorded_routes()
    routes["/api/airport-events"] = (200, b"<html>maintenance</html>")
    engine, _, _ = make_engine(routes=routes)
    snap = engine.snapshot()
    assert "error" in snap.sources["faa-events"]
    assert not os.path.exists(os.path.join(engine.cfg.cache_dir, "faa_events.json"))


def test_state_file_is_valid_json_and_atomic(make_engine):
    engine, _, _ = make_engine({"NAS_ALERT_TYPES": "gdp"})
    engine.cycle()
    engine.store.flush(FIXTURE_NOW.timestamp())
    with open(os.path.join(engine.cfg.cache_dir, "state.json"), encoding="utf-8") as f:
        st = json.load(f)
    assert st["version"] == "v1.0.0" and len(st["active"]) == 2
    assert not [f for f in os.listdir(engine.cfg.cache_dir) if f.startswith(".tmp-")]


def test_corrupt_state_is_ignored(tmp_path):
    (tmp_path / "state.json").write_text("{not json")
    store = nas.Store(str(tmp_path))
    assert store.active == {} and store.cleared == {}


def test_metar_files_pruned(make_engine):
    engine, _, _ = make_engine()
    for i in range(nas.METAR_CACHE_FILES_MAX + 5):
        engine.store.save(f"metar_K{i:03d}.json", [], "awc-metar")
    files = [f for f in os.listdir(engine.cfg.cache_dir) if f.startswith("metar_")]
    assert len(files) == nas.METAR_CACHE_FILES_MAX


@pytest.mark.parametrize("env,needle", [
    ({"NAS_MODE": "radar"}, "NAS_MODE"),
    ({"NAS_AIRPORTS": "MIA,K!!"}, "NAS_AIRPORTS"),
    ({"NAS_DEFAULT_AIRPORT": "TOOLONG"}, "NAS_DEFAULT_AIRPORT"),
    ({"NAS_ALERT_TYPES": "groundstop,typo"}, "NAS_ALERT_TYPES"),
    ({"NAS_TIMEZONE": "Mars/Olympus"}, "NAS_TIMEZONE"),
    ({"NAS_REFRESH_SECONDS": "10"}, "NAS_REFRESH_SECONDS"),
    ({"NAS_MAX_LEN": "500"}, "NAS_MAX_LEN"),
    ({"NAS_ALERT_CLEARED": "maybe"}, "NAS_ALERT_CLEARED"),
    ({"NAS_FAA_BASE": "ftp://x"}, "NAS_FAA_BASE"),
    ({"NAS_WEB_PORT": "abc"}, "NAS_WEB_PORT"),
])
def test_invalid_config_reported(env, needle):
    cfg = nas.load_config(env)
    assert any(e.startswith(needle) for e in cfg.errors), cfg.errors


@needs_zoneinfo
def test_config_defaults_and_aliases():
    cfg = nas.load_config({})
    assert cfg.mode == "demo" and cfg.alert_types == ["groundstop", "gdp"] and cfg.errors == []
    assert cfg.cache_dir.endswith("nas_cache")
    cfg = nas.load_config({"NAS_MODE": "live", "NAS_ALERT_TYPES": "gs,closures,delays", "NAS_AIRPORTS": "KMIA,mia,FLL",
                           "TZ": "America/New_York"})
    assert cfg.alert_types == ["groundstop", "closure", "delay"]
    assert cfg.airports == ["MIA", "FLL"] and cfg.default_airport == ""
    assert cfg.tz_name == "America/New_York"
    assert nas.load_config({"NAS_AIRPORTS": "KMIA"}).default_airport == "MIA"
    assert nas.load_config({"NAS_ALERT_TYPES": ""}).alert_types == []
    assert nas.load_config({"NAS_ALERT_TYPES": "all"}).alert_types == list(nas.KINDS)


def test_named_zone_without_zoneinfo_is_reported(monkeypatch):
    monkeypatch.setattr(nas, "ZoneInfo", None)
    cfg = nas.load_config({"NAS_TIMEZONE": "America/New_York"})
    assert cfg.tz_name == "UTC"
    assert any("backports.zoneinfo" in e for e in cfg.errors)
    assert nas.load_config({"NAS_TIMEZONE": "UTC"}).errors == []


@needs_zoneinfo
def test_time_formatting_local_zone():
    cfg = nas.load_config({"NAS_TIMEZONE": "America/New_York"})
    now = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    assert nas.fmt_time(cfg, datetime(2026, 12, 1, 21, 30, tzinfo=timezone.utc), now) == "16:30 EST"
    assert nas.fmt_time(cfg, datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc), now) == "Dec 3 16:30 EST"
    assert nas.fmt_time(cfg, datetime(2027, 12, 29, 18, 0, tzinfo=timezone.utc), now) == "Dec 29 2027 13:00 EST"
    utc = nas.load_config({})
    assert nas.fmt_time(utc, datetime(2026, 12, 1, 21, 30, tzinfo=timezone.utc), now) == "21:30Z"


@pytest.mark.parametrize("m,txt", [(None, ""), (5, "5m"), (60, "1h"), (61, "1h01m"), (228, "3h48m")])
def test_fmt_minutes(m, txt):
    assert nas.fmt_minutes(m) == txt


def test_clamp_and_fit():
    assert len(nas.clamp_text("x" * 300)) == 200
    assert nas.clamp_text("a\nb\t c") == "a b c"
    out = nas.fit_parts(["HEAD"] + [f"item{i:02d}" for i in range(60)], 80, more=lambda n: f"+{n} more")
    assert len(out) <= 80 and out.endswith("more")


def test_mqtt_gating():
    cfg = nas.load_config({"NAS_MQTT_HOST": "broker"})
    assert nas.mqtt_enabled(cfg, {})
    assert not nas.mqtt_enabled(cfg, {"MESSAGE": "!nas"})
    assert not nas.mqtt_enabled(cfg, {"TIMER_NAME": "t"})
    assert not nas.mqtt_enabled(cfg, {"VIA_MQTT": "true"})
    cfg2 = nas.load_config({"NAS_MQTT_HOST": "broker", "NAS_MQTT_ALLOW_IN_MESHMONITOR": "true"})
    assert nas.mqtt_enabled(cfg2, {"TIMER_NAME": "t"})
    assert not nas.mqtt_enabled(cfg2, {"TIMER_NAME": "t", "VIA_MQTT": "true"})
    assert not nas.mqtt_enabled(nas.load_config({}), {})


def test_mqtt_event_never_contains_password():
    cfg = nas.load_config({"NAS_MQTT_HOST": "b", "NAS_MQTT_PASSWORD": "s3cret"})
    ev = nas.build_event(cfg, "groundstop_new", "🛑 GROUND STOP | EWR", {"airport": "EWR"})
    assert "s3cret" not in json.dumps(ev)
    assert ev["source"] == "national-airspace-system-status" and ev["version"] == "v1.0.0"


def test_dashboard_payload(make_engine):
    engine, _, _ = make_engine()
    d = nas.dashboard_payload(engine)
    assert d["counts"]["gdp"] == 2 and d["counts"]["closure"] == 5
    sfo = next(e for e in d["events"] if e["kind"] == "gdp" and e["airport"] == "SFO")
    assert sfo["name"] == "San Francisco International" and "avg 54m" in sfo["summary"]
    assert len(d["plan"]) == 11
    json.dumps(d)  # serialisable


def test_dashboard_payload_when_down(make_engine):
    engine, _, _ = make_engine(routes={})
    d = nas.dashboard_payload(engine)
    assert d["error"].startswith("FAA NAS data unavailable") and d["events"] == []


def test_dashboard_html_never_uses_innerhtml():
    page = nas.DASHBOARD_HTML
    assert "innerHTML" not in page and "textContent" in page
    assert 'href="/favicon.ico"' in page and "/manifest.webmanifest" in page
    assert "not affiliated with or endorsed by the FAA" in page
