# OLED Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Interim 4-view rotating dashboard on the SSD1306 OLED of `oajm-rbpiz2w` while the BME680 is dead.
**Architecture:** `dashboard.py` holds pure collectors (dict out) and renderers (PIL `Image` 128×64 mode "1" out); `oled_dashboard.py` is the loop that pushes images to a luma `ssd1306`. Own systemd unit.
**Tech Stack:** Python 3.11+, Pillow, luma.oled, requests, PyYAML (all already in venv). No new deps.
**Spec:** `docs/superpowers/specs/2026-12-05-oled-dashboard-design.md`

## Global Constraints
- Screen text in English. Location label `North York, ON`; never street address or attacker IPs.
- Defaults: lat 43.7689, lon -79.3704, view 8 s, weather refresh 1800 s, security refresh 600 s, night 23:00–07:00 contrast low.
- Security URL `https://oajm.tech/api/security.json`; Open-Meteo `https://api.open-meteo.com/v1/forecast`.
- No network/hardware access in tests.

## Review Focus
1. Network down at boot → views still render with `--` placeholders, loop never crashes.
2. Network drops later → last good data kept (stale cache), not blanked.
3. Unknown WMO weather code → generic cloud icon + "Unknown" label.
4. Missing keys in security.json → `--`.
5. Display init failure → service exits non-zero so systemd retries (RestartSec 10).

---

### Task 1: Collectors
**Files:** Create `src/bme680_monitor/dashboard.py`; Test `tests/test_dashboard.py`
**Produces:**
- `parse_weather(payload: dict) -> dict` → `{"temp": float, "code": int, "label": str, "days": [{"name": str, "hi": float, "lo": float, "code": int}] * 3}`
- `parse_security(payload: dict) -> dict` → `{"ssh_today", "ssh_7d", "banned_7d", "visits_today"}` (int or None)
- `read_pi_stats(proc_root: str = "/") -> dict` → `{"cpu_temp", "load1", "ram_pct", "disk_pct", "uptime_s", "ip"}`
- `class CachedFetcher(url, params, ttl, parser)` with `.get(now) -> dict | None` that keeps last good value on exception.
- [ ] Tests: parse sample Open-Meteo payload (3 days, day name "Today" for first); unknown code → label "Unknown"; security payload missing `security` → all None; read_pi_stats against a tmp fake `/proc` tree; CachedFetcher returns cached value when fetch raises.
- [ ] Implement; run `venv/bin/python -m pytest tests/test_dashboard.py -v` → PASS. Commit.

### Task 2: Renderers + icons
**Files:** Modify `src/bme680_monitor/dashboard.py`; Test `tests/test_dashboard.py`
**Produces:** `render_view(index: int, data: dict, now: datetime, shift: tuple[int,int]=(0,0)) -> Image` for views 0 weather+clock, 1 forecast, 2 Pi stats, 3 security; `draw_icon(draw, code, x, y, size)`.
- [ ] Tests: each view returns 128×64 mode "1" image with lit pixels, with full data and with all-None data.
- [ ] Implement; save PNG previews to scratch for visual check. Commit.

### Task 3: Loop, config, service, docs
**Files:** Create `oled_dashboard.py`, `scripts/oled-dashboard.service`; Modify `config/config.template.yaml` (`dashboard:` block), `README.md`.
- [ ] `main()` loop: rotate views every 8 s, shift cycles every 5 min through (0,0),(1,0),(1,1),(0,1); `device.contrast(10)` at night else 200; exit 1 if display init fails.
- [ ] Deploy to Zero (branch checkout), stop+disable `bme680-sensor`, install+enable unit, verify journal + photo-free check via logs. Commit.
