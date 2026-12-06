"""Interim OLED dashboard: weather, location, Pi stats and intrusion counts.

Used while the BME680 sensor hardware is being replaced (BME680#16). Pure data
collectors and renderers only — no hardware access — so everything here is
testable without the OLED. The hardware loop lives in ``oled_dashboard.py``.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import socket
from datetime import datetime
from typing import Callable, Optional

import requests
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 128, 64
VIEW_COUNT = 4

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
SECURITY_URL = "https://oajm.tech/api/security.json"

# WMO weather interpretation codes → (short label, icon kind)
_WMO = {
    0: ("Clear", "sun"),
    1: ("Mostly clear", "sun"),
    2: ("Partly cloudy", "partly"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "fog"),
    48: ("Rime fog", "fog"),
    51: ("Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Drizzle", "rain"),
    56: ("Frz drizzle", "rain"),
    57: ("Frz drizzle", "rain"),
    61: ("Light rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy rain", "rain"),
    66: ("Frz rain", "rain"),
    67: ("Frz rain", "rain"),
    71: ("Light snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Showers", "rain"),
    81: ("Showers", "rain"),
    82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"),
    86: ("Snow showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm", "storm"),
    99: ("Thunderstorm", "storm"),
}


def weather_label(code: Optional[int]) -> str:
    return _WMO.get(code, ("Unknown", "cloud"))[0]


def _icon_kind(code: Optional[int]) -> str:
    return _WMO.get(code, ("Unknown", "cloud"))[1]


# ── Collectors ────────────────────────────────────────────────────────────────

def weather_params(latitude: float, longitude: float) -> dict:
    return {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "forecast_days": 3,
        "timezone": "auto",
    }


def parse_weather(payload: dict) -> dict:
    """Turn an Open-Meteo forecast payload into the dashboard weather dict."""
    current = payload.get("current") or {}
    daily = payload.get("daily") or {}
    code = current.get("weather_code")
    days = []
    times = daily.get("time") or []
    for i, iso in enumerate(times[:3]):
        try:
            name = "Today" if i == 0 else datetime.fromisoformat(iso).strftime("%a")
            days.append({
                "name": name,
                "hi": daily["temperature_2m_max"][i],
                "lo": daily["temperature_2m_min"][i],
                "code": daily["weather_code"][i],
            })
        except (KeyError, IndexError, ValueError, TypeError):
            break
    return {
        "temp": current.get("temperature_2m"),
        "code": code,
        "label": weather_label(code),
        "days": days,
    }


def parse_security(payload: dict) -> dict:
    """Extract intrusion counters from pi-backend's public security.json."""
    sec = payload.get("security") or {}
    web = payload.get("web") or {}
    return {
        "ssh_today": sec.get("ssh_attempts_today"),
        "ssh_7d": sec.get("ssh_attempts_7d"),
        "banned_7d": sec.get("fail2ban_banned_total"),
        "visits_today": web.get("visits_today"),
    }


def _read(path: str) -> Optional[str]:
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return None


def _local_ip() -> Optional[str]:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent for UDP connect
            return s.getsockname()[0]
    except OSError:
        return None


def read_pi_stats(root: str = "/") -> dict:
    """Read CPU temp, load, RAM %, disk %, uptime and IP from /proc and /sys."""
    stats: dict = {"cpu_temp": None, "load1": None, "ram_pct": None, "disk_pct": None,
                   "uptime_s": None, "ip": None, "hostname": socket.gethostname()}

    raw = _read(os.path.join(root, "sys/class/thermal/thermal_zone0/temp"))
    if raw:
        try:
            stats["cpu_temp"] = int(raw.strip()) / 1000.0
        except ValueError:
            pass

    raw = _read(os.path.join(root, "proc/loadavg"))
    if raw:
        try:
            stats["load1"] = float(raw.split()[0])
        except (ValueError, IndexError):
            pass

    raw = _read(os.path.join(root, "proc/uptime"))
    if raw:
        try:
            stats["uptime_s"] = int(float(raw.split()[0]))
        except (ValueError, IndexError):
            pass

    raw = _read(os.path.join(root, "proc/meminfo"))
    if raw:
        mem = {}
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                mem[parts[0].rstrip(":")] = int(parts[1])
        total, avail = mem.get("MemTotal"), mem.get("MemAvailable")
        if total and avail is not None:
            stats["ram_pct"] = round(100 * (total - avail) / total)

    try:
        du = shutil.disk_usage(root)
        stats["disk_pct"] = round(100 * du.used / du.total)
    except OSError:
        pass

    if root == "/":
        stats["ip"] = _local_ip()
    return stats


class CachedFetcher:
    """Fetch JSON with a TTL; on failure keep serving the last good value."""

    def __init__(
        self,
        url: str,
        params: Optional[dict],
        ttl: float,
        parser: Callable[[dict], dict],
        http_get: Callable = requests.get,
        retry_after: float = 120.0,
        timeout: float = 10.0,
    ):
        self.url = url
        self.params = params
        self.ttl = ttl
        self.parser = parser
        self.http_get = http_get
        self.retry_after = retry_after
        self.timeout = timeout
        self.value = None
        self._next_fetch = float("-inf")

    def get(self, now: float):
        if now >= self._next_fetch:
            try:
                resp = self.http_get(self.url, params=self.params, timeout=self.timeout)
                resp.raise_for_status()
                self.value = self.parser(resp.json())
                self._next_fetch = now + self.ttl
            except Exception as e:  # network, HTTP or parse errors
                logger.warning("Fetch failed for %s: %s", self.url, e)
                self._next_fetch = now + min(self.retry_after, self.ttl)
        return self.value


# ── Rendering ─────────────────────────────────────────────────────────────────

_FONT_DIR = "/usr/share/fonts/truetype/dejavu"
_font_cache: dict = {}


def _font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _font_cache:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        try:
            _font_cache[key] = ImageFont.truetype(os.path.join(_FONT_DIR, name), size)
        except OSError:
            try:
                _font_cache[key] = ImageFont.truetype(name, size)
            except OSError:
                _font_cache[key] = ImageFont.load_default()
    return _font_cache[key]


def _fmt(value, fmt: str = "{}", none: str = "--") -> str:
    return none if value is None else fmt.format(value)


def format_uptime(seconds: Optional[int]) -> str:
    if seconds is None:
        return "--"
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    return f"{days}d{hours:02d}h" if days else f"{hours}h{minutes:02d}m"


def _temp(value) -> str:
    return "--" if value is None else f"{round(value):d}°"


def _sun(d, x, y, s):
    r = s * 0.22
    cx, cy = x + s / 2, y + s / 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=1)
    for k in range(8):
        a = k * math.pi / 4
        d.line([cx + math.cos(a) * r * 1.5, cy + math.sin(a) * r * 1.5,
                cx + math.cos(a) * r * 2.2, cy + math.sin(a) * r * 2.2], fill=1)


def _cloud(d, x, y, s, fill=1):
    d.ellipse([x + s * .10, y + s * .40, x + s * .50, y + s * .80], fill=fill, outline=1)
    d.ellipse([x + s * .30, y + s * .22, x + s * .75, y + s * .70], fill=fill, outline=1)
    d.ellipse([x + s * .55, y + s * .42, x + s * .92, y + s * .80], fill=fill, outline=1)
    d.rectangle([x + s * .30, y + s * .60, x + s * .75, y + s * .80], fill=fill)


def draw_icon(d: ImageDraw.ImageDraw, code: Optional[int], x: int, y: int, size: int) -> None:
    """Draw a simple 1-bit weather icon for a WMO code in a size×size box."""
    kind = _icon_kind(code)
    s = size
    if kind == "sun":
        _sun(d, x, y, s)
    elif kind == "partly":
        _sun(d, x - s * .15, y - s * .2, s * .8)
        _cloud(d, x + s * .1, y + s * .15, s * .9, fill=0)
    elif kind == "fog":
        for k in range(4):
            yy = y + s * (.3 + .15 * k)
            d.line([x + s * .1 + (k % 2) * 3, yy, x + s * .9 - ((k + 1) % 2) * 3, yy], fill=1, width=2)
    else:  # cloud, rain, snow, storm
        top = y - s * .15 if kind != "cloud" else y
        _cloud(d, x, top, s)
        base = top + s * .85
        if kind == "rain":
            for k in range(3):
                xx = x + s * (.3 + .2 * k)
                d.line([xx, base, xx - 2, base + s * .15], fill=1)
        elif kind == "snow":
            for k in range(3):
                xx = x + s * (.3 + .2 * k)
                d.text((xx - 2, base - 2), "*", font=_font(max(8, int(s * .3))), fill=1)
        elif kind == "storm":
            cx = x + s * .5
            d.line([cx, base, cx - 3, base + s * .1, cx + 1, base + s * .1,
                    cx - 2, base + s * .25], fill=1, width=1)


def _title(d, text: str, right: str = "") -> None:
    d.text((0, 0), text, font=_font(10, bold=True), fill=1)
    if right:
        w = d.textlength(right, font=_font(10))
        d.text((WIDTH - w - 1, 0), right, font=_font(10), fill=1)
    d.line([0, 12, WIDTH - 1, 12], fill=1)


def _view_weather(d, data, now):
    _title(d, data.get("location") or "--")
    w = data.get("weather")
    if w:
        draw_icon(d, w.get("code"), 2, 15, 30)
        d.text((40, 13), _temp(w.get("temp")) + "C", font=_font(22, bold=True), fill=1)
        d.text((40, 38), w.get("label", "--")[:14], font=_font(10), fill=1)
    else:
        d.text((4, 22), "Weather offline", font=_font(11), fill=1)
    d.text((0, 52), now.strftime("%H:%M"), font=_font(11, bold=True), fill=1)
    date = now.strftime("%a %d %b")
    d.text((WIDTH - d.textlength(date, font=_font(10)) - 1, 53), date, font=_font(10), fill=1)


def _view_forecast(d, data, now):
    _title(d, "FORECAST")
    w = data.get("weather") or {}
    days = w.get("days") or []
    if not days:
        d.text((4, 28), "No forecast yet", font=_font(11), fill=1)
        return
    for i, day in enumerate(days[:3]):
        y = 15 + i * 16
        d.text((0, y + 1), day["name"], font=_font(10, bold=True), fill=1)
        draw_icon(d, day.get("code"), 40, y, 14)
        txt = f"{_temp(day.get('hi'))} / {_temp(day.get('lo'))}"
        d.text((WIDTH - d.textlength(txt, font=_font(10)) - 1, y + 1), txt, font=_font(10), fill=1)


def _view_pi(d, data, now):
    p = data.get("pi") or {}
    _title(d, "PI ZERO 2W", _fmt(p.get("ip")))
    f = _font(10)
    d.text((0, 15), f"CPU {_fmt(p.get('cpu_temp'), '{:.0f}°C')}", font=f, fill=1)
    d.text((68, 15), f"Load {_fmt(p.get('load1'), '{:.2f}')}", font=f, fill=1)
    d.text((0, 28), f"RAM {_fmt(p.get('ram_pct'), '{}%')}", font=f, fill=1)
    d.text((68, 28), f"Disk {_fmt(p.get('disk_pct'), '{}%')}", font=f, fill=1)
    d.text((0, 41), f"Up {format_uptime(p.get('uptime_s'))}", font=f, fill=1)
    d.text((0, 53), "Sensor: awaiting swap", font=_font(9), fill=1)


def _view_security(d, data, now):
    _title(d, "SECURITY")
    s = data.get("security")
    if not s:
        d.text((4, 28), "Security offline", font=_font(11), fill=1)
        return
    f = _font(10)
    for i, (label, txt) in enumerate(security_rows(s)):
        y = 14 + i * 12
        d.text((0, y), label, font=f, fill=1)
        d.text((WIDTH - d.textlength(txt, font=_font(10, bold=True)) - 1, y), txt,
               font=_font(10, bold=True), fill=1)


def _compact(value) -> str:
    if value is None:
        return "--"
    value = int(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{value // 1000}k"
    return str(value)


def security_rows(s: dict) -> list:
    """(label, value text) pairs for the security view, sized to fit 128 px."""
    return [
        ("SSH tries today", _compact(s.get("ssh_today"))),
        ("SSH tries 7d", _compact(s.get("ssh_7d"))),
        ("Banned IPs 7d", _compact(s.get("banned_7d"))),
        ("Web visits today", _compact(s.get("visits_today"))),
    ]


_VIEWS = (_view_weather, _view_forecast, _view_pi, _view_security)


def render_view(index: int, data: dict, now: datetime, shift: tuple = (0, 0)) -> Image.Image:
    """Render one dashboard view as a 128×64 1-bit image, optionally pixel-shifted."""
    img = Image.new("1", (WIDTH, HEIGHT), 0)
    _VIEWS[index % VIEW_COUNT](ImageDraw.Draw(img), data, now)
    dx, dy = shift
    if dx or dy:
        shifted = Image.new("1", (WIDTH, HEIGHT), 0)
        shifted.paste(img, (dx, dy))
        img = shifted
    return img


def is_night(now: datetime, start_hour: int = 23, end_hour: int = 7) -> bool:
    h = now.hour
    return h >= start_hour or h < end_hour if start_hour > end_hour else start_hour <= h < end_hour
