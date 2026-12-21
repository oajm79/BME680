# BME680 Environmental Sensor Monitor

[![Python](https://img.shields.io/badge/Python-3.7+-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

Professional air quality monitoring system for Raspberry Pi using the BME680 environmental sensor with OLED display, automated calibration, and persistent data logging.

## 🌟 Features

- **Real-time Environmental Monitoring** - Temperature, humidity, pressure, and air quality
- **Dedicated Homelab Sensor Node** - Deployed on Raspberry Pi Zero 2W (`oajm-rbpiz2w`), persisting data to SQLite for `pi-backend` and the public dashboard
- **Intelligent Calibration** - Automatic burn-in and baseline establishment with persistence
- **Hybrid Air Quality Algorithm** - Combines absolute and relative thresholds for accurate readings
- **Weather API Hardening** - Robust retries with exponential backoff for local outdoor reference baseline comparison
- **Comfort Interpretations** - Human-readable assessments with actionable recommendations
- **OLED Display Support** - Alternating views with sensor data and comfort emoji, including compatibility shim for Pillow 10+ / `luma.oled`
- **SQLite Data Storage** - Efficient database storage with statistics and non-blocking rolling 30-day auto-cleanup (`data/sensor_data.db`, reusing freed B-tree pages without blocking the BME680 320°C heater loop with midnight `VACUUM`)
- **On-Demand WhatsApp Telemetry Charts (`bme680-tools-mcp.py`)** - High-DPI dark-theme PNG charts (`chart_generator.py`) with server-side SQLite downsampling and a 7-day (`168h`) guardrail cap exposed via MCP to OpenClaw
- **Telegram Notifications** - Alerts for air quality, temperature, humidity + daily summaries
- **Optimized Logging & I2C Self-Healing** - Reduced log frequency (15 min) with I2C error log throttling (every 300s) and automatic `BME680` bus re-initialization every 30s on `Remote I/O error` to protect SD storage and recover from transient bus resets
- **Configuration Management** - YAML-based configuration without code changes
- **Professional Logging** - Structured logs with automatic rotation
- **Service Management** - Systemd integration for auto-start (`bme680-sensor.service`)
- **Unit Tests** - Comprehensive test coverage
- **Modular Architecture** - Clean, maintainable codebase

## 📁 Project Structure

```
BME680/
├── src/                    # Source code
│   └── bme680_monitor/    # Main package
│       ├── config.py           # Configuration management
│       ├── sensor_manager.py   # BME680 interface
│       ├── air_quality.py      # Hybrid AQI algorithm
│       ├── comfort_index.py    # Comfort interpretations
│       ├── display.py          # OLED display with alternating views
│       ├── dashboard.py        # Interim OLED dashboard views (weather, Pi, security)
│       ├── database.py         # SQLite data storage
│       ├── chart_generator.py  # SQLite downsampling & dark-theme PNG chart renderer
│       ├── telegram_notifier.py # Telegram notifications
│       └── data_logger.py      # CSV logging (legacy)
├── bme680-tools-mcp.py    # Stdio JSON-RPC MCP server for WhatsApp telemetry charts
├── data/                  # SQLite database (auto-created)
├── tests/                 # Unit tests
├── docs/                  # Documentation
│   ├── AIR_QUALITY_ALGORITHM.md
│   ├── COMFORT_INTERPRETATIONS.md
│   └── CHANGELOG.md
├── scripts/               # Utility scripts
│   ├── sensor_control.sh  # Service control
│   └── bme680-sensor.service  # Systemd service
├── config/                # Configuration files
│   └── config.yaml       # Main configuration
├── sensor.py             # Main entry point
├── oled_dashboard.py     # Interim OLED dashboard loop (oled-dashboard.service)
├── setup.py              # Package installation
├── pyproject.toml        # Build configuration
├── Makefile              # Development tasks
└── requirements.txt      # Dependencies
```

## 🚀 Quick Start

### Prerequisites

- Raspberry Pi (any model with I2C)
- BME680 sensor module
- Optional: 0.96" OLED display (SSD1306)

### Installation

```bash
# Clone the repository
git clone <your-repo-url>
cd BME680

# Create virtual environment
make setup-venv
source venv/bin/activate

# Install dependencies
make install

# Or install with development tools
make install-dev
```

### Configuration

Edit `config/config.yaml` to match your hardware:

```yaml
sensor:
  i2c_address: 0x77  # Change to 0x76 if needed

oled:
  enabled: true      # Set to false if no display
  i2c_address: 0x3C
```

### Running

```bash
# Direct execution
make run

# Or using control script
make start   # Start as background service
make status  # Check status
make logs    # View live logs
make stop    # Stop service
```

## 📖 Documentation

Comprehensive documentation is available in the [docs/](docs/) directory:

- **[Full Documentation](docs/README.md)** - Complete usage guide
- **[Migration Guide](docs/MIGRATION.md)** - Upgrading from v1.0
- **[Changelog](docs/CHANGELOG.md)** - Version history
- **[Air Quality Algorithm](docs/AIR_QUALITY_ALGORITHM.md)** - Hybrid algorithm explanation
- **[Comfort Interpretations](docs/COMFORT_INTERPRETATIONS.md)** - Assessment guide

## ⚙️ Configuration

### Logging Frequency

By default, the sensor logs to `sensor.log` every 15 minutes, while `measures.csv` captures every reading. To adjust the log frequency, edit `sensor.py`:

```python
# Line 23 in sensor.py
LOG_INTERVAL_MINUTES = 15  # Change to your preferred interval
```

### OLED Display Timing

The OLED display alternates between two views. To adjust timing, edit `src/bme680_monitor/display.py`:

```python
# Lines 61-62
self._normal_view_duration = 5.0   # Normal view duration (seconds)
self._comfort_view_duration = 3.0  # Comfort view duration (seconds)
```

### Telegram Setup

1. Create a bot with [@BotFather](https://t.me/BotFather):
   - Send `/newbot` and follow instructions
   - Copy the bot token

2. Get your Chat ID with [@userinfobot](https://t.me/userinfobot):
   - Start a chat and it will show your ID

3. Configure in `config/config.yaml`:

```yaml
telegram:
  enabled: true
  bot_token: "YOUR_BOT_TOKEN"
  chat_id: "YOUR_CHAT_ID"
```

### Storage Mode

Choose between SQLite (recommended) or CSV:

```yaml
data_logging:
  storage_mode: "sqlite"  # or "csv" for legacy
```

## 🔧 Development

### Running Tests

```bash
# Run all tests
make test

# Run with coverage
make test-cov

# Lint code
make lint

# Format code
make format

# Type checking
make typecheck
```

### Project Commands

```bash
make help          # Show all available commands
make install       # Install package
make test          # Run tests
make clean         # Clean build artifacts
make build         # Build distribution
```

## 📊 Data Output

### SQLite Database (Default)

Sensor data is stored in `data/sensor_data.db` with the following schema:

| Column | Description |
|--------|-------------|
| id | Auto-increment ID |
| timestamp | Reading time (ISO format) |
| temperature_c | Temperature (°C) |
| humidity_rh | Humidity (%) |
| pressure_hpa | Pressure (hPa) |
| gas_resistance_ohms | Gas sensor (Ω) |
| air_quality_index | 0=Cal, 1=Poor, 2=Mod, 3=Good |
| air_quality_label | Human-readable quality |
| comfort_level | 0-4 (Very Uncomfortable to Very Comfortable) |
| comfort_label | Human-readable comfort |

Query examples:
```bash
# View recent readings
sqlite3 data/sensor_data.db "SELECT * FROM measurements ORDER BY timestamp DESC LIMIT 10"

# Get 24h statistics
sqlite3 data/sensor_data.db "SELECT AVG(temperature_c), MIN(humidity_rh), MAX(humidity_rh) FROM measurements WHERE timestamp > datetime('now', '-24 hours')"
```

### CSV Format (Legacy)

If using `storage_mode: "csv"`, data is logged to `measures.csv`:

| Column | Description |
|--------|-------------|
| timestamp | Reading time |
| temperature_c | Temperature (°C) |
| humidity_rh | Humidity (%) |
| pressure_hpa | Pressure (hPa) |
| gas_resistance_ohms | Gas sensor (Ω) |
| air_quality_index | 0=Cal, 1=Poor, 2=Mod, 3=Good |
| air_quality_label | Human-readable quality |

### Air Quality Algorithm

The system uses a **hybrid algorithm** combining:

1. **Relative Assessment** (baseline comparison):
   ```
   ratio = current_gas_resistance / baseline
   Good:     ratio > 1.35
   Moderate: 0.70 ≤ ratio ≤ 1.35
   Poor:     ratio < 0.70
   ```

2. **Absolute Assessment** (scientific thresholds):
   ```
   Excellent: > 150 kΩ
   Good:      > 100 kΩ
   Moderate:  > 50 kΩ
   Poor:      < 50 kΩ
   ```

The final quality is the **minimum** of both assessments for safety, with a configurable **hysteresis deadband** (`air_quality.hysteresis_margin`, default `0.05` / 5%) on both relative and absolute band exits (`Poor → Moderate` requires `ratio ≥ 0.75` and `> 52.5 kΩ`; `Good → Moderate` requires `ratio ≤ 1.30` and `≤ 95 kΩ`) plus multi-reading and time-based transition debounce in `TelegramNotifier` (`telegram.confirmation_readings = 15`, `telegram.debounce_seconds = 120.0`) to prevent threshold-flapping alert spam. Similarly, humidity and temperature transitions incorporate deadbands (`telegram.alerts.humidity_hysteresis = 2.0%`, `telegram.alerts.temperature_hysteresis = 0.5°C`) to prevent repeated alert oscillation around thresholds. See [AIR_QUALITY_ALGORITHM.md](docs/AIR_QUALITY_ALGORITHM.md) for details.

## 🛠️ Hardware Setup

### Wiring

```
BME680 → Raspberry Pi
VCC  → 3.3V (Pin 1)
GND  → GND  (Pin 6)
SDA  → SDA  (Pin 3)
SCL  → SCL  (Pin 5)

OLED → Raspberry Pi (shared I2C)
VCC  → 3.3V
GND  → GND
SDA  → SDA
SCL  → SCL
```

### Enable I2C

```bash
sudo raspi-config
# Navigate to: Interface Options → I2C → Enable

# Or use make command
make enable-i2c
```

### Verify Hardware

```bash
# Check I2C devices
make check-hardware

# Should show:
#   0x3C (OLED)
#   0x77 (BME680)
```

## 🔄 Systemd Service

Install as a system service for auto-start:

```bash
# Install service
make install-service

# Enable and start
sudo systemctl enable bme680-sensor
sudo systemctl start bme680-sensor

# Check status
sudo systemctl status bme680-sensor

# View logs
sudo journalctl -u bme680-sensor -f
```

## 🖥️ Interim OLED Dashboard (sensor replacement, BME680#16)

While the BME680 hardware is being replaced, the OLED runs `oled_dashboard.py`
(`src/bme680_monitor/dashboard.py`) as `oled-dashboard.service`. Four views rotate
every 8 s: weather + clock + location, 3-day forecast (Open-Meteo), Pi Zero stats
(`/proc`, `/sys`), and intrusion counters from `https://oajm.tech/api/security.json`
(SSH attempts, fail2ban bans, web visits). Last good data is kept if the network
drops; content shifts 1 px every 5 min and contrast drops 23:00–07:00 to avoid
OLED burn-in. Settings: `dashboard:` block in `config/config.yaml` (defaults built in).

The unit declares `Conflicts=bme680-sensor.service`, so only one owns the display.

```bash
# Switch to the dashboard (sensor broken)
sudo cp scripts/oled-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl disable --now bme680-sensor
sudo systemctl enable --now oled-dashboard

# Switch back once the new BME680 is installed
sudo systemctl disable --now oled-dashboard
sudo systemctl enable --now bme680-sensor
```

## 🧪 Calibration

For accurate air quality readings:

1. **Position** sensor in clean, outdoor air during calibration
2. **Wait** 5 minutes for burn-in
3. **Sample** baseline for 5 minutes
4. **Avoid** smoke, cooking, or chemical fumes

The baseline is automatically saved and reloaded on restart.

## 📈 Data Visualization

### On-Demand WhatsApp Telemetry Charts & MCP Server (`bme680-tools-mcp.py`)

`src/bme680_monitor/chart_generator.py` and `bme680-tools-mcp.py` allow querying historical sensor trends and dispatching high-resolution dark-theme PNG charts directly to WhatsApp via OpenClaw (`get_bme680_telemetry_chart`):

- **Timeframe & 7-Day Guardrail:**
  - Default window: `12` hours.
  - Hard maximum cap: `168` hours (**7 days**). Any request `> 168` hours is automatically clamped to `168` hours (`clamped: True`).
  - Semantic presets: `last_night` (yesterday `22:00` to today `08:00` local time), `today` (`00:00` to now), `last_24h` (`24h`), and `last_7d` (`168h`).
- **Server-Side SQLite Downsampling (`fetch_bme680_history`):**
  - Queries local `data/sensor_data.db` if present, or executes a single aggregated SQLite query over SSH on the Raspberry Pi Zero 2W (`oajm@10.0.0.219`) to protect its 512 MB RAM and return `<250` rows:
    - `<= 24h`: 5-minute buckets (`300` seconds)
    - `24h < hours <= 72h`: 15-minute buckets (`900` seconds)
    - `> 72h`: 60-minute buckets (`3600` seconds)
- **High-DPI Dark-Theme PNG Renderer (`generate_bme680_chart`):**
  - Uses Pillow (`PIL`) with `DejaVuSans` / `DejaVuSans-Bold` at 2x supersampling downscaled with `Image.Resampling.LANCZOS`.
  - Supports `metric` in `("all", "temperature", "humidity", "air_quality", "pressure")` with shaded `MIN`–`MAX` bands, comfort reference thresholds (`18–24°C`, `30–60%RH`, `50/100 kΩ`), and callout badges for `MIN`, `MAX`, and `LAST`.
- **MCP Throttling & Idempotency:**
  - Protected by `RateLimiter(min_interval_seconds=2.0)` and `IdempotencyGuard(ttl_seconds=120.0)` from `shared_services.mcp_throttle`.

### Offline / Notebook Analysis

Use the CSV output with:

- **Grafana** - Time-series dashboards
- **Jupyter** - Data analysis notebooks
- **Excel/LibreOffice** - Charts and graphs
- **Python/pandas** - Custom analysis

Example:

```python
import pandas as pd
df = pd.read_csv('measures.csv')
df['timestamp'] = pd.to_datetime(df['timestamp'])
df.set_index('timestamp').plot()
```

## 🤝 Contributing

Contributions welcome! Please:

1. Fork the repository
2. Create a feature branch
3. Write tests for new features
4. Ensure all tests pass: `make test`
5. Format code: `make format`
6. Submit a pull request

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- [Pimoroni BME680 Library](https://github.com/pimoroni/bme680-python)
- [Luma.OLED](https://github.com/rm-hull/luma.oled)
- BME680 community for calibration insights

## 📞 Support

- **Issues**: [GitHub Issues](https://github.com/yourusername/BME680/issues)
- **Documentation**: [docs/README.md](docs/README.md)
- **Hardware Issues**: Check `make check-hardware`

## 🗺️ Roadmap

- [ ] Web dashboard
- [ ] REST API
- [ ] InfluxDB integration
- [ ] Multi-sensor support
- [ ] Mobile app
- [ ] Email/SMS alerts

## 🔒 Homelab Integration & Invariants

- **Homelab Architecture:**
  - On `oajm-rbpiz2w`, `pi-backend/runner.py` reads `data/sensor_data.db` and pushes `bme680.json` to Hostinger every 60 seconds.
  - On `oajm-rbpi5`, `pi-backend/services/watchdog.py` monitors the Pi Zero node connectivity and data freshness.
- **Invariants & Commands:**
  - Do not alter gas baseline calibration formulas without a prior 20-minute burn-in validation.
  - Telegram/OpenClaw alerts route through `shared-services-lib`.
  - Run unit tests via `.venv/bin/pytest tests/` and syntax check via `python3 -m py_compile sensor.py`.

---

## Related Write-up

- [BME680 Air Quality Monitor on Raspberry Pi Zero 2W](https://oajm.tech/blog/bme680-air-quality.html) — full architecture write-up on [oajm.tech](https://oajm.tech/).

**Version**: 2.2.0 | **Python**: 3.7+ | **Platform**: Linux (Raspberry Pi)
