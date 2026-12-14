import pytest
import asyncio
import time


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


def _as_str(value, default: str) -> str:
    text = str(value or '').strip()
    return text if text else default


def _wifi_cfg(test_config):
    return test_config.get('protocols', {}).get('wifi', {})


def _ble_cfg(test_config):
    return test_config.get('protocols', {}).get('ble', {})


@pytest.mark.mqtt
class TestMQTTMessaging:
    """MQTT 消息测试"""

    @pytest.mark.asyncio
    async def test_mqtt_pub_sub(self, mqtt_tester, test_config):
        mqtt_profile = _profile_section(test_config, 'mqtt')
        result = await mqtt_tester.test_pub_sub(
            topic=_as_str(mqtt_profile.get('pub_sub_topic'), 'device/test/status'),
            payload=_as_str(mqtt_profile.get('pub_sub_payload'), '{"status":"online"}'),
            timeout=5.0,
        )
        assert result['success'], "MQTT 消息收发失败"

    @pytest.mark.asyncio
    async def test_mqtt_stress(self, mqtt_tester, test_config):
        mqtt_profile = _profile_section(test_config, 'mqtt')
        result = await mqtt_tester.stress_test(
            topic=_as_str(mqtt_profile.get('stress_topic'), 'device/test/telemetry'),
            count=_as_int(mqtt_profile.get('stress_count'), 100),
            interval=_as_float(mqtt_profile.get('stress_interval_sec'), 0.01),
        )
        assert result['success_rate'] >= 95, f"成功率过低: {result['success_rate']}%"
        assert result['throughput_msg_per_sec'] >= 50


class TestBLECommunication:
    """蓝牙通信测试"""

    @pytest.mark.asyncio
    @pytest.mark.ble
    async def test_ble_connect(self, ble_tester, test_config):
        address = test_config['test_device']['ble_address']
        if not address:
            pytest.skip("未配置 BLE 地址（test_device.ble_address）")

        cfg = _ble_cfg(test_config)
        timeout = float(cfg.get('connect_timeout_sec', 10.0))
        retries = max(1, int(cfg.get('connect_retries', 2)))
        retry_interval = float(cfg.get('connect_retry_interval_sec', 1.0))

        result = {'success': False, 'error': 'NOT_ATTEMPTED'}
        for attempt in range(retries):
            result = await ble_tester.connect(address, timeout=timeout)
            if result.get('success'):
                break
            if attempt < retries - 1:
                await ble_tester.disconnect()
                await asyncio.sleep(retry_interval)

        assert result['success'], f"BLE 连接失败: {result.get('error')}"
        await ble_tester.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.ble
    async def test_ble_throughput(self, ble_tester, test_config):
        address = test_config['test_device']['ble_address']
        if not address:
            pytest.skip("未配置 BLE 地址（test_device.ble_address）")

        cfg = _ble_cfg(test_config)
        ble_profile = _profile_section(test_config, 'ble')
        timeout = float(cfg.get('connect_timeout_sec', 10.0))
        retries = max(1, int(cfg.get('connect_retries', 2)))
        retry_interval = float(cfg.get('connect_retry_interval_sec', 1.0))
        data_size = int(cfg.get('throughput_data_size', 100))
        count = int(cfg.get('throughput_count', 50))
        min_success_rate = float(cfg.get('min_throughput_success_rate', 95))
        throughput_uuid = _as_str(
            ble_profile.get('throughput_uuid'),
            '00002a00-0000-1000-8000-00805f9b34fb',
        )
        if not throughput_uuid:
            pytest.skip('未配置 BLE 吞吐特征 UUID（device_profile.ble.throughput_uuid）')

        connect_result = {'success': False, 'error': 'NOT_ATTEMPTED'}
        for attempt in range(retries):
            connect_result = await ble_tester.connect(address, timeout=timeout)
            if connect_result.get('success'):
                break
            if attempt < retries - 1:
                await ble_tester.disconnect()
                await asyncio.sleep(retry_interval)
        assert connect_result['success'], f"BLE 连接失败: {connect_result.get('error')}"

        try:
            result = await ble_tester.test_throughput(
                uuid=throughput_uuid,
                data_size=data_size,
                count=count,
            )

            assert result['success_rate'] >= min_success_rate, f"成功率过低: {result['success_rate']}%"
        finally:
            await ble_tester.disconnect()


class TestWiFiConnectivity:
    """WiFi 连接测试"""

    @pytest.mark.wifi
    def test_wifi_connect(self, test_config):
        from protocols.wifi_tester import WiFiTester

        ssid = test_config['test_device']['wifi_ssid']
        password = test_config['test_device']['wifi_password']
        if not ssid or not password:
            pytest.skip("未配置 WiFi 凭据（test_device.wifi_ssid / wifi_password）")

        cfg = _wifi_cfg(test_config)
        tester = WiFiTester(interface=_as_str(cfg.get('interface'), 'wlan0'))
        timeout = int(cfg.get('connect_timeout', 30))
        retries = max(1, int(cfg.get('connect_retries', 2)))
        retry_interval = float(cfg.get('connect_retry_interval_sec', 2.0))
        max_elapsed = float(cfg.get('max_connect_elapsed_sec', 15))

        result = {'success': False, 'error': 'NOT_ATTEMPTED'}
        for attempt in range(retries):
            result = tester.connect(ssid, password, timeout=timeout)
            if result.get('success'):
                break
            if attempt < retries - 1:
                time.sleep(retry_interval)

        assert result['success'], f"WiFi 连接失败: {result.get('error')}"
        assert result['elapsed_seconds'] < max_elapsed, "连接时间过长"

    @pytest.mark.wifi
    def test_ping_cloud_server(self, test_config):
        from protocols.wifi_tester import WiFiTester

        cfg = _wifi_cfg(test_config)
        tester = WiFiTester(interface=_as_str(cfg.get('interface'), 'wlan0'))
        host = cfg.get('ping_host', 'api.petlibro.com')
        count = int(cfg.get('ping_count', 10))
        retries = max(1, int(cfg.get('ping_retries', 2)))
        max_loss = float(cfg.get('max_ping_loss_percent', 10))
        max_rtt = float(cfg.get('max_ping_avg_rtt_ms', 200))

        result = {'success': False, 'packet_loss_percent': 100, 'avg_rtt_ms': 0}
        for attempt in range(retries):
            result = tester.ping_test(host, count=count)
            if (
                result.get('success')
                and result.get('packet_loss_percent', 100) < max_loss
                and result.get('avg_rtt_ms', 0) < max_rtt
            ):
                break
            if attempt < retries - 1:
                time.sleep(1.0)

        assert result['success'], "无法 ping 通云端"
        assert result['packet_loss_percent'] < max_loss, f"丢包率过高: {result['packet_loss_percent']}%"
        assert result['avg_rtt_ms'] < max_rtt, f"延迟过高: {result['avg_rtt_ms']}ms"
