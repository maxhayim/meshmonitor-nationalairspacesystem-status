import importlib.util
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "tests"))

_spec = importlib.util.spec_from_file_location("nas", os.path.join(ROOT, "national_airspace_system_status.py"))
nas = importlib.util.module_from_spec(_spec)
sys.modules["nas"] = nas
_spec.loader.exec_module(nas)

# Time the recorded fixtures were captured.
FIXTURE_NOW = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


def fixture_bytes(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


class FakeHttp:
    """Routes URLs by substring to (status, body) or an exception. Records calls."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def __call__(self, url, timeout, accept="application/json"):
        self.calls.append(url)
        for key, val in self.routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise nas.ProviderError("network error: no route")

    def count(self, key):
        return sum(1 for u in self.calls if key in u)


def recorded_routes():
    return {
        "/api/airport-events": (200, fixture_bytes("airport_events.json")),
        "/api/airport-status-information": (200, fixture_bytes("airport_status_information.xml")),
        "/api/operations-plan": (200, fixture_bytes("operations_plan.json")),
        "metar?ids=KMIA": (200, fixture_bytes("metar_kmia.json")),
        "metar?ids=": (204, b""),
    }


class Clock:
    def __init__(self, now=FIXTURE_NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def make_engine(tmp_path):
    """make_engine(env=None, routes=None, now=None) -> (engine, http, clock)."""

    def _make(env=None, routes=None, now=None, cache_dir=None):
        e = {"NAS_MODE": "live", "NAS_CACHE_DIR": str(cache_dir or tmp_path / "cache"), "NAS_TIMEZONE": "UTC"}
        e.update(env or {})
        cfg = nas.load_config(e)
        assert not cfg.errors, cfg.errors
        http = FakeHttp(recorded_routes() if routes is None else routes)
        clock = Clock(now or FIXTURE_NOW)
        return nas.Engine(cfg, now_fn=clock, http=http), http, clock

    return _make
