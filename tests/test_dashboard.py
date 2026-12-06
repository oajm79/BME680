"""Tests for the interim OLED dashboard (no network, no hardware)."""

from datetime import datetime

import pytest

from bme680_monitor import dashboard as db


WEATHER_PAYLOAD = {
    "current": {"temperature_2m": -3.4, "weather_code": 0},
    "daily": {
        "time": ["2026-12-05", "2026-12-06", "2026-12-07"],
        "temperature_2m_max": [-1.2, 0.4, 2.0],
        "temperature_2m_min": [-6.1, -4.0, -3.3],
        "weather_code": [3, 73, 0],
    },
}


# ── Collectors ────────────────────────────────────────────────────────────────

def test_parse_weather_current_and_days():
    w = db.parse_weather(WEATHER_PAYLOAD)
    assert w["temp"] == pytest.approx(-3.4)
    assert w["code"] == 0
    assert w["label"] == "Clear"
    assert len(w["days"]) == 3
    assert w["days"][0]["name"] == "Today"
    assert w["days"][1]["name"] == "Sun"
    assert w["days"][1]["code"] == 73
    assert w["days"][2]["hi"] == pytest.approx(2.0)
    assert w["days"][2]["lo"] == pytest.approx(-3.3)


def test_parse_weather_unknown_code():
    payload = {"current": {"temperature_2m": 1.0, "weather_code": 42}, "daily": {}}
    w = db.parse_weather(payload)
    assert w["label"] == "Unknown"
    assert w["days"] == []


def test_parse_security_full():
    payload = {
        "web": {"visits_today": 10},
        "security": {"ssh_attempts_today": 2, "ssh_attempts_7d": 9, "fail2ban_banned_total": 3},
    }
    assert db.parse_security(payload) == {
        "ssh_today": 2, "ssh_7d": 9, "banned_7d": 3, "visits_today": 10,
    }


def test_parse_security_missing_keys():
    assert db.parse_security({}) == {
        "ssh_today": None, "ssh_7d": None, "banned_7d": None, "visits_today": None,
    }


def test_read_pi_stats_from_fake_proc(tmp_path):
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc/loadavg").write_text("0.15 0.10 0.05 1/100 123\n")
    (tmp_path / "proc/uptime").write_text("4980.5 1000.0\n")
    (tmp_path / "proc/meminfo").write_text(
        "MemTotal:  400000 kB\nMemFree: 100000 kB\nMemAvailable:  200000 kB\n"
    )
    tz = tmp_path / "sys/class/thermal/thermal_zone0"
    tz.mkdir(parents=True)
    (tz / "temp").write_text("42123\n")

    s = db.read_pi_stats(str(tmp_path))
    assert s["load1"] == pytest.approx(0.15)
    assert s["uptime_s"] == 4980
    assert s["ram_pct"] == 50
    assert s["cpu_temp"] == pytest.approx(42.1, abs=0.05)
    assert 0 <= s["disk_pct"] <= 100


def test_read_pi_stats_missing_files(tmp_path):
    s = db.read_pi_stats(str(tmp_path))
    assert s["load1"] is None
    assert s["cpu_temp"] is None
    assert s["ram_pct"] is None
    assert s["uptime_s"] is None


def test_cached_fetcher_keeps_last_good_value():
    calls = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        calls["n"] += 1
        if calls["n"] > 1:
            raise ConnectionError("offline")

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return {"v": 1}

        return R()

    f = db.CachedFetcher("http://x", None, ttl=10, parser=lambda p: p["v"], http_get=fake_get)
    assert f.get(now=0) == 1
    assert f.get(now=5) == 1          # within TTL → no new call
    assert calls["n"] == 1
    assert f.get(now=20) == 1         # refetch fails → stale value kept
    assert calls["n"] == 2


def test_cached_fetcher_initial_failure_returns_none():
    def boom(url, params=None, timeout=None):
        raise ConnectionError("offline")

    f = db.CachedFetcher("http://x", None, ttl=10, parser=lambda p: p, http_get=boom)
    assert f.get(now=0) is None


def test_cached_fetcher_retries_soon_after_failure():
    calls = {"n": 0}

    def boom(url, params=None, timeout=None):
        calls["n"] += 1
        raise ConnectionError("offline")

    f = db.CachedFetcher("http://x", None, ttl=1800, parser=lambda p: p, http_get=boom,
                         retry_after=60)
    f.get(now=0)
    f.get(now=30)
    assert calls["n"] == 1
    f.get(now=61)
    assert calls["n"] == 2


# ── Renderers ─────────────────────────────────────────────────────────────────

FULL_DATA = {
    "location": "North York, ON",
    "weather": db.parse_weather(WEATHER_PAYLOAD),
    "pi": {"cpu_temp": 42.1, "load1": 0.15, "ram_pct": 53, "disk_pct": 5,
           "uptime_s": 4980, "ip": "10.0.0.219", "hostname": "oajm-rbpiz2w"},
    "security": {"ssh_today": 0, "ssh_7d": 0, "banned_7d": 3, "visits_today": 10},
}
EMPTY_DATA = {"location": "North York, ON", "weather": None,
              "pi": {k: None for k in FULL_DATA["pi"]}, "security": None}
NOW = datetime(2026, 12, 5, 22, 41)


@pytest.mark.parametrize("data", [FULL_DATA, EMPTY_DATA], ids=["full", "empty"])
@pytest.mark.parametrize("index", range(db.VIEW_COUNT))
def test_render_view_returns_lit_128x64_image(index, data):
    img = db.render_view(index, data, NOW)
    assert img.size == (128, 64)
    assert img.mode == "1"
    assert img.getbbox() is not None


def test_render_view_shift_moves_pixels():
    a = db.render_view(2, FULL_DATA, NOW, shift=(0, 0))
    b = db.render_view(2, FULL_DATA, NOW, shift=(1, 1))
    assert a.tobytes() != b.tobytes()


@pytest.mark.parametrize("code", [0, 2, 3, 45, 61, 71, 95, 999])
def test_draw_icon_all_codes(code):
    from PIL import Image, ImageDraw

    img = Image.new("1", (32, 32), 0)
    db.draw_icon(ImageDraw.Draw(img), code, 0, 0, 30)
    assert img.getbbox() is not None


def test_format_uptime():
    assert db.format_uptime(4980) == "1h23m"
    assert db.format_uptime(90061) == "1d01h"
    assert db.format_uptime(None) == "--"


# ── Review fixes ──────────────────────────────────────────────────────────────

def test_security_rows_fit_with_large_numbers():
    big = {"ssh_today": 99999, "ssh_7d": 999999, "banned_7d": 99999, "visits_today": 99999}
    for label, value in db.security_rows(big):
        used = db._font(10).getlength(label) + db._font(10, bold=True).getlength(value)
        assert used <= db.WIDTH - 4, (label, value)


def test_dashboard_exits_after_persistent_display_failure(monkeypatch):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import oled_dashboard as od

    class DeadDevice:
        def contrast(self, level):
            raise OSError("Remote I/O error")

        def display(self, img):
            raise OSError("Remote I/O error")

        def clear(self):
            raise OSError("Remote I/O error")

    settings = dict(od.DEFAULTS, view_seconds=0)
    monkeypatch.setattr(od, "load_settings", lambda: settings)
    monkeypatch.setattr(od, "open_device", lambda s: DeadDevice())
    monkeypatch.setattr(od.db.CachedFetcher, "get", lambda self, now: None)
    assert od.main() == 1


def test_render_error_does_not_count_as_display_failure(monkeypatch):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import oled_dashboard as od

    shown = []

    class Device:
        def contrast(self, level):
            pass

        def display(self, img):
            shown.append(img)
            if len(shown) >= 3:
                od.signal.raise_signal(od.signal.SIGTERM)

        def clear(self):
            pass

    real_render = db.render_view

    def flaky(index, data, now, shift=(0, 0)):
        if index == 0:
            raise TypeError("bad payload")
        return real_render(index, data, now, shift)

    settings = dict(od.DEFAULTS, view_seconds=0)
    monkeypatch.setattr(od, "load_settings", lambda: settings)
    monkeypatch.setattr(od, "open_device", lambda s: Device())
    monkeypatch.setattr(od.db.CachedFetcher, "get", lambda self, now: None)
    monkeypatch.setattr(od.db, "render_view", flaky)
    assert od.main() == 0
    assert len(shown) == 3
