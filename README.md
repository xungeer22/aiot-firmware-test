# AIoT 嵌入式固件自动化测试框架

基于 PetLibro 智能宠物设备产品线的嵌入式固件自动化测试方案。

## 功能特性

- 🔌 **串口通信测试** - 串口驱动、数据监控、命令发送、日志分析
- 📡 **协议测试** - WiFi、BLE、MQTT、HTTP 协议自动化测试
- ⚙️ **功能测试** - 传感器、电机、存储、电源、OTA 升级测试
- 📊 **性能测试** - 稳定性、压力、吞吐量测试
- 🔄 **CI/CD 集成** - Docker、Jenkins 配置

## 目录结构

```
aiot-firmware-test/
├── config/                 # 配置文件
├── protocols/              # 协议测试模块
│   ├── wifi_tester.py     # WiFi 测试
│   ├── ble_tester.py      # BLE 测试
│   └── mqtt_tester.py     # MQTT 测试
├── hw_serial/              # 串口测试模块（避免与 PySerial 包名 serial 冲突）
│   ├── serial_driver.py   # 串口驱动
│   ├── data_monitor.py    # 数据监控
│   ├── command_sender.py  # 命令发送
│   └── log_analyzer.py    # 日志分析
├── functional/             # 功能测试模块
│   ├── sensor_test.py     # 传感器测试
│   └── motor_test.py      # 电机测试
├── performance/            # 性能与稳定性模块
│   ├── memory_monitor.py  # 内存监控
│   ├── stress_runner.py   # 压力测试执行
│   ├── stability_test.py  # 稳定性测试
│   └── benchmark.py       # 性能基准
├── testcases/              # 测试用例
│   ├── unit/               # 单元/模块级测试
│   ├── integration/        # 集成测试
│   ├── protocols/          # 协议测试
│   └── performance/        # 性能与稳定性测试
├── scripts/                # 辅助脚本（含运行元数据生成）
├── utils/                  # 公共工具（配置加载等）
├── reports/                # 测试报告
├── conftest.py             # pytest 配置
├── pytest.ini              # pytest 设置
├── requirements.txt        # 依赖
├── Dockerfile              # Docker 配置
├── Jenkinsfile             # Jenkins 配置
└── README.md               # 本文件
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置

默认配置文件：`config/test_config.yaml`
设备切换模板：`config/device_profile_template.yaml`

```yaml
serial:
  port: COM3
  baudrate: 115200

mqtt:
  host: mqtt.petlibro.com
  port: 1883
  username: ""
  password: ""
  client_id: ""
  keepalive: 60

test_device:
  ble_address: "00:11:22:33:44:55"
  wifi_ssid: ""
  wifi_password: ""

protocols:
  wifi:
    interface: wlan0
    connect_timeout: 30
    connect_retries: 2
    ping_count: 10
    ping_retries: 2
  ble:
    connect_timeout_sec: 10.0
    connect_retries: 2
    throughput_count: 50

# 用例层设备画像（协议 topic、sensor/motor ID、阈值）
device_profile:
  mqtt:
    pub_sub_topic: "device/test/status"
    stress_topic: "device/test/telemetry"
  ble:
    throughput_uuid: "00002a00-0000-1000-8000-00805f9b34fb"
  sensor:
    temperature_sensor_id: 1
    weight_sensor_id: 2
    water_level_sensor_id: 3
  motor:
    primary_motor_id: 1
  integration:
    feeding_sensor_id: 2
    feeding_motor_id: 1
```

优先级：`默认配置 < YAML 文件 < 环境变量 < CLI 参数`。

```bash
# 环境变量覆盖
set AIOT_MQTT_HOST=127.0.0.1
set AIOT_SERIAL_PORT=COM5

# CLI 覆盖（最高优先级）
pytest --aiot-config-file config/test_config.yaml --serial-port COM5 --mqtt-host 127.0.0.1

# 按设备切换配置文件（推荐）：不同设备仅改 YAML，不改模块代码
pytest --aiot-config-file config/device_af204.yaml

# WiFi/BLE 超时与重试参数（可用于弱网/抖动环境）
pytest --wifi-connect-timeout 45 --wifi-connect-retries 3 --ble-connect-timeout 15 --ble-connect-retries 3

# MQTT 与网卡接口覆盖
pytest --mqtt-client-id af204-test --mqtt-keepalive 90 --wifi-interface wlan1
```

### 3. 运行测试

```bash
# 运行所有测试
pytest

# 运行指定模块
pytest testcases/integration/test_integration.py

# 运行指定标记
pytest -m mqtt
pytest -m "not hardware"

# 并行执行
pytest -n 4

# 配置契约预检（执行前先检查配置完整性）
pytest --collect-only -q --aiot-contract-check strict -m "not hardware and not wifi and not ble"

# 生成 HTML 报告
pytest --html=reports/report.html --self-contained-html

# 生成 Allure 报告
pytest --alluredir=reports/allure-results
allure serve reports/allure-results

# 生成运行元数据
python scripts/gen_run_metadata.py --config config/test_config.yaml --output reports/run_metadata.json
```

Jenkins 也支持配置化切换：

```bash
# 指定设备配置文件（在 Jenkins 环境变量中设置）
AIOT_CONFIG_FILE=config/device_af204.yaml

# 指定硬件设备映射参数（覆盖默认 --device /dev/ttyUSB0 --device /dev/ttyACM0）
AIOT_DOCKER_HW_DEVICES="--device /dev/ttyUSB2 --device /dev/ttyUSB3"
```

## 测试标记

| 标记 | 说明 |
|------|------|
| `@pytest.mark.hardware` | 需要真实硬件 |
| `@pytest.mark.wifi` | WiFi 相关测试 |
| `pytest.mark.ble` | BLE 相关测试 |
| `@pytest.mark.mqtt` | MQTT 相关测试 |
| `@pytest.mark.slow` | 慢速测试 |
| `@pytest.mark.integration` | 集成测试 |

## Docker 使用

```bash
# 构建镜像
docker build -t aiot-test .

# 运行测试
docker run --rm -v $(pwd)/reports:/app/reports aiot-test

# 运行硬件测试（需要设备访问权限）
docker run --rm --privileged -v /dev:/dev aiot-test pytest -m hardware
```

## 代码示例

### 串口通信

```python
from hw_serial.serial_driver import SerialDriver, SerialConfig
from hw_serial.command_sender import CommandSender, Command, CommandType

# 连接串口
config = SerialConfig(port='COM3', baudrate=115200)
driver = SerialDriver(config)
driver.connect()

# 发送命令
sender = CommandSender(driver)
cmd = Command(cmd_type=CommandType.READ, payload=b'\x01\x01')
result = sender.send(cmd)

print(f"响应: {result['response']}")

driver.disconnect()
```

### 传感器测试

```python
from functional.sensor_test import SensorTester

tester = SensorTester(cmd_sender)

# 读取传感器
result = tester.read_sensor(sensor_id=1)
print(f"温度: {result['value']}°C")

# 测试精度
result = tester.test_sensor_accuracy(
    sensor_id=2,
    reference_value=100.0,
    tolerance=0.02
)
print(f"精度测试: {'通过' if result['success'] else '失败'}")
```

### 电机测试

```python
from functional.motor_test import MotorTester

tester = MotorTester(cmd_sender)

# 设置速度
tester.set_speed(motor_id=1, speed=1000)

# 测试速度控制精度
result = tester.test_speed_control(
    motor_id=1,
    target_speed=1000,
    tolerance=5
)

# 停止
tester.stop(motor_id=1)
```

### MQTT 测试

```python
import asyncio
from protocols.mqtt_tester import MQTTTester, MQTTConfig

async def test_mqtt():
    config = MQTTConfig(
        host='mqtt.petlibro.com',
        port=1883
    )
    tester = MQTTTester(config)
    
    await tester.connect()
    
    # 发布订阅测试
    result = await tester.test_pub_sub(
        topic='device/test/status',
        payload='{"status":"online"}'
    )
    
    await tester.disconnect()

asyncio.run(test_mqtt())
```

## 文档

- [嵌入式固件自动化测试方案设计文档.md](./嵌入式固件自动化测试方案设计文档.md) - 完整的需求调研、模块规划、技术选型、测试用例清单

## License

MIT
