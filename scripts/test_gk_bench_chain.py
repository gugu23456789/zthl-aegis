#!/usr/bin/env python3
"""`gk_bench_chain.py` 机检臂：链路场景形状 / 中位聚合 / 噪声标注 / 失败不伪装。

判据（与脚本 docstring 一致）：
  A 形状：admit-on / admit-off / review 三行都在，且 latency 含 p50/p95/p99；
  B 归因口径：on 与 off 走**同一段读写代码**，唯一差别是闸判定（源码级断言，不靠跑分）；
  C 中位：多轮 → 各分位取中位、ok 取与、errors 合并、runs 记录；
  D 噪声：spread_cv > 0.20 ⟹ 标 noise；≤ 0.20 ⟹ 不标；
  E 失败不伪装：闸判定失败/读取失败 ⟹ errors 非空且 ok=false。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_bench_chain as B  # noqa: E402


def _row(name="chain-admit-on", p50=1.0, p95=2.0, p99=3.0, count=10):
    return {"scenario": name, "ops": count,
            "latency": {"count": count, "p50_ms": p50, "p95_ms": p95, "p99_ms": p99},
            "threshold_ms": 100.0, "ok": True, "errors": [], "detail": "", "runs": 1}


def test_thresholds_cover_all_scenarios():
    """阈值表必须覆盖四个场景名（漏一个就无法判 ok）。"""
    for name in ("chain-admit-on", "chain-admit-off", "chain-merge", "chain-review"):
        assert name in B.THRESHOLDS, name
        assert B.THRESHOLDS[name] > 0


def test_repeat_override_pins_merge_single():
    """merge 全扫必须强制单次（重复会把 full 拖成十分钟级）。"""
    assert B.REPEAT_OVERRIDE.get("chain-merge") == 1


def test_quick_and_full_share_scenario_set():
    """挡位只改强度、不改场景集合（smoke 除外）。

    覆盖矩阵/登记表按**场景名**比对 ⟹ quick 少 chain-merge 会让基线缺场景、registry 悬空、
    合并前置闸拦下整次合并（2026-12-26 实测事故）。
    """
    assert B.scenario_names("quick") == B.scenario_names("full")
    assert "chain-merge" in B.scenario_names("quick")
    assert B.scenario_names("smoke") == ["chain-admit-on", "chain-admit-off", "chain-review"]


def test_admit_on_and_off_share_same_io_code():
    """归因口径的源码级保证：off 分支只是跳过闸判定，读写路径同一份实现。"""
    src = open(B.__file__, encoding="utf-8").read()
    body = src.split("def run_admit", 1)[1].split("def run_merge", 1)[0]
    assert "if with_gate:" in body
    # 读写与写状态必须出现在 with_gate 之外（否则 on/off 的差就不只是闸）
    tail = body.split("if with_gate:", 1)[1]
    assert "_read_state" in tail and "_write_state" in tail
    assert body.count("_read_state") == 1 and body.count("_write_state") == 1


def test_median_row_takes_median_percentiles():
    rows = [_row(p50=1.0, p95=2.0, p99=3.0), _row(p50=3.0, p95=9.0, p99=11.0),
            _row(p50=2.0, p95=4.0, p99=5.0)]
    m = B._median_row(rows)
    assert m["latency"]["p50_ms"] == 2.0
    assert m["latency"]["p95_ms"] == 4.0
    assert m["latency"]["p99_ms"] == 5.0
    assert m["runs"] == 3
    assert m["latency"]["count"] == 30


def test_median_row_single_run_passthrough():
    """单轮直通：内容不变（实现已委托 common.median_rows，故比内容不比对象）。"""
    r = _row()
    assert B._median_row([r]) == r


def test_median_row_marks_noise_above_threshold():
    rows = [_row(p95=1.0), _row(p95=2.0), _row(p95=4.0)]     # 极差/均值 ≈ 1.14
    m = B._median_row(rows)
    assert m["spread_cv"] > 0.20 and "noise" in m, m


def test_median_row_quiet_when_stable():
    rows = [_row(p95=10.0), _row(p95=10.2), _row(p95=10.1)]
    m = B._median_row(rows)
    assert m["spread_cv"] <= 0.20 and "noise" not in m, m


def test_median_row_ok_is_and_and_errors_merged():
    a, b = _row(), _row()
    b["ok"] = False
    b["errors"] = ["boom"]
    m = B._median_row([a, b])
    assert m["ok"] is False and "boom" in m["errors"]


def test_unknown_node_marks_error_not_crash():
    """闸判定失败必须落进 errors（ok=false），不得抛穿 benchmark。"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "s.json")
        import gk_bench_common as C
        C.init_state(p, target_bytes=8 * 1024, label="t")
        old = B.NODE
        B.NODE = "NOT_A_NODE"
        try:
            row = B.run_admit(p, ops=1, with_gate=True)
        finally:
            B.NODE = old
    assert row["ok"] is False and row["errors"], row


def test_review_scenario_ok_on_real_registry():
    row = B.run_review(ops=1)
    assert row["scenario"] == "chain-review" and row["ok"], row


def test_review_scenario_skips_when_neighbors_missing(monkeypatch):
    """导出面（公开包）：`gk_paper_neighbors` 缺席 ⟹ 显式跳过（ops=0 + detail），不伪装。"""
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "gk_paper_neighbors":
            raise ImportError("simulated: excluded from export surface")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    row = B.run_review(ops=1)
    assert row["scenario"] == "chain-review" and row["ok"] and row["ops"] == 0, row
    assert "跳过" in row["detail"], row


def test_merge_scenario_without_tag_is_explicit_skip(monkeypatch):
    """无 tag 时显式跳过（ok=true + detail 说明），不伪装成「测过」。"""
    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(B.subprocess, "check_output", boom)
    row = B.run_merge()
    assert row["ok"] and row["ops"] == 0 and "跳过" in row["detail"], row


def test_main_smoke_json_shape(capsys):
    assert B.main(["--smoke", "--json"]) == 0
    import json
    payload = json.loads(capsys.readouterr().out)
    names = [s["scenario"] for s in payload["scenarios"]]
    assert names == ["chain-admit-on", "chain-admit-off", "chain-review"], names
    assert payload["config"]["repeat"] == 1
    for s in payload["scenarios"]:
        if "跳过" in (s.get("detail") or ""):
            # 导出面（公开包）无 gk_paper_neighbors ⟹ chain-review 显式跳过、空延迟
            assert s["ops"] == 0 and s["ok"], s
        else:
            assert s["latency"]["p95_ms"] > 0
