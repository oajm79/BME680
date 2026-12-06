#!/usr/bin/env python3
"""Interim OLED dashboard for oajm-rbpiz2w while the BME680 sensor is replaced.

Rotates four views (weather + clock, 3-day forecast, Pi stats, security) on the
SSD1306 OLED. Runs as ``oled-dashboard.service``; stop it and re-enable
``bme680-sensor.service`` once the new sensor is installed (see README).
"""

import logging
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from bme680_monitor import dashboard as db  # noqa: E402
from bme680_monitor.config import Config  # noqa: E402
from bme680_monitor.display import _apply_pillow_compatibility_shim  # noqa: E402

logger = logging.getLogger("oled_dashboard")

DEFAULTS = {
    "location_name": "North York, ON",
    "latitude": 43.7689,
    "longitude": -79.3704,
    "view_seconds": 8,
    "weather_refresh_seconds": 1800,
    "security_refresh_seconds": 600,
    "security_url": db.SECURITY_URL,
    "pixel_shift_minutes": 5,
    "night_start_hour": 23,
    "night_end_hour": 7,
    "contrast_day": 200,
    "contrast_night": 10,
}
SHIFTS = ((0, 0), (1, 0), (1, 1), (0, 1))
MAX_DISPLAY_FAILURES = 5  # then exit 1 so systemd re-opens the I2C device


class _SkipFrame(Exception):
    """Internal: nothing to draw this cycle."""


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    cfg_path = Path(__file__).resolve().parent / "config" / "config.yaml"
    try:
        section = Config(str(cfg_path)).get("dashboard", {}) or {}
        settings.update({k: v for k, v in section.items() if k in DEFAULTS})
    except FileNotFoundError:
        logger.info("No config.yaml found; using dashboard defaults")
    return settings


def open_device(settings: dict):
    from luma.core.interface.serial import i2c
    from luma.oled.device import ssd1306

    _apply_pillow_compatibility_shim()
    cfg_path = Path(__file__).resolve().parent / "config" / "config.yaml"
    address = 0x3C
    try:
        address = Config(str(cfg_path)).get("oled.i2c_address", 0x3C)
    except FileNotFoundError:
        pass
    return ssd1306(i2c(port=1, address=address))


def main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    settings = load_settings()

    try:
        device = open_device(settings)
    except Exception as e:
        logger.error("Cannot open OLED display: %s", e)
        return 1

    running = {"on": True}

    def _stop(signum, frame):
        running["on"] = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    weather = db.CachedFetcher(
        db.OPEN_METEO_URL,
        db.weather_params(settings["latitude"], settings["longitude"]),
        ttl=settings["weather_refresh_seconds"],
        parser=db.parse_weather,
    )
    security = db.CachedFetcher(
        settings["security_url"], None,
        ttl=settings["security_refresh_seconds"],
        parser=db.parse_security,
    )

    logger.info("OLED dashboard started (%s)", settings["location_name"])
    view, contrast, failures = 0, None, 0
    while running["on"]:
        mono = time.monotonic()
        now = datetime.now()
        data = {
            "location": settings["location_name"],
            "weather": weather.get(mono),
            "security": security.get(mono),
            "pi": db.read_pi_stats(),
        }
        night = db.is_night(now, settings["night_start_hour"], settings["night_end_hour"])
        wanted = settings["contrast_night"] if night else settings["contrast_day"]
        shift_period = max(1, int(settings["pixel_shift_minutes"])) * 60
        shift = SHIFTS[int(time.time() // shift_period) % len(SHIFTS)]
        try:
            frame = db.render_view(view, data, now, shift)
        except Exception as e:  # bad payload for one view: skip it, the display is fine
            logger.warning("Render of view %d failed: %s", view, e)
            frame = None
        try:
            if frame is None:
                raise _SkipFrame
            if wanted != contrast:
                device.contrast(wanted)
                contrast = wanted
            device.display(frame)
            failures = 0
        except _SkipFrame:
            pass
        except Exception as e:  # I2C hiccup: retry a few times, then let systemd restart us
            failures += 1
            contrast = None
            if failures == 1 or failures >= MAX_DISPLAY_FAILURES:
                logger.warning("Display update failed (%d in a row): %s", failures, e)
            if failures >= MAX_DISPLAY_FAILURES:
                logger.error("Display unreachable; exiting so systemd restarts the service")
                return 1

        view = (view + 1) % db.VIEW_COUNT
        deadline = time.monotonic() + settings["view_seconds"]
        while running["on"] and time.monotonic() < deadline:
            time.sleep(0.25)

    try:
        device.clear()
    except Exception:
        pass
    logger.info("OLED dashboard stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
