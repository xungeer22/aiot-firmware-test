import json
import os
import threading
import time
import tracemalloc
from collections import deque
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Deque, Dict, List, Optional


@dataclass
class MemorySample:
    timestamp: float
    rss_bytes: int
    traced_current_bytes: int
    traced_peak_bytes: int


def _get_process_rss_bytes() -> int:
    # Linux: 直接读取 /proc/self/status。
    if os.path.exists("/proc/self/status"):
        try:
            with open("/proc/self/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].isdigit():
                            return int(parts[1]) * 1024
        except OSError:
            pass

    # Windows: 使用 WinAPI 查询进程工作集大小。
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.wintypes.DWORD),
                    ("PageFaultCount", ctypes.wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            psapi = ctypes.WinDLL("Psapi.dll")
            kernel32 = ctypes.WinDLL("Kernel32.dll")
            GetCurrentProcess = kernel32.GetCurrentProcess
            GetCurrentProcess.restype = ctypes.wintypes.HANDLE
            GetProcessMemoryInfo = psapi.GetProcessMemoryInfo

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            ok = GetProcessMemoryInfo(
                GetCurrentProcess(),
                ctypes.byref(counters),
                counters.cb,
            )
            if ok:
                return int(counters.WorkingSetSize)
        except Exception:
            pass

    # 回退：仅返回 tracemalloc 当前值（若已开启）。
    if tracemalloc.is_tracing():
        current, _ = tracemalloc.get_traced_memory()
        return int(current)
    return 0


def _linear_regression_slope(xs: List[float], ys: List[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    x_bar = mean(xs)
    y_bar = mean(ys)
    den = sum((x - x_bar) ** 2 for x in xs)
    if den <= 1e-12:
        return 0.0
    num = sum((x - x_bar) * (y - y_bar) for x, y in zip(xs, ys))
    return num / den


class MemoryMonitor:
    """进程内存监控器（RSS + tracemalloc）。"""

    def __init__(
        self,
        sample_interval_sec: float = 1.0,
        max_samples: int = 10000,
        enable_tracemalloc: bool = True,
    ):
        self.sample_interval_sec = max(0.05, float(sample_interval_sec))
        self.max_samples = max(10, int(max_samples))
        self.enable_tracemalloc = bool(enable_tracemalloc)

        self._samples: Deque[MemorySample] = deque(maxlen=self.max_samples)
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._running:
            return
        if self.enable_tracemalloc and not tracemalloc.is_tracing():
            tracemalloc.start()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def is_running(self) -> bool:
        return self._running

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()
        if self.enable_tracemalloc and tracemalloc.is_tracing():
            tracemalloc.reset_peak()

    def sample_once(self) -> MemorySample:
        rss = _get_process_rss_bytes()
        if tracemalloc.is_tracing():
            traced_current, traced_peak = tracemalloc.get_traced_memory()
        else:
            traced_current, traced_peak = 0, 0
        sample = MemorySample(
            timestamp=time.time(),
            rss_bytes=int(rss),
            traced_current_bytes=int(traced_current),
            traced_peak_bytes=int(traced_peak),
        )
        with self._lock:
            self._samples.append(sample)
        return sample

    def get_samples(self, count: Optional[int] = None) -> List[MemorySample]:
        with self._lock:
            data = list(self._samples)
        if count is None:
            return data
        return data[-max(0, int(count)) :]

    def get_summary(self) -> Dict:
        samples = self.get_samples()
        if not samples:
            return {
                "sample_count": 0,
                "rss_min_bytes": 0,
                "rss_max_bytes": 0,
                "rss_avg_bytes": 0,
                "rss_growth_bytes": 0,
                "traced_peak_bytes": 0,
                "duration_seconds": 0,
            }

        rss_values = [s.rss_bytes for s in samples]
        trace_peaks = [s.traced_peak_bytes for s in samples]
        duration = max(0.0, samples[-1].timestamp - samples[0].timestamp)
        return {
            "sample_count": len(samples),
            "rss_min_bytes": min(rss_values),
            "rss_max_bytes": max(rss_values),
            "rss_avg_bytes": int(mean(rss_values)),
            "rss_growth_bytes": rss_values[-1] - rss_values[0],
            "traced_peak_bytes": max(trace_peaks),
            "duration_seconds": round(duration, 3),
        }

    def detect_leak(
        self,
        threshold_bytes_per_min: int = 1 * 1024 * 1024,
        min_samples: int = 10,
    ) -> Dict:
        samples = self.get_samples()
        if len(samples) < min_samples:
            return {
                "suspected_leak": False,
                "reason": "insufficient_samples",
                "sample_count": len(samples),
                "slope_bytes_per_min": 0,
            }

        t0 = samples[0].timestamp
        xs = [s.timestamp - t0 for s in samples]
        ys = [float(s.rss_bytes) for s in samples]
        slope_bps = _linear_regression_slope(xs, ys)
        slope_bpm = slope_bps * 60.0
        return {
            "suspected_leak": slope_bpm >= threshold_bytes_per_min,
            "sample_count": len(samples),
            "threshold_bytes_per_min": int(threshold_bytes_per_min),
            "slope_bytes_per_min": int(slope_bpm),
        }

    def export_json(self, output_path: str) -> Dict:
        payload = {
            "summary": self.get_summary(),
            "samples": [asdict(s) for s in self.get_samples()],
        }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return {"success": True, "output_path": output_path, "sample_count": len(payload["samples"])}

    def _run_loop(self) -> None:
        while self._running:
            self.sample_once()
            time.sleep(self.sample_interval_sec)
