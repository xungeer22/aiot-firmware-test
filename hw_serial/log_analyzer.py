import re
from typing import Dict, List, Any, Optional
from collections import Counter
from datetime import datetime
from hw_serial.data_monitor import DataMonitor


class LogAnalyzer:
    """串口日志分析器"""
    
    # 常见日志级别
    LOG_LEVELS = ['DEBUG', 'INFO', 'WARN', 'WARNING', 'ERROR', 'FATAL', 'CRITICAL']
    
    def __init__(self, monitor: DataMonitor):
        self.monitor = monitor
    
    def parse_log_line(self, line: str) -> Dict[str, Any]:
        """解析日志行"""
        patterns = {
            'timestamp': r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d{3})?)\]',
            'level': r'\[(DEBUG|INFO|WARN|WARNING|ERROR|FATAL|CRITICAL)\]',
            'module': r'\[([a-zA-Z_][a-zA-Z0-9_]*)\]',
            'message': r'\]\s*(.+)$'
        }
        
        result = {'raw': line}
        
        for key, pattern in patterns.items():
            match = re.search(pattern, line, re.IGNORECASE if key == 'level' else 0)
            if match:
                if key == 'message':
                    result[key] = match.group(1).strip()
                else:
                    result[key] = match.group(1)
        
        return result
    
    def analyze_error_frequency(self, sample_count: int = 10000) -> Dict[str, int]:
        """分析错误频率"""
        data = self.monitor.get_recent_data(sample_count)
        error_patterns = [r'ERROR', r'FAIL', r'Exception', r'Error', r'CRITICAL', r'FATAL']
        
        errors = Counter()
        for record in data:
            try:
                text = record['raw'].decode('utf-8', errors='ignore')
                for pattern in error_patterns:
                    matches = re.findall(pattern, text, re.IGNORECASE)
                    for match in matches:
                        errors[match.upper()] += 1
            except:
                pass
        
        return dict(errors.most_common())
    
    def search_pattern(self, pattern: str, sample_count: int = 10000) -> List[Dict[str, Any]]:
        """搜索特定模式"""
        data = self.monitor.get_recent_data(sample_count)
        results = []
        
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(pattern), re.IGNORECASE)
        
        for record in data:
            try:
                text = record['raw'].decode('utf-8', errors='ignore')
                if regex.search(text):
                    results.append({
                        'timestamp': record['timestamp'],
                        'match': text.strip(),
                        'hex': record['hex']
                    })
            except:
                pass
        
        return results
    
    def extract_metrics(self, sample_count: int = 1000) -> Dict[str, Any]:
        """提取关键指标"""
        data = self.monitor.get_recent_data(sample_count)
        
        metrics = {
            'total_packets': len(data),
            'total_bytes': sum(r['length'] for r in data),
            'avg_packet_size': 0,
            'time_span_seconds': 0,
            'packets_per_second': 0,
            'bytes_per_second': 0
        }
        
        if data:
            metrics['avg_packet_size'] = metrics['total_bytes'] / metrics['total_packets']
            
            # 计算时间跨度
            try:
                first_time = datetime.fromisoformat(data[0]['timestamp'])
                last_time = datetime.fromisoformat(data[-1]['timestamp'])
                time_span = (last_time - first_time).total_seconds()
                
                metrics['time_span_seconds'] = time_span
                
                if time_span > 0:
                    metrics['packets_per_second'] = metrics['total_packets'] / time_span
                    metrics['bytes_per_second'] = metrics['total_bytes'] / time_span
            except:
                pass
        
        return metrics
    
    def detect_anomalies(self, sample_count: int = 500) -> List[Dict[str, Any]]:
        """检测异常"""
        anomalies = []
        data = self.monitor.get_recent_data(sample_count)
        
        if not data:
            return anomalies
        
        # 计算平均包大小
        avg_size = sum(r['length'] for r in data) / len(data)
        
        # 检测异常大的数据包
        for record in data:
            if record['length'] > avg_size * 3 and avg_size > 0:
                anomalies.append({
                    'type': 'large_packet',
                    'timestamp': record['timestamp'],
                    'size': record['length'],
                    'avg_size': round(avg_size, 2),
                    'ratio': round(record['length'] / avg_size, 2)
                })
        
        # 检测连续错误
        error_count = 0
        error_start = None
        
        for record in data:
            try:
                text = record['raw'].decode('utf-8', errors='ignore')
                if any(level in text.upper() for level in ['ERROR', 'FAIL', 'CRITICAL']):
                    if error_count == 0:
                        error_start = record['timestamp']
                    error_count += 1
                else:
                    if error_count >= 5:
                        anomalies.append({
                            'type': 'consecutive_errors',
                            'count': error_count,
                            'start_time': error_start,
                            'end_time': record['timestamp']
                        })
                    error_count = 0
                    error_start = None
            except:
                pass
        
        # 检测最后一组连续错误
        if error_count >= 5:
            anomalies.append({
                'type': 'consecutive_errors',
                'count': error_count,
                'start_time': error_start,
                'end_time': data[-1]['timestamp'] if data else None
            })
        
        return anomalies
    
    def get_log_summary(self, sample_count: int = 5000) -> Dict[str, Any]:
        """获取日志摘要"""
        data = self.monitor.get_recent_data(sample_count)
        
        summary = {
            'total_lines': len(data),
            'by_level': Counter(),
            'by_module': Counter(),
            'errors': [],
            'warnings': []
        }
        
        for record in data:
            try:
                text = record['raw'].decode('utf-8', errors='ignore')
                parsed = self.parse_log_line(text)
                
                # 统计级别
                if 'level' in parsed:
                    summary['by_level'][parsed['level']] += 1
                
                # 统计模块
                if 'module' in parsed:
                    summary['by_module'][parsed['module']] += 1
                
                # 收集错误和警告
                if parsed.get('level') == 'ERROR':
                    summary['errors'].append({
                        'timestamp': record['timestamp'],
                        'message': parsed.get('message', text)[:200]
                    })
                elif parsed.get('level') in ['WARN', 'WARNING']:
                    summary['warnings'].append({
                        'timestamp': record['timestamp'],
                        'message': parsed.get('message', text)[:200]
                    })
            except:
                pass
        
        summary['by_level'] = dict(summary['by_level'])
        summary['by_module'] = dict(summary['by_module'].most_common(20))
        
        return summary

    def format_recent_for_diagnosis(self, sample_count: int = 200) -> str:
        """
        将最近串口日志格式化为纯文本，便于外部 RAG/LLM 做根因分析（本方法不发起网络请求）。
        可与 CI 中上传的 artifacts 或本地 Ollama/OpenAI 配合使用。
        """
        data = self.monitor.get_recent_data(sample_count)
        lines = []
        for record in data:
            try:
                text = record['raw'].decode('utf-8', errors='replace').strip()
            except Exception:
                text = repr(record.get('raw', b''))
            lines.append(f"{record.get('timestamp', '')}\t{text}")
        return '\n'.join(lines)

    def line_length_zscores(self, sample_count: int = 500) -> List[Dict[str, Any]]:
        """
        基于包长度的简单统计异常（z-score），作为无 ML 依赖的轻量“异常候选”列表，
        可辅助后续 AI/规则引擎筛选，不替代硬件断言。
        """
        data = self.monitor.get_recent_data(sample_count)
        if len(data) < 3:
            return []
        lengths = [r['length'] for r in data]
        mean = sum(lengths) / len(lengths)
        var = sum((x - mean) ** 2 for x in lengths) / len(lengths)
        std = var ** 0.5
        if std < 1e-9:
            return []
        out = []
        for record in data:
            z = abs((record['length'] - mean) / std)
            if z >= 3.0:
                out.append({
                    'timestamp': record['timestamp'],
                    'length': record['length'],
                    'z_score': round(z, 2),
                    'mean_length': round(mean, 2),
                })
        return out
