import time
from typing import Dict, List, Any
from dataclasses import dataclass
from hw_serial.command_sender import CommandSender, Command, CommandType


@dataclass
class SensorData:
    """传感器数据"""
    sensor_id: int
    sensor_type: str
    value: float
    unit: str
    timestamp: float
    raw: bytes = b''


class SensorTester:
    """传感器测试"""
    
    def __init__(self, cmd_sender: CommandSender):
        self.cmd_sender = cmd_sender
        self.sensor_readings: List[SensorData] = []
        
        # 传感器类型映射
        self.sensor_types = {
            0x01: ('temperature', '°C'),
            0x02: ('humidity', '%'),
            0x03: ('weight', 'g'),
            0x04: ('distance', 'mm'),
            0x05: ('light', 'lux'),
            0x06: ('current', 'mA'),
            0x07: ('voltage', 'mV'),
            0x08: ('battery', '%'),
        }
    
    def read_sensor(self, sensor_id: int, timeout: float = 2.0) -> Dict[str, Any]:
        """读取传感器数据"""
        cmd = Command(
            cmd_type=CommandType.READ,
            payload=bytes([0x01, sensor_id]),
            timeout=timeout,
            description=f'Read sensor {sensor_id}'
        )
        
        result = self.cmd_sender.send(cmd)
        
        if result['success'] and result.get('parsed'):
            parsed = result['parsed']
            if parsed.get('valid') and parsed.get('payload'):
                try:
                    payload = parsed['payload']
                    if len(payload) >= 5:
                        sensor_type = payload[0]
                        value = int.from_bytes(payload[1:5], 'big', signed=True) / 100.0
                        
                        type_info = self.sensor_types.get(sensor_type, ('unknown', ''))
                        
                        sensor_data = SensorData(
                            sensor_id=sensor_id,
                            sensor_type=type_info[0],
                            value=value,
                            unit=type_info[1],
                            timestamp=time.time(),
                            raw=payload
                        )
                        
                        self.sensor_readings.append(sensor_data)
                        
                        # 限制缓存大小
                        if len(self.sensor_readings) > 1000:
                            self.sensor_readings = self.sensor_readings[-500:]
                        
                        return {
                            'success': True,
                            'sensor_id': sensor_id,
                            'sensor_type': type_info[0],
                            'value': value,
                            'unit': type_info[1],
                            'raw': payload.hex()
                        }
                except Exception as e:
                    return {'success': False, 'sensor_id': sensor_id, 'error': str(e)}
        
        return {'success': False, 'sensor_id': sensor_id, 'error': 'parse_failed'}
    
    def read_multiple(self, sensor_ids: List[int], interval: float = 0.1) -> List[Dict]:
        """读取多个传感器"""
        results = []
        for sid in sensor_ids:
            result = self.read_sensor(sid)
            results.append(result)
            time.sleep(interval)
        return results
    
    def test_sensor_range(self, sensor_id: int, 
                          expected_min: float, expected_max: float,
                          samples: int = 100,
                          interval: float = 0.05) -> Dict[str, Any]:
        """测试传感器范围"""
        values = []
        out_of_range_count = 0
        errors = []
        
        for i in range(samples):
            result = self.read_sensor(sensor_id)
            
            if result['success']:
                values.append(result['value'])
                
                if not (expected_min <= result['value'] <= expected_max):
                    out_of_range_count += 1
                    errors.append({
                        'sample': i,
                        'value': result['value'],
                        'error': 'out_of_range'
                    })
            else:
                errors.append({
                    'sample': i,
                    'error': result.get('error', 'unknown')
                })
            
            time.sleep(interval)
        
        return {
            'success': out_of_range_count == 0 and len(values) == samples,
            'sensor_id': sensor_id,
            'samples': len(values),
            'expected_range': [expected_min, expected_max],
            'min': min(values) if values else None,
            'max': max(values) if values else None,
            'avg': sum(values) / len(values) if values else None,
            'std_dev': self._std_dev(values) if len(values) > 1 else 0,
            'out_of_range': out_of_range_count,
            'pass_rate': (len(values) - out_of_range_count) / len(values) * 100 if values else 0,
            'errors': errors[:10]  # 只保留前10个错误
        }
    
    def test_sensor_stability(self, sensor_id: int, 
                               duration_seconds: int = 60,
                               sample_interval: float = 0.5,
                               max_fluctuation: float = 5.0) -> Dict[str, Any]:
        """测试传感器稳定性"""
        values = []
        start_time = time.time()
        errors = 0
        
        while time.time() - start_time < duration_seconds:
            result = self.read_sensor(sensor_id)
            
            if result['success']:
                values.append({
                    'value': result['value'],
                    'timestamp': time.time()
                })
            else:
                errors += 1
            
            time.sleep(sample_interval)
        
        # 计算数据抖动
        if len(values) > 1:
            diffs = [abs(values[i]['value'] - values[i-1]['value']) 
                    for i in range(1, len(values))]
            avg_diff = sum(diffs) / len(diffs)
            max_diff = max(diffs)
        else:
            avg_diff = max_diff = 0
        
        return {
            'success': avg_diff < max_fluctuation and errors == 0,
            'sensor_id': sensor_id,
            'samples': len(values),
            'duration_seconds': duration_seconds,
            'avg_fluctuation': round(avg_diff, 4),
            'max_fluctuation': round(max_diff, 4),
            'max_allowed': max_fluctuation,
            'read_errors': errors,
            'value_range': [min(v['value'] for v in values), max(v['value'] for v in values)] if values else None
        }
    
    def test_sensor_accuracy(self, sensor_id: int, 
                             reference_value: float,
                             tolerance: float = 0.05,
                             samples: int = 10) -> Dict[str, Any]:
        """测试传感器精度"""
        values = []
        errors = 0
        
        for i in range(samples):
            result = self.read_sensor(sensor_id)
            if result['success']:
                values.append(result['value'])
            else:
                errors += 1
            time.sleep(0.1)
        
        if not values:
            return {'success': False, 'error': 'no_valid_readings', 'read_errors': errors}
        
        avg_value = sum(values) / len(values)
        error = abs(avg_value - reference_value)
        error_percent = (error / reference_value * 100) if reference_value != 0 else 0
        
        return {
            'success': error_percent <= tolerance * 100,
            'sensor_id': sensor_id,
            'samples': len(values),
            'average': round(avg_value, 4),
            'reference': reference_value,
            'error': round(error, 4),
            'error_percent': round(error_percent, 2),
            'tolerance_percent': tolerance * 100,
            'read_errors': errors,
            'pass': error_percent <= tolerance * 100
        }
    
    def test_sensor_response_time(self, sensor_id: int, 
                                   expected_max_ms: float = 100,
                                   samples: int = 20) -> Dict[str, Any]:
        """测试传感器响应时间"""
        response_times = []
        errors = 0
        
        for i in range(samples):
            start = time.time()
            result = self.read_sensor(sensor_id)
            elapsed_ms = (time.time() - start) * 1000
            
            if result['success']:
                response_times.append(elapsed_ms)
            else:
                errors += 1
        
        if not response_times:
            return {'success': False, 'error': 'no_valid_readings'}
        
        avg_time = sum(response_times) / len(response_times)
        
        return {
            'success': avg_time <= expected_max_ms,
            'sensor_id': sensor_id,
            'samples': len(response_times),
            'avg_response_ms': round(avg_time, 2),
            'max_response_ms': round(max(response_times), 2),
            'min_response_ms': round(min(response_times), 2),
            'expected_max_ms': expected_max_ms,
            'read_errors': errors
        }
    
    def calibrate_sensor(self, sensor_id: int, 
                         reference_value: float) -> Dict[str, Any]:
        """校准传感器"""
        cmd = Command(
            cmd_type=CommandType.CALIBRATE,
            payload=bytes([sensor_id]) + int(reference_value * 100).to_bytes(4, 'big'),
            timeout=5.0,
            description=f'Calibrate sensor {sensor_id} to {reference_value}'
        )
        
        result = self.cmd_sender.send(cmd)
        
        return {
            'success': result['success'],
            'sensor_id': sensor_id,
            'reference_value': reference_value,
            'response': result
        }
    
    def get_history(self, sensor_id: int = None, count: int = 100) -> List[SensorData]:
        """获取历史数据"""
        if sensor_id is not None:
            return [d for d in self.sensor_readings if d.sensor_id == sensor_id][-count:]
        return self.sensor_readings[-count:]
    
    def clear_history(self):
        """清空历史数据"""
        self.sensor_readings.clear()
    
    def _std_dev(self, values: List[float]) -> float:
        """计算标准差"""
        if len(values) < 2:
            return 0
        avg = sum(values) / len(values)
        variance = sum((x - avg) ** 2 for x in values) / (len(values) - 1)
        return variance ** 0.5
