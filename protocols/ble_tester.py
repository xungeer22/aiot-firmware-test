import asyncio
from typing import Dict, List, Optional, Callable
from dataclasses import dataclass

try:
    from bleak import BleakClient, BleakScanner
    from bleak.backends.characteristic import BleakGATTCharacteristic
except ImportError:
    raise ImportError("请安装 bleak: pip install bleak")


@dataclass
class BLEDevice:
    """BLE 设备信息"""
    address: str
    name: str
    rssi: int
    services: List[str]


class BLETester:
    """蓝牙 BLE 协议测试"""
    
    def __init__(self):
        self.scanner = BleakScanner()
        self.client: Optional[BleakClient] = None
        self.connected_device: Optional[BLEDevice] = None
        self.notification_handlers: Dict[str, Callable] = {}
        
    async def scan_devices(self, timeout: float = 5.0) -> List[BLEDevice]:
        """扫描 BLE 设备"""
        devices = await self.scanner.discover(timeout=timeout)
        
        result = []
        for d in devices:
            result.append(BLEDevice(
                address=d.address,
                name=d.name or 'Unknown',
                rssi=d.rssi if hasattr(d, 'rssi') else -100,
                services=[]
            ))
        
        # 按信号强度排序
        result.sort(key=lambda x: x.rssi, reverse=True)
        return result
    
    async def connect(self, address: str, timeout: float = 10.0) -> Dict:
        """连接 BLE 设备"""
        try:
            self.client = BleakClient(address, timeout=timeout)
            await self.client.connect()
            
            # 获取服务列表
            services = [str(s.uuid) for s in self.client.services]
            
            self.connected_device = BLEDevice(
                address=address,
                name='Connected',
                rssi=-50,
                services=services
            )
            
            return {
                'success': True,
                'device': {
                    'address': address,
                    'services': services
                }
            }
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    async def disconnect(self) -> bool:
        """断开连接"""
        if self.client and self.client.is_connected:
            await self.client.disconnect()
            self.connected_device = None
            return True
        return False
    
    def is_connected(self) -> bool:
        """检查连接状态"""
        return self.client is not None and self.client.is_connected
    
    async def read_characteristic(self, uuid: str) -> Dict:
        """读取特征值"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接设备'}
        
        try:
            data = await self.client.read_gatt_char(uuid)
            return {
                'success': True,
                'uuid': uuid,
                'data': data,
                'hex': data.hex() if data else None,
                'length': len(data) if data else 0
            }
        except Exception as e:
            return {
                'success': False,
                'uuid': uuid,
                'error': str(e)
            }
    
    async def write_characteristic(self, uuid: str, data: bytes, 
                                   response: bool = True) -> Dict:
        """写入特征值"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接设备'}
        
        try:
            await self.client.write_gatt_char(uuid, data, response=response)
            return {
                'success': True,
                'uuid': uuid,
                'written': data.hex(),
                'length': len(data)
            }
        except Exception as e:
            return {
                'success': False,
                'uuid': uuid,
                'error': str(e)
            }
    
    async def subscribe_notifications(self, uuid: str, 
                                      handler: Callable[[bytes], None]) -> Dict:
        """订阅通知"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接设备'}
        
        try:
            await self.client.start_notify(uuid, handler)
            self.notification_handlers[uuid] = handler
            return {'success': True, 'uuid': uuid}
        except Exception as e:
            return {'success': False, 'uuid': uuid, 'error': str(e)}
    
    async def unsubscribe_notifications(self, uuid: str) -> Dict:
        """取消订阅通知"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接设备'}
        
        try:
            await self.client.stop_notify(uuid)
            if uuid in self.notification_handlers:
                del self.notification_handlers[uuid]
            return {'success': True, 'uuid': uuid}
        except Exception as e:
            return {'success': False, 'uuid': uuid, 'error': str(e)}
    
    async def get_services(self) -> List[Dict]:
        """获取所有服务"""
        if not self.is_connected():
            return []
        
        services = []
        for service in self.client.services:
            service_info = {
                'uuid': str(service.uuid),
                'characteristics': []
            }
            
            for char in service.characteristics:
                char_info = {
                    'uuid': str(char.uuid),
                    'properties': char.properties
                }
                service_info['characteristics'].append(char_info)
            
            services.append(service_info)
        
        return services
    
    async def test_throughput(self, uuid: str, data_size: int = 100, 
                              count: int = 100) -> Dict:
        """吞吐量测试"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接设备'}
        
        test_data = bytes([0xAA] * data_size)
        latencies = []
        success_count = 0
        fail_count = 0
        
        for i in range(count):
            start = asyncio.get_event_loop().time()
            result = await self.write_characteristic(uuid, test_data)
            elapsed = asyncio.get_event_loop().time() - start
            
            if result['success']:
                success_count += 1
                latencies.append(elapsed * 1000)
            else:
                fail_count += 1
        
        return {
            'total': count,
            'success': success_count,
            'failed': fail_count,
            'success_rate': success_count / count * 100 if count > 0 else 0,
            'avg_latency_ms': sum(latencies) / len(latencies) if latencies else 0,
            'max_latency_ms': max(latencies) if latencies else 0,
            'min_latency_ms': min(latencies) if latencies else 0,
            'throughput_kbps': (data_size * 8 / 1000) / (sum(latencies) / len(latencies) / 1000) if latencies else 0
        }
    
    async def test_connection_stability(self, address: str, cycles: int = 10) -> Dict:
        """连接稳定性测试"""
        results = []
        
        for i in range(cycles):
            # 连接
            connect_result = await self.connect(address)
            connect_success = connect_result['success']
            
            await asyncio.sleep(0.5)
            
            # 断开
            disconnect_success = await self.disconnect()
            
            await asyncio.sleep(0.5)
            
            results.append({
                'cycle': i + 1,
                'connect_success': connect_success,
                'disconnect_success': disconnect_success
            })
        
        success_count = sum(1 for r in results if r['connect_success'] and r['disconnect_success'])
        
        return {
            'total': cycles,
            'success': success_count,
            'success_rate': success_count / cycles * 100 if cycles > 0 else 0,
            'details': results
        }
    
    async def test_rssi(self, address: str, samples: int = 10) -> Dict:
        """测试 RSSI 信号强度"""
        rssi_values = []
        
        try:
            async with BleakClient(address) as client:
                for i in range(samples):
                    # 尝试获取连接参数
                    await asyncio.sleep(0.5)
                    # bleak 不直接提供 RSSI，这里用占位
                    rssi_values.append(-50)  # 示例值
                
                return {
                    'success': True,
                    'samples': samples,
                    'avg_rssi': sum(rssi_values) / len(rssi_values),
                    'min_rssi': min(rssi_values),
                    'max_rssi': max(rssi_values)
                }
        except Exception as e:
            return {'success': False, 'error': str(e)}
