"""Timer Trigger notifications: new / updated / cleared alerts, dedupe and persistence."""

import io
import json
from datetime import datetime, timedelta, timezone

from conftest import fixture_bytes, nas, recorded_routes

T0 = datetime(2026, 12, 1, 20, 10, tzinfo=timezone.utc)


def gs_routes(end="2026-12-01T21:30:00Z", with_gs=True):
    events = json.loads(fixture_bytes("synthetic_ground_stop_events.json"))
    if with_gs:
        events[0]["groundStop"]["endTime"] = end
    else:
        events[0]["groundStop"] = None
    routes = recorded_routes()
    routes["/api/airport-events"] = (200, json.dumps(events).encode())
    routes["/api/airport-status-information"] = (
        200, b"<AIRPORT_STATUS_INFORMATION><Update_Time>Tue Dec 1 20:02:00 2026 GMT</Update_Time></AIRPORT_STATUS_INFORMATION>")
    return routes


def timer(engine):
    engine._snapshot = None
    buf = io.StringIO()
    nas.run_timer(engine=engine, stream=buf)
    return json.loads(buf.getvalue())


def msgs(payload):
    if "responses" in payload:
        return payload["responses"]
    return [payload["response"]] if payload["response"] else []


def test_new_alert_once_then_silent(make_engine):
    engine, _, clock = make_engine(routes=gs_routes(), now=T0)
    first = msgs(timer(engine))
    assert first == ["🛑 GROUND STOP | EWR | thunderstorms | until 21:30Z | EXT MEDIUM"]
    clock.now += timedelta(minutes=5)
    assert msgs(timer(engine)) == []


def test_dedupe_survives_restart(make_engine, tmp_path):
    cache = tmp_path / "shared"
    e1, _, _ = make_engine(routes=gs_routes(), now=T0, cache_dir=cache)
    assert len(msgs(timer(e1))) == 1
    e2, _, _ = make_engine(routes=gs_routes(), now=T0 + timedelta(minutes=5), cache_dir=cache)
    assert msgs(timer(e2)) == []


def test_extension_alert(make_engine):
    engine, http, clock = make_engine(routes=gs_routes(), now=T0)
    timer(engine)
    clock.now += timedelta(minutes=5)
    http.routes = gs_routes(end="2026-12-01T22:15:00Z")
    out = msgs(timer(engine))
    assert out == ["🛑 EXTENDED GROUND STOP | EWR | thunderstorms | until 22:15Z | EXT MEDIUM"]
    clock.now += timedelta(minutes=5)
    assert msgs(timer(engine)) == []


def test_updates_can_be_disabled(make_engine):
    engine, http, clock = make_engine({"NAS_ALERT_UPDATES": "false"}, routes=gs_routes(), now=T0)
    timer(engine)
    clock.now += timedelta(minutes=5)
    http.routes = gs_routes(end="2026-12-01T22:15:00Z")
    assert msgs(timer(engine)) == []


def test_cleared_after_grace_period(make_engine):
    engine, http, clock = make_engine(routes=gs_routes(), now=T0)
    timer(engine)
    http.routes = gs_routes(with_gs=False)
    clock.now += timedelta(minutes=5)
    assert msgs(timer(engine)) == []          # within 10 min grace
    clock.now += timedelta(minutes=6)
    assert msgs(timer(engine)) == ["✅ GROUND STOP ENDED | EWR"]
    clock.now += timedelta(minutes=5)
    assert msgs(timer(engine)) == []


def test_flapping_event_does_not_realert(make_engine):
    engine, http, clock = make_engine({"NAS_ALERT_CLEARED": "false"}, routes=gs_routes(), now=T0)
    timer(engine)
    http.routes = gs_routes(with_gs=False)
    clock.now += timedelta(minutes=11)
    assert msgs(timer(engine)) == []
    http.routes = gs_routes()
    clock.now += timedelta(minutes=5)
    assert msgs(timer(engine)) == []          # back within NAS_REALERT_MINUTES
    http.routes = gs_routes(with_gs=False)
    clock.now += timedelta(minutes=11)
    timer(engine)
    http.routes = gs_routes()
    clock.now += timedelta(minutes=40)
    assert len(msgs(timer(engine))) == 1      # genuinely new later on


def test_no_clear_or_alert_when_provider_fails(make_engine):
    engine, http, clock = make_engine(routes=gs_routes(), now=T0)
    timer(engine)
    http.routes = {}
    for _ in range(4):
        clock.now += timedelta(minutes=10)
        assert msgs(timer(engine)) == []
    assert any(k.startswith("groundstop:EWR") for k in engine.store.active)


def test_no_alerts_from_stale_cache(make_engine):
    engine, http, clock = make_engine({"NAS_ALERT_TYPES": "groundstop"}, routes={}, now=T0)
    # Seed a cache, then make the providers fail so only old cache remains.
    engine.http.routes = gs_routes()
    engine.snapshot()
    engine._snapshot = None
    http.routes = {}
    clock.now += timedelta(minutes=20)
    assert engine.snapshot().stale
    assert msgs(timer(engine)) == []


def test_alert_types_and_watch_list(make_engine):
    engine, _, _ = make_engine({"NAS_ALERT_TYPES": "groundstop"}, now=T0)
    assert msgs(timer(engine)) == []          # recorded data has GDPs but no ground stops
    engine, _, _ = make_engine({"NAS_ALERT_TYPES": "gdp", "NAS_AIRPORTS": "KSFO"})
    out = msgs(timer(engine))
    assert out == ["⏳ GROUND DELAY | SFO | low ceilings | avg 54m max 3h48m | until 07:59Z"]


def test_more_than_five_alerts_are_summarised(make_engine):
    engine, _, _ = make_engine({"NAS_ALERT_TYPES": "all"}, now=T0)
    out = msgs(timer(engine))
    assert len(out) == 5
    assert out[-1].startswith("➕ ") and "more NAS alerts" in out[-1]
    assert all(len(m) <= 200 for m in out)


def test_delay_and_deicing_formats(make_engine):
    routes = recorded_routes()
    routes["/api/airport-events"] = (200, fixture_bytes("synthetic_ground_stop_events.json"))
    routes["/api/airport-status-information"] = (200, fixture_bytes("synthetic_ground_stop.xml"))
    engine, _, _ = make_engine({"NAS_ALERT_TYPES": "delay,deicing,afp"}, routes=routes, now=T0)
    out = msgs(timer(engine))
    assert "🕒 ARR DELAY | EWR | WX:Thunderstorms | 1h01m-1h45m ↑" in out
    assert "❄️ DEICING | ORD | since 18:05Z" in out
    assert "🌀 AIRSPACE FLOW | FCAA08 | thunderstorms | avg 40m | until 2359" in out


def test_timer_demo_and_config_error(tmp_path):
    buf = io.StringIO()
    nas.run_timer(env={"NAS_MODE": "demo", "NAS_CACHE_DIR": str(tmp_path)}, stream=buf)
    assert "DEMO" in json.loads(buf.getvalue())["response"]
    buf = io.StringIO()
    nas.run_timer(env={"NAS_MODE": "live", "NAS_ALERT_TYPES": "bogus", "NAS_CACHE_DIR": str(tmp_path)}, stream=buf)
    assert json.loads(buf.getvalue()) == {"response": ""}


def test_mm_out_many_shapes():
    buf = io.StringIO()
    nas.mm_out_many([], stream=buf)
    nas.mm_out_many(["one"], stream=buf)
    nas.mm_out_many(["a", "b"], stream=buf)
    lines = [json.loads(l) for l in buf.getvalue().splitlines()]
    assert lines == [{"response": ""}, {"response": "one"}, {"responses": ["a", "b"]}]
