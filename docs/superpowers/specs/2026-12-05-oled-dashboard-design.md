# OLED Dashboard (interim, while BME680 hardware is replaced) — Design

**Status:** approved by Omar, 2026-12-05. Tracks BME680#16 (sensor hardware failure).

## Intent
The BME680 on `oajm-rbpiz2w` no longer answers on I2C (`0x76`/`0x77` → Errno 5); the SSD1306 OLED
(`0x3c`) still works. Until the sensor is replaced, use the screen for something nice and useful:
weather forecast, current location, Pi information and intrusion counts.

## Goals / non-goals
- Goals: 4 rotating views (weather now + clock, 3-day forecast, Pi Zero stats, security); readable at a glance; OLED-friendly.
- Non-goals: replacing `sensor.py`; touching pi-backend; new hardware.
- Anti-goals: showing street address / IPs of attackers; fighting `sensor.py` for the display; breaking the swap back.

## Approaches
1. **Standalone `oled_dashboard.py` + own systemd unit (chosen)** — isolated, swap back = stop one unit, start the other.
2. Add a "no sensor" mode inside `sensor.py` — couples interim feature to the sensor loop; more risk to production code.
3. Run on Pi 5 and push frames over network — needless complexity.
Omar delegated the how ("decide vos") and approved approach 1.

## Design
- `src/bme680_monitor/dashboard.py`: pure data collectors + renderers (PIL image 128×64) — testable with no hardware.
  - Weather: Open-Meteo `forecast` (current temp + weather_code, daily max/min/code, 3 days), refresh every 30 min, cached on failure.
  - Location: fixed `North York, ON` (coords 43.7689, -79.3704 from pi-backend `sky.py`), configurable via `config.yaml` `dashboard:` block.
  - Pi stats from `/proc` + `/sys` (CPU temp, load, RAM %, disk %, uptime, IP last octet). No new deps.
  - Security: `https://oajm.tech/api/security.json` (`ssh_attempts_today`, `ssh_attempts_7d`, `fail2ban_banned_total`, web `visits_today`), refresh every 10 min.
  - Hand-drawn weather icons (sun, cloud, rain, snow, storm, fog); text in English.
- `oled_dashboard.py` entry point: rotate views every 8 s, 1-px pixel shift every few minutes, contrast low 23:00–07:00.
- `scripts/oled-dashboard.service` (mirrors `bme680-sensor.service`); `bme680-sensor.service` stopped + disabled while in use.
- README: section on interim dashboard and how to swap back.

## Left to the builder
Exact layout pixels, icon shapes, fonts (DejaVu available on the Zero).
