import subprocess
import time
import re
import platform
import os
import tempfile
from typing import Dict, List, Optional
from dataclasses import dataclass


@dataclass
class WiFiNetwork:
    """WiFi 网络信息"""
    ssid: str
    signal: int
    security: str
    channel: int
    bssid: str = ""


class WiFiTester:
    """WiFi 协议测试（支持 Linux/macOS/Windows）"""
    
    def __init__(self, interface: str = 'wlan0'):
        self.interface = interface
        self.system = platform.system()
        
    def scan_networks(self) -> List[WiFiNetwork]:
        """扫描可用网络"""
        if self.system == 'Linux':
            return self._scan_linux()
        elif self.system == 'Darwin':
            return self._scan_macos()
        elif self.system == 'Windows':
            return self._scan_windows()
        else:
            print(f"不支持的系统: {self.system}")
            return []
    
    def _scan_linux(self) -> List[WiFiNetwork]:
        """Linux 扫描（使用 nmcli）"""
        try:
            result = subprocess.run(
                ['nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY,CHAN,BSSID', 'dev', 'wifi', 'list'],
                capture_output=True, text=True, timeout=10
            )
            
            networks = []
            for line in result.stdout.strip().split('\n'):
                parts = line.split(':')
                if len(parts) >= 4 and parts[0]:
                    networks.append(WiFiNetwork(
                        ssid=parts[0],
                        signal=int(parts[1]) if parts[1].isdigit() else 0,
                        security=parts[2] if len(parts) > 2 else '',
                        channel=int(parts[3]) if parts[3].isdigit() else 0,
                        bssid=parts[4] if len(parts) > 4 else ''
                    ))
            return networks
        except Exception as e:
            print(f"扫描失败: {e}")
            return []
    
    def _scan_macos(self) -> List[WiFiNetwork]:
        """macOS 扫描"""
        try:
            result = subprocess.run(
                ['/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport', '-s'],
                capture_output=True, text=True, timeout=10
            )
            
            networks = []
            lines = result.stdout.strip().split('\n')[1:]  # 跳过表头
            
            for line in lines:
                if line.strip():
                    parts = line.split()
                    if len(parts) >= 7:
                        networks.append(WiFiNetwork(
                            ssid=parts[0],
                            signal=int(parts[2]) if parts[2].lstrip('-').isdigit() else 0,
                            security=parts[-1],
                            channel=int(parts[3]) if parts[3].isdigit() else 0
                        ))
            return networks
        except Exception as e:
            print(f"扫描失败: {e}")
            return []
    
    def _scan_windows(self) -> List[WiFiNetwork]:
        """Windows 扫描"""
        try:
            result = subprocess.run(
                ['netsh', 'wlan', 'show', 'networks', 'mode=bssid'],
                capture_output=True, text=True, timeout=10,
                encoding='utf-8', errors='ignore'
            )
            
            networks = []
            current_ssid = None
            
            for line in result.stdout.split('\n'):
                line = line.strip()
                if line.startswith('SSID'):
                    current_ssid = line.split(':')[-1].strip()
                elif '信号' in line or 'Signal' in line:
                    signal = int(line.split(':')[-1].strip().replace('%', ''))
                    if current_ssid:
                        networks.append(WiFiNetwork(
                            ssid=current_ssid,
                            signal=signal,
                            security='',
                            channel=0
                        ))
                        current_ssid = None
            
            return networks
        except Exception as e:
            print(f"扫描失败: {e}")
            return []
    
    def connect(self, ssid: str, password: str, timeout: int = 30) -> Dict:
        """连接 WiFi"""
        start_time = time.time()
        
        if self.system == 'Linux':
            return self._connect_linux(ssid, password, timeout, start_time)
        elif self.system == 'Windows':
            return self._connect_windows(ssid, password, timeout, start_time)
        else:
            return {'success': False, 'error': f'不支持的系统: {self.system}'}
    
    def _connect_linux(self, ssid: str, password: str, timeout: int, start_time: float) -> Dict:
        """Linux 连接"""
        try:
            subprocess.run(['nmcli', 'dev', 'disconnect', self.interface], 
                          capture_output=True, timeout=5)
            time.sleep(1)
            
            result = subprocess.run(
                ['nmcli', 'dev', 'wifi', 'connect', ssid, 'password', password],
                capture_output=True, text=True, timeout=timeout
            )
            
            elapsed = time.time() - start_time
            
            return {
                'success': result.returncode == 0,
                'ssid': ssid,
                'elapsed_seconds': elapsed,
                'message': result.stdout or result.stderr
            }
        except subprocess.TimeoutExpired:
            return {'success': False, 'ssid': ssid, 'error': '连接超时'}
        except Exception as e:
            return {'success': False, 'ssid': ssid, 'error': str(e)}
    
    def _connect_windows(self, ssid: str, password: str, timeout: int, start_time: float) -> Dict:
        """Windows 连接"""
        profile_path = None
        try:
            # 创建配置文件
            profile = f"""<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
    <name>{ssid}</name>
    <SSIDConfig>
        <SSID>
            <name>{ssid}</name>
        </SSID>
    </SSIDConfig>
    <connectionType>ESS</connectionType>
    <connectionMode>auto</connectionMode>
    <MSM>
        <security>
            <authEncryption>
                <authentication>WPA2PSK</authentication>
                <encryption>AES</encryption>
                <useOneX>false</useOneX>
            </authEncryption>
            <sharedKey>
                <keyType>passPhrase</keyType>
                <protected>false</protected>
                <keyMaterial>{password}</keyMaterial>
            </sharedKey>
        </security>
            </MSM>
</WLANProfile>"""

            with tempfile.NamedTemporaryFile(
                mode='w',
                suffix='.xml',
                prefix='wifi_profile_',
                delete=False,
                encoding='utf-8',
            ) as f:
                f.write(profile)
                profile_path = f.name

            # 添加配置文件
            add_result = subprocess.run(
                ['netsh', 'wlan', 'add', 'profile', f'filename={profile_path}'],
                capture_output=True,
                text=True,
                timeout=10,
                encoding='utf-8', errors='ignore'
            )
            if add_result.returncode != 0:
                return {
                    'success': False,
                    'ssid': ssid,
                    'error': 'PROFILE_ADD_FAILED',
                    'message': add_result.stderr or add_result.stdout,
                }

            # 发起连接
            connect_result = subprocess.run(
                ['netsh', 'wlan', 'connect', f'name={ssid}'],
                capture_output=True,
                text=True,
                timeout=min(timeout, 15),
                encoding='utf-8',
                errors='ignore',
            )

            deadline = start_time + timeout
            connected = False
            last_info = {}
            while time.time() < deadline:
                info = self._get_info_windows()
                last_info = info
                if info.get('connected') and info.get('ssid') == ssid:
                    connected = True
                    break
                time.sleep(1.0)

            elapsed = time.time() - start_time

            if connected:
                return {
                    'success': True,
                    'ssid': ssid,
                    'elapsed_seconds': elapsed,
                    'message': connect_result.stdout,
                }

            return {
                'success': False,
                'ssid': ssid,
                'error': 'CONNECT_TIMEOUT',
                'elapsed_seconds': elapsed,
                'message': connect_result.stdout or connect_result.stderr,
                'connection_info': last_info,
            }
        except subprocess.TimeoutExpired:
            return {'success': False, 'ssid': ssid, 'error': 'CONNECT_TIMEOUT'}
        except Exception as e:
            return {'success': False, 'ssid': ssid, 'error': str(e)}
        finally:
            if profile_path and os.path.exists(profile_path):
                try:
                    os.remove(profile_path)
                except OSError:
                    pass
    
    def disconnect(self) -> bool:
        """断开连接"""
        try:
            if self.system == 'Linux':
                result = subprocess.run(
                    ['nmcli', 'dev', 'disconnect', self.interface],
                    capture_output=True, timeout=10
                )
            elif self.system == 'Windows':
                result = subprocess.run(
                    ['netsh', 'wlan', 'disconnect'],
                    capture_output=True, timeout=10
                )
            else:
                return False
            
            return result.returncode == 0
        except:
            return False
    
    def get_connection_info(self) -> Dict:
        """获取当前连接信息"""
        if self.system == 'Linux':
            return self._get_info_linux()
        elif self.system == 'Windows':
            return self._get_info_windows()
        else:
            return {'connected': False, 'error': '不支持的系统'}
    
    def _get_info_linux(self) -> Dict:
        """Linux 获取连接信息"""
        try:
            result = subprocess.run(
                ['nmcli', '-t', '-f', 'ACTIVE,SSID,SIGNAL,BSSID', 'dev', 'wifi', 'list'],
                capture_output=True, text=True, timeout=10
            )
            
            for line in result.stdout.strip().split('\n'):
                if line.startswith('yes:'):
                    parts = line.split(':')
                    return {
                        'connected': True,
                        'ssid': parts[1],
                        'signal': int(parts[2]) if parts[2].isdigit() else 0,
                        'bssid': parts[3] if len(parts) > 3 else ''
                    }
            
            return {'connected': False}
        except Exception as e:
            return {'connected': False, 'error': str(e)}
    
    def _get_info_windows(self) -> Dict:
        """Windows 获取连接信息"""
        try:
            result = subprocess.run(
                ['netsh', 'wlan', 'show', 'interfaces'],
                capture_output=True, text=True, timeout=10,
                encoding='utf-8', errors='ignore'
            )
            
            info = {'connected': False}
            
            for line in result.stdout.split('\n'):
                line = line.strip()
                if '状态' in line or 'State' in line:
                    if 'connected' in line.lower() or '已连接' in line:
                        info['connected'] = True
                elif 'SSID' in line and 'BSSID' not in line:
                    info['ssid'] = line.split(':')[-1].strip()
                elif '信号' in line or 'Signal' in line:
                    signal_str = line.split(':')[-1].strip().replace('%', '')
                    info['signal'] = int(signal_str) if signal_str.isdigit() else 0
            
            return info
        except Exception as e:
            return {'connected': False, 'error': str(e)}
    
    def test_reconnect(self, ssid: str, password: str, count: int = 10) -> Dict:
        """重连测试"""
        results = []
        success_count = 0
        
        for i in range(count):
            self.disconnect()
            time.sleep(2)
            
            result = self.connect(ssid, password)
            results.append(result)
            
            if result['success']:
                success_count += 1
            time.sleep(1)
        
        return {
            'total': count,
            'success': success_count,
            'success_rate': success_count / count * 100,
            'details': results
        }
    
    def ping_test(self, host: str = '8.8.8.8', count: int = 10) -> Dict:
        """网络连通性测试"""
        try:
            param = '-n' if self.system == 'Windows' else '-c'
            result = subprocess.run(
                ['ping', param, str(count), host],
                capture_output=True, text=True, timeout=30
            )
            
            # 解析结果
            if self.system == 'Windows':
                loss_match = re.search(r'(\d+)%.*丢失', result.stdout)
                rtt_match = re.search(r'平均 = (\d+)ms', result.stdout)
            else:
                loss_match = re.search(r'(\d+)% packet loss', result.stdout)
                rtt_match = re.search(r'rtt min/avg/max/mdev = [\d.]+/([\d.]+)', result.stdout)
            
            return {
                'success': result.returncode == 0,
                'packet_loss_percent': int(loss_match.group(1)) if loss_match else 100,
                'avg_rtt_ms': float(rtt_match.group(1)) if rtt_match else 0,
                'output': result.stdout
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def test_signal_strength(self) -> Dict:
        """测试信号强度"""
        info = self.get_connection_info()
        
        if not info.get('connected'):
            return {'success': False, 'error': '未连接'}
        
        signal = info.get('signal', 0)
        
        return {
            'success': True,
            'signal': signal,
            'quality': self._get_signal_quality(signal)
        }
    
    def _get_signal_quality(self, signal: int) -> str:
        """获取信号质量描述"""
        if signal >= 80:
            return 'excellent'
        elif signal >= 60:
            return 'good'
        elif signal >= 40:
            return 'fair'
        elif signal >= 20:
            return 'weak'
        else:
            return 'very_weak'
