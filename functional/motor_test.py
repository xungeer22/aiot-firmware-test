import time
from typing import Dict, List, Any
from hw_serial.command_sender import CommandSender, Command, CommandType


class MotorTester:
    """电机控制测试"""
    
    def __init__(self, cmd_sender: CommandSender):
        self.cmd_sender = cmd_sender
        self.motor_states: Dict[int, Dict] = {}
    
    def set_speed(self, motor_id: int, speed: int, timeout: float = 2.0) -> Dict[str, Any]:
        """设置电机速度
        
        Args:
            motor_id: 电机 ID
            speed: 速度值 (0-65535)
            timeout: 超时时间
        """
        cmd = Command(
            cmd_type=CommandType.CONTROL,
            payload=bytes([
                0x01,  # 子命令：设置速度
                motor_id,
                (speed >> 8) & 0xFF,
                speed & 0xFF
            ]),
            timeout=timeout,
            description=f'Set motor {motor_id} speed to {speed}'
        )
        
        result = self.cmd_sender.send(cmd)
        
        # 更新状态
        if result['success']:
            self.motor_states[motor_id] = {
                'speed': speed,
                'state': 'running' if speed > 0 else 'stopped',
                'timestamp': time.time()
            }
        
        return result
    
    def get_speed(self, motor_id: int, timeout: float = 2.0) -> Dict[str, Any]:
        """获取当前速度"""
        cmd = Command(
            cmd_type=CommandType.QUERY,
            payload=bytes([0x02, motor_id]),
            timeout=timeout,
            description=f'Query motor {motor_id} speed'
        )
        
        result = self.cmd_sender.send(cmd)
        
        if result['success'] and result.get('parsed'):
            parsed = result['parsed']
            if parsed.get('valid') and parsed.get('payload'):
                try:
                    payload = parsed['payload']
                    if len(payload) >= 2:
                        speed = int.from_bytes(payload[0:2], 'big')
                        return {
                            'success': True,
                            'motor_id': motor_id,
                            'speed': speed
                        }
                except Exception as e:
                    return {'success': False, 'motor_id': motor_id, 'error': str(e)}
        
        return {'success': False, 'motor_id': motor_id, 'error': 'parse_failed'}
    
    def stop(self, motor_id: int) -> Dict[str, Any]:
        """停止电机"""
        return self.set_speed(motor_id, 0)
    
    def stop_all(self, motor_ids: List[int] = None) -> List[Dict]:
        """停止所有电机"""
        if motor_ids is None:
            motor_ids = list(self.motor_states.keys())
        
        results = []
        for mid in motor_ids:
            results.append(self.stop(mid))
        return results
    
    def test_speed_control(self, motor_id: int, target_speed: int, 
                           tolerance: int = 5,
                           settle_time: float = 0.5) -> Dict[str, Any]:
        """测试速度控制精度"""
        # 设置速度
        set_result = self.set_speed(motor_id, target_speed)
        if not set_result['success']:
            return {'success': False, 'error': '设置速度失败', 'detail': set_result}
        
        # 等待稳定
        time.sleep(settle_time)
        
        # 读取实际速度
        actual_result = self.get_speed(motor_id)
        if not actual_result['success']:
            self.stop(motor_id)
            return {'success': False, 'error': '读取速度失败', 'detail': actual_result}
        
        actual_speed = actual_result['speed']
        error = abs(actual_speed - target_speed)
        
        # 停止电机
        self.stop(motor_id)
        
        return {
            'success': error <= tolerance,
            'motor_id': motor_id,
            'target': target_speed,
            'actual': actual_speed,
            'error': error,
            'tolerance': tolerance,
            'error_percent': (error / target_speed * 100) if target_speed > 0 else 0
        }
    
    def test_speed_range(self, motor_id: int, 
                         speeds: List[int] = None,
                         tolerance: int = 5) -> Dict[str, Any]:
        """测试速度范围"""
        if speeds is None:
            speeds = [0, 500, 1000, 2000, 3000, 5000]
        
        results = []
        success_count = 0
        
        for speed in speeds:
            result = self.test_speed_control(motor_id, speed, tolerance)
            results.append({
                'target': speed,
                'actual': result.get('actual'),
                'success': result['success'],
                'error': result.get('error', 0)
            })
            if result['success']:
                success_count += 1
            time.sleep(0.5)
        
        self.stop(motor_id)
        
        return {
            'success': success_count == len(speeds),
            'motor_id': motor_id,
            'total': len(speeds),
            'passed': success_count,
            'success_rate': success_count / len(speeds) * 100,
            'details': results
        }
    
    def test_acceleration(self, motor_id: int, 
                          from_speed: int, to_speed: int,
                          expected_time_ms: int,
                          tolerance_percent: float = 20.0) -> Dict[str, Any]:
        """测试加速性能"""
        self.set_speed(motor_id, from_speed)
        time.sleep(0.5)
        
        start_time = time.time()
        self.set_speed(motor_id, to_speed)
        
        # 轮询等待达到目标速度
        timeout = expected_time_ms * 3 / 1000
        while True:
            result = self.get_speed(motor_id)
            if result['success']:
                if abs(result['speed'] - to_speed) <= to_speed * 0.05:
                    elapsed_ms = (time.time() - start_time) * 1000
                    break
            if (time.time() - start_time) * 1000 > expected_time_ms * 2:
                elapsed_ms = (time.time() - start_time) * 1000
                break
            time.sleep(0.01)
        
        self.stop(motor_id)
        
        variance_percent = abs(elapsed_ms - expected_time_ms) / expected_time_ms * 100
        
        return {
            'success': variance_percent <= tolerance_percent,
            'motor_id': motor_id,
            'from_speed': from_speed,
            'to_speed': to_speed,
            'expected_ms': expected_time_ms,
            'actual_ms': round(elapsed_ms, 2),
            'variance_percent': round(variance_percent, 2),
            'tolerance_percent': tolerance_percent
        }
    
    def test_overcurrent_protection(self, motor_id: int, 
                                    test_speed: int = 10000,
                                    expected_trigger_time_ms: int = 1000) -> Dict[str, Any]:
        """测试过流保护（需要硬件配合或外部阻塞）"""
        # 设置高速
        self.set_speed(motor_id, test_speed)
        
        # 监测保护触发
        start_time = time.time()
        protection_triggered = False
        trigger_time_ms = 0
        
        while (time.time() - start_time) * 1000 < expected_trigger_time_ms * 2:
            result = self.get_speed(motor_id)
            if result['success']:
                if result['speed'] < test_speed * 0.5:
                    protection_triggered = True
                    trigger_time_ms = (time.time() - start_time) * 1000
                    break
            time.sleep(0.05)
        
        self.stop(motor_id)
        
        return {
            'success': protection_triggered,
            'motor_id': motor_id,
            'test_speed': test_speed,
            'protection_triggered': protection_triggered,
            'trigger_time_ms': round(trigger_time_ms, 2) if protection_triggered else None,
            'expected_trigger_time_ms': expected_trigger_time_ms
        }
    
    def test_running_duration(self, motor_id: int, 
                              speed: int, 
                              duration_seconds: int,
                              sample_interval: float = 0.5,
                              stability_threshold: float = 0.1) -> Dict[str, Any]:
        """测试持续运行稳定性"""
        self.set_speed(motor_id, speed)
        
        samples = []
        errors = 0
        start_time = time.time()
        
        while time.time() - start_time < duration_seconds:
            result = self.get_speed(motor_id)
            
            if result['success']:
                samples.append({
                    'speed': result['speed'],
                    'timestamp': time.time(),
                    'deviation': abs(result['speed'] - speed) / speed if speed > 0 else 0
                })
                
                if abs(result['speed'] - speed) > speed * stability_threshold:
                    errors += 1
            else:
                errors += 1
            
            time.sleep(sample_interval)
        
        self.stop(motor_id)
        
        reliability = (len(samples) - errors) / len(samples) * 100 if samples else 0
        
        return {
            'success': errors == 0,
            'motor_id': motor_id,
            'target_speed': speed,
            'duration_seconds': duration_seconds,
            'samples': len(samples),
            'errors': errors,
            'reliability': round(reliability, 2),
            'stability_threshold': stability_threshold,
            'max_deviation': max(s['deviation'] for s in samples) if samples else 0,
            'avg_deviation': sum(s['deviation'] for s in samples) / len(samples) if samples else 0
        }
    
    def test_direction_control(self, motor_id: int, 
                               forward_speed: int = 1000,
                               reverse_speed: int = -1000) -> Dict[str, Any]:
        """测试方向控制（假设负值表示反转）"""
        results = {
            'forward': None,
            'reverse': None
        }
        
        # 正转测试
        fwd_result = self.test_speed_control(motor_id, forward_speed)
        results['forward'] = {
            'target': forward_speed,
            'actual': fwd_result.get('actual'),
            'success': fwd_result['success']
        }
        
        time.sleep(0.5)
        
        # 反转测试
        rev_result = self.test_speed_control(motor_id, abs(reverse_speed))
        results['reverse'] = {
            'target': reverse_speed,
            'actual': rev_result.get('actual'),
            'success': rev_result['success']
        }
        
        self.stop(motor_id)
        
        return {
            'success': results['forward']['success'] and results['reverse']['success'],
            'motor_id': motor_id,
            'results': results
        }
    
    def stress_test(self, motor_id: int, 
                    cycles: int = 50,
                    speeds: List[int] = None) -> Dict[str, Any]:
        """电机压力测试"""
        if speeds is None:
            speeds = [0, 1000, 2000, 1000, 0]
        
        results = []
        success_count = 0
        errors = []
        
        for cycle in range(cycles):
            for speed in speeds:
                result = self.set_speed(motor_id, speed)
                
                if result['success']:
                    success_count += 1
                else:
                    errors.append({
                        'cycle': cycle,
                        'speed': speed,
                        'error': result.get('error')
                    })
                
                time.sleep(0.1)
        
        self.stop(motor_id)
        
        total_commands = cycles * len(speeds)
        
        return {
            'success': len(errors) == 0,
            'motor_id': motor_id,
            'cycles': cycles,
            'total_commands': total_commands,
            'successful': success_count,
            'failed': len(errors),
            'success_rate': success_count / total_commands * 100,
            'errors': errors[:20]  # 只保留前20个错误
        }
    
    def get_state(self, motor_id: int) -> Dict[str, Any]:
        """获取电机状态"""
        return self.motor_states.get(motor_id, {'state': 'unknown'})
