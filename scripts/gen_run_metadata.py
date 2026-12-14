#!/usr/bin/env python3
import argparse
import json
import os
import platform
import socket
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import yaml


def _load_config(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def _mask_sensitive(data: Dict[str, Any]) -> Dict[str, Any]:
    masked = deepcopy(data)
    mqtt = masked.get("mqtt")
    if isinstance(mqtt, dict) and mqtt.get("password"):
        mqtt["password"] = "***"
    test_device = masked.get("test_device")
    if isinstance(test_device, dict) and test_device.get("wifi_password"):
        test_device["wifi_password"] = "***"
    return masked


def _build_metadata(config: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": {
            "hostname": socket.gethostname(),
            "platform": platform.platform(),
            "python_version": platform.python_version(),
        },
        "ci": {
            "job_name": os.environ.get("JOB_NAME", ""),
            "build_number": os.environ.get("BUILD_NUMBER", ""),
            "build_url": os.environ.get("BUILD_URL", ""),
            "branch_name": os.environ.get("BRANCH_NAME", ""),
            "git_commit": os.environ.get("GIT_COMMIT", ""),
        },
        "dut": {
            "firmware_version": os.environ.get("AIOT_FIRMWARE_VERSION", ""),
            "device_sn": os.environ.get("AIOT_DEVICE_SN", ""),
            "device_model": os.environ.get("AIOT_DEVICE_MODEL", ""),
        },
        "config_snapshot": _mask_sensitive(config),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate test run metadata JSON.")
    parser.add_argument(
        "--config",
        default="config/test_config.yaml",
        help="Path to runtime config yaml. Default: config/test_config.yaml",
    )
    parser.add_argument(
        "--output",
        default="reports/run_metadata.json",
        help="Output metadata JSON path. Default: reports/run_metadata.json",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    config = _load_config(config_path)
    metadata = _build_metadata(config)

    with output_path.open("w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    print(f"Metadata written to {output_path}")


if __name__ == "__main__":
    main()
