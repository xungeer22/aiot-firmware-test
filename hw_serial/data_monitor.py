import threading
import time
from collections import deque
from datetime import datetime
from typing import Callable, Optional, List, Dict, Any
from hw_serial.serial_driver import SerialDriver


class DataMonitor:
    """串口数据实时监控"""
    
    def __init__(self, driver: SerialDriver, buffer_size: int = 1000):
        self.driver = driver
        self.buffer = deque(maxlen=buffer_size)
        self.monitoring = False
        self.monitor_thread: Optional[threading.Thread] = None
        self.callbacks: List[Callable] = []
        self.error_count = 0
        
    def add_callback(self, callback: Callable):
        """添加数据回调"""
        self.callbacks.append(callback)
    
    def remove_callback(self, callback: Callable):
        """移除数据回调"""
        if callback in self.callbacks:
            self.callbacks.remove(callback)
    
    def start(self):
        """开始监控"""
        if self.monitoring:
            return
        self.monitoring = True
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
    
    def stop(self):
        """停止监控"""
        self.monitoring = False
        if self.monitor_thread:
            self.monitor_thread.join(timeout=2.0)
            self.monitor_thread = None
    
    def _monitor_loop(self):
        """监控循环"""
        while self.monitoring:
            try:
                if self.driver.serial and self.driver.serial.in_waiting:
                    data = self.driver.read_response()
                    timestamp = datetime.now().isoformat()
                    
                    record = {
                        'timestamp': timestamp,
                        'raw': data,
                        'hex': data.hex(),
                        'length': len(data)
                    }
                    
                    self.buffer.append(record)
                    
                    # 触发回调
                    for callback in self.callbacks:
                        try:
                            callback(record)
                        except Exception as e:
                            self.error_count += 1
                else:
                    time.sleep(0.01)
            except Exception as e:
                self.error_count += 1
                time.sleep(0.1)
    
    def get_recent_data(self, count: int = 100) -> List[Dict[str, Any]]:
        """获取最近的数据"""
        return list(self.buffer)[-count:]
    
    def get_all_data(self) -> List[Dict[str, Any]]:
        """获取所有缓存数据"""
        return list(self.buffer)
    
    def search_data(self, pattern: bytes) -> List[Dict[str, Any]]:
        """搜索数据模式"""
        return [r for r in self.buffer if pattern in r['raw']]
    
    def search_hex(self, hex_pattern: str) -> List[Dict[str, Any]]:
        """搜索十六进制模式"""
        return [r for r in self.buffer if hex_pattern.lower() in r['hex'].lower()]
    
    def clear_buffer(self):
        """清空缓存"""
        self.buffer.clear()
    
    def export_to_file(self, filename: str):
        """导出数据到文件"""
        with open(filename, 'w', encoding='utf-8') as f:
            f.write("# Serial Data Log\n")
            f.write("# Format: timestamp | hex_data\n\n")
            for record in self.buffer:
                f.write(f"{record['timestamp']} | {record['hex']}\n")
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        if not self.buffer:
            return {
                'total_packets': 0,
                'total_bytes': 0,
                'avg_packet_size': 0,
                'is_monitoring': self.monitoring
            }
        
        total_bytes = sum(r['length'] for r in self.buffer)
        
        return {
            'total_packets': len(self.buffer),
            'total_bytes': total_bytes,
            'avg_packet_size': total_bytes / len(self.buffer),
            'error_count': self.error_count,
            'is_monitoring': self.monitoring
        }
