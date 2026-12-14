import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from enum import Enum
from hw_serial.serial_driver import SerialDriver


class CommandType(Enum):
    """命令类型枚举"""
    READ = 0x01
    WRITE = 0x02
    CONTROL = 0x03
    QUERY = 0x04
    OTA = 0x05
    RESET = 0x06
    CALIBRATE = 0x07


@dataclass
class Command:
    """命令定义"""
    cmd_type: CommandType
    payload: bytes
    expected_response: Optional[bytes] = None
    timeout: float = 2.0
    description: str = ""


class CommandSender:
    """命令发送器"""
    
    # 帧格式常量
    FRAME_HEAD = b'\xAA\x55'
    FRAME_TAIL = b'\x55\xAA'
    
    def __init__(self, driver: SerialDriver):
        self.driver = driver
        self.command_history: List[Dict[str, Any]] = []
        self.max_history = 1000
        
    def _build_frame(self, cmd: Command) -> bytes:
        """构建数据帧
        
        帧格式: HEAD(2) + LEN(1) + TYPE(1) + PAYLOAD(N) + CHECKSUM(1) + TAIL(2)
        """
        length = len(cmd.payload) + 1  # +1 for type byte
        frame_data = bytes([length, cmd.cmd_type.value]) + cmd.payload
        
        # 计算校验和（简单累加和）
        checksum = sum(frame_data) & 0xFF
        
        return self.FRAME_HEAD + frame_data + bytes([checksum]) + self.FRAME_TAIL
    
    def _parse_response(self, response: bytes) -> Optional[Dict[str, Any]]:
        """解析响应帧"""
        if len(response) < 6:
            return None
        
        # 检查帧头帧尾
        if response[:2] != self.FRAME_HEAD or response[-2:] != self.FRAME_TAIL:
            return None
        
        # 解析帧内容
        length = response[2]
        cmd_type = response[3]
        payload = response[4:-3]
        checksum = response[-3]
        
        # 校验
        expected_checksum = sum(response[2:-3]) & 0xFF
        if checksum != expected_checksum:
            return {'valid': False, 'error': 'checksum_mismatch'}
        
        return {
            'valid': True,
            'length': length,
            'cmd_type': cmd_type,
            'payload': payload,
            'payload_hex': payload.hex()
        }
    
    def send(self, cmd: Command) -> Dict[str, Any]:
        """发送命令并返回结果"""
        frame = self._build_frame(cmd)
        
        self.driver.clear_buffer()
        start_time = time.time()
        
        # 发送
        success = self.driver.send_command(frame)
        if not success:
            result = {
                'success': False,
                'error': 'send_failed',
                'command': frame.hex(),
                'description': cmd.description
            }
            self._add_history(result)
            return result
        
        # 等待并读取响应
        time.sleep(0.05)
        response = self.driver.read_response()
        
        elapsed = time.time() - start_time
        
        # 解析响应
        parsed = self._parse_response(response) if response else None
        
        result = {
            'success': response and len(response) > 0 and (parsed is None or parsed.get('valid', True)),
            'command': frame.hex(),
            'response': response.hex() if response else None,
            'parsed': parsed,
            'elapsed_ms': elapsed * 1000,
            'timestamp': time.time(),
            'description': cmd.description
        }
        
        self._add_history(result)
        return result
    
    def send_and_verify(self, cmd: Command) -> bool:
        """发送并验证响应"""
        result = self.send(cmd)
        if not result['success']:
            return False
        
        if cmd.expected_response and result['response']:
            return cmd.expected_response.hex() in result['response']
        
        return True
    
    def batch_send(self, commands: List[Command], interval: float = 0.1) -> List[Dict[str, Any]]:
        """批量发送命令"""
        results = []
        for cmd in commands:
            result = self.send(cmd)
            results.append(result)
            time.sleep(interval)
        return results
    
    def stress_test(self, cmd: Command, count: int, interval: float = 0.05) -> Dict[str, Any]:
        """压力测试"""
        success_count = 0
        fail_count = 0
        latencies = []
        
        for i in range(count):
            result = self.send(cmd)
            if result['success']:
                success_count += 1
                latencies.append(result['elapsed_ms'])
            else:
                fail_count += 1
            time.sleep(interval)
        
        return {
            'total': count,
            'success': success_count,
            'failed': fail_count,
            'success_rate': success_count / count * 100 if count > 0 else 0,
            'avg_latency_ms': sum(latencies) / len(latencies) if latencies else 0,
            'max_latency_ms': max(latencies) if latencies else 0,
            'min_latency_ms': min(latencies) if latencies else 0
        }
    
    def _add_history(self, result: Dict[str, Any]):
        """添加到历史记录"""
        self.command_history.append(result)
        if len(self.command_history) > self.max_history:
            self.command_history.pop(0)
    
    def get_history(self, count: int = 100) -> List[Dict[str, Any]]:
        """获取历史记录"""
        return self.command_history[-count:]
    
    def clear_history(self):
        """清空历史记录"""
        self.command_history.clear()
    
    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
        if not self.command_history:
            return {'total': 0, 'success': 0, 'failed': 0, 'success_rate': 0}
        
        success = sum(1 for r in self.command_history if r['success'])
        total = len(self.command_history)
        
        return {
            'total': total,
            'success': success,
            'failed': total - success,
            'success_rate': success / total * 100 if total > 0 else 0
        }
