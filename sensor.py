#!/usr/bin/env python
"""
BME680 Environmental Sensor Monitor

Professional air quality monitoring system with:
- Automatic calibration and baseline management
- OLED display support
- SQLite data logging
- Telegram notifications
- Configurable settings via YAML

Author: BME680 Monitor Project
Version: 2.2.0
"""

import time
import logging
import sys
import os
from pathlib import Path
from typing import Optional

# ===== CONFIGURATION CONSTANTS =====
# Adjust these values to customize logging behavior
LOG_INTERVAL_MINUTES = 15  # Write to sensor.log every N minutes
# ==================================

# Add src directory to path for imports
sys.path.insert(0, str(Path(__file__).parent / "src"))

from bme680_monitor import (
    Config,
    SensorManager,
    AirQualityCalculator,
    OLEDDisplay,
    DataLogger,
    DatabaseManager,
    TelegramNotifier,
    AlertType,
    ComfortIndexCalculator,
    WeatherService
)


from shared_services.logging_setup import setup_logging as _shared_setup_logging
from shared_services.openclaw import SendResult


def setup_logging(config: Config) -> None:
    """Setup logging configuration using shared_services with daily 15-day rotation."""
    log_file = Path(config.log_filename) if config.log_file_enabled else None
    file_level = getattr(logging, config.log_level, logging.INFO)
    _shared_setup_logging(
        log_file=log_file,
        file_level=file_level,
        backup_count=14,  # 14 rotated days + 1 active = 15 days total
        capture_warnings=True,
    )
    # Filter known third-party deprecation until upstream luma.oled adopts get_flattened_data
    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning, message=r".*getdata is deprecated.*")


def print_calibration_tips(config: Config) -> None:
    """Print calibration tips for the user."""
    logger = logging.getLogger(__name__)

    logger.info("=" * 60)
    logger.info("CALIBRATION TIPS FOR BEST RESULTS:")
    logger.info("=" * 60)
    logger.info("• Position sensor in CLEAN AIR environment during burn-in")
    logger.info("• Open windows or place sensor outdoors for baseline")
    logger.info("• Avoid smoke, cooking fumes, or chemicals nearby")
    logger.info(f"• Clean air baseline: {config.clean_air_min/1000:.0f}kΩ - {config.clean_air_max/1000:.0f}kΩ is typical")
    logger.info("=" * 60)


def check_alerts(
    config: Config,
    telegram: TelegramNotifier,
    temperature: float,
    humidity: float,
    air_quality_label: str,
    gas_resistance: Optional[float],
    weather: Optional[WeatherService] = None
) -> None:
    """
    Check conditions and send alerts only on state transitions.

    Uses transition-based alerting: alerts are sent only when conditions
    change from good to bad (or vice versa), not repeatedly while in
    the same state.

    Args:
        config: Configuration object
        telegram: Telegram notifier instance
        temperature: Current temperature
        humidity: Current humidity
        air_quality_label: Current air quality label
        gas_resistance: Current gas resistance
        weather: Optional weather service for outdoor comparison data
    """
    if not telegram.is_enabled():
        return

    # Get outdoor weather data for comparison (uses cache to avoid API spam)
    weather_data = weather.get_current_conditions() if weather and weather.is_enabled() else None

    # Air quality alert (transition-based)
    if config.telegram_alert_air_quality_poor:
        telegram.check_air_quality_transition(
            quality_label=air_quality_label,
            gas_resistance=gas_resistance or 0,
            temperature=temperature,
            humidity=humidity,
            weather_data=weather_data
        )

    # Temperature alerts (transition-based)
    telegram.check_temperature_transition(
        temperature=temperature,
        high_threshold=config.telegram_alert_temperature_high,
        low_threshold=config.telegram_alert_temperature_low,
        weather_data=weather_data,
        hysteresis=config.telegram_alert_temperature_hysteresis,
    )

    # Humidity alerts (transition-based)
    telegram.check_humidity_transition(
        humidity=humidity,
        high_threshold=config.telegram_alert_humidity_high,
        low_threshold=config.telegram_alert_humidity_low,
        weather_data=weather_data,
        hysteresis=config.telegram_alert_humidity_hysteresis,
    )


def main():
    """Main execution function."""
    # Load configuration from config directory
    config_path = Path(__file__).parent / "config" / "config.yaml"

    try:
        config = Config(str(config_path))
    except FileNotFoundError as e:
        print(f"Error: {e}")
        print(f"\nPlease create a config.yaml file at: {config_path}")
        sys.exit(1)

    # Setup logging
    setup_logging(config)
    logger = logging.getLogger(__name__)

    logger.info("=" * 60)
    logger.info("BME680 Environmental Sensor Monitor v2.2.0")
    logger.info("=" * 60)
    logger.info(f"Storage mode: {config.storage_mode}")
    logger.info(f"Log interval: Every {LOG_INTERVAL_MINUTES} minutes")

    # Initialize Telegram notifier
    telegram = TelegramNotifier(
        bot_token=config.telegram_bot_token,
        chat_id=config.telegram_chat_id,
        thread_id=config.telegram_message_thread_id,
        use_openclaw=config.telegram_use_openclaw,
        openclaw_account=config.telegram_openclaw_account,
        enabled=config.telegram_enabled,
        rate_limit_seconds=config.telegram_rate_limit,
        quiet_hours_start=config.telegram_quiet_hours_start,
        quiet_hours_end=config.telegram_quiet_hours_end,
        confirmation_readings=config.telegram_confirmation_readings,
        debounce_seconds=config.telegram_debounce_seconds,
        state_file="data/.alert_state.json",
    )

    if telegram.is_enabled():
        logger.info("Telegram notifications: Enabled")
    else:
        logger.info("Telegram notifications: Disabled")

    # Initialize sensor (allow deferred init so transient I2C disconnects do not
    # trigger a systemd crash-restart loop and repeated Telegram shutdown alerts)
    sensor_manager = SensorManager(
        i2c_address=config.sensor_i2c_address,
        gas_heater_temperature=config.gas_heater_temperature,
        gas_heater_duration=config.gas_heater_duration,
        allow_deferred_init=True,
    )

    # Initialize air quality calculator
    air_quality = AirQualityCalculator(
        baseline_file=config.baseline_file,
        burn_in_duration=config.burn_in_duration,
        baseline_sampling_duration=config.baseline_sampling_duration,
        recalibration_interval=config.recalibration_interval,
        good_threshold=config.good_air_threshold,
        poor_threshold=config.poor_air_threshold,
        clean_air_min=config.clean_air_min,
        clean_air_max=config.clean_air_max,
        baseline_max_age_hours=config.baseline_max_age,
        excellent_threshold_abs=config.excellent_threshold_abs,
        good_threshold_abs=config.good_threshold_abs,
        moderate_threshold_abs=config.moderate_threshold_abs,
        hysteresis_margin=config.air_quality_hysteresis,
    )

    # Initialize OLED display
    display = OLEDDisplay(
        enabled=config.oled_enabled,
        i2c_address=config.oled_i2c_address,
        width=config.oled_width,
        height=config.oled_height,
        yellow_section_height=config.oled_yellow_section_height,
        font_name=config.oled_font_name,
        font_size=config.oled_font_size,
        line_height=config.oled_line_height,
        title=config.oled_title
    )

    # Initialize data storage based on config
    db_manager = None
    data_logger = None

    if config.storage_mode == "sqlite":
        db_manager = DatabaseManager(
            db_path=config.database_path,
            table_name=config.database_table
        )
        logger.info(f"SQLite database: {config.database_path}")
    else:
        data_logger = DataLogger(
            filename=config.csv_filename,
            flush_immediately=config.flush_immediately
        )
        logger.info(f"CSV logging: {config.csv_filename}")

    # Initialize comfort index calculator
    comfort_calc = ComfortIndexCalculator()

    # Initialize weather service for outdoor comparison
    weather = WeatherService(
        latitude=config.location_latitude,
        longitude=config.location_longitude,
        location_name=config.location_name,
        enabled=config.location_enabled
    )

    if weather.is_enabled():
        logger.info(f"Weather service: Enabled ({config.location_name})")
    else:
        logger.info("Weather service: Disabled")

    # Print calibration tips
    print_calibration_tips(config)

    logger.info(f"Reading data every {config.sampling_interval} second(s). Press Ctrl+C to exit.")

    # Send startup notification only when sensor hardware is currently reachable
    if telegram.is_enabled() and config.telegram_system_notifications and sensor_manager.is_available():
        telegram.send_startup_message("2.2.0")

    # Track time for logging intervals and daily summary
    last_log_time = time.time()
    log_interval_seconds = LOG_INTERVAL_MINUTES * 60
    last_daily_summary_day = -1
    daily_summary_attempts = 0
    daily_summary_attempt_day = -1
    daily_summary_next_retry = 0.0
    last_cleanup_day = -1
    sensor_failure_count = 0
    sensor_failure_alert_sent = False
    sensor_alert_failed_attempts = 0
    sensor_alert_next_retry = 0.0
    SENSOR_FAILURE_ALERT_MINUTES = 5

    db_failure_count = 0
    db_failure_alert_sent = False
    db_alert_failed_attempts = 0
    db_alert_next_retry = 0.0
    DB_FAILURE_ALERT_THRESHOLD = 5
    ALERT_MAX_FAILED_ATTEMPTS = 3
    ALERT_RETRY_BACKOFF_S = 300.0

    # Main monitoring loop
    try:
        while True:
            # Read sensor data
            sensor_data = sensor_manager.read()

            if sensor_data is None:
                sensor_failure_count += 1
                if sensor_failure_count == 1 or sensor_failure_count % 300 == 0:
                    logger.warning(f"Failed to read sensor data (consecutive={sensor_failure_count})")
                failure_minutes = (sensor_failure_count * config.sampling_interval) / 60
                if (telegram.is_enabled() and
                        not sensor_failure_alert_sent and
                        failure_minutes >= SENSOR_FAILURE_ALERT_MINUTES and
                        sensor_alert_failed_attempts < ALERT_MAX_FAILED_ATTEMPTS and
                        time.monotonic() >= sensor_alert_next_retry):
                    sent = telegram.send_message(
                        f"⚠️ BME680 Sensor Error\n"
                        f"Sensor unresponsive for {failure_minutes:.0f} minutes.\n"
                        f"Error: Remote I/O (I2C not responding)"
                    )
                    if sent or getattr(telegram, "last_send_result", None) == SendResult.TIMEOUT:
                        sensor_failure_alert_sent = True
                        sensor_alert_failed_attempts = 0
                        sensor_alert_next_retry = 0.0
                    else:
                        sensor_alert_failed_attempts += 1
                        sensor_alert_next_retry = time.monotonic() + ALERT_RETRY_BACKOFF_S
                        if sensor_alert_failed_attempts >= ALERT_MAX_FAILED_ATTEMPTS:
                            logger.warning(
                                "Suppressing BME680 sensor failure alerts after %d failed attempts until recovery",
                                sensor_alert_failed_attempts,
                            )
                time.sleep(config.sampling_interval)
                continue

            # Reset sensor failure tracking on successful read
            if sensor_failure_alert_sent:
                telegram.send_message("✅ BME680 Sensor recovered — reading data normally")
                sensor_failure_alert_sent = False
            sensor_failure_count = 0
            sensor_alert_failed_attempts = 0
            sensor_alert_next_retry = 0.0

            # Get comfort interpretations
            comfort_report = comfort_calc.get_comprehensive_report(
                temperature=sensor_data.temperature,
                humidity=sensor_data.humidity,
                pressure=sensor_data.pressure
            )

            # Format output with interpretations (clear and concise)
            output = (
                f"{comfort_report['temperature']['label']} | "
                f"💧 {comfort_report['humidity']['label']} | "
                f"{comfort_report['pressure']['label']}"
            )

            # Initialize air quality variables
            gas_resistance_val = None
            air_quality_index = None
            air_quality_label = "Calibrating..."

            # Process gas resistance if available
            if sensor_data.heat_stable and sensor_data.gas_resistance is not None:
                gas_resistance_val = sensor_data.gas_resistance

                # Update air quality calculation
                air_quality_index, air_quality_label = air_quality.update(
                    gas_resistance=gas_resistance_val,
                    heat_stable=sensor_data.heat_stable
                )
            else:
                # Gas sensor not stable yet
                air_quality_index, air_quality_label = air_quality.update(
                    gas_resistance=0,
                    heat_stable=False
                )

            # Check for alerts
            check_alerts(
                config=config,
                telegram=telegram,
                temperature=sensor_data.temperature,
                humidity=sensor_data.humidity,
                air_quality_label=air_quality_label,
                gas_resistance=gas_resistance_val,
                weather=weather
            )

            # Log to console only every LOG_INTERVAL_MINUTES
            current_time = time.time()
            time_since_last_log = current_time - last_log_time

            if time_since_last_log >= log_interval_seconds:
                output += f" | 🫁 Air: {air_quality_label}"
                logger.info("")
                logger.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
                logger.info(f"📊 SENSOR READING ({LOG_INTERVAL_MINUTES} min interval)")
                logger.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
                logger.info(output)
                logger.info("")
                logger.info("Detailed conditions:")
                logger.info(f"   Temperature: {comfort_report['temperature']['recommendation']}")
                logger.info(f"   Humidity:    {comfort_report['humidity']['recommendation']}")
                logger.info(f"   Forecast:    {comfort_report['pressure']['forecast']}")
                logger.info(f"   💼 Comfort:  {comfort_report['overall_comfort']['summary']} - {comfort_report['overall_comfort']['recommendation']}")
                logger.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
                logger.info("")
                last_log_time = current_time

            # Log to database or CSV
            if db_manager:
                row_id = db_manager.log_reading(
                    temperature=sensor_data.temperature,
                    humidity=sensor_data.humidity,
                    pressure=sensor_data.pressure,
                    gas_resistance=gas_resistance_val,
                    air_quality_index=air_quality_index,
                    air_quality_label=air_quality_label,
                    comfort_level=int(comfort_report['overall_comfort']['level']),
                    comfort_label=comfort_report['overall_comfort']['summary']
                )
                if row_id == -1:
                    db_failure_count += 1
                    logger.error(f"Database write failure ({db_failure_count} consecutive)")
                    if (telegram.is_enabled() and
                            not db_failure_alert_sent and
                            db_failure_count >= DB_FAILURE_ALERT_THRESHOLD and
                            db_alert_failed_attempts < ALERT_MAX_FAILED_ATTEMPTS and
                            time.monotonic() >= db_alert_next_retry):
                        sent = telegram.send_message(
                            f"🚨 BME680 Database Error\n"
                            f"SQLite write failure ({db_failure_count} consecutive failures).\n"
                            f"Possible full SD card, locked database, or bad permissions."
                        )
                        if sent or getattr(telegram, "last_send_result", None) == SendResult.TIMEOUT:
                            db_failure_alert_sent = True
                            db_alert_failed_attempts = 0
                            db_alert_next_retry = 0.0
                        else:
                            db_alert_failed_attempts += 1
                            db_alert_next_retry = time.monotonic() + ALERT_RETRY_BACKOFF_S
                            if db_alert_failed_attempts >= ALERT_MAX_FAILED_ATTEMPTS:
                                logger.warning(
                                    "Suppressing BME680 database failure alerts after %d failed attempts until recovery",
                                    db_alert_failed_attempts,
                                )
                else:
                    if db_failure_alert_sent:
                        telegram.send_message("✅ BME680 Database recovered — writes resumed normally")
                        db_failure_alert_sent = False
                    db_failure_count = 0
                    db_alert_failed_attempts = 0
                    db_alert_next_retry = 0.0
            elif data_logger:
                data_logger.log_reading(
                    temperature=sensor_data.temperature,
                    humidity=sensor_data.humidity,
                    pressure=sensor_data.pressure,
                    gas_resistance=gas_resistance_val,
                    air_quality_index=air_quality_index,
                    air_quality_label=air_quality_label
                )

            # Update OLED display
            if display.is_available():
                display.update(
                    temperature=sensor_data.temperature,
                    humidity=sensor_data.humidity,
                    pressure=sensor_data.pressure,
                    air_quality_label=air_quality_label,
                    gas_resistance=gas_resistance_val,
                    air_quality_index=air_quality_index,
                    comfort_report=comfort_report
                )

            # Check for daily tasks
            current_hour = time.localtime().tm_hour
            current_day = time.localtime().tm_yday

            # Daily summary via Telegram
            if (telegram.is_enabled() and
                config.telegram_daily_summary and
                current_hour == config.telegram_daily_summary_hour and
                current_day != last_daily_summary_day and
                db_manager):

                if daily_summary_attempt_day != current_day:
                    daily_summary_attempt_day = current_day
                    daily_summary_attempts = 0
                    daily_summary_next_retry = 0.0

                stats = db_manager.get_statistics(hours=24)
                if (
                    stats
                    and (stats.get("reading_count") or 0) > 0
                    and daily_summary_attempts < 3
                    and time.monotonic() >= daily_summary_next_retry
                ):
                    daily_summary_attempts += 1
                    weather_data = weather.get_current_conditions() if weather.is_enabled() else None
                    sent = telegram.send_daily_summary(
                        stats=stats,
                        current_conditions={
                            'temperature': sensor_data.temperature,
                            'humidity': sensor_data.humidity,
                            'pressure': sensor_data.pressure
                        },
                        weather_data=weather_data
                    )
                    if sent or getattr(telegram, "last_send_result", None) == SendResult.TIMEOUT:
                        last_daily_summary_day = current_day
                    elif daily_summary_attempts >= 3:
                        logger.error("Daily summary failed 3 times today; suppressing further retries until tomorrow.")
                        last_daily_summary_day = current_day
                    else:
                        daily_summary_next_retry = time.monotonic() + 300.0

            # Database cleanup (once per day)
            if (db_manager and
                config.database_cleanup_days > 0 and
                current_day != last_cleanup_day):

                db_manager.cleanup_old_data(days=config.database_cleanup_days)
                last_cleanup_day = current_day

            # Legacy CSV rotation
            if data_logger:
                data_logger.rotate_if_needed(max_size_mb=100)

            # Wait before next reading
            time.sleep(config.sampling_interval)

    except KeyboardInterrupt:
        logger.info("\nSensor reading stopped by user.")
        if telegram.is_enabled() and config.telegram_system_notifications:
            telegram.send_shutdown_message("User requested")

    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        if telegram.is_enabled() and config.telegram_system_notifications:
            telegram.send_shutdown_message(f"Error: {str(e)[:50]}")
        sys.exit(1)

    finally:
        # Cleanup
        if display.is_available():
            display.clear()
        if db_manager:
            db_manager.close()
        logger.info("Shutdown complete.")


if __name__ == "__main__":
    main()
