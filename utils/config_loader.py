import copy
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yaml


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _parse_int(raw: str) -> int:
    return int(raw)


def _parse_str(raw: str) -> str:
    return raw


def _parse_float(raw: str) -> float:
    return float(raw)


def _parse_bool(raw: str) -> bool:
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _set_nested(target: Dict[str, Any], path: str, value: Any) -> None:
    node = target
    parts = path.split(".")
    for key in parts[:-1]:
        if key not in node or not isinstance(node[key], dict):
            node[key] = {}
        node = node[key]
    node[parts[-1]] = value


def _load_yaml_config(path: Optional[Path]) -> Dict[str, Any]:
    if not path or not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config file must contain a mapping object: {path}")
    return data


def _load_env_overrides() -> Dict[str, Any]:
    env_map: Dict[str, tuple[str, Callable[[str], Any]]] = {
        "AIOT_SERIAL_PORT": ("serial.port", _parse_str),
        "AIOT_SERIAL_BAUDRATE": ("serial.baudrate", _parse_int),
        "AIOT_MQTT_HOST": ("mqtt.host", _parse_str),
        "AIOT_MQTT_PORT": ("mqtt.port", _parse_int),
        "AIOT_MQTT_USERNAME": ("mqtt.username", _parse_str),
        "AIOT_MQTT_PASSWORD": ("mqtt.password", _parse_str),
        "AIOT_MQTT_CLIENT_ID": ("mqtt.client_id", _parse_str),
        "AIOT_MQTT_KEEPALIVE": ("mqtt.keepalive", _parse_int),
        "AIOT_MQTT_CLEAN_SESSION": ("mqtt.clean_session", _parse_bool),
        "AIOT_BLE_ADDRESS": ("test_device.ble_address", _parse_str),
        "AIOT_WIFI_SSID": ("test_device.wifi_ssid", _parse_str),
        "AIOT_WIFI_PASSWORD": ("test_device.wifi_password", _parse_str),
        "AIOT_WIFI_INTERFACE": ("protocols.wifi.interface", _parse_str),
        "AIOT_WIFI_CONNECT_TIMEOUT": ("protocols.wifi.connect_timeout", _parse_int),
        "AIOT_WIFI_CONNECT_RETRIES": ("protocols.wifi.connect_retries", _parse_int),
        "AIOT_WIFI_CONNECT_RETRY_INTERVAL_SEC": ("protocols.wifi.connect_retry_interval_sec", _parse_float),
        "AIOT_WIFI_PING_HOST": ("protocols.wifi.ping_host", _parse_str),
        "AIOT_WIFI_PING_COUNT": ("protocols.wifi.ping_count", _parse_int),
        "AIOT_WIFI_PING_RETRIES": ("protocols.wifi.ping_retries", _parse_int),
        "AIOT_BLE_CONNECT_TIMEOUT_SEC": ("protocols.ble.connect_timeout_sec", _parse_float),
        "AIOT_BLE_CONNECT_RETRIES": ("protocols.ble.connect_retries", _parse_int),
        "AIOT_BLE_CONNECT_RETRY_INTERVAL_SEC": ("protocols.ble.connect_retry_interval_sec", _parse_float),
        "AIOT_BLE_THROUGHPUT_COUNT": ("protocols.ble.throughput_count", _parse_int),
        "AIOT_BLE_THROUGHPUT_DATA_SIZE": ("protocols.ble.throughput_data_size", _parse_int),
    }
    out: Dict[str, Any] = {}
    for env_name, (path, parser) in env_map.items():
        raw = os.environ.get(env_name)
        if raw is None or raw == "":
            continue
        _set_nested(out, path, parser(raw))
    return out


def _prune_none_values(data: Any) -> Any:
    if isinstance(data, dict):
        pruned = {}
        for key, value in data.items():
            pv = _prune_none_values(value)
            if pv is not None:
                pruned[key] = pv
        return pruned
    return data


def load_runtime_config(
    default_config: Dict[str, Any],
    config_file: Optional[str] = None,
    cli_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    config = copy.deepcopy(default_config)

    file_overrides = _load_yaml_config(Path(config_file)) if config_file else {}
    if file_overrides:
        _deep_merge(config, file_overrides)

    env_overrides = _load_env_overrides()
    if env_overrides:
        _deep_merge(config, env_overrides)

    if cli_overrides:
        cleaned_cli = _prune_none_values(cli_overrides)
        if cleaned_cli:
            _deep_merge(config, cleaned_cli)

    return config
