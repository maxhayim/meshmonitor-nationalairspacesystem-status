"""Provider parsing: FAA NAS Status JSON + XML, operations plan, METAR, identifiers."""

import json
from datetime import datetime, timezone

import pytest

from conftest import fixture_bytes, nas


def recorded_events():
    return nas.parse_airport_events(json.loads(fixture_bytes("airport_events.json")))


def test_airport_events_recorded():
    events, info = recorded_events()
    kinds = sorted((e.kind, e.airport) for e in events)
    assert ("gdp", "SFO") in kinds and ("gdp", "SEA") in kinds
    assert ("delay", "LGA") in kinds and ("delay", "SAN") in kinds
    assert ("closure", "HNL") in kinds
    sfo = next(e for e in events if e.kind == "gdp" and e.airport == "SFO")
    assert sfo.reason == "low ceilings"
    assert sfo.avg_min == 54.0 and sfo.max_min == 228
    assert sfo.end == datetime(2026, 12, 1, 7, 59, tzinfo=timezone.utc)
    lga = next(e for e in events if e.kind == "delay" and e.airport == "LGA")
    assert lga.direction == "departure" and lga.trend == "increasing"
    assert lga.min_text == "31 minutes" and lga.max_text == "45 minutes"
    assert info["SFO"]["arrival_runways"].startswith("28L/28R")
    assert info["HNL"]["name"] == "Honolulu International"


def test_airport_events_synthetic_ground_stop_and_deicing():
    events, _ = nas.parse_airport_events(json.loads(fixture_bytes("synthetic_ground_stop_events.json")))
    gs = next(e for e in events if e.kind == "groundstop")
    assert gs.airport == "EWR" and gs.reason == "thunderstorms"
    assert gs.end == datetime(2026, 12, 1, 21, 30, tzinfo=timezone.utc)
    assert gs.text == "EXT MEDIUM"
    arr = next(e for e in events if e.kind == "delay")
    assert arr.direction == "arrival"
    assert any(e.kind == "deicing" and e.airport == "ORD" for e in events)


def test_airport_events_bad_schema():
    with pytest.raises(nas.ProviderError):
        nas.parse_airport_events({"not": "a list"})
    events, info = nas.parse_airport_events([None, 3, {"airportId": ""}, {"airportId": "MIA"}])
    assert events == [] and "MIA" in info


def test_status_xml_recorded():
    events, updated = nas.parse_status_xml(fixture_bytes("airport_status_information.xml"))
    assert updated == datetime(2026, 12, 1, 2, 57, 12, tzinfo=timezone.utc)
    gdp = {e.airport: e for e in events if e.kind == "gdp"}
    assert gdp["SFO"].avg_min == 54 and gdp["SFO"].max_min == 228
    assert gdp["SEA"].avg_min == 61
    delays = [e for e in events if e.kind == "delay"]
    assert {e.airport for e in delays} == {"LGA", "SAN"}
    assert all(e.direction == "departure" for e in delays)
    closures = [e for e in events if e.kind == "closure"]
    assert len(closures) == 5
    hnl = [e for e in closures if e.airport == "HNL"]
    assert {e.ref for e in hnl} == {"11/427", "11/428"}
    assert all(e.end == datetime(2027, 12, 29, 18, 0, tzinfo=timezone.utc) for e in hnl)


def test_status_xml_synthetic_ground_stop_afp_and_unknown_type():
    events, _ = nas.parse_status_xml(fixture_bytes("synthetic_ground_stop.xml"))
    gs = {e.airport: e for e in events if e.kind == "groundstop"}
    assert set(gs) == {"EWR", "BOS"}
    assert gs["BOS"].end_text == "4:15 pm EST"
    afp = next(e for e in events if e.kind == "afp")
    assert afp.airport == "FCAA08" and afp.avg_min == 40 and afp.end_text == "2359"
    other = next(e for e in events if e.kind == "other")
    assert other.airport == "ATL" and other.text == "Future Program Type"


@pytest.mark.parametrize("body", [
    "<html>maintenance</html>",
    "<!DOCTYPE x [<!ENTITY a 'b'>]><AIRPORT_STATUS_INFORMATION/>",
    "<AIRPORT_STATUS_INFORMATION><Delay_type>",
    b"",
    None,
])
def test_status_xml_rejects_bad_input(body):
    with pytest.raises(nas.ProviderError):
        nas.parse_status_xml(body)


def test_merge_prefers_json_and_keeps_extra_xml_closures():
    ev_json, _ = recorded_events()
    ev_xml, _ = nas.parse_status_xml(fixture_bytes("airport_status_information.xml"))
    merged = nas.merge_events(ev_json, ev_xml)
    gdp = [e for e in merged if e.kind == "gdp"]
    assert len(gdp) == 2 and all(e.source == "events" for e in gdp)
    delays = [e for e in merged if e.kind == "delay"]
    assert len(delays) == 2
    closures = [e for e in merged if e.kind == "closure"]
    # JSON carries one NOTAM per airport; the XML feed has a second HNL NOTAM.
    assert len(closures) == 5
    assert len({e.key for e in merged}) == len(merged)


def test_merge_fills_ground_stop_from_xml_when_json_has_none():
    ev_json, _ = recorded_events()
    ev_xml, _ = nas.parse_status_xml(fixture_bytes("synthetic_ground_stop.xml"))
    merged = nas.merge_events(ev_json, ev_xml)
    assert {e.airport for e in merged if e.kind == "groundstop"} == {"EWR", "BOS"}
    assert merged[0].kind == "groundstop"  # sorted by severity


def test_closure_text_and_window():
    s = "!HNL 11/428 HNL AD AP CLSD TO F-35 VTOL 2611261248-2712291800"
    assert nas.clean_closure_text(s) == ("11/428", "AD AP CLSD TO F-35 VTOL")
    start, end = nas.closure_window(s)
    assert start == datetime(2026, 11, 26, 12, 48, tzinfo=timezone.utc)
    assert end == datetime(2027, 12, 29, 18, 0, tzinfo=timezone.utc)
    assert nas.clean_closure_text("free text only") == ("", "free text only")
    assert nas.closure_window("free text") == (None, None)


@pytest.mark.parametrize("text,minutes", [
    ("54 minutes", 54), ("3 hours and 48 minutes", 228), ("1 hour and 1 minute", 61),
    ("2 hours", 120), ("45", 45), ("", None), (None, None), ("soon", None),
])
def test_parse_duration_text(text, minutes):
    assert nas.parse_duration_text(text) == minutes


@pytest.mark.parametrize("value,expected", [
    ("KMIA", ("MIA", "KMIA")), ("mia", ("MIA", "KMIA")), (" kjfk ", ("JFK", "KJFK")),
    ("PHNL", ("HNL", "PHNL")), ("HNL", ("HNL", "PHNL")), ("PANC", ("ANC", "PANC")),
    ("TJSJ", ("SJU", "TJSJ")), ("SJU", ("SJU", "TJSJ")), ("X21", ("X21", "X21")),
    ("EGLL", ("EGLL", "EGLL")),
])
def test_parse_airport(value, expected):
    assert nas.parse_airport(value) == expected


@pytest.mark.parametrize("value", ["", "KM", "KMIAX", "K-MI", "MI A", "../x", None])
def test_parse_airport_invalid(value):
    with pytest.raises(nas.ConfigError):
        nas.parse_airport(value)


def test_operations_plan_recorded():
    plan = nas.parse_operations_plan(json.loads(fixture_bytes("operations_plan.json")))
    assert len(plan["terminal"]) == 7 and len(plan["enroute"]) == 4
    assert plan["link"].startswith("https://www.fly.faa.gov/adv/")
    assert nas.plan_item_short(plan["terminal"][0]) == "AFTER 0400 SEA GS/GDP?"
    assert nas.plan_item_short(plan["terminal"][3]) == "AFTER 1600 TEB GS/GDP/AFP?"
    with pytest.raises(nas.ProviderError):
        nas.parse_operations_plan([])


def test_metar_recorded_and_empty():
    m = nas.parse_metar(json.loads(fixture_bytes("metar_kmia.json")))
    assert m["icao"] == "KMIA" and m["category"] == "VFR"
    assert m["raw"].startswith("METAR KMIA 010253Z")
    assert m["obs"] == "2026-12-01T02:53:00Z"
    assert nas.parse_metar([]) is None
    with pytest.raises(nas.ProviderError):
        nas.parse_metar({"x": 1})


def test_faa_update_time():
    assert nas._parse_faa_update_time("Tue Dec 1 02:57:12 2026 GMT") == datetime(2026, 12, 1, 2, 57, 12, tzinfo=timezone.utc)
    assert nas._parse_faa_update_time("garbage") is None
