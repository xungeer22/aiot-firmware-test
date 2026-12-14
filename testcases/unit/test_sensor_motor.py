import time

import pytest

from functional.motor_test import MotorTester
from functional.sensor_test import SensorTester
from hw_serial.command_sender import CommandSender


def _profile_section(test_config, name: str):
    profile = test_config.get('device_profile', {})
    section = profile.get(name, {})
    return section if isinstance(section, dict) else {}


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class TestSensors:
    """传感器测试"""

    @pytest.fixture(autouse=True)
    def setup(self, serial_driver, test_config):
        cmd_sender = CommandSender(serial_driver)
        self.tester = SensorTester(cmd_sender)
        self.sensor_cfg = _profile_section(test_config, 'sensor')

    def test_temperature_sensor_range(self):
        result = self.tester.test_sensor_range(
            sensor_id=_as_int(self.sensor_cfg.get('temperature_sensor_id'), 1),
            expected_min=_as_float(self.sensor_cfg.get('temperature_min'), -10.0),
            expected_max=_as_float(self.sensor_cfg.get('temperature_max'), 50.0),
            samples=_as_int(self.sensor_cfg.get('temperature_samples'), 50),
        )
        assert result['success'], f"温度超出范围: {result}"
        assert result['pass_rate'] >= 95.0

    def test_weight_sensor_accuracy(self):
        result = self.tester.test_sensor_accuracy(
            sensor_id=_as_int(self.sensor_cfg.get('weight_sensor_id'), 2),
            reference_value=_as_float(self.sensor_cfg.get('weight_reference'), 100.0),
            tolerance=_as_float(self.sensor_cfg.get('weight_tolerance'), 0.02),
        )
        assert result['success'], f"重量误差过大: {result['error_percent']}%"

    def test_sensor_response_time(self):
        result = self.tester.test_sensor_response_time(
            sensor_id=_as_int(self.sensor_cfg.get('response_sensor_id'), 1),
            expected_max_ms=_as_float(self.sensor_cfg.get('response_max_ms'), 100),
            samples=_as_int(self.sensor_cfg.get('response_samples'), 20),
        )
        assert result['success'], f"响应时间过长: {result['avg_response_ms']}ms"

    @pytest.mark.slow
    def test_sensor_stability_short(self):
        result = self.tester.test_sensor_stability(
            sensor_id=_as_int(self.sensor_cfg.get('stability_sensor_id'), 1),
            duration_seconds=_as_int(self.sensor_cfg.get('stability_duration_seconds'), 10),
            max_fluctuation=_as_float(self.sensor_cfg.get('stability_max_fluctuation'), 5.0),
        )
        assert result['success'], f"传感器数据抖动过大: {result['avg_fluctuation']}"


class TestMotors:
    """电机测试"""

    @pytest.fixture(autouse=True)
    def setup(self, serial_driver, test_config):
        cmd_sender = CommandSender(serial_driver)
        self.tester = MotorTester(cmd_sender)
        self.motor_cfg = _profile_section(test_config, 'motor')

    def test_speed_control_accuracy(self):
        motor_id = _as_int(self.motor_cfg.get('primary_motor_id'), 1)
        result = self.tester.test_speed_control(
            motor_id=motor_id,
            target_speed=_as_int(self.motor_cfg.get('speed_control_target'), 1000),
            tolerance=_as_int(self.motor_cfg.get('speed_control_tolerance'), 5),
        )
        assert result['success'], f"速度误差: {result['error']}"

    def test_speed_range(self):
        motor_id = _as_int(self.motor_cfg.get('primary_motor_id'), 1)
        raw_speeds = self.motor_cfg.get('speed_range_values', [0, 500, 1000, 2000, 3000])
        speeds = list(raw_speeds) if isinstance(raw_speeds, (list, tuple)) else [0, 500, 1000, 2000, 3000]
        result = self.tester.test_speed_range(
            motor_id=motor_id,
            speeds=speeds,
            tolerance=_as_int(self.motor_cfg.get('speed_range_tolerance'), 10),
        )
        assert result['success_rate'] >= 80, f"成功率: {result['success_rate']}%"

    def test_motor_stop(self):
        motor_id = _as_int(self.motor_cfg.get('primary_motor_id'), 1)
        self.tester.set_speed(
            motor_id=motor_id,
            speed=_as_int(self.motor_cfg.get('stop_test_speed'), 1000),
        )
        time.sleep(0.5)

        result = self.tester.stop(motor_id=motor_id)
        assert result['success']

        time.sleep(0.5)
        state = self.tester.get_speed(motor_id=motor_id)
        if state['success']:
            assert state['speed'] == 0 or state['speed'] < 100

    @pytest.mark.hardware
    def test_running_duration(self):
        motor_id = _as_int(self.motor_cfg.get('primary_motor_id'), 1)
        result = self.tester.test_running_duration(
            motor_id=motor_id,
            speed=_as_int(self.motor_cfg.get('run_duration_speed'), 1000),
            duration_seconds=_as_int(self.motor_cfg.get('run_duration_seconds'), 30),
        )
        assert result['success'], f"可靠性: {result['reliability']}%"
