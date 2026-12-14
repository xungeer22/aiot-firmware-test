import json
import time

import pytest

from performance.benchmark import BenchmarkCase, BenchmarkRunner
from performance.memory_monitor import MemoryMonitor
from performance.stability_test import StabilityConfig, StabilityTester
from performance.stress_runner import StressConfig, StressRunner


pytestmark = pytest.mark.performance


def test_memory_monitor_sampling_and_export(tmp_path):
    monitor = MemoryMonitor(sample_interval_sec=0.05, max_samples=100, enable_tracemalloc=True)

    monitor.start()
    time.sleep(0.15)
    monitor.stop()

    sample = monitor.sample_once()
    assert sample.timestamp > 0

    summary = monitor.get_summary()
    assert summary["sample_count"] >= 1
    assert "rss_avg_bytes" in summary

    out = tmp_path / "memory_report.json"
    result = monitor.export_json(str(out))
    assert result["success"] is True
    assert out.exists()


def test_memory_monitor_detect_leak_with_insufficient_samples():
    monitor = MemoryMonitor(sample_interval_sec=0.05, max_samples=10)
    monitor.sample_once()

    leak = monitor.detect_leak(min_samples=5)
    assert leak["suspected_leak"] is False
    assert leak["reason"] == "insufficient_samples"


def test_stress_runner_success():
    runner = StressRunner()

    def workload():
        return {"success": True}

    result = runner.run(workload, StressConfig(iterations=10, concurrency=2, timeout_sec=1.0))
    assert result["success"] is True
    assert result["total_executed"] == 10
    assert result["fail_count"] == 0
    assert result["throughput_per_sec"] > 0


def test_stress_runner_timeout_failure():
    runner = StressRunner()

    def workload():
        time.sleep(0.2)
        return {"success": True}

    result = runner.run(workload, StressConfig(iterations=3, concurrency=1, timeout_sec=0.05))
    assert result["success"] is False
    assert result["fail_count"] >= 1
    assert "timeout" in result["error_summary"]


def test_stability_tester_short_success():
    tester = StabilityTester()

    def scenario():
        return {"success": True}

    cfg = StabilityConfig(
        duration_seconds=2,
        interval_seconds=0.2,
        scenario_timeout_sec=1.0,
        max_failure_rate=0.2,
        min_memory_samples=1,
    )
    result = tester.run(scenario, cfg)
    assert result["total_iterations"] > 0
    assert result["success_count"] == result["total_iterations"]
    assert result["success"] is True


def test_stress_runner_resume_from_checkpoint(tmp_path):
    runner = StressRunner()
    checkpoint_file = tmp_path / "stress_checkpoint.json"
    counter = {"n": 0}

    def unstable():
        counter["n"] += 1
        if counter["n"] == 1:
            return {"success": False, "error": "first_fail"}
        return {"success": True}

    first_cfg = StressConfig(
        iterations=6,
        concurrency=1,
        fail_fast=True,
        checkpoint_file=str(checkpoint_file),
        checkpoint_every=1,
    )
    first = runner.run(unstable, first_cfg)
    assert first["success"] is False
    assert checkpoint_file.exists()

    resumed_cfg = StressConfig(
        iterations=6,
        concurrency=1,
        fail_fast=False,
        checkpoint_file=str(checkpoint_file),
        checkpoint_every=1,
        resume_from_checkpoint=True,
    )
    second = runner.run(lambda: {"success": True}, resumed_cfg)
    assert second["resumed_from_checkpoint"] is True
    assert second["total_executed"] == 6
    assert second["fail_count"] >= 1


def test_stability_tester_resume_from_checkpoint(tmp_path):
    tester = StabilityTester()
    checkpoint_file = tmp_path / "stability_checkpoint.json"
    calls = {"n": 0}

    def unstable_scenario():
        calls["n"] += 1
        if calls["n"] <= 2:
            return {"success": False, "error": "unstable"}
        return {"success": True}

    first_cfg = StabilityConfig(
        duration_seconds=1,
        interval_seconds=0.05,
        scenario_timeout_sec=0.2,
        max_failure_rate=1.0,
        max_consecutive_failures=2,
        min_memory_samples=1,
        checkpoint_file=str(checkpoint_file),
        checkpoint_every=1,
    )
    first = tester.run(unstable_scenario, first_cfg)
    assert first["stopped_early"] is True
    assert checkpoint_file.exists()

    second_cfg = StabilityConfig(
        duration_seconds=2,
        interval_seconds=0.05,
        scenario_timeout_sec=0.2,
        max_failure_rate=1.0,
        max_consecutive_failures=20,
        min_memory_samples=1,
        checkpoint_file=str(checkpoint_file),
        checkpoint_every=1,
        resume_from_checkpoint=True,
    )
    second = tester.run(lambda: {"success": True}, second_cfg)
    assert second["resumed_from_checkpoint"] is True
    assert second["total_iterations"] >= first["total_iterations"]


def test_benchmark_runner_case_and_suite():
    runner = BenchmarkRunner()

    def fast():
        return True

    def slow():
        time.sleep(0.01)
        return True

    fast_case = BenchmarkCase(name="fast", func=fast, warmup_runs=1, benchmark_runs=5, timeout_sec=1.0)
    slow_case = BenchmarkCase(name="slow", func=slow, warmup_runs=1, benchmark_runs=5, timeout_sec=1.0)

    single = runner.run_case(fast_case)
    assert single["success"] is True
    assert single["success_count"] == 5
    assert single["avg_latency_ms"] >= 0

    suite = runner.run_suite([slow_case, fast_case])
    assert suite["total_cases"] == 2
    assert len(suite["ranking_by_latency"]) >= 1


def test_benchmark_gap_report_and_export(tmp_path):
    runner = BenchmarkRunner()

    baseline_suite = {
        "results": [
            {"name": "fast", "avg_latency_ms": 8.0, "throughput_per_sec": 125.0, "success_rate": 100.0},
            {"name": "slow", "avg_latency_ms": 20.0, "throughput_per_sec": 50.0, "success_rate": 100.0},
        ]
    }
    target_suite = {
        "results": [
            {"name": "fast", "avg_latency_ms": 10.0, "throughput_per_sec": 100.0, "success_rate": 95.0},
            {"name": "slow", "avg_latency_ms": 18.0, "throughput_per_sec": 55.0, "success_rate": 100.0},
        ]
    }
    report = runner.compare_suites(baseline_suite, target_suite, baseline_label="host", target_label="board")
    assert report["total_compared_cases"] == 2
    assert report["latency_regression_count"] >= 1

    out = tmp_path / "gap_report.json"
    exported = runner.export_gap_report(report, str(out))
    assert exported["success"] is True
    with out.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    assert payload["target_label"] == "board"
