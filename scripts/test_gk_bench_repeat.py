#!/usr/bin/env python3
"""`gk_bench_common.median_rows` / `repeat_of` 机检臂（2026-12-25）。

判据：多轮取中位（不是均值）、按 scenario 名对齐、ok 取与、errors 去重合并、
spread_cv 超阈标 noise（不判红）、单轮直通、`--repeat` 挡位解析。
动机：单次采集等于随机数 —— state p99 三次重采 563.7→774.6→569.2（±35%）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_bench_common as C  # noqa: E402


def _s(name, p50, p95, p99, count=10, ok=True, errors=None):
    return {"scenario": name, "ok": ok, "errors": errors or [],
            "latency": {"count": count, "p50_ms": p50, "p95_ms": p95, "p99_ms": p99}}


def test_median_not_mean():
    """取中位而非均值：三值 [1, 2, 100] 的中位是 2（均值会是 34.3）。"""
    runs = [[_s("a", 1.0, 1.0, 1.0)], [_s("a", 2.0, 2.0, 2.0)], [_s("a", 100.0, 100.0, 100.0)]]
    out = C.median_rows(runs)
    assert out[0]["latency"]["p50_ms"] == 2.0, out
    assert out[0]["latency"]["p95_ms"] == 2.0 and out[0]["latency"]["p99_ms"] == 2.0


def test_align_by_name_not_position():
    """跨轮场景顺序不同也按名对齐，输出顺序沿第一轮。"""
    r1 = [_s("a", 1.0, 1.0, 1.0), _s("b", 5.0, 5.0, 5.0)]
    r2 = [_s("b", 7.0, 7.0, 7.0), _s("a", 3.0, 3.0, 3.0)]
    r3 = [_s("a", 2.0, 2.0, 2.0), _s("b", 6.0, 6.0, 6.0)]
    out = C.median_rows([r1, r2, r3])
    assert [s["scenario"] for s in out] == ["a", "b"], out
    assert out[0]["latency"]["p50_ms"] == 2.0 and out[1]["latency"]["p50_ms"] == 6.0


def test_ok_is_and_errors_deduped():
    runs = [[_s("a", 1.0, 1.0, 1.0, errors=["boom"])],
            [_s("a", 1.0, 1.0, 1.0, ok=False, errors=["boom", "bang"])]]
    out = C.median_rows(runs)[0]
    assert out["ok"] is False, out
    assert out["errors"] == ["boom", "bang"], out


def test_count_sums_and_runs_recorded():
    runs = [[_s("a", 1.0, 1.0, 1.0, count=10)], [_s("a", 1.0, 1.0, 1.0, count=10)]]
    out = C.median_rows(runs)[0]
    assert out["latency"]["count"] == 20 and out["runs"] == 2, out


def test_noise_flag_fires_above_threshold():
    runs = [[_s("a", 1.0, 1.0, 1.0)], [_s("a", 2.0, 2.0, 2.0)], [_s("a", 9.0, 9.0, 9.0)]]
    out = C.median_rows(runs)[0]
    assert out["spread_cv"] > 0.20 and "noise" in out, out


def test_noise_flag_quiet_when_stable():
    runs = [[_s("a", 1.0, 10.0, 12.0)], [_s("a", 1.0, 10.2, 12.1)], [_s("a", 1.0, 10.1, 12.2)]]
    out = C.median_rows(runs)[0]
    assert out["spread_cv"] <= 0.20 and "noise" not in out, out


def test_single_run_passthrough_shape():
    row = _s("a", 1.0, 2.0, 3.0)
    out = C.median_rows([[row]])
    assert out == [row] and out[0]["latency"]["p95_ms"] == 2.0


def test_empty_runs():
    assert C.median_rows([]) == []


def test_repeat_of_modes():
    assert C.repeat_of("smoke", 0) == 1
    assert C.repeat_of("quick", 0) == 3
    assert C.repeat_of("full", 0) == 3
    assert C.repeat_of("full", 5) == 5
    assert C.repeat_of("smoke", 2) == 2
