# `import serial` 为 PySerial 第三方库；本地包已命名为 hw_serial，避免命名冲突。
import serial
import serial.tools.list_ports
from typing import Optional, List
from dataclasses import dataclass


@dataclass
class SerialConfig:
    """串口配置"""
    port: str
    baudrate: int = 115200
    bytesize: int = serial.EIGHTBITS
    parity: str = serial.PARITY_NONE
    stopbits: int = serial.STOPBITS_ONE
    timeout: float = 1.0


class SerialDriver:
    """串口驱动封装"""
    
    def __init__(self, config: SerialConfig):
        self.config = config
        self.serial: Optional[serial.Serial] = None
        
    @staticmethod
    def list_ports() -> List[str]:
        """列出可用串口"""
        ports = serial.tools.list_ports.comports()
        return [port.device for port in ports]
    
    def connect(self) -> bool:
        """连接串口"""
        try:
            self.serial = serial.Serial(
                port=self.config.port,
                baudrate=self.config.baudrate,
                bytesize=self.config.bytesize,
                parity=self.config.parity,
                stopbits=self.config.stopbits,
                timeout=self.config.timeout
            )
            return self.serial.is_open
        except serial.SerialException as e:
            print(f"串口连接失败: {e}")
            return False
    
    def disconnect(self):
        """断开连接"""
        if self.serial and self.serial.is_open:
            self.serial.close()
    
    def send_command(self, command: bytes) -> bool:
        """发送命令"""
        if not self.serial or not self.serial.is_open:
            return False
        try:
            self.serial.write(command)
            self.serial.flush()
            return True
        except serial.SerialException:
            return False
    
    def read_response(self, size: int = 1024) -> bytes:
        """读取响应"""
        if not self.serial or not self.serial.is_open:
            return b''
        return self.serial.read(size)
    
    def read_line(self) -> str:
        """读取一行"""
        if not self.serial or not self.serial.is_open:
            return ''
        return self.serial.readline().decode('utf-8', errors='ignore').strip()
    
    def read_until(self, expected: bytes, timeout: float = 5.0) -> bytes:
        """读取直到指定字符"""
        if not self.serial:
            return b''
        self.serial.timeout = timeout
        return self.serial.read_until(expected)
    
    def clear_buffer(self):
        """清空缓冲区"""
        if self.serial:
            self.serial.reset_input_buffer()
            self.serial.reset_output_buffer()
    
    def is_connected(self) -> bool:
        """检查连接状态"""
        return self.serial is not None and self.serial.is_open
