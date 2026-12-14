import asyncio
import json
import logging
import os
import urllib.error
import urllib.request
import warnings
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest

from hw_serial.serial_driver import SerialDriver, SerialConfig
from protocols.mqtt_tester import MQTTTester, MQTTConfig
from protocols.ble_tester import BLETester
from utils.config_loader import load_runtime_config

logger = logging.getLogger(__name__)

# aiomqtt 在 Windows 默认 ProactorEventLoop 下存在兼容问题，统一切到 Selector 策略。
with warnings.catch_warnings():
    warnings.simplefilter('ignore', DeprecationWarning)
    _WINDOWS_SELECTOR_POLICY = getattr(asyncio, 'WindowsSelectorEventLoopPolicy', None)

if os.name == 'nt' and _WINDOWS_SELECTOR_POLICY is not None:
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        asyncio.set_event_loop_policy(_WINDOWS_SELECTOR_POLICY())

# ============ 默认配置 ============
DEFAULT_CONFIG = {
    'serial': {
        'port': 'COM3',
        'baudrate': 115200
    },
    'mqtt': {
        'host': 'localhost',
        'port': 1883,
        'username': '',
        'password': '',
        'client_id': '',
        'keepalive': 60,
        'clean_session': True,
    },
    'test_device': {
        'ble_address': '00:11:22:33:44:55',
        'wifi_ssid': '',
        'wifi_password': ''
    },
    'protocols': {
        'wifi': {
            'interface': 'wlan0',
            'connect_timeout': 30,
            'connect_retries': 2,
            'connect_retry_interval_sec': 2.0,
            'max_connect_elapsed_sec': 15,
            'ping_host': 'api.petlibro.com',
            'ping_count': 10,
            'ping_retries': 2,
            'max_ping_loss_percent': 10,
            'max_ping_avg_rtt_ms': 200,
        },
        'ble': {
            'connect_timeout_sec': 10.0,
            'connect_retries': 2,
            'connect_retry_interval_sec': 1.0,
            'throughput_data_size': 100,
            'throughput_count': 50,
            'min_throughput_success_rate': 95,
        },
    },
    # 用例层设备画像：切换设备时优先改这里（或指定新的 --aiot-config-file）。
    'device_profile': {
        'mqtt': {
            'pub_sub_topic': 'device/test/status',
            'pub_sub_payload': '{"status":"online"}',
            'stress_topic': 'device/test/telemetry',
            'stress_count': 100,
            'stress_interval_sec': 0.01,
        },
        'ble': {
            'throughput_uuid': '00002a00-0000-1000-8000-00805f9b34fb',
        },
        'sensor': {
            'temperature_sensor_id': 1,
            'weight_sensor_id': 2,
            'water_level_sensor_id': 3,
            'temperature_min': -10.0,
            'temperature_max': 50.0,
            'temperature_samples': 50,
            'weight_reference': 100.0,
            'weight_tolerance': 0.02,
            'response_sensor_id': 1,
            'response_max_ms': 100,
            'response_samples': 20,
            'stability_sensor_id': 1,
            'stability_duration_seconds': 10,
            'stability_max_fluctuation': 5.0,
        },
        'motor': {
            'primary_motor_id': 1,
            'speed_control_target': 1000,
            'speed_control_tolerance': 5,
            'speed_range_values': [0, 500, 1000, 2000, 3000],
            'speed_range_tolerance': 10,
            'stop_test_speed': 1000,
            'run_duration_speed': 1000,
            'run_duration_seconds': 30,
            'full_cycle_speed': 1500,
            'full_cycle_duration_seconds': 3,
        },
        'integration': {
            'feeding_sensor_id': 2,
            'water_level_sensor_id': 3,
            'feeding_motor_id': 1,
            'feeding_motor_speed': 1000,
            'feeding_run_seconds': 5,
            'feeding_dispense_min_g': 5.0,
            'feeding_dispense_max_g': 10.0,
        },
    },
}

_CONTRACT_MODE_VALUES = ('off', 'warn', 'strict')
_BLE_PLACEHOLDER_VALUES = {'00:11:22:33:44:55'}


def _build_cli_overrides(pytest_config: pytest.Config) -> Dict[str, Any]:
    return {
        'serial': {
            'port': pytest_config.getoption('--serial-port'),
            'baudrate': pytest_config.getoption('--baudrate'),
        },
        'mqtt': {
            'host': pytest_config.getoption('--mqtt-host'),
            'port': pytest_config.getoption('--mqtt-port'),
            'username': pytest_config.getoption('--mqtt-username'),
            'password': pytest_config.getoption('--mqtt-password'),
            'client_id': pytest_config.getoption('--mqtt-client-id'),
            'keepalive': pytest_config.getoption('--mqtt-keepalive'),
        },
        'test_device': {
            'ble_address': pytest_config.getoption('--ble-address'),
            'wifi_ssid': pytest_config.getoption('--wifi-ssid'),
            'wifi_password': pytest_config.getoption('--wifi-password'),
        },
        'protocols': {
            'wifi': {
                'interface': pytest_config.getoption('--wifi-interface'),
                'connect_timeout': pytest_config.getoption('--wifi-connect-timeout'),
                'connect_retries': pytest_config.getoption('--wifi-connect-retries'),
                'ping_count': pytest_config.getoption('--wifi-ping-count'),
                'ping_retries': pytest_config.getoption('--wifi-ping-retries'),
                'ping_host': pytest_config.getoption('--wifi-ping-host'),
            },
            'ble': {
                'connect_timeout_sec': pytest_config.getoption('--ble-connect-timeout'),
                'connect_retries': pytest_config.getoption('--ble-connect-retries'),
                'throughput_count': pytest_config.getoption('--ble-throughput-count'),
            },
        },
    }


def _resolve_runtime_config(pytest_config: pytest.Config) -> Dict[str, Any]:
    cache_key = '_aiot_runtime_config_cache'
    cached = getattr(pytest_config, cache_key, None)
    if isinstance(cached, dict):
        return cached

    root = Path(__file__).resolve().parent
    config_file = (
        pytest_config.getoption('--aiot-config-file')
        or os.environ.get('AIOT_TEST_CONFIG')
        or str(root / 'config' / 'test_config.yaml')
    )
    config = load_runtime_config(
        default_config=DEFAULT_CONFIG,
        config_file=config_file,
        cli_overrides=_build_cli_overrides(pytest_config),
    )
    setattr(pytest_config, cache_key, config)
    return config


def _safe_to_float(value: Any) -> float:
    return float(value)


def _safe_to_int(value: Any) -> int:
    return int(value)


def _validate_positive_number(
    errors: List[str],
    value: Any,
    path_name: str,
    converter,
    *,
    min_value: float,
) -> None:
    try:
        parsed = converter(value)
    except (TypeError, ValueError):
        errors.append(f'{path_name} 必须是数字，当前值={value!r}')
        return
    if parsed < min_value:
        errors.append(f'{path_name} 必须 >= {min_value}，当前值={parsed}')


def _collect_selected_markers(items: List[pytest.Item]) -> Set[str]:
    out: Set[str] = set()
    for item in items:
        for marker in item.iter_markers():
            out.add(marker.name)
    return out


def _collect_contract_issues(config: Dict[str, Any], markers: Set[str]) -> Dict[str, List[str]]:
    errors: List[str] = []
    warnings_msg: List[str] = []

    serial_cfg = config.get('serial', {})
    mqtt_cfg = config.get('mqtt', {})
    dev_cfg = config.get('test_device', {})
    wifi_cfg = config.get('protocols', {}).get('wifi', {})
    ble_cfg = config.get('protocols', {}).get('ble', {})
    profile_cfg = config.get('device_profile', {})
    profile_cfg = profile_cfg if isinstance(profile_cfg, dict) else {}
    mqtt_profile = profile_cfg.get('mqtt', {})
    ble_profile = profile_cfg.get('ble', {})
    sensor_profile = profile_cfg.get('sensor', {})
    motor_profile = profile_cfg.get('motor', {})
    integration_profile = profile_cfg.get('integration', {})
    mqtt_profile = mqtt_profile if isinstance(mqtt_profile, dict) else {}
    ble_profile = ble_profile if isinstance(ble_profile, dict) else {}
    sensor_profile = sensor_profile if isinstance(sensor_profile, dict) else {}
    motor_profile = motor_profile if isinstance(motor_profile, dict) else {}
    integration_profile = integration_profile if isinstance(integration_profile, dict) else {}

    serial_port = str(serial_cfg.get('port', '')).strip()
    mqtt_host = str(mqtt_cfg.get('host', '')).strip()
    ble_address = str(dev_cfg.get('ble_address', '')).strip()
    wifi_ssid = str(dev_cfg.get('wifi_ssid', '')).strip()
    wifi_password = str(dev_cfg.get('wifi_password', '')).strip()

    _validate_positive_number(errors, serial_cfg.get('baudrate'), 'serial.baudrate', _safe_to_int, min_value=1)
    _validate_positive_number(errors, mqtt_cfg.get('port'), 'mqtt.port', _safe_to_int, min_value=1)
    _validate_positive_number(errors, mqtt_cfg.get('keepalive', 60), 'mqtt.keepalive', _safe_to_int, min_value=1)
    _validate_positive_number(
        errors,
        wifi_cfg.get('connect_timeout'),
        'protocols.wifi.connect_timeout',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        wifi_cfg.get('connect_retries'),
        'protocols.wifi.connect_retries',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        ble_cfg.get('connect_timeout_sec'),
        'protocols.ble.connect_timeout_sec',
        _safe_to_float,
        min_value=0.1,
    )
    _validate_positive_number(
        errors,
        ble_cfg.get('connect_retries'),
        'protocols.ble.connect_retries',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        ble_cfg.get('throughput_count'),
        'protocols.ble.throughput_count',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        sensor_profile.get('temperature_sensor_id'),
        'device_profile.sensor.temperature_sensor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        sensor_profile.get('weight_sensor_id'),
        'device_profile.sensor.weight_sensor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        sensor_profile.get('water_level_sensor_id'),
        'device_profile.sensor.water_level_sensor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        motor_profile.get('primary_motor_id'),
        'device_profile.motor.primary_motor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        integration_profile.get('feeding_sensor_id'),
        'device_profile.integration.feeding_sensor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        integration_profile.get('feeding_motor_id'),
        'device_profile.integration.feeding_motor_id',
        _safe_to_int,
        min_value=1,
    )
    _validate_positive_number(
        errors,
        integration_profile.get('feeding_run_seconds'),
        'device_profile.integration.feeding_run_seconds',
        _safe_to_float,
        min_value=0.1,
    )

    if 'mqtt' in markers:
        if not mqtt_host:
            errors.append('执行 mqtt 用例需要配置 mqtt.host（或 AIOT_MQTT_HOST / --mqtt-host）')
        if not str(mqtt_profile.get('pub_sub_topic', '')).strip():
            errors.append('执行 mqtt 用例需要配置 device_profile.mqtt.pub_sub_topic')
        if not str(mqtt_profile.get('stress_topic', '')).strip():
            errors.append('执行 mqtt 用例需要配置 device_profile.mqtt.stress_topic')

    if {'integration', 'hardware'} & markers:
        if not serial_port:
            errors.append('执行 integration/hardware 用例需要配置 serial.port（或 AIOT_SERIAL_PORT / --serial-port）')

    if 'wifi' in markers:
        if not wifi_ssid:
            errors.append('执行 wifi 用例需要配置 test_device.wifi_ssid')
        if not wifi_password:
            errors.append('执行 wifi 用例需要配置 test_device.wifi_password')
        if not str(wifi_cfg.get('ping_host', '')).strip():
            errors.append('执行 wifi 用例需要配置 protocols.wifi.ping_host')

    if 'ble' in markers:
        if not ble_address:
            errors.append('执行 ble 用例需要配置 test_device.ble_address')
        elif ble_address in _BLE_PLACEHOLDER_VALUES:
            warnings_msg.append(
                'test_device.ble_address 仍是占位值 00:11:22:33:44:55，'
                '可能导致 ble 用例无法连接真实设备'
            )
        if not str(ble_profile.get('throughput_uuid', '')).strip():
            errors.append('执行 ble 吞吐用例需要配置 device_profile.ble.throughput_uuid')

    return {'errors': errors, 'warnings': warnings_msg}


def _emit_contract_messages(pytest_config: pytest.Config, level: str, lines: List[str]) -> None:
    if not lines:
        return
    terminal = pytest_config.pluginmanager.getplugin('terminalreporter')
    prefix = f'[AIOT-CONTRACT][{level}]'
    if terminal:
        for line in lines:
            terminal.write_line(f'{prefix} {line}')
    else:
        for line in lines:
            print(f'{prefix} {line}', flush=True)


# ============ Fixtures ============
@pytest.fixture(scope='session')
def serial_driver(custom_config):
    """串口驱动 fixture"""
    serial_cfg = custom_config['serial']
    serial_port = str(serial_cfg.get('port', '')).strip()
    baudrate = int(serial_cfg.get('baudrate', 115200))
    if not serial_port:
        pytest.skip('未配置串口端口（serial.port/--serial-port/AIOT_SERIAL_PORT）')

    config = SerialConfig(
        port=serial_port,
        baudrate=baudrate
    )
    driver = SerialDriver(config)
    
    if not driver.connect():
        pytest.skip(f"无法连接串口 {config.port}")
    
    yield driver
    
    driver.disconnect()


@pytest.fixture(scope='session')
def mqtt_tester(custom_config):
    """MQTT 测试器 fixture"""
    mqtt_cfg = custom_config['mqtt']
    try:
        keepalive = max(1, int(mqtt_cfg.get('keepalive', 60)))
    except (TypeError, ValueError):
        keepalive = 60
    config = MQTTConfig(
        host=mqtt_cfg['host'],
        port=mqtt_cfg['port'],
        username=mqtt_cfg.get('username'),
        password=mqtt_cfg.get('password'),
        client_id=(str(mqtt_cfg.get('client_id', '') or '').strip() or None),
        keepalive=keepalive,
        clean_session=bool(mqtt_cfg.get('clean_session', True)),
    )
    tester = MQTTTester(config)

    result = asyncio.run(tester.connect())

    if not result['success']:
        pytest.skip(f"无法连接 MQTT Broker: {result.get('error')}")

    yield tester

    asyncio.run(tester.disconnect())


@pytest.fixture(scope='session')
def ble_tester():
    """BLE 测试器 fixture"""
    tester = BLETester()
    yield tester


@pytest.fixture(scope='session')
def test_config(custom_config):
    """测试配置 fixture"""
    return custom_config


# ============ 命令行选项 ============
def pytest_addoption(parser):
    parser.addoption('--aiot-config-file', action='store', default=None,
                     help='测试配置文件路径（YAML）')
    parser.addoption('--serial-port', action='store', default=None,
                     help='串口设备路径')
    parser.addoption('--baudrate', action='store', default=None, type=int,
                     help='波特率')
    parser.addoption('--mqtt-host', action='store', default=None,
                     help='MQTT Broker 地址')
    parser.addoption('--mqtt-port', action='store', default=None, type=int,
                     help='MQTT Broker 端口')
    parser.addoption('--mqtt-username', action='store', default=None,
                     help='MQTT 用户名')
    parser.addoption('--mqtt-password', action='store', default=None,
                     help='MQTT 密码')
    parser.addoption('--mqtt-client-id', action='store', default=None,
                     help='MQTT Client ID')
    parser.addoption('--mqtt-keepalive', action='store', default=None, type=int,
                     help='MQTT Keepalive（秒）')
    parser.addoption('--ble-address', action='store', default=None,
                     help='BLE 设备地址')
    parser.addoption('--wifi-ssid', action='store', default=None,
                     help='WiFi SSID')
    parser.addoption('--wifi-password', action='store', default=None,
                     help='WiFi 密码')
    parser.addoption('--wifi-interface', action='store', default=None,
                     help='WiFi 网卡接口名（Linux 常见为 wlan0）')
    parser.addoption('--wifi-connect-timeout', action='store', default=None, type=int,
                     help='WiFi 连接超时（秒）')
    parser.addoption('--wifi-connect-retries', action='store', default=None, type=int,
                     help='WiFi 连接重试次数')
    parser.addoption('--wifi-ping-count', action='store', default=None, type=int,
                     help='WiFi 连通性 ping 次数')
    parser.addoption('--wifi-ping-retries', action='store', default=None, type=int,
                     help='WiFi 连通性重试次数')
    parser.addoption('--wifi-ping-host', action='store', default=None,
                     help='WiFi 连通性 ping 主机')
    parser.addoption('--ble-connect-timeout', action='store', default=None, type=float,
                     help='BLE 连接超时（秒）')
    parser.addoption('--ble-connect-retries', action='store', default=None, type=int,
                     help='BLE 连接重试次数')
    parser.addoption('--ble-throughput-count', action='store', default=None, type=int,
                     help='BLE 吞吐测试发送次数')
    parser.addoption(
        '--aiot-contract-check',
        action='store',
        choices=_CONTRACT_MODE_VALUES,
        default=os.environ.get('AIOT_CONTRACT_CHECK', 'warn'),
        help='配置契约检查模式：off/warn/strict。可通过 AIOT_CONTRACT_CHECK 覆盖。',
    )


@pytest.fixture(scope='session')
def custom_config(request):
    """自定义配置 fixture"""
    return _resolve_runtime_config(request.config)


def pytest_collection_finish(session: pytest.Session) -> None:
    mode = str(session.config.getoption('--aiot-contract-check')).strip().lower()
    if mode not in _CONTRACT_MODE_VALUES or mode == 'off':
        return

    markers = _collect_selected_markers(list(session.items))
    issues = _collect_contract_issues(_resolve_runtime_config(session.config), markers)
    warnings_msg = issues['warnings']
    errors = issues['errors']

    if warnings_msg:
        _emit_contract_messages(session.config, 'WARN', warnings_msg)
    if not errors:
        return

    if mode == 'strict':
        msg = '\n'.join(['配置契约检查失败（strict）：'] + [f'- {line}' for line in errors])
        raise pytest.UsageError(msg)

    _emit_contract_messages(session.config, 'ERROR', errors)


def _diag_system_and_user_prompt(nodeid: str, longrepr: str):
    system = (
        '你是嵌入式与 AIoT 固件测试助手。根据 pytest 失败信息，'
        '用中文给出 3～5 条可操作的排查步骤（硬件连接、超时、阈值、网络、固件版本等），'
        '不要编造不存在的日志内容。'
    )
    user = f'失败用例: {nodeid}\n\npytest 输出:\n{longrepr[:12000]}'
    return system, user


def _parse_openai_style_completion(data: dict):
    """解析 OpenAI 兼容的 chat/completions JSON（含智谱 BigModel）。"""
    choices = data.get('choices')
    if not choices:
        return None
    first = choices[0] if isinstance(choices[0], dict) else None
    if not first:
        return None
    msg = first.get('message')
    if not isinstance(msg, dict):
        return None
    content = msg.get('content')
    reasoning = msg.get('reasoning_content')
    parts = []
    if reasoning:
        parts.append(str(reasoning).strip())
    if content:
        parts.append(str(content).strip())
    if parts:
        return '\n\n'.join(parts)
    return None


def _fetch_zhipu_glm_failure_hint(nodeid: str, longrepr: str):
    """
    智谱 GLM（默认 GLM-5.1，Coding API 路径）。
    文档：https://docs.bigmodel.cn/cn/guide/start/model-overview
    对话补全：https://docs.bigmodel.cn/cn/guide/models/text/glm-5（同系列 OpenAI 兼容格式）
    GLM-5.1 Base：https://docs.bigmodel.cn/cn/coding-plan/using5-1

    需设置环境变量 AIOT_ZHIPU_API_KEY（密钥请自行配置，勿提交仓库）。
    可选：AIOT_ZHIPU_API_BASE、AIOT_ZHIPU_MODEL、AIOT_ZHIPU_THINKING
    """
    api_key = os.environ.get('AIOT_ZHIPU_API_KEY', '').strip()
    if not api_key:
        return None
    url = os.environ.get(
        'AIOT_ZHIPU_API_BASE',
        'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions',
    ).strip()
    model = os.environ.get('AIOT_ZHIPU_MODEL', 'GLM-5.1').strip()
    system, user = _diag_system_and_user_prompt(nodeid, longrepr)
    payload: dict = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': user},
        ],
        'stream': False,
        'temperature': float(os.environ.get('AIOT_ZHIPU_TEMPERATURE', '0.3')),
        'max_tokens': int(os.environ.get('AIOT_ZHIPU_MAX_TOKENS', '2048')),
    }
    if os.environ.get('AIOT_ZHIPU_THINKING', '').strip() in ('1', 'true', 'yes', 'on'):
        payload['thinking'] = {'type': 'enabled'}

    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            'Content-Type': 'application/json; charset=utf-8',
            'Authorization': f'Bearer {api_key}',
        },
        method='POST',
    )
    timeout = float(os.environ.get('AIOT_LLM_DIAG_TIMEOUT_SEC', '120'))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
    except (urllib.error.URLError, OSError) as e:
        logger.warning('智谱 GLM 诊断请求失败: %s', e)
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:2000]
    err = data.get('error')
    if isinstance(err, dict) and err.get('message'):
        logger.warning('智谱 API 错误: %s', err.get('message'))
        return None
    hint = _parse_openai_style_completion(data)
    if hint:
        return hint
    return raw[:2000]


def _fetch_ollama_chat_failure_hint(nodeid: str, longrepr: str):
    """兼容 Ollama /api/chat（无 Bearer）。"""
    url = os.environ.get('AIOT_LLM_DIAG_URL', '').strip()
    if not url:
        return None
    model = os.environ.get('AIOT_LLM_MODEL', 'llama3.2').strip()
    system, user = _diag_system_and_user_prompt(nodeid, longrepr)
    body = json.dumps(
        {
            'model': model,
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user', 'content': user},
            ],
            'stream': False,
        },
        ensure_ascii=False,
    ).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=body,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    timeout = float(os.environ.get('AIOT_LLM_DIAG_TIMEOUT_SEC', '45'))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
    except (urllib.error.URLError, OSError) as e:
        logger.warning('AIOT LLM 诊断请求失败: %s', e)
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:2000]
    msg = data.get('message')
    if isinstance(msg, dict) and msg.get('content'):
        return str(msg['content']).strip()
    if isinstance(data.get('response'), str):
        return data['response'].strip()
    hint = _parse_openai_style_completion(data)
    if hint:
        return hint
    return raw[:2000]


def _fetch_ai_failure_hint(nodeid: str, longrepr: str):
    """
    失败用例诊断：优先智谱 GLM-5.1（需 AIOT_ZHIPU_API_KEY），否则回退 Ollama（需 AIOT_LLM_DIAG_URL）。
    均使用标准库 urllib，无额外依赖。
    """
    hint = _fetch_zhipu_glm_failure_hint(nodeid, longrepr)
    if hint:
        return hint
    return _fetch_ollama_chat_failure_hint(nodeid, longrepr)


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when != 'call' or not rep.failed:
        return
    if os.environ.get('AIOT_LLM_DIAG', '').strip() not in ('1', 'true', 'yes', 'on'):
        return
    hint = _fetch_ai_failure_hint(item.nodeid, str(rep.longrepr))
    if hint:
        line = f'\n[AIOT-AI-DIAG] {hint}\n'
        print(line, flush=True)
        secs = getattr(rep, 'sections', None)
        if isinstance(secs, list):
            secs.append(('aiot-ai-diag', hint))
