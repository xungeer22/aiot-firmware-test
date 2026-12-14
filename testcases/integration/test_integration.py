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


class TestIntegration:
    """集成测试（与 Jenkins Integration 阶段对应）"""

    @pytest.fixture(autouse=True)
    def setup(self, serial_driver, test_config):
        self.cmd_sender = CommandSender(serial_driver)
        self.sensor_tester = SensorTester(self.cmd_sender)
        self.motor_tester = MotorTester(self.cmd_sender)
        self.int_cfg = _profile_section(test_config, 'integration')
        self.motor_cfg = _profile_section(test_config, 'motor')

    @pytest.mark.integration
    def test_feeding_cycle(self):
        """喂食周期测试"""
        feeding_sensor_id = _as_int(self.int_cfg.get('feeding_sensor_id'), 2)
        feeding_motor_id = _as_int(self.int_cfg.get('feeding_motor_id'), 1)
        feeding_motor_speed = _as_int(self.int_cfg.get('feeding_motor_speed'), 1000)
        feeding_run_seconds = _as_float(self.int_cfg.get('feeding_run_seconds'), 5)
        dispense_min = _as_float(self.int_cfg.get('feeding_dispense_min_g'), 5.0)
        dispense_max = _as_float(self.int_cfg.get('feeding_dispense_max_g'), 10.0)

        result = self.sensor_tester.read_sensor(sensor_id=feeding_sensor_id)
        assert result['success'], "无法读取食物余量"
        initial_weight = result['value']
        assert initial_weight > 50, "食物余量不足"

        motor_result = self.motor_tester.set_speed(
            motor_id=feeding_motor_id,
            speed=feeding_motor_speed,
        )
        assert motor_result['success'], "无法启动电机"

        time.sleep(feeding_run_seconds)

        result_after = self.sensor_tester.read_sensor(sensor_id=feeding_sensor_id)
        assert result_after['success'], "无法读取投放后余量"

        final_weight = result_after['value']
        dispensed = initial_weight - final_weight
        assert dispense_min <= dispensed <= dispense_max, f"投放量异常: {dispensed}g"

        self.motor_tester.stop(motor_id=feeding_motor_id)

    @pytest.mark.integration
    def test_water_level_monitoring(self):
        """水位监控测试"""
        sensor_id = _as_int(self.int_cfg.get('water_level_sensor_id'), 3)
        result = self.sensor_tester.read_sensor(sensor_id=sensor_id)

        if result['success']:
            assert 10 <= result['value'] <= 200, f"水位异常: {result['value']}mm"

    @pytest.mark.hardware
    def test_full_dispensing_cycle(self):
        """完整出粮周期测试"""
        feeding_sensor_id = _as_int(self.int_cfg.get('feeding_sensor_id'), 2)
        feeding_motor_id = _as_int(self.int_cfg.get('feeding_motor_id'), 1)
        full_cycle_speed = _as_int(self.motor_cfg.get('full_cycle_speed'), 1500)
        full_cycle_duration = _as_float(self.motor_cfg.get('full_cycle_duration_seconds'), 3)

        initial = self.sensor_tester.read_sensor(sensor_id=feeding_sensor_id)
        assert initial['success']

        self.motor_tester.set_speed(motor_id=feeding_motor_id, speed=full_cycle_speed)
        time.sleep(full_cycle_duration)

        self.motor_tester.stop(motor_id=feeding_motor_id)
        time.sleep(1)

        final = self.sensor_tester.read_sensor(sensor_id=feeding_sensor_id)
        assert final['success']

        dispensed = initial['value'] - final['value']
        assert dispensed > 0, "未检测到出粮"
