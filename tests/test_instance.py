"""--instance gives each timer its own cache and ledger folder."""
import pytest

from conftest import nas


def test_no_instance_keeps_the_default_folder(monkeypatch):
    monkeypatch.setattr(nas.sys, "argv", ["national_airspace_system_status.py"])
    cfg = nas.load_config({"NAS_CACHE_DIR": "/data/nas_cache"})
    assert cfg.cache_dir == "/data/nas_cache" and not cfg.errors


def test_instance_appends_the_name(monkeypatch):
    monkeypatch.setattr(nas.sys, "argv", ["national_airspace_system_status.py", "--instance=meshtastic"])
    cfg = nas.load_config({"NAS_CACHE_DIR": "/data/nas_cache"})
    assert cfg.cache_dir == "/data/nas_cache_meshtastic" and not cfg.errors


def test_bad_instance_is_reported(monkeypatch):
    monkeypatch.setattr(nas.sys, "argv", ["national_airspace_system_status.py", "--instance=../up"])
    cfg = nas.load_config({"NAS_CACHE_DIR": "/data/nas_cache"})
    assert any("--instance" in e for e in cfg.errors)
    assert cfg.cache_dir == "/data/nas_cache"
