#!/usr/bin/env python3
"""gk_measure_collect.py 验收臂（2026-12-24，ECC-BF14780B03C8 的测量事实链）。

锁四件事：
  ① 同输入 ⟹ 同输出（`ts` 取日志内时间，不取 `now()`；条目顺序固定）；
  ② 中位/最大/最近结果按 `mode` 分开算，不串（full 与 subset 互不污染）；
  ③ 坏行/异 schema 行只计数 `skipped`，不猜字段、不中断；
  ④ 无样本或日志缺失 ⟹ exit 2 fail-loud；`--write` 只落指定目标文件。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gk_measure_collect as C  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _run(**over):
    base = {"schema": "gk-test-gate/1", "ts": "2026-12-23T10:00:00+08:00", "mode": "full",
            "budget_s": 3000, "wall_s": 100.0, "passed": 10, "failed": 0, "errors": 0}
    base.update(over)
    return base


def _write(tmp_path, lines):
    p = tmp_path / "log.jsonl"
    body = []
    for item in lines:
        body.append(item if isinstance(item, str)
                    else json.dumps(item, ensure_ascii=False))
    p.write_text("\n".join(body) + "\n", encoding="utf-8")
    return p


def _entries(payload):
    return {e["key"]: e for e in payload["entries"]}


def test_median_and_max_are_per_mode(tmp_path):
    log = _write(tmp_path, [
        _run(mode="full", wall_s=100.0),
        _run(mode="full", wall_s=300.0),
        _run(mode="full", wall_s=200.0),
        _run(mode="subset", wall_s=50.0, budget_s=600),
    ])
    e = _entries(C.build(str(log)))
    assert e["test_gate.full.runs"]["value"] == 3
    assert e["test_gate.full.wall_s.median"]["value"] == 200.0
    assert e["test_gate.full.wall_s.max"]["value"] == 300.0
    assert e["test_gate.subset.runs"]["value"] == 1
    assert e["test_gate.subset.wall_s.median"]["value"] == 50.0
    assert e["test_gate.subset.budget_s"]["value"] == 600.0


def test_latest_run_result_only(tmp_path):
    log = _write(tmp_path, [
        _run(passed=10, failed=0, errors=0),
        _run(ts="2026-12-23T11:00:00+08:00", passed=7, failed=2, errors=1),
    ])
    e = _entries(C.build(str(log)))
    assert e["test_gate.full.passed"]["value"] == 7
    assert e["test_gate.full.failed"]["value"] == 2
    assert e["test_gate.full.errors"]["value"] == 1
    assert e["test_gate.full.runs"]["value"] == 2
    assert e["test_gate.full.passed"]["ts"] == "2026-12-23T11:00:00+08:00", "取最近一次样本的 ts"


def test_bad_and_foreign_lines_counted_not_guessed(tmp_path):
    log = _write(tmp_path, [
        "not json at all",
        {"schema": "other/1", "mode": "full", "wall_s": 1.0},
        _run(wall_s=100.0),
    ])
    payload = C.build(str(log))
    assert payload["source"]["lines"] == 1 and payload["source"]["skipped"] == 2
    assert payload["source"]["first_ts"] == payload["source"]["last_ts"] == "2026-12-23T10:00:00+08:00"


def test_deterministic_same_input_same_output(tmp_path):
    log = _write(tmp_path, [_run(), _run(mode="subset", wall_s=50.0)])
    a = json.dumps(C.build(str(log)), ensure_ascii=False, sort_keys=True)
    b = json.dumps(C.build(str(log)), ensure_ascii=False, sort_keys=True)
    assert a == b


def test_every_entry_has_provenance(tmp_path):
    log = _write(tmp_path, [_run(), _run(mode="subset", wall_s=50.0)])
    for e in C.build(str(log))["entries"]:
        assert e["key"] and e["source"] and e["ts"], e
        assert isinstance(e["value"], (int, float)), e
        assert e["unit"], e


def test_write_only_target(tmp_path):
    log = _write(tmp_path, [_run()])
    before = log.read_text(encoding="utf-8")
    out = tmp_path / "sub" / "measurements.json"
    rc = C.main(["--from-log", str(log), "--write", "--out", str(out)])
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8"))["schema"] == C.SCHEMA
    assert log.read_text(encoding="utf-8") == before, "聚合器不得改动输入日志"


def test_missing_log_fails_loud(tmp_path, capsys):
    rc = C.main(["--from-log", str(tmp_path / "nope.jsonl")])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2 and out["ok"] is False and "不存在" in out["error"]


def test_no_valid_sample_fails_loud(tmp_path, capsys):
    log = _write(tmp_path, ["garbage", {"schema": "other/1"}])
    empty = tmp_path / "nobench"
    empty.mkdir()
    rc = C.main(["--from-log", str(log), "--skill-dir", str(empty)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2 and out["ok"] is False


def test_unknown_arg_fails_loud(tmp_path, capsys):
    rc = C.main(["--nope"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2 and out["ok"] is False


def test_live_measurements_file_is_schema_conformant():
    """入库的 measurements.json 必须可被生成器确定性消费（缺文件 ⟹ GK-FACTS 无测量行）。"""
    p = ROOT / "references" / "measurements.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["schema"] == C.SCHEMA
    assert d["entries"], "入库文件不得为空"
    keys = {e["key"] for e in d["entries"]}
    for k in ("test_gate.full.wall_s.median", "test_gate.full.budget_s",
              "test_gate.full.passed", "test_gate.subset.wall_s.median"):
        assert k in keys, (k, sorted(keys))
    assert d["source"]["schema"] == C.LOG_SCHEMA


# ── 基准源（bench-baseline.json）+ 刷新检查（2026-12-24）────────────────────

def _bench(tmp_path):
    d = tmp_path / "references"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "bench-baseline.json"
    p.write_text(json.dumps({
        "schema": "gk-bench-baseline/v1",
        "created_at": "2026-01-02T03:04:05+00:00",
        "benchmarks": {
            "state": {"scenarios": [
                {"wall_s": 1.5, "ops_s": 10.0, "latency": {"p99_ms": 3.0}, "write_amp": 2.0},
                {"wall_s": 2.5, "ops_s": 20.0, "latency": {"p99_ms": 5.0}, "write_amp": 1.0},
            ]},
            "gate": {"scenarios": [{"wall_s": 0.1, "ops_s": 1.0,
                                    "latency": {"p99_ms": 9.0}}]},
        },
    }, ensure_ascii=False), encoding="utf-8")
    return p


def test_bench_entries_aggregate_max_and_ts(tmp_path):
    e = {x["key"]: x for x in C.bench_entries(str(_bench(tmp_path)))}
    assert e["bench.baseline_at"]["value"] == "2026-01-02"
    assert e["bench.state.scenarios"]["value"] == 2
    assert e["bench.state.wall_s.max"]["value"] == 2.5
    assert e["bench.state.ops_s.max"]["value"] == 20.0
    assert e["bench.state.p99_ms.max"]["value"] == 5.0
    assert e["bench.state.write_amp.max"]["value"] == 2.0
    assert e["bench.gate.scenarios"]["value"] == 1
    assert "bench.gate.write_amp.max" not in e, "缺指标的套件不得凭空造条目"
    assert all(x["ts"] == "2026-01-02T03:04:05+00:00" for x in e.values())


def test_build_only_pulls_bench_when_skill_dir_given(tmp_path):
    _bench(tmp_path)
    log = _write(tmp_path, [_run()])
    plain = {x["key"] for x in C.build(str(log))["entries"]}
    assert not any(k.startswith("bench.") for k in plain)
    withdir = {x["key"] for x in C.build(str(log), skill_dir=str(tmp_path))["entries"]}
    assert "bench.state.p99_ms.max" in withdir


def test_check_flags_stale_entries(tmp_path):
    import datetime as dt
    _bench(tmp_path)
    log = _write(tmp_path, [_run()])
    payload = C.build(str(log), skill_dir=str(tmp_path))
    late = dt.datetime(2026, 6, 1, tzinfo=dt.timezone.utc).timestamp()
    res = C.check(payload, baseline_path=str(_bench(tmp_path)), max_age_days=90, now=late)
    assert res["ok"] is False and res["stale"], res
    assert all(x["age_days"] > 90 for x in res["stale"])
    fresh = C.check(payload, baseline_path=str(_bench(tmp_path)), max_age_days=90,
                    now=dt.datetime(2026, 1, 3, tzinfo=dt.timezone.utc).timestamp())
    assert fresh["stale"] == [] and fresh["ok"] is True


def test_check_flags_bench_drift(tmp_path):
    _bench(tmp_path)
    log = _write(tmp_path, [_run()])
    payload = C.build(str(log), skill_dir=str(tmp_path))
    payload["entries"] = [e for e in payload["entries"] if e["key"] != "bench.state.ops_s.max"]
    res = C.check(payload, baseline_path=str(_bench(tmp_path)), max_age_days=99999)
    assert res["ok"] is False and [d["key"] for d in res["drift"]] == ["bench.state.ops_s.max"]


def test_check_flags_missing_ts(tmp_path):
    log = _write(tmp_path, [_run()])
    payload = C.build(str(log))
    payload["entries"].append({"key": "x", "value": 1, "unit": "", "source": "s", "ts": ""})
    res = C.check(payload, max_age_days=99999, now=0.0)
    assert res["ok"] is False and res["no_ts"]


def test_nightly_runs_freshness_gate():
    """陈旧/漂移检查必须挂在 bench-nightly 上（否则「长期未更新」无人发现）。"""
    wf = (ROOT / ".github" / "workflows" / "bench-nightly.yml").read_text(encoding="utf-8")
    assert "gk_measure_collect.py --check" in wf
    assert "--max-age-days" in wf
    # 纪律：CI 不自动改基线（人工复核后 --init-baseline 滚动，别让门禁变成自证）
    assert "python scripts/gk_bench_compare.py --init-baseline" not in wf


def test_cli_check_on_live_file_passes():
    rc = C.main(["--check"])
    assert rc in (0, 1), "只允许 PASS 或「已标记」两种退出码"
    assert rc == 0, "入库测量应无陈旧/漂移（陈旧则须重跑 --write 或更新基准）"


def test_release_runs_bench_refresh_and_suite_gate():
    """2026-12-24（owner 裁定）：benchmark 每次发版都要刷新并维护增删。

    判据：release.yml 发版预检含 ① `--check` ② 更严的 30 天口径 ③ 套件集合核对；
    同样禁止 CI 自动 `--init-baseline`（基线只由人复核后滚动，避免门禁自证）。
    2026-12-26：套件集合必须含 `chain`（六套齐 —— 少一套就核对不到，等于没核对）。
    """
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "gk_measure_collect.py --check" in wf
    assert "--max-age-days 30" in wf
    assert "--expect-suites state,satellite,gate,release,runtime,chain" in wf
    assert "python scripts/gk_bench_compare.py --init-baseline" not in wf


def test_sync_runs_downstream_in_fixed_order(tmp_path, monkeypatch):
    """一键链的**顺序**是语义：基线 → 测量 → 事实块 → 覆盖矩阵 → 三项复检。

    顺序错（先算事实块再滚基线）就会把上一版数字写进 SKILL.md —— 正是 2026-12-26 的
    事故形态。故这里断言的是调用序，不是「跑完就行」。
    """
    calls = []

    def fake_run(script, args, root):
        """记录调用序的替身：只验证顺序与参数，不真的起子进程。"""
        calls.append((script, tuple(args)))
        return 0, "ok"

    monkeypatch.setattr(C, "_run", fake_run)
    log = tmp_path / "log.jsonl"
    log.write_text("{}\n", encoding="utf-8")
    res = C.sync(log=str(log), collect=True)
    assert res["ok"], res
    assert [c[0] for c in calls] == [
        "gk_bench_compare.py", "gk_measure_collect.py", "gk_docgen_facts.py",
        "gk_mechanism_docs.py", "gk_docgen_facts.py", "gk_mechanism_docs.py",
        "gk_measure_collect.py", "gk_red_vectors.py", "gk_sdk_gate_align.py",
        "gk_xplat_audit.py", "gk_sdk_gap.py", "gk_sdk_log.py"], calls
    assert "--init-baseline" in calls[0][1] and "--collect" in calls[0][1]
    assert calls[1][1][0] == "--from-log"


def test_sync_no_collect_skips_baseline_and_lists_failures(tmp_path, monkeypatch):
    """`--no-collect` 不碰基线；任一步非 0 ⟹ ok=false 且**列出失败步骤**（不吞）。

    无 test-gate 日志时 measurements 步显式 skip（不算失败，但要在 steps 里看得见）。
    """
    calls = []

    def fake_run(script, args, root):
        """固定让覆盖矩阵步失败的替身：验「失败被列出」而非「跑通」。"""
        calls.append(script)
        return (1 if script == "gk_mechanism_docs.py" else 0), "x"

    monkeypatch.setattr(C, "_run", fake_run)
    res = C.sync(log=str(tmp_path / "missing.jsonl"), collect=False)
    assert not res["ok"] and "coverage" in res["failed"], res
    assert "gk_bench_compare.py" not in calls
    assert any(s["step"] == "measurements" and "skip" in s["tail"] for s in res["steps"])


def test_sync_includes_readonly_mapping_families(tmp_path, monkeypatch):
    """只读映射族纳入复检：红队向量 / SDK 契约 / 跨平台一致性必跑；论文事实包无 `--paper-dir` 显式 skip。

    这些族没有写面（人工登记 / 跨仓 / 静态审计），「刷新」无从谈起 ⟹ 唯一能自动做的是**每次验一遍**。
    漏掉它们就会回到「只在 CI 才查」的老状态。
    """
    calls = []

    def fake_run(script, args, root):
        """记录被调脚本的替身：验「哪些族被执行」，不真的跑子进程。"""
        calls.append(script)
        return 0, "ok"

    monkeypatch.setattr(C, "_run", fake_run)
    res = C.sync(log=str(tmp_path / "x.jsonl"), collect=False)
    assert "gk_red_vectors.py" in calls and "gk_sdk_gate_align.py" in calls, calls
    assert "gk_xplat_audit.py" in calls, calls          # 跨平台一致性（2026-12-27 纳入）
    assert "gk_sdk_gap.py" in calls, calls              # SDK gap 门禁（2026-12-27 纳入）
    assert "gk_sdk_log.py" in calls, calls              # SDK 调用审计 sidecar（2026-12-27 纳入）
    assert "gk_paper_bridge.py" not in calls
    assert any(s["step"] == "check:paper-facts" and "skip" in s["tail"] for s in res["steps"])


def test_sync_runs_paper_bridge_check_when_dir_given(tmp_path, monkeypatch):
    """给了 `--paper-dir` 就必须真跑论文事实包对账（不许继续 skip 蒙过去）。"""
    calls = []

    def fake_run(script, args, root):
        """记录 (脚本, 参数) 的替身：验论文桥收到 check + --paper-dir。"""
        calls.append((script, tuple(args)))
        return 0, "ok"

    monkeypatch.setattr(C, "_run", fake_run)
    C.sync(log=str(tmp_path / "x.jsonl"), collect=False,
           paper_dir="/tmp/paper", paper_id="paper-demo")
    hit = [a for s, a in calls if s == "gk_paper_bridge.py"]
    assert hit and hit[0][0] == "check" and "--paper-dir" in hit[0], hit


# ── 2026-12-27：一键链的「路径归一化」硬约束 ────────────────────────────────────
# owner 经验：「一键链总会有些奇怪的路径归一化漏洞」。编排层的失效模式不是崩溃，而是
# **静默空转**（打不开的文件被当成 "没有数据" 跳过）⟹ 这里把两类形态风险钉成机检。

def test_path_shape_issue_detects_cross_platform_paths():
    """形态 ↔ 平台不匹配必须报；同侧路径必须放行。"""
    import os
    if os.name == "nt":
        assert C.path_shape_issue("/mnt/c/x"), "Windows 解释器收 POSIX 路径必须报"
        assert not C.path_shape_issue("C:/x")
    else:
        assert C.path_shape_issue("C:/x"), "POSIX 解释器收盘符路径必须报"
        assert not C.path_shape_issue("/mnt/c/x")


def test_sync_passes_absolute_paths_to_children(tmp_path, monkeypatch):
    """传给子进程的基线/输出目录必须绝对（相对串会随调用方 cwd 漂到别处）。"""
    import os
    calls = []

    def fake_run(script, args, root):
        """记录 (脚本, 参数) 的替身：验路径绝对化，不起子进程。"""
        calls.append((script, tuple(args)))
        return 0, "ok"

    monkeypatch.setattr(C, "_run", fake_run)
    C.sync(skill_dir=str(tmp_path), log=str(tmp_path / "x.jsonl"),
           collect=True, out_dir="dist/bench")
    first = calls[0][1]
    assert os.path.isabs(first[first.index("--init-baseline") + 1]), first
    assert os.path.isabs(first[first.index("--out-dir") + 1]), first


def test_sync_fails_loud_on_path_shape_mismatch(monkeypatch):
    """形态不匹配 ⟹ 整条链立刻失败，且**不得**起任何子进程（不许空转装成功）。"""
    import os
    bad = "C:/definitely/wrong" if os.name != "nt" else "/mnt/c/definitely/wrong"
    called = []

    def boom(*a, **k):
        called.append(a)
        return 0, "ok"

    monkeypatch.setattr(C, "_run", boom)
    res = C.sync(skill_dir=bad)
    assert not res["ok"] and res["failed"] == ["path-shape"], res
    assert not called, "形态不匹配时不得起任何子进程"
    assert res["steps"][0]["step"] == "path-shape"


def test_expect_suites_flags_missing_and_extra(tmp_path):
    """套件增删必须被门禁看见：新套件没滚进基线 / 基线残留已不跑的套件。"""
    base = tmp_path / "references" / "bench-baseline.json"
    base.parent.mkdir(parents=True, exist_ok=True)
    base.write_text(json.dumps({"schema": "gk-bench-baseline/v1",
                                "created_at": "2026-12-24T00:00:00+00:00",
                                "benchmarks": {"state": {}, "runtime": {}}}),
                    encoding="utf-8")
    log = _write(tmp_path, [_run()])
    payload = C.build(str(log))
    # 让 drift 为空（否则测的是漂移而不是套件集合）：补上与基线同值的 baseline_at 条目
    payload["entries"].append({"key": "bench.baseline_at", "value": "2026-12-24", "unit": "",
                               "source": "x", "ts": "2026-12-24T00:00:00+00:00"})
    ok = C.check(payload, baseline_path=str(base), max_age_days=99999, now=0.0,
                 expect_suites="state,runtime")
    assert ok["ok"] is True and ok["suites"] == {"missing": [], "extra": []}
    bad = C.check(payload, baseline_path=str(base), max_age_days=99999, now=0.0,
                  expect_suites="state,satellite")
    assert bad["ok"] is False
    assert bad["suites"]["missing"] == ["satellite"]
    assert bad["suites"]["extra"] == ["runtime"]
