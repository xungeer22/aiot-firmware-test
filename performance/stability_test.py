import json
import os
import threading
import time
from dataclasses import dataclass
from statistics import mean
from typing import Any, Callable, Dict, List, Optional

from performance.memory_monitor import MemoryMonitor


@dataclass
class StabilityConfig:
    duration_seconds: int = 3600
    interval_seconds: float = 1.0
    scenario_timeout_sec: float = 15.0
    max_failure_rate: float = 0.05
    leak_threshold_bytes_per_min: int = 1 * 1024 * 1024
    min_memory_samples: int = 10
    max_consecutive_failures: int = 20
    error_examples_limit: int = 30
    checkpoint_file: str = ''
    checkpoint_every: int = 20
    resume_from_checkpoint: bool = True


def _invoke_with_timeout(
    scenario: Callable[..., Any],
    timeout_sec: float,
    *args,
    **kwargs,
) -> Dict[str, Any]:
    container: Dict[str, Any] = {}

    def runner() -> None:
        try:
            container["value"] = scenario(*args, **kwargs)
        except Exception as exc:
            container["error"] = str(exc)

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join(timeout=max(0.01, timeout_sec))

    if t.is_alive():
        return {"success": False, "error": "timeout"}
    if "error" in container:
        return {"success": False, "error": container["error"]}

    value = container.get("value")
    if isinstance(value, dict):
        return {
            "success": bool(value.get("success", True)),
            "value": value,
            "error": value.get("error"),
        }
    if isinstance(value, bool):
        return {"success": value, "value": value, "error": None if value else "returned_false"}
    return {"success": True, "value": value, "error": None}


def _load_checkpoint(checkpoint_file: str) -> Dict[str, Any]:
    path = str(checkpoint_file or '').strip()
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_checkpoint(checkpoint_file: str, payload: Dict[str, Any]) -> None:
    path = str(checkpoint_file or '').strip()
    if not path:
        return
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f'{path}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class StabilityTester:
    """稳定性测试执行器：按持续时长反复执行场景并监控失败率与内存趋势。"""

    def __init__(self, memory_monitor: Optional[MemoryMonitor] = None):
        self.memory_monitor = memory_monitor or MemoryMonitor(sample_interval_sec=1.0, max_samples=20000)

    def run(
        self,
        scenario: Callable[..., Any],
        config: Optional[StabilityConfig] = None,
        *args,
        **kwargs,
    ) -> Dict[str, Any]:
        cfg = config or StabilityConfig()
        duration = max(1, int(cfg.duration_seconds))
        interval = max(0.05, float(cfg.interval_seconds))
        checkpoint_file = str(cfg.checkpoint_file or '').strip()
        checkpoint_every = max(1, int(cfg.checkpoint_every))

        self.memory_monitor.reset()
        self.memory_monitor.start()

        total = 0
        success = 0
        failures = 0
        consecutive_failures = 0
        max_consecutive_failures = 0
        latencies_ms: List[float] = []
        errors: List[Dict[str, Any]] = []
        stopped_early = False
        stop_reason = ''
        resumed_from_checkpoint = False
        previous_elapsed = 0.0

        if checkpoint_file and cfg.resume_from_checkpoint:
            ckpt = _load_checkpoint(checkpoint_file)
            if ckpt and not bool(ckpt.get('completed')):
                resumed_from_checkpoint = True
                total = max(0, int(ckpt.get('total_iterations', 0)))
                success = max(0, int(ckpt.get('success_count', 0)))
                failures = max(0, int(ckpt.get('fail_count', 0)))
                consecutive_failures = max(0, int(ckpt.get('consecutive_failures', 0)))
                max_consecutive_failures = max(0, int(ckpt.get('max_consecutive_failures', 0)))
                previous_elapsed = max(0.0, float(ckpt.get('elapsed_seconds', 0.0)))
                for v in ckpt.get('latencies_ms', []):
                    try:
                        latencies_ms.append(float(v))
                    except (TypeError, ValueError):
                        continue
                raw_examples = ckpt.get('error_examples', [])
                if isinstance(raw_examples, list):
                    errors = [x for x in raw_examples if isinstance(x, dict)][: cfg.error_examples_limit]

        start_ts = time.time()
        completed_since_checkpoint = 0

        def save_checkpoint(completed: bool = False) -> None:
            if not checkpoint_file:
                return
            payload = {
                'completed': bool(completed),
                'duration_seconds': duration,
                'elapsed_seconds': round(previous_elapsed + max(0.0, time.time() - start_ts), 6),
                'total_iterations': total,
                'success_count': success,
                'fail_count': failures,
                'consecutive_failures': consecutive_failures,
                'max_consecutive_failures': max_consecutive_failures,
                'latencies_ms': [round(v, 6) for v in latencies_ms],
                'error_examples': errors[: cfg.error_examples_limit],
                'updated_at': round(time.time(), 3),
            }
            _save_checkpoint(checkpoint_file, payload)

        while previous_elapsed + (time.time() - start_ts) < duration:
            one_start = time.perf_counter()
            result = _invoke_with_timeout(scenario, cfg.scenario_timeout_sec, *args, **kwargs)
            elapsed_ms = (time.perf_counter() - one_start) * 1000.0

            total += 1
            latencies_ms.append(elapsed_ms)
            completed_since_checkpoint += 1

            if result["success"]:
                success += 1
                consecutive_failures = 0
            else:
                failures += 1
                consecutive_failures += 1
                max_consecutive_failures = max(max_consecutive_failures, consecutive_failures)
                err = result.get("error") or "unknown_error"
                if len(errors) < cfg.error_examples_limit:
                    errors.append(
                        {
                            "iteration": total,
                            "error": err,
                            "latency_ms": round(elapsed_ms, 2),
                            "timestamp": round(time.time(), 3),
                        }
                    )

                if consecutive_failures >= cfg.max_consecutive_failures:
                    stopped_early = True
                    stop_reason = "too_many_consecutive_failures"
                    break

            if completed_since_checkpoint >= checkpoint_every:
                save_checkpoint(completed=False)
                completed_since_checkpoint = 0

            remaining = interval - (time.perf_counter() - one_start)
            if remaining > 0:
                time.sleep(remaining)

        self.memory_monitor.stop()
        run_elapsed = max(0.001, previous_elapsed + (time.time() - start_ts))
        failure_rate = (failures / total) if total else 1.0
        leak = self.memory_monitor.detect_leak(
            threshold_bytes_per_min=cfg.leak_threshold_bytes_per_min,
            min_samples=cfg.min_memory_samples,
        )
        memory_summary = self.memory_monitor.get_summary()

        is_success = (
            total > 0
            and failure_rate <= cfg.max_failure_rate
            and not leak.get("suspected_leak", False)
            and not stopped_early
        )

        save_checkpoint(completed=(not stopped_early and run_elapsed >= duration))

        return {
            "success": is_success,
            "total_iterations": total,
            "success_count": success,
            "fail_count": failures,
            "failure_rate": round(failure_rate, 4),
            "max_allowed_failure_rate": cfg.max_failure_rate,
            "max_consecutive_failures": max_consecutive_failures,
            "stopped_early": stopped_early,
            "stop_reason": stop_reason,
            "avg_latency_ms": round(mean(latencies_ms), 3) if latencies_ms else 0.0,
            "max_latency_ms": round(max(latencies_ms), 3) if latencies_ms else 0.0,
            "min_latency_ms": round(min(latencies_ms), 3) if latencies_ms else 0.0,
            "elapsed_seconds": round(run_elapsed, 3),
            "iterations_per_sec": round(total / run_elapsed, 3),
            "memory_summary": memory_summary,
            "leak_detection": leak,
            "error_examples": errors,
            "resumed_from_checkpoint": resumed_from_checkpoint,
            "checkpoint_file": checkpoint_file,
        }
