"""Benchmark failures must not appear as fast, correct measurements."""

import subprocess
import sys

import pytest

from benchmarks.compile_time import measure
from benchmarks.cross_language import run_benchmarks
from benchmarks.cross_language.run_benchmarks import (
    LangResult,
    SingleRun,
    _compute_geomean_ratios,
)


def test_failed_sample_disqualifies_result():
    result = LangResult(
        "example",
        "Mapanare O2",
        runs=[
            SingleRun(wall_time_s=0.1, output="checksum = 42"),
            SingleRun(output="TIMEOUT"),
        ],
    )
    result.aggregate("checksum = 42")
    assert not result.correct


def test_checksum_prefix_is_not_a_match():
    result = LangResult(
        "example",
        "Mapanare O2",
        runs=[
            SingleRun(wall_time_s=0.1, output="checksum = 420"),
        ],
    )
    result.aggregate("checksum = 42")
    assert not result.correct


def test_ratios_use_actual_label_and_only_correct_runs():
    entries = [
        {"benchmark": "good", "language": "Mapanare O2", "wall_median_ms": 2, "correct": True},
        {"benchmark": "good", "language": "C", "wall_median_ms": 1, "correct": True},
        {"benchmark": "bad", "language": "Mapanare O2", "wall_median_ms": 0.01, "correct": False},
        {"benchmark": "bad", "language": "C", "wall_median_ms": 1, "correct": True},
    ]
    assert _compute_geomean_ratios({"results": entries}) == {"C": 2.0}


def test_compile_measurement_rejects_failure():
    with pytest.raises(subprocess.CalledProcessError):
        measure([sys.executable, "-c", "raise SystemExit(3)"], 2)


def test_missing_metrics_stay_missing(monkeypatch):
    monkeypatch.setattr(run_benchmarks, "_TIME_BIN", "/no/such/program")
    program = "print('42'); print('__BENCH_METRICS__'); print('wall_time_s=0.5')"
    run = run_benchmarks._run_with_metrics([sys.executable, "-c", program])
    assert (run.wall_time_s, run.cpu_time_s, run.peak_memory_kb) == (0.5, None, None)
    result = LangResult("example", "Rust -O", runs=[run])
    result.aggregate("42")
    assert result.correct
    assert (result.cpu_median_ms, result.mem_peak_kb) == (None, None)


def test_python_is_timed_without_a_memory_profiler(monkeypatch):
    programs = []

    def record(command, **_):
        with open(command[-1], encoding="utf-8") as program:
            programs.append(program.read())
        return SingleRun(wall_time_s=0.1)

    monkeypatch.setattr(run_benchmarks, "_run_with_metrics", record)
    run_benchmarks.run_python(run_benchmarks.BENCHMARKS[0], 1)
    assert len(programs) == 2
    assert not any("tracemalloc" in program for program in programs)
