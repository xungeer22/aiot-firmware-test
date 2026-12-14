import json
import os
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from statistics import mean
from typing import Any, Callable, Dict, List, Optional

from performance.memory_monitor import MemoryMonitor


@dataclass
class StressConfig:
    iterations: int = 200
    concurrency: int = 4
    timeout_sec: float = 10.0
    submit_interval_sec: float = 0.0
    fail_fast: bool = False
    error_examples_limit: int = 20
    checkpoint_file: str = ''
    checkpoint_every: int = 20
    resume_from_checkpoint: bool = True


def _invoke_with_timeout(
    workload: Callable[..., Any],
    timeout_sec: float,
    *args,
    **kwargs,
) -> Dict[str, Any]:
    container: Dict[str, Any] = {}

    def runner() -> None:
        try:
            container["value"] = workload(*args, **kwargs)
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


def _percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    q = min(1.0, max(0.0, q))
    idx = int((len(sorted_vals) - 1) * q)
    return float(sorted_vals[idx])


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


class StressRunner:
    """通用压力执行器：并发执行 workload 并输出吞吐与延迟指标。"""

    def __init__(self, memory_monitor: Optional[MemoryMonitor] = None):
        self.memory_monitor = memory_monitor

    def run(
        self,
        workload: Callable[..., Any],
        config: Optional[StressConfig] = None,
        *args,
        **kwargs,
    ) -> Dict[str, Any]:
        cfg = config or StressConfig()
        iterations = max(1, int(cfg.iterations))
        concurrency = max(1, int(cfg.concurrency))
        checkpoint_file = str(cfg.checkpoint_file or '').strip()
        checkpoint_every = max(1, int(cfg.checkpoint_every))

        latencies_ms: List[float] = []
        success_count = 0
        fail_count = 0
        error_counter: Counter = Counter()
        errors: List[Dict[str, Any]] = []
        resumed_from_checkpoint = False
        previous_elapsed = 0.0
        next_idx = 0

        if checkpoint_file and cfg.resume_from_checkpoint:
            ckpt = _load_checkpoint(checkpoint_file)
            if ckpt and not bool(ckpt.get('completed')):
                resumed_from_checkpoint = True
                next_idx = max(0, min(iterations, int(ckpt.get('next_submit_index', 0))))
                success_count = max(0, int(ckpt.get('success_count', 0)))
                fail_count = max(0, int(ckpt.get('fail_count', 0)))
                previous_elapsed = max(0.0, float(ckpt.get('elapsed_seconds', 0.0)))
                for v in ckpt.get('latencies_ms', []):
                    try:
                        latencies_ms.append(float(v))
                    except (TypeError, ValueError):
                        continue
                raw_summary = ckpt.get('error_summary', {})
                if isinstance(raw_summary, dict):
                    error_counter.update(
                        {
                            str(k): int(v)
                            for k, v in raw_summary.items()
                            if isinstance(v, (int, float))
                        }
                    )
                raw_examples = ckpt.get('error_examples', [])
                if isinstance(raw_examples, list):
                    errors = [x for x in raw_examples if isinstance(x, dict)][: cfg.error_examples_limit]

        monitor_started_here = False
        if self.memory_monitor and not self.memory_monitor.is_running():
            self.memory_monitor.reset()
            self.memory_monitor.start()
            monitor_started_here = True

        start_ts = time.time()
        stop_submit = False
        completed_since_checkpoint = 0

        def save_checkpoint(completed: bool = False) -> None:
            if not checkpoint_file:
                return
            payload = {
                'completed': bool(completed),
                'total_requested': iterations,
                'next_submit_index': iterations if completed else next_idx,
                'success_count': success_count,
                'fail_count': fail_count,
                'latencies_ms': [round(v, 6) for v in latencies_ms],
                'error_summary': dict(error_counter),
                'error_examples': errors[: cfg.error_examples_limit],
                'elapsed_seconds': round(previous_elapsed + max(0.0, time.time() - start_ts), 6),
                'updated_at': round(time.time(), 3),
            }
            _save_checkpoint(checkpoint_file, payload)

        def run_once(idx: int) -> Dict[str, Any]:
            started = time.perf_counter()
            result = _invoke_with_timeout(workload, cfg.timeout_sec, *args, **kwargs)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return {"index": idx, "result": result, "latency_ms": elapsed_ms}

        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            active: Dict[Future, int] = {}

            while next_idx < iterations and len(active) < concurrency:
                fut = executor.submit(run_once, next_idx)
                active[fut] = next_idx
                next_idx += 1
                if cfg.submit_interval_sec > 0:
                    time.sleep(cfg.submit_interval_sec)

            while active:
                done, _ = wait(active.keys(), timeout=0.2, return_when=FIRST_COMPLETED)
                if not done:
                    continue

                for fut in done:
                    idx = active.pop(fut)
                    item = fut.result()
                    latency = float(item["latency_ms"])
                    result = item["result"]
                    latencies_ms.append(latency)
                    completed_since_checkpoint += 1

                    if result["success"]:
                        success_count += 1
                    else:
                        fail_count += 1
                        err = result.get("error") or "unknown_error"
                        error_counter[err] += 1
                        if len(errors) < cfg.error_examples_limit:
                            errors.append({"index": idx, "error": err, "latency_ms": round(latency, 2)})
                        if cfg.fail_fast:
                            stop_submit = True

                if completed_since_checkpoint >= checkpoint_every:
                    save_checkpoint(completed=False)
                    completed_since_checkpoint = 0

                while not stop_submit and next_idx < iterations and len(active) < concurrency:
                    fut = executor.submit(run_once, next_idx)
                    active[fut] = next_idx
                    next_idx += 1
                    if cfg.submit_interval_sec > 0:
                        time.sleep(cfg.submit_interval_sec)

                if stop_submit and not active:
                    break

        elapsed_total = max(0.001, previous_elapsed + (time.time() - start_ts))
        executed_total = success_count + fail_count

        memory_summary = self.memory_monitor.get_summary() if self.memory_monitor else {}
        if monitor_started_here and self.memory_monitor:
            self.memory_monitor.stop()

        save_checkpoint(completed=executed_total >= iterations)

        return {
            "success": fail_count == 0,
            "total_requested": iterations,
            "total_executed": executed_total,
            "success_count": success_count,
            "fail_count": fail_count,
            "success_rate": (success_count / executed_total * 100.0) if executed_total else 0.0,
            "avg_latency_ms": round(mean(latencies_ms), 3) if latencies_ms else 0.0,
            "p50_latency_ms": round(_percentile(latencies_ms, 0.5), 3),
            "p95_latency_ms": round(_percentile(latencies_ms, 0.95), 3),
            "max_latency_ms": round(max(latencies_ms), 3) if latencies_ms else 0.0,
            "min_latency_ms": round(min(latencies_ms), 3) if latencies_ms else 0.0,
            "throughput_per_sec": round(executed_total / elapsed_total, 3),
            "elapsed_seconds": round(elapsed_total, 3),
            "error_summary": dict(error_counter),
            "error_examples": errors,
            "memory_summary": memory_summary,
            "resumed_from_checkpoint": resumed_from_checkpoint,
            "checkpoint_file": checkpoint_file,
        }
