"""Regression tests for 2026-12-28 BME680 security & reliability audit fixes (#19)."""

import importlib.util
import io
import json
import math
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from shared_services.openclaw import SendResult
from bme680_monitor.air_quality import AirQualityCalculator
from bme680_monitor.comfort_index import ComfortIndexCalculator
from bme680_monitor.database import DatabaseManager
from bme680_monitor.sensor_manager import SensorManager
from bme680_monitor.telegram_notifier import TelegramNotifier
from bme680_monitor.weather_service import WeatherService


def _load_mcp_module():
    mcp_path = Path(__file__).resolve().parent.parent / "bme680-tools-mcp.py"
    spec = importlib.util.spec_from_file_location("bme680_tools_mcp", mcp_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rothfusz_heat_index_formula_fixed():
    calc = ComfortIndexCalculator()
    hi, label = calc.calculate_heat_index(30.0, 70.0)
    assert math.isclose(hi, 35.04, abs_tol=0.15)
    assert "Feels like:" in label


def test_openclaw_timeout_skips_direct_telegram_fallback(tmp_path):
    notifier = TelegramNotifier(
        bot_token="fake",
        chat_id="123",
        use_openclaw=True,
        enabled=True,
        state_file=str(tmp_path / "alert_state.json"),
    )
    mock_oc = MagicMock()
    mock_oc.send_message_result.return_value = SendResult.TIMEOUT
    mock_oc.last_send_timed_out = True
    notifier._openclaw = mock_oc

    with patch("bme680_monitor.telegram_notifier._BaseTelegramNotifier.send_message") as mock_http:
        ok = notifier.send_message("Alert <test>", force=True)
    assert ok is False
    assert notifier.last_send_result == SendResult.TIMEOUT
    mock_http.assert_not_called()


def test_daily_summary_handles_none_values(tmp_path):
    notifier = TelegramNotifier(
        bot_token="fake",
        chat_id="123",
        use_openclaw=False,
        enabled=True,
        state_file=str(tmp_path / "alert_state.json"),
    )
    stats = {
        "temp_min": None, "temp_max": None, "temp_avg": None,
        "humidity_min": None, "humidity_max": None, "humidity_avg": None,
        "pressure_min": None, "pressure_max": None, "pressure_avg": None,
        "reading_count": 0,
    }
    with patch.object(notifier, "send_message", return_value=True) as mock_send:
        assert notifier.send_daily_summary(stats, {}) is True
        mock_send.assert_called_once()


def test_database_rejects_invalid_table_name(tmp_path):
    with pytest.raises(ValueError):
        DatabaseManager(db_path=tmp_path / "t.db", table_name="bad; DROP TABLE x")


def test_air_quality_rejects_corrupt_and_zero_baseline(tmp_path):
    bf = tmp_path / "gas_baseline.json"
    bf.write_text(json.dumps({"baseline": "bad", "timestamp": "nope"}))
    aq = AirQualityCalculator(
        baseline_file=str(bf),
        burn_in_duration=10,
        baseline_sampling_duration=10,
        recalibration_interval=3600,
        good_threshold=0.95,
        poor_threshold=0.80,
        clean_air_min=10000,
        clean_air_max=500000,
    )
    assert aq.gas_baseline is None

    bf.write_text(json.dumps({"baseline": 0, "timestamp": 1e10}))
    assert aq.load_baseline() is False


def test_sensor_manager_partial_init_leaves_sensor_none():
    fake_sensor = MagicMock()
    fake_sensor.set_gas_heater_temperature.side_effect = OSError("I2C error")
    with patch("bme680_monitor.sensor_manager.bme680.BME680", return_value=fake_sensor):
        mgr = SensorManager(allow_deferred_init=True)
    assert mgr.sensor is None
    assert mgr.is_available() is False


def test_sensor_manager_discards_nan_and_counts_false_reads():
    fake_sensor = MagicMock()
    fake_sensor.get_sensor_data.return_value = True
    fake_sensor.data.temperature = float("nan")
    fake_sensor.data.humidity = 50.0
    fake_sensor.data.pressure = 1013.0
    fake_sensor.data.heat_stable = True
    fake_sensor.data.gas_resistance = 100000.0
    with patch("bme680_monitor.sensor_manager.bme680.BME680", return_value=fake_sensor):
        mgr = SensorManager(allow_deferred_init=True)
        assert mgr.read() is None
        fake_sensor.get_sensor_data.return_value = False
        before = mgr._consecutive_read_errors
        assert mgr.read() is None
        assert mgr._consecutive_read_errors == before + 1


def test_sensor_manager_reinitializes_on_repeated_discarded_samples():
    fake_sensor = MagicMock()
    fake_sensor.get_sensor_data.return_value = True
    fake_sensor.data.temperature = float("nan")
    fake_sensor.data.humidity = 50.0
    fake_sensor.data.pressure = 1013.0
    fake_sensor.data.heat_stable = True
    fake_sensor.data.gas_resistance = 100000.0
    with patch("bme680_monitor.sensor_manager.bme680.BME680", return_value=fake_sensor):
        mgr = SensorManager(allow_deferred_init=True)
        mgr._reinit_interval = 3
        with patch.object(mgr, "_initialize_sensor") as mock_reinit:
            assert mgr.read() is None
            assert mgr.read() is None
            mock_reinit.assert_not_called()
            assert mgr.read() is None
            mock_reinit.assert_called_once_with(quiet=True)


def test_weather_service_handles_null_current():
    ws = WeatherService(latitude=0, longitude=0, enabled=True)
    with patch.object(ws, "_fetch_weather", return_value={"current": None}), patch.object(
        ws, "_fetch_air_quality", return_value={"current": None}
    ):
        res = ws.get_current_conditions()
    assert res["temperature"] is None
    assert res["aqi"] is None


def test_mcp_handles_malformed_jsonrpc_without_crashing(capsys):
    mod = _load_mcp_module()
    fake_stdin = io.StringIO('[1]\nnot json\n{"jsonrpc":"2.0","id":2,"method":"ping","params":null}\n')
    with patch("sys.stdin", fake_stdin), patch.object(mod, "_configure_logging"):
        mod.main()
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert lines[0]["error"]["code"] == -32600
    assert lines[1]["error"]["code"] == -32700
    assert lines[2]["id"] == 2
    assert lines[2]["result"] == {}
