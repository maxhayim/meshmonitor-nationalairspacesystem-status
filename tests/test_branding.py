"""Branding, version and documentation consistency across the repository."""

import os
import re
import struct

import pytest

from conftest import ROOT, nas

TEXT_EXT = (".py", ".md", ".txt", ".example", ".yml", ".yaml", ".svg")
REPO = "github.com/maxhayim/meshmonitor-nationalairspacesystem-status"
VERSION = "1.0.0"


def repo_files():
    out = []
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "nas_cache", "cache", "__pycache__",
                                                ".pytest_cache", "dist", ".prismor")]
        for f in files:
            if f.endswith(TEXT_EXT) or f in (".gitignore", ".env.example", "LICENSE"):
                out.append(os.path.join(dirpath, f))
    return out


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def test_version_constants_agree():
    head = read("national_airspace_system_status.py")[:1024]
    assert "# mm_meta:" in head  # MeshMonitor reads mm_meta from the first 1KB
    assert "#   name: National Airspace System Status" in head
    assert f"#   version: {VERSION}" in head
    assert "#   emoji: 🛫" in head
    assert "#   source: maxhayim/meshmonitor-nationalairspacesystem-status/national_airspace_system_status.py" in head
    assert nas.NAS_VERSION == f"v{VERSION}"
    assert f"National Airspace System Status — v{VERSION}" in head
    assert f"## [v{VERSION}]" in read("CHANGELOG.md")
    assert f"Release-v{VERSION}-orange" in read("README.md")
    assert f"National Airspace System Status v{VERSION}" in read(".env.example")
    notes = read(f"docs/releases/v{VERSION}.md")
    assert notes.startswith(f"# 🛫 📡 National Airspace System Status — v{VERSION}\n")
    assert f"**Tag:** `v{VERSION}`" in notes


def test_script_starts_with_shebang_and_is_stdlib_only():
    src = read("national_airspace_system_status.py")
    assert src.startswith("#!/usr/bin/env python3\n")
    imports = set(re.findall(r"^(?:from|import)\s+([A-Za-z_][\w]*)", src, re.M))
    stdlib = {"__future__", "html", "json", "os", "re", "shutil", "subprocess", "sys", "tempfile", "time",
              "urllib", "xml", "dataclasses", "datetime", "typing", "zoneinfo", "backports", "http", "threading"}
    assert imports <= stdlib, imports - stdlib


@pytest.mark.parametrize("name,size", [("logo.png", 2048), ("icon-512.png", 512), ("icon-192.png", 192)])
def test_png_assets_exist_with_expected_size(name, size):
    with open(os.path.join(ROOT, "docs", "assets", name), "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", head[16:24])
    assert (w, h) == (size, size)


def test_svg_master_and_favicon():
    svg = read("docs/assets/logo.svg")
    assert svg.startswith("<svg") and 'viewBox="0 0 1024 1024"' in svg
    assert "<title id=\"title\">MeshMonitor National Airspace System Status Logo</title>" in svg
    assert "<image" not in svg and "href=\"http" not in svg  # no embedded or hotlinked bitmaps
    with open(os.path.join(ROOT, "docs", "assets", "favicon.ico"), "rb") as f:
        assert f.read(4) == b"\x00\x00\x01\x00"


def test_readme_opening_and_badges():
    readme = read("README.md")
    assert readme.startswith('<p align="center">\n  <img src="docs/assets/logo.png"')
    assert 'width="200"' in readme.split("</p>")[0]
    assert "# 🛫 📡 National Airspace System Status" in readme
    for badge in ("Python-3.8%2B", "License-MIT", f"{REPO}/releases", f"{REPO}/actions/workflows/tests.yml/badge.svg"):
        assert badge in readme
    assert "not affiliated with, endorsed by, or an official product of the Federal Aviation Administration" in readme


REQUIRED_SECTIONS = [
    "Project Overview", "How It Works", "Quick Start", "Features", "Supported Data Sources", "Operating Modes",
    "Requirements", "Configuration", "MeshMonitor Integration", "Commands and Automatic Alerts",
    "Optional MQTT Integration", "Remote Access", "Known Limitations", "Testing", "License", "Contributing",
    "Related Projects", "Acknowledgments",
]


def test_readme_sections_in_order():
    headings = [h for h in re.findall(r"^## (.+)$", read("README.md"), re.M)]
    positions = []
    for sec in REQUIRED_SECTIONS:
        idx = next((i for i, h in enumerate(headings) if sec in h), None)
        assert idx is not None, f"missing section {sec}"
        positions.append(idx)
    assert positions == sorted(positions), headings


def test_related_projects_linked():
    readme = read("README.md")
    for url in ("https://github.com/Yeraze/MeshMonitor", "https://github.com/maxhayim/meshmonitor-orbitandlaunch-alert",
                "https://github.com/maxhayim/meshmonitor-skyandsea-alert"):
        assert url in readme


def test_install_urls_point_to_known_repos():
    allowed = {REPO, "github.com/maxhayim/meshmonitor-orbitandlaunch-alert", "github.com/maxhayim/meshmonitor-skyandsea-alert"}
    for p in repo_files():
        with open(p, encoding="utf-8") as f:
            text = f.read()
        for url in re.findall(r"github\.com/maxhayim/[A-Za-z0-9._-]+", text):
            assert re.sub(r"\.git$", "", url.rstrip(".")) in allowed, (p, url)


@pytest.mark.parametrize("pattern", [r"\bOLA_", r"!ola\b", r"orbit_and_launch_alert\.py", r"\bSSA_", r"!ssa\b",
                                     r"sky_and_sea_alert\.py", r"sgp4", r"CelesTrak", r"Launch Library"])
def test_no_stale_companion_identifiers(pattern):
    hits = []
    for p in repo_files():
        if p.endswith("test_branding.py"):
            continue
        with open(p, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if re.search(pattern, line):
                    hits.append(f"{os.path.relpath(p, ROOT)}:{n}: {line.strip()}")
    assert not hits, hits


def test_no_faa_logo_or_seal_assets():
    for name in os.listdir(os.path.join(ROOT, "docs", "assets")):
        assert not re.search(r"faa|seal|dot", name, re.I), name


def test_documentation_links_resolve():
    for doc in ("README.md", "CONTRIBUTING.md", "docs/meshmonitor.md", "docs/providers.md", "docs/configuration.md",
                "docs/examples.md", f"docs/releases/v{VERSION}.md"):
        base = os.path.dirname(os.path.join(ROOT, doc))
        for target in re.findall(r"\]\(([^)#\s]+)\)", read(doc)):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            assert os.path.exists(os.path.normpath(os.path.join(base, target))), (doc, target)


def test_both_mesh_networks_documented():
    for name in ("README.md", "SECURITY.md", "docs/meshmonitor.md"):
        text = read(name)
        assert "Meshtastic" in text and "MeshCore" in text, name


def test_every_command_documented():
    readme = read("README.md")
    for cmd in ("!nas status", "!nas airport", "!nas delays", "!nas groundstops", "!nas closures", "!nas weather",
                "!nas advisories", "!nas sources", "!nas demo", "!nas help"):
        assert f"`{cmd}" in readme, cmd
        assert cmd.split()[1] in nas.COMMAND_ALIASES


def test_every_config_variable_documented():
    src = read("national_airspace_system_status.py")
    used = set(re.findall(r'"(NAS_[A-Z_]+)"', src))
    conf = read("docs/configuration.md")
    example = read(".env.example")
    missing = sorted(v for v in used if v not in conf)
    assert not missing, missing
    missing_example = sorted(v for v in used if v not in example and v != "NAS_DEBUG")
    assert not missing_example, missing_example
