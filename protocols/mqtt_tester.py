import asyncio
import json
import time
from typing import Dict, List, Callable, Optional, Any
from dataclasses import dataclass, field

try:
    import aiomqtt
except ImportError:
    raise ImportError("请安装 aiomqtt: pip install aiomqtt")


@dataclass
class MQTTMessage:
    """MQTT 消息"""
    topic: str
    payload: bytes
    qos: int
    retain: bool
    timestamp: float


@dataclass
class MQTTConfig:
    """MQTT 配置"""
    host: str
    port: int = 1883
    username: Optional[str] = None
    password: Optional[str] = None
    client_id: Optional[str] = None
    keepalive: int = 60
    clean_session: bool = True


class MQTTTester:
    """MQTT 协议测试"""
    
    def __init__(self, config: MQTTConfig):
        self.config = config
        self.client: Optional[aiomqtt.Client] = None
        self.received_messages: List[MQTTMessage] = []
        self.subscribed_topics: List[str] = []
        self._is_connected = False
        
    async def connect(self) -> Dict:
        """连接 MQTT Broker"""
        try:
            self.client = aiomqtt.Client(
                hostname=self.config.host,
                port=self.config.port,
                username=self.config.username,
                password=self.config.password,
                identifier=self.config.client_id,
                keepalive=self.config.keepalive
            )
            await self.client.__aenter__()
            self._is_connected = True
            
            return {
                'success': True,
                'broker': f"{self.config.host}:{self.config.port}"
            }
        except Exception as e:
            self._is_connected = False
            return {'success': False, 'error': str(e)}
    
    async def disconnect(self):
        """断开连接"""
        if self.client:
            try:
                await self.client.__aexit__(None, None, None)
            except:
                pass
            self.client = None
            self._is_connected = False
    
    def is_connected(self) -> bool:
        """检查连接状态"""
        return self._is_connected and self.client is not None
    
    async def subscribe(self, topic: str, qos: int = 0) -> Dict:
        """订阅主题"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接'}
        
        try:
            await self.client.subscribe(topic, qos=qos)
            self.subscribed_topics.append(topic)
            
            return {
                'success': True,
                'topic': topic,
                'qos': qos
            }
        except Exception as e:
            return {
                'success': False,
                'topic': topic,
                'error': str(e)
            }
    
    async def unsubscribe(self, topic: str) -> Dict:
        """取消订阅"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接'}
        
        try:
            await self.client.unsubscribe(topic)
            if topic in self.subscribed_topics:
                self.subscribed_topics.remove(topic)
            
            return {'success': True, 'topic': topic}
        except Exception as e:
            return {'success': False, 'topic': topic, 'error': str(e)}
    
    async def publish(self, topic: str, payload: Any, 
                      qos: int = 0, retain: bool = False) -> Dict:
        """发布消息"""
        if not self.is_connected():
            return {'success': False, 'error': '未连接'}
        
        try:
            # 处理不同类型的 payload
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload)
            elif isinstance(payload, bytes):
                pass
            else:
                payload = str(payload)
            
            published_at = time.time()
            await self.client.publish(topic, payload, qos=qos, retain=retain)
            elapsed = time.time() - published_at
            payload_size = len(payload) if isinstance(payload, bytes) else len(str(payload))
            
            return {
                'success': True,
                'topic': topic,
                'payload_size': payload_size,
                'qos': qos,
                'retain': retain,
                'elapsed_ms': elapsed * 1000,
                'published_at': published_at
            }
        except Exception as e:
            return {
                'success': False,
                'topic': topic,
                'error': str(e)
            }
    
    async def listen(self, timeout: float = 5.0, 
                     callback: Optional[Callable[[MQTTMessage], None]] = None,
                     max_messages: int = 100) -> List[MQTTMessage]:
        """监听消息"""
        if not self.is_connected():
            return []
        
        messages = []
        start_time = time.time()
        
        try:
            async with asyncio.timeout(timeout):
                async for message in self.client.messages:
                    msg = MQTTMessage(
                        topic=str(message.topic),
                        payload=message.payload,
                        qos=message.qos,
                        retain=message.retain,
                        timestamp=time.time()
                    )
                    messages.append(msg)
                    self.received_messages.append(msg)
                    
                    # 限制缓存大小
                    if len(self.received_messages) > 1000:
                        self.received_messages = self.received_messages[-500:]
                    
                    if callback:
                        try:
                            callback(msg)
                        except Exception:
                            pass
                    
                    if len(messages) >= max_messages:
                        break
                        
                    if time.time() - start_time >= timeout:
                        break
        except asyncio.TimeoutError:
            pass
        except Exception as e:
            print(f"监听错误: {e}")
        
        return messages
    
    async def test_pub_sub(self, topic: str, payload: str, timeout: float = 5.0) -> Dict:
        """发布订阅测试"""
        # 先订阅
        sub_result = await self.subscribe(topic)
        if not sub_result['success']:
            return sub_result
        
        # 发布
        pub_result = await self.publish(topic, payload)
        if not pub_result['success']:
            return pub_result
        
        # 监听
        messages = await self.listen(timeout)
        
        # 验证
        received = False
        latency_ms = None
        published_at = pub_result.get('published_at')
        
        for msg in messages:
            if msg.topic == topic:
                try:
                    if msg.payload.decode() == payload:
                        received = True
                        if published_at is not None:
                            latency_ms = (msg.timestamp - published_at) * 1000
                        break
                except:
                    pass
        
        return {
            'success': received,
            'published': payload,
            'received': received,
            'latency_ms': latency_ms,
            'messages_received': len(messages)
        }
    
    async def stress_test(self, topic: str, count: int = 100, 
                          interval: float = 0.01) -> Dict:
        """压力测试"""
        success_count = 0
        fail_count = 0
        latencies = []
        start_time = time.time()
        
        for i in range(count):
            payload = json.dumps({
                'seq': i,
                'timestamp': time.time(),
                'data': f'test_message_{i}'
            })
            
            result = await self.publish(topic, payload)
            
            if result['success']:
                success_count += 1
                latencies.append(result['elapsed_ms'])
            else:
                fail_count += 1
            
            if interval > 0:
                await asyncio.sleep(interval)
        
        total_time = time.time() - start_time
        
        return {
            'total': count,
            'success': success_count,
            'failed': fail_count,
            'success_rate': success_count / count * 100 if count > 0 else 0,
            'avg_latency_ms': sum(latencies) / len(latencies) if latencies else 0,
            'max_latency_ms': max(latencies) if latencies else 0,
            'min_latency_ms': min(latencies) if latencies else 0,
            'throughput_msg_per_sec': count / total_time if total_time > 0 else 0,
            'total_time_seconds': total_time
        }
    
    async def test_qos(self, topic: str, qos_levels: List[int] = [0, 1, 2]) -> Dict:
        """测试 QoS 级别"""
        results = {}
        
        for qos in qos_levels:
            payload = f'qos_test_{qos}_{time.time()}'
            
            # 订阅
            await self.subscribe(topic, qos=qos)
            
            # 发布
            pub_result = await self.publish(topic, payload, qos=qos)
            
            # 监听
            messages = await self.listen(timeout=2.0)
            
            # 验证
            received = any(
                msg.topic == topic and 
                msg.qos >= qos and
                msg.payload.decode() == payload
                for msg in messages
            )
            
            results[f'qos_{qos}'] = {
                'publish_success': pub_result['success'],
                'received': received,
                'latency_ms': pub_result['elapsed_ms']
            }
            
            await self.unsubscribe(topic)
        
        return {
            'success': all(r['received'] for r in results.values()),
            'results': results
        }
    
    async def test_retain(self, topic: str) -> Dict:
        """测试保留消息"""
        payload = f'retain_test_{time.time()}'
        
        # 发布保留消息
        pub_result = await self.publish(topic, payload, retain=True)
        if not pub_result['success']:
            return {'success': False, 'error': '发布失败', 'detail': pub_result}
        
        # 订阅并立即检查
        await self.subscribe(topic)
        messages = await self.listen(timeout=2.0, max_messages=10)
        
        # 验证保留消息
        retain_received = any(
            msg.retain and msg.topic == topic
            for msg in messages
        )
        
        # 清理保留消息（发布空消息）
        await self.publish(topic, '', retain=True)
        await self.unsubscribe(topic)
        
        return {
            'success': retain_received,
            'retain_message_received': retain_received
        }
    
    def get_statistics(self) -> Dict:
        """获取统计信息"""
        if not self.received_messages:
            return {
                'total_messages': 0,
                'topics': {}
            }
        
        topics = {}
        for msg in self.received_messages:
            if msg.topic not in topics:
                topics[msg.topic] = 0
            topics[msg.topic] += 1
        
        return {
            'total_messages': len(self.received_messages),
            'subscribed_topics': self.subscribed_topics,
            'topics': topics
        }
    
    def clear_messages(self):
        """清空消息缓存"""
        self.received_messages.clear()
