import json
import threading
import time
from dataclasses import dataclass, field
from statistics import mean, pstdev
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


@dataclass
class BenchmarkCase:
    name: str
    func: Callable[..., Any]
    args: Tuple[Any, ...] = field(default_factory=tuple)
    kwargs: Dict[str, Any] = field(default_factory=dict)
    warmup_runs: int = 3
    benchmark_runs: int = 20
    timeout_sec: float = 10.0


def _invoke_with_timeout(
    func: Callable[..., Any],
    timeout_sec: float,
    *args,
    **kwargs,
) -> Dict[str, Any]:
    container: Dict[str, Any] = {}

    def runner() -> None:
        try:
            container["value"] = func(*args, **kwargs)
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
        return {"success": bool(value.get("success", True)), "value": value, "error": value.get("error")}
    if isinstance(value, bool):
        return {"success": value, "value": value, "error": None if value else "returned_false"}
    return {"success": True, "value": value, "error": None}


def _percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    q = max(0.0, min(1.0, q))
    idx = int((len(values) - 1) * q)
    return float(values[idx])


class BenchmarkRunner:
    """性能基准执行器：支持 warmup、多轮采样与统计汇总。"""

    def run_case(self, case: BenchmarkCase) -> Dict[str, Any]:
        warmup_runs = max(0, int(case.warmup_runs))
        benchmark_runs = max(1, int(case.benchmark_runs))

        # Warmup 不计入统计。
        for _ in range(warmup_runs):
            _invoke_with_timeout(case.func, case.timeout_sec, *case.args, **case.kwargs)

        durations_ms: List[float] = []
        errors: List[Dict[str, Any]] = []

        for i in range(benchmark_runs):
            start = time.perf_counter()
            res = _invoke_with_timeout(case.func, case.timeout_sec, *case.args, **case.kwargs)
            elapsed_ms = (time.perf_counter() - start) * 1000.0

            if res["success"]:
                durations_ms.append(elapsed_ms)
            else:
                errors.append(
                    {
                        "run": i + 1,
                        "error": res.get("error") or "unknown_error",
                        "elapsed_ms": round(elapsed_ms, 3),
                    }
                )

        success_count = len(durations_ms)
        fail_count = len(errors)
        total = success_count + fail_count

        if durations_ms:
            avg = mean(durations_ms)
            std = pstdev(durations_ms) if len(durations_ms) > 1 else 0.0
            min_v = min(durations_ms)
            max_v = max(durations_ms)
            p50 = _percentile(durations_ms, 0.5)
            p95 = _percentile(durations_ms, 0.95)
            throughput = 1000.0 / avg if avg > 0 else 0.0
        else:
            avg = std = min_v = max_v = p50 = p95 = throughput = 0.0

        return {
            "name": case.name,
            "success": fail_count == 0,
            "warmup_runs": warmup_runs,
            "benchmark_runs": benchmark_runs,
            "total_runs": total,
            "success_count": success_count,
            "fail_count": fail_count,
            "success_rate": (success_count / total * 100.0) if total else 0.0,
            "avg_latency_ms": round(avg, 3),
            "stddev_latency_ms": round(std, 3),
            "min_latency_ms": round(min_v, 3),
            "max_latency_ms": round(max_v, 3),
            "p50_latency_ms": round(p50, 3),
            "p95_latency_ms": round(p95, 3),
            "throughput_per_sec": round(throughput, 3),
            "errors": errors[:20],
        }

    def run_suite(self, cases: Iterable[BenchmarkCase]) -> Dict[str, Any]:
        results = [self.run_case(case) for case in cases]
        succeeded = [r for r in results if r["success_count"] > 0]
        ranking = sorted(
            (
                {"name": r["name"], "avg_latency_ms": r["avg_latency_ms"], "throughput_per_sec": r["throughput_per_sec"]}
                for r in succeeded
            ),
            key=lambda x: x["avg_latency_ms"],
        )
        return {
            "success": all(r["success"] for r in results),
            "total_cases": len(results),
            "results": results,
            "ranking_by_latency": ranking,
        }

    @staticmethod
    def compare_case_results(
        baseline: Dict[str, Any],
        target: Dict[str, Any],
        *,
        baseline_label: str = 'host',
        target_label: str = 'device',
    ) -> Dict[str, Any]:
        baseline_latency = float(baseline.get('avg_latency_ms', 0.0) or 0.0)
        target_latency = float(target.get('avg_latency_ms', 0.0) or 0.0)
        baseline_tp = float(baseline.get('throughput_per_sec', 0.0) or 0.0)
        target_tp = float(target.get('throughput_per_sec', 0.0) or 0.0)
        baseline_sr = float(baseline.get('success_rate', 0.0) or 0.0)
        target_sr = float(target.get('success_rate', 0.0) or 0.0)

        latency_gap_ms = target_latency - baseline_latency
        throughput_gap = target_tp - baseline_tp
        success_rate_gap = target_sr - baseline_sr

        latency_gap_pct = (latency_gap_ms / baseline_latency * 100.0) if baseline_latency > 0 else 0.0
        throughput_gap_pct = (throughput_gap / baseline_tp * 100.0) if baseline_tp > 0 else 0.0

        return {
            'name': str(target.get('name') or baseline.get('name') or ''),
            'baseline_label': baseline_label,
            'target_label': target_label,
            'baseline_avg_latency_ms': round(baseline_latency, 3),
            'target_avg_latency_ms': round(target_latency, 3),
            'latency_gap_ms': round(latency_gap_ms, 3),
            'latency_gap_percent': round(latency_gap_pct, 3),
            'baseline_throughput_per_sec': round(baseline_tp, 3),
            'target_throughput_per_sec': round(target_tp, 3),
            'throughput_gap_per_sec': round(throughput_gap, 3),
            'throughput_gap_percent': round(throughput_gap_pct, 3),
            'baseline_success_rate': round(baseline_sr, 3),
            'target_success_rate': round(target_sr, 3),
            'success_rate_gap_percent': round(success_rate_gap, 3),
            'target_is_slower': latency_gap_ms > 0,
            'target_is_faster': latency_gap_ms < 0,
        }

    def compare_suites(
        self,
        baseline_suite: Dict[str, Any],
        target_suite: Dict[str, Any],
        *,
        baseline_label: str = 'host',
        target_label: str = 'device',
    ) -> Dict[str, Any]:
        baseline_map = {
            str(item.get('name')): item
            for item in baseline_suite.get('results', [])
            if isinstance(item, dict) and item.get('name')
        }
        target_map = {
            str(item.get('name')): item
            for item in target_suite.get('results', [])
            if isinstance(item, dict) and item.get('name')
        }

        compared: List[Dict[str, Any]] = []
        for name in sorted(set(baseline_map.keys()) & set(target_map.keys())):
            compared.append(
                self.compare_case_results(
                    baseline_map[name],
                    target_map[name],
                    baseline_label=baseline_label,
                    target_label=target_label,
                )
            )

        latency_regression_count = sum(1 for item in compared if item['latency_gap_ms'] > 0)
        throughput_regression_count = sum(1 for item in compared if item['throughput_gap_per_sec'] < 0)
        success_regression_count = sum(1 for item in compared if item['success_rate_gap_percent'] < 0)

        return {
            'baseline_label': baseline_label,
            'target_label': target_label,
            'total_compared_cases': len(compared),
            'latency_regression_count': latency_regression_count,
            'throughput_regression_count': throughput_regression_count,
            'success_rate_regression_count': success_regression_count,
            'results': compared,
        }

    @staticmethod
    def export_gap_report(gap_report: Dict[str, Any], output_path: str) -> Dict[str, Any]:
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(gap_report, f, ensure_ascii=False, indent=2)
        return {'success': True, 'output_path': output_path, 'total': len(gap_report.get('results', []))}
