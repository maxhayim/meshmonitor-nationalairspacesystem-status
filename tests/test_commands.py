"""Auto Responder commands: output shape, content, demo mode, invalid input."""

import io
import json
from datetime import datetime, timezone

import pytest

from conftest import fixture_bytes, nas, recorded_routes


def run(engine, message):
    buf = io.StringIO()
    nas.run_meshmonitor_command(message, engine=engine, stream=buf)
    out = buf.getvalue()
    assert out.count("\n") == 1, out  # exactly one JSON object
    return json.loads(out)["response"]


ALL_COMMANDS = ["!nas", "!nas status", "!nas airport KSFO", "!nas airport KMIA", "!nas delays",
                "!nas groundstops", "!nas closures", "!nas weather KMIA", "!nas advisories",
                "!nas sources", "!nas demo", "!nas help", "/nas", "!NAS STATUS", "!nas bogus"]


@pytest.mark.parametrize("msg", ALL_COMMANDS)
def test_every_command_is_one_short_json_reply(make_engine, msg):
    engine, _, _ = make_engine()
    text = run(engine, msg)
    assert text and len(text) <= 200


def test_status_summary(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas")
    assert text.startswith("🛫 NAS")
    assert "🛑 GS 0" in text and "⏳ GDP 2 SEA SFO" in text and "🕒 DLY 2 LGA SAN" in text
    assert "🚧 CLSD 5" in text
    assert text.endswith("02:57Z")  # FAA update time, UTC display


def test_status_normal_when_no_programs(make_engine):
    routes = recorded_routes()
    routes["/api/airport-events"] = (200, b"[]")
    routes["/api/airport-status-information"] = (
        200, b"<AIRPORT_STATUS_INFORMATION><Update_Time>Tue Dec 1 02:57:12 2026 GMT</Update_Time></AIRPORT_STATUS_INFORMATION>")
    engine, _, _ = make_engine(routes=routes)
    assert run(engine, "!nas").startswith("✅ NAS normal")
    assert run(engine, "!nas groundstops").startswith("✅ No FAA ground stops")
    assert run(engine, "!nas closures").startswith("✅ No FAA airport closures")


def test_airport_with_gdp_and_runway_config(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas airport KSFO")
    assert text.startswith("🛫 SFO")
    assert "⏳ GDP avg 54m (low ceilings) max 3h48m" in text
    assert "🛬 28L/28R" in text and "AAR 36" in text


def test_airport_accepts_faa_or_icao_and_reports_normal(make_engine):
    engine, _, _ = make_engine()
    assert run(engine, "!nas airport mia").startswith("✅ MIA | no FAA delays reported")
    assert run(engine, "!nas airport KMIA").startswith("✅ MIA")
    assert "🚧" in run(engine, "!nas airport PHNL")


def test_airport_default_and_usage(make_engine):
    engine, _, _ = make_engine({"NAS_DEFAULT_AIRPORT": "KSFO"})
    assert run(engine, "!nas airport").startswith("🛫 SFO")
    engine, _, _ = make_engine()
    assert run(engine, "!nas airport").startswith("⚠️ Usage")
    assert run(engine, "!nas airport K!X").startswith("⚠️ invalid airport")


def test_delays_and_groundstops(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas delays")
    assert text.startswith("⏳ DELAYS 4")
    assert "GDP SFO" in text and "LGA DEP 31m-45m ↑" in text
    routes = recorded_routes()
    routes["/api/airport-events"] = (200, fixture_bytes("synthetic_ground_stop_events.json"))
    routes["/api/airport-status-information"] = (200, fixture_bytes("synthetic_ground_stop.xml"))
    engine, _, _ = make_engine(routes=routes, now=datetime(2026, 12, 1, 20, 10, tzinfo=timezone.utc))
    gs = run(engine, "!nas groundstops")
    assert gs.startswith("🛑 GROUND STOPS 2")
    assert "GS EWR til 21:30Z (thunderstorms)" in gs and "GS BOS til 4:15 pm EST" in gs


def test_watch_list_sorts_watched_airports_first(make_engine):
    engine, _, _ = make_engine({"NAS_AIRPORTS": "KSFO"})
    text = run(engine, "!nas delays")
    assert text.index("SFO") < text.index("SEA")


def test_closures_summary(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas closures")
    assert text.startswith("🚧 CLOSURES 5 | HNL(2) LAS LAX SAN")


def test_weather(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas weather KMIA")
    assert text == "🟢 VFR | KMIA 010253Z 12005KT 10SM FEW025 SCT200 BKN250 26/24 A3005"
    assert run(engine, "!nas wx mia") == text  # FAA id mapped to ICAO
    assert run(engine, "!nas weather KZZZ").startswith("❓ No METAR for KZZZ")
    engine, _, _ = make_engine({"NAS_WEATHER": "false"})
    assert run(engine, "!nas weather KMIA").startswith("⚠️ Weather disabled")


def test_advisories(make_engine):
    engine, _, _ = make_engine()
    text = run(engine, "!nas advisories")
    assert text.startswith("📋 OPS PLAN | AFTER 0400 SEA GS/GDP?")
    assert text.endswith("more")


def test_sources(make_engine):
    engine, _, _ = make_engine({"NAS_AIRPORTS": "MIA,FLL"})
    text = run(engine, "!nas sources")
    assert "v1.0.0" in text and "events ok" in text and "xml ok" in text and "watch MIA,FLL" in text


def test_unknown_and_non_nas_messages(make_engine):
    engine, _, _ = make_engine()
    assert run(engine, "!nas bogus").startswith("❓ Unknown 'bogus'")
    assert run(engine, "hello there") == ""
    assert run(engine, "!nasx") == ""
    assert run(engine, "!nas help").startswith("!nas [status|airport")


def test_demo_mode_never_touches_network(make_engine):
    engine, http, _ = make_engine({"NAS_MODE": "demo"})
    for msg in ALL_COMMANDS:
        text = run(engine, msg)
        if msg not in ("!nas help", "!nas bogus", "!nas sources"):
            assert "DEMO" in text, msg
    assert http.calls == []


def test_config_error_reported_not_replaced(tmp_path):
    buf = io.StringIO()
    nas.run_meshmonitor_command("!nas", env={"NAS_MODE": "live", "NAS_REFRESH_SECONDS": "5",
                                             "NAS_CACHE_DIR": str(tmp_path)}, stream=buf)
    assert json.loads(buf.getvalue())["response"].startswith("⚠️ Config: NAS_REFRESH_SECONDS: 5 out of range")


def test_exception_never_leaks_traceback(make_engine, monkeypatch):
    engine, _, _ = make_engine()
    monkeypatch.setattr(engine, "cmd_status", lambda: 1 / 0)
    assert run(engine, "!nas") == "⚠️ NAS Status error (see MeshMonitor logs)"


def test_provider_down_reports_unavailable(make_engine):
    engine, _, _ = make_engine(routes={})
    text = run(engine, "!nas")
    assert text.startswith("⚠️ FAA NAS data unavailable")
    assert run(engine, "!nas advisories").startswith("⚠️ ATCSCC operations plan unavailable")


def test_main_entrypoint_uses_message_env(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("MESSAGE", "!nas help")
    monkeypatch.setenv("NAS_CACHE_DIR", str(tmp_path))
    assert nas.main([]) == 0
    assert json.loads(capsys.readouterr().out)["response"].startswith("!nas [")


def test_version_flag(capsys):
    assert nas.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "National Airspace System Status v1.0.0"
