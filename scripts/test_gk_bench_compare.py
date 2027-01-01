#!/usr/bin/env python3
"""`gk_bench_compare.py` 机检臂（S5）：容差内放行、超容差红、失败/残留硬红、发布门只 WARN。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_bench_compare as C  # noqa: E402


def _base(amp=1.0, p99=10.0, sat_amp=1.0, gate_amp=1.0, rel=10.0):
    return {"benchmarks": {
        "state": {"scenarios": [{"scenario": "s", "write_amp": amp, "p99_ms": p99,
                                 "success_ops": 10, "total_ops": 10}],
                  "crash": [{"trial": i, "checksum_ok": True, "tmp_left": 0, "ok": True}
                            for i in (1, 2)], "ok": True},
        "satellite": {"scenarios": [{"scenario": "sat", "write_amp": sat_amp, "ok": True}],
                      "ok": True},
        "gate": {"scenarios": [{"scenario": "gate", "write_amp": gate_amp, "ok": True}],
                 "ok": True},
        "release": {"scenarios": [{"scenario": "release-doc-release", "wall_s": rel,
                                   "ok": True}], "ok": True},
    }}


def _cur(amp=1.0, p99=10.0, sat_amp=1.0, gate_amp=1.0, rel=10.0,
         success=10, total=10, crash_ok=True, tmp=0):
    return {"state": {"scenarios": [{"scenario": "s", "write_amp": amp, "p99_ms": p99,
                                     "success_ops": success, "total_ops": total}],
                      "crash": [{"trial": 1, "checksum_ok": crash_ok, "tmp_left": tmp,
                                 "ok": True}], "ok": True},
            "satellite": {"scenarios": [{"scenario": "sat", "write_amp": sat_amp,
                                         "ok": True}], "ok": True},
            "gate": {"scenarios": [{"scenario": "gate", "write_amp": gate_amp,
                                    "ok": True}], "ok": True},
            "release": {"scenarios": [{"scenario": "release-doc-release", "wall_s": rel,
                                       "ok": True}], "ok": True}}


def test_within_tolerance_passes():
    r = C.compare(_base(), _cur(amp=1.2, p99=12.0, sat_amp=1.2, gate_amp=1.2),
                  tolerance=1.25)
    assert r["ok"] and not r["violations"], r


# ── 2026-11-08：回归归因三分类 + 基线过时 ────────────────────────────────────
def _dg_res():
    """造一条 write_amp 超阈的 compare 结果。"""
    return C.compare(_base(amp=1.0), _cur(amp=4.0), tolerance=1.25)


def test_diagnose_probe_mismatch_when_amp_schema_differs():
    """口径不匹配：一侧有 `amp_per_state`、另一侧没有 ⟹ 不判回归。"""
    base = _base()
    cur = {"state": {"scenarios": [{"scenario": "s", "write_amp": 4.0, "p99_ms": 10.0,
                                    "amp_per_state": 0.03,
                                    "success_ops": 10, "total_ops": 10}],
                     "crash": [{"trial": 1, "checksum_ok": True, "tmp_left": 0}], "ok": True}}
    dg = C.diagnose(_dg_res(), base, cur, repo="/nonexistent")
    assert dg["probe_mismatch"] is True
    kinds = {it["kind"] for it in dg["items"]}
    assert kinds == {"probe_mismatch"}, dg


def test_diagnose_mechanism_change_uses_changed_modules():
    """基线以来机制模块有改动 ⟹ mechanism_change（先确认有意，再谈回归）。"""
    base = _base()
    base["git_head"] = "deadbeef"
    cur = {"state": {"scenarios": [{"scenario": "s", "write_amp": 4.0, "p99_ms": 10.0,
                                    "success_ops": 10, "total_ops": 10}],
                     "crash": [{"trial": 1, "checksum_ok": True, "tmp_left": 0}], "ok": True}}
    orig = C._changed_since
    try:
        C._changed_since = lambda h, repo=".": ["scripts/gk_json_utils.py", "README.md"]
        dg = C.diagnose(_dg_res(), base, cur, repo=".")
    finally:
        C._changed_since = orig
    assert dg["changed_modules"] == ["scripts/gk_json_utils.py"], dg
    assert {it["kind"] for it in dg["items"]} == {"mechanism_change"}, dg


def test_diagnose_regression_when_nothing_changed():
    """机制未变 + 口径一致 + 仍超阈 ⟹ regression（唯一判红分支）。"""
    base = _base()
    base["git_head"] = "deadbeef"
    cur = {"state": {"scenarios": [{"scenario": "s", "write_amp": 4.0, "p99_ms": 10.0,
                                    "success_ops": 10, "total_ops": 10}],
                     "crash": [{"trial": 1, "checksum_ok": True, "tmp_left": 0}], "ok": True}}
    orig = C._changed_since
    try:
        C._changed_since = lambda h, repo=".": []
        dg = C.diagnose(_dg_res(), base, cur, repo=".")
    finally:
        C._changed_since = orig
    assert {it["kind"] for it in dg["items"]} == {"regression"}, dg


def test_stale_baseline_warns():
    """基线落后超阈值 ⟹ WARN（不阻断），提示重采。"""
    base = _base()
    base["git_head"] = "deadbeef"
    base["stale_after_commits"] = 5
    orig = C._commits_since
    try:
        C._commits_since = lambda h, repo=".": 42
        r = C.compare(base, _cur(), tolerance=1.25)
    finally:
        C._commits_since = orig
    assert r["ok"], "基线过时不应阻断"
    assert any(w["metric"] == "baseline.stale" for w in r["warnings"]), r


def test_over_tolerance_is_violation():
    r = C.compare(_base(), _cur(amp=1.5), tolerance=1.25)
    assert not r["ok"]
    assert any(v["metric"] == "state.write_amp" for v in r["violations"])


def test_failed_ops_is_hard_failure():
    r = C.compare(_base(), _cur(success=9, total=10))
    assert not r["ok"]
    assert any(v["metric"] == "state.failed" for v in r["violations"])


def test_crash_residue_and_checksum():
    r1 = C.compare(_base(), _cur(tmp=2))
    r2 = C.compare(_base(), _cur(crash_ok=False))
    assert not r1["ok"] and not r2["ok"]
    assert any(v["metric"] == "state.crash.tmp_left" for v in r1["violations"])
    assert any(v["metric"] == "state.crash.checksum" for v in r2["violations"])


def test_release_wall_warns_by_default_and_strict_fails():
    a = C.compare(_base(rel=10.0), _cur(rel=20.0))
    b = C.compare(_base(rel=10.0), _cur(rel=20.0), strict_release=True)
    assert a["ok"] and a["warnings"], a
    assert not b["ok"] and b["violations"], b


def test_release_missing_scenario_is_violation():
    """基线有发布门场景而当前没跑 ⟹ 红。

    旧形态（`release.results[{name}]`）在 `scenarios[]` 口径下**恒 0 场景** ⟹ 覆盖矩阵数不到
    release、也永远触发不了这条判据（2026-12-26「怎么还缺场景」的真身）。
    """
    cur = _cur()
    cur["release"]["scenarios"] = []
    r = C.compare(_base(), cur)
    assert not r["ok"], r
    assert any(v["metric"] == "release.scenario" for v in r["violations"]), r


def test_suite_spec_is_the_single_parameter_surface():
    """统一采集表的键 = 六个段，且每个脚本真实存在（漏登记 = 少采一套且静默）。"""
    keys = [k for k, _ in C.SUITE_SPEC]
    assert keys == ["state", "satellite", "gate", "runtime", "chain", "release"], keys
    here = os.path.dirname(os.path.abspath(C.__file__))
    missing = [s for _, s in C.SUITE_SPEC if not os.path.isfile(os.path.join(here, s))]
    assert not missing, missing


def test_collect_suites_pins_cwd_and_absolutizes_out_dir(monkeypatch):
    """`--collect` 的子进程必须固定 cwd 且拿到绝对 out_dir。

    2026-12-27（owner：「一键链总会有路径归一化漏洞」）：原先继承调用方 cwd + 原样传相对串
    ⟹ 从别的目录调 `--collect` 会把六份报告写到调用方目录，且不出任何错。
    """
    calls = []

    class _P:
        returncode = 0
        stdout = '{"scenarios": [], "ok": true}'
        stderr = ""

    def fake_run(argv, **kw):
        """记录 (argv, kwargs) 的替身：只验调用形态，不起子进程。"""
        calls.append((list(argv), kw))
        return _P()

    monkeypatch.setattr(C.subprocess, "run", fake_run)
    C.collect_suites("quick", "dist/bench")
    assert len(calls) == len(C.SUITE_SPEC), calls
    for argv, kw in calls:
        assert kw.get("cwd"), "子进程必须固定 cwd（禁继承调用方）"
        assert os.path.isabs(argv[argv.index("--out-dir") + 1]), argv


def test_missing_scenario_is_violation():
    cur = _cur()
    cur["state"]["scenarios"] = []
    r = C.compare(_base(), cur)
    assert not r["ok"]


def test_new_scenario_warns_only():
    cur = _cur()
    cur["satellite"]["scenarios"].append({"scenario": "new", "write_amp": 2.0, "ok": True})
    r = C.compare(_base(), cur)
    assert r["ok"] and any(w["scenario"] == "new" for w in r["warnings"])


def test_init_baseline_reuse_suites_keeps_untouched(tmp_path):
    """--reuse-suites（2026-12-29 加速）：只给 state 时，旧基线其余套件必须原样保留。"""
    out = tmp_path / "baseline.json"
    out.write_text(json.dumps({"benchmarks": {
        "runtime": {"scenarios": [{"scenario": "route-resolve"}]},
        "satellite": {"scenarios": [{"scenario": "x"}]}}}), encoding="utf-8")
    cur = tmp_path / "state.json"
    cur.write_text(json.dumps(_cur()["state"]), encoding="utf-8")
    rc = C.main(["--init-baseline", str(out), "--state", str(cur),
                 "--reuse-suites", "--json"])
    assert rc == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert set(got["benchmarks"]) == {"state", "runtime", "satellite"}, got["benchmarks"].keys()
    assert got["benchmarks"]["runtime"]["scenarios"][0]["scenario"] == "route-resolve"


def test_init_baseline_writes_schema(tmp_path):
    cur = _cur()
    files = {}
    for k in ("state", "satellite", "gate", "release"):
        p = tmp_path / (k + ".json")
        p.write_text(json.dumps(cur[k]), encoding="utf-8")
        files[k] = p
    out = tmp_path / "baseline.json"
    rc = C.main(["--init-baseline", str(out),
                 "--state", str(files["state"]),
                 "--satellite", str(files["satellite"]),
                 "--gate", str(files["gate"]),
                 "--release", str(files["release"]), "--json"])
    assert rc == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["schema"] == "gk-bench-baseline/v1"
    assert got["environment"] and "state" in got["benchmarks"]


# ── 2026-11-14：真实报告口径（p99 嵌套 / amp_per_state 双侧可比）──────────────
def _state_doc(scenario):
    """当前侧：顶层 section 形态（compare 的 `current`）。"""
    return {"state": {"scenarios": [scenario], "crash": [], "ok": True}}


def _state_base(scenario):
    """基线侧：`benchmarks.<section>` 形态（compare 的 `baseline`）。"""
    return {"benchmarks": {"state": {"scenarios": [scenario], "crash": [], "ok": True}}}


def _scenario(amp=1.0, p99=10.0, amp_per_state=None):
    s = {"scenario": "s", "write_amp": amp, "latency": {"p99_ms": p99},
         "success_ops": 10, "total_ops": 10}
    if amp_per_state is not None:
        s["amp_per_state"] = amp_per_state
    return s


def test_p99_nested_latency_is_compared():
    """真实 bench 的 p99 在 `latency.p99_ms`：必须能判红（旧实现恒空操作）。"""
    r = C.compare(_state_base(_scenario(p99=10.0)), _state_doc(_scenario(p99=20.0)),
                  tolerance=1.25, only=["state"])
    assert not r["ok"]
    assert any(v["metric"] == "state.p99_ms" for v in r["violations"]), r


def test_legacy_top_level_p99_still_works():
    """旧基线/旧夹具把 p99 放顶层：保持兼容。"""
    r = C.compare(_base(p99=10.0), _cur(p99=20.0), tolerance=1.25)
    assert any(v["metric"] == "state.p99_ms" for v in r["violations"]), r


# ── 2026-12-29：抗噪判据（尾部 p99 的样本量底 + 重复噪声上界）─────────────────
def _tail(amp=1.0, p99=10.0, count=300, cv=None):
    s = {"scenario": "s", "write_amp": amp,
         "latency": {"p99_ms": p99, "count": count},
         "success_ops": 10, "total_ops": 10}
    if cv is not None:
        s["spread_cv_p99"] = cv
    return s


def test_p99_noise_floor_degrades_to_warn():
    """超 1.25× 但仍在 1+2×spread_cv 噪声上界内 ⟹ WARN（带 noise_cv），不判红。"""
    base = _state_base(_tail(p99=10.0, cv=0.67))
    cur = _state_doc(_tail(p99=16.0))          # 1.6× < 1+2×0.67=2.34
    r = C.compare(base, cur, tolerance=1.25, only=["state"])
    assert r["ok"], r
    w = [x for x in r["warnings"] if x["metric"] == "state.p99_ms"]
    assert w and w[0].get("noise_cv") == 0.67, r


def test_p99_beyond_noise_ceiling_still_red():
    """超噪声上界（> 1+2×spread_cv）仍判红 —— 噪声底不是免死金牌。"""
    base = _state_base(_tail(p99=10.0, cv=0.67))
    cur = _state_doc(_tail(p99=25.0))          # 2.5× > 2.34
    r = C.compare(base, cur, tolerance=1.25, only=["state"])
    assert not r["ok"], r
    assert any(v["metric"] == "state.p99_ms" for v in r["violations"]), r


def test_p99_low_sample_degrades_to_warn():
    """任一侧样本 < 200 ⟹ p99≈max，降级 WARN（标 low_sample），不判红。"""
    base = _state_base(_tail(p99=10.0, count=60))
    cur = _state_doc(_tail(p99=30.0, count=60))
    r = C.compare(base, cur, tolerance=1.25, only=["state"])
    assert r["ok"], r
    w = [x for x in r["warnings"] if x["metric"] == "state.p99_ms"]
    assert w and w[0].get("low_sample") == 60, r


def test_p99_high_sample_high_spread_still_red():
    """样本充足（≥200）且超噪声上界：即便带 spread_cv 也判红。"""
    base = _state_base(_tail(p99=10.0, count=300, cv=0.1))
    cur = _state_doc(_tail(p99=15.0, count=300))   # 1.5× > max(1.25, 1.2)=1.25
    r = C.compare(base, cur, tolerance=1.25, only=["state"])
    assert not r["ok"], r


def test_amp_per_state_both_sides_is_regression_not_probe_mismatch():
    """两侧都有 amp_per_state ⟹ 用它比；超阈必须归因为 regression，不得被口径掩盖。"""
    base = _state_base(_scenario(amp=0.3, amp_per_state=0.03))
    cur = _state_doc(_scenario(amp=0.3, amp_per_state=0.12))
    r = C.compare(base, cur, tolerance=1.25, only=["state"])
    assert not r["ok"]
    amp_v = [v for v in r["violations"] if v["metric"] == "state.write_amp"]
    assert amp_v and amp_v[0].get("field") == "amp_per_state", r
    base["git_head"] = "deadbeef"
    dg = C.diagnose(r, base, cur, repo="/nonexistent")
    assert dg["probe_mismatch"] is False, dg
    assert {it["kind"] for it in dg["items"]} == {"regression"}, dg


# ── 2026-12-24：runtime（治理热点）纳入基线对比 ──────────────────────────────
def _rt(p95=10.0, ok=True, name="route-resolve"):
    sc = {"scenario": name, "ops": 100,
          "latency": {"p50_ms": p95 * 0.8, "p95_ms": p95, "p99_ms": p95 * 1.1},
          "threshold_ms": 50.0, "ok": ok, "errors": []}
    return {"ok": ok, "mode": "full", "scenarios": [sc]}


def _rt_base(p95=10.0, name="route-resolve"):
    return {"benchmarks": {"runtime": _rt(p95=p95, name=name)}}


def _rt_cur(p95=10.0, ok=True, name="route-resolve"):
    """当前侧：`current` 的段形态（`{'runtime': 报告本体}`，与 CLI 装载一致）。"""
    return {"runtime": _rt(p95=p95, ok=ok, name=name)}


def test_runtime_p95_regression_is_violation():
    """热点 p95 超容差 ⟹ 回归（此前 runtime 不进基线，只能靠人看报告）。"""
    r = C.compare(_rt_base(10.0), _rt_cur(20.0), tolerance=1.25, only=["runtime"])
    assert not r["ok"]
    assert any(v["metric"] == "runtime.p95_ms" for v in r["violations"]), r


def test_runtime_ok_false_is_hard_failure():
    """bench 自判 ok=false（p95 超阈/异常）⟹ 硬红，不因基线数字接近而放行。"""
    r = C.compare(_rt_base(10.0), _rt_cur(10.0, ok=False), tolerance=1.25, only=["runtime"])
    assert not r["ok"]
    assert any(v["metric"] == "runtime.ok" for v in r["violations"]), r


def test_runtime_missing_scenario_is_violation():
    """基线有 merge-guard、当前没跑 ⟹ 红（不得用「没测」冒充没退化）。"""
    r = C.compare(_rt_base(10.0, name="merge-guard"), _rt_cur(10.0),
                  tolerance=1.25, only=["runtime"])
    assert not r["ok"]
    assert any(v["metric"] == "runtime.scenario" for v in r["violations"]), r


def test_runtime_new_scenario_warns_only():
    """基线场景仍在、只**追加**新热点 ⟹ WARN 不阻断（新基准一上来不该红）。"""
    cur = _rt_cur(10.0)
    cur["runtime"]["scenarios"].append(
        {"scenario": "new-hotspot", "ops": 100, "latency": {"p95_ms": 10.0},
         "threshold_ms": 50.0, "ok": True, "errors": []})
    r = C.compare(_rt_base(10.0), cur, tolerance=1.25, only=["runtime"])
    assert r["ok"] and any(w.get("scenario") == "new-hotspot" for w in r["warnings"]), r


def test_runtime_no_ratio_downgrades_cross_env():
    """夜间跨环境（Windows 基线 vs ubuntu runner）⟹ ratio 降 WARN，硬失败仍判红。"""
    r = C.compare(_rt_base(10.0), _rt_cur(20.0), tolerance=1.25, only=["runtime"],
                  no_ratio=True)
    assert r["ok"] and any(w["metric"] == "runtime.p95_ms" for w in r["warnings"]), r


def test_init_baseline_includes_runtime(tmp_path):
    p = tmp_path / "runtime.json"
    p.write_text(json.dumps(_rt()), encoding="utf-8")
    out = tmp_path / "baseline.json"
    rc = C.main(["--init-baseline", str(out), "--runtime", str(p), "--json"])
    assert rc == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert "runtime" in got["benchmarks"], got


# ---- chain（2026-12-25）：端到端链路 + 闸占比 ---------------------------------


def _chain(on=20.0, off=10.0, ok_on=True, ok_off=True, rev=5.0, noise=None,
           drop_off=False, extra=None):
    """构链场景行：on/off 共享形状，差值即闸本身。"""
    rows = [{"scenario": "chain-admit-on", "latency": {"count": 10, "p50_ms": on * 0.8,
                                                       "p95_ms": on, "p99_ms": on * 1.1},
             "ok": ok_on, "ops": 10},
            {"scenario": "chain-review",
             "latency": {"count": 5, "p50_ms": rev, "p95_ms": rev, "p99_ms": rev},
             "ok": True, "ops": 5}]
    if not drop_off:
        rows.insert(1, {"scenario": "chain-admit-off",
                        "latency": {"count": 10, "p50_ms": off * 0.8, "p95_ms": off,
                                    "p99_ms": off * 1.1},
                        "ok": ok_off, "ops": 10})
    if extra:
        rows.append(extra)
    if noise:
        rows[0]["noise"] = noise
    return rows


def test_chain_within_tolerance_passes():
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain()}}},
                  {"chain": {"scenarios": _chain(on=21.0, off=11.0)}},
                  tolerance=1.25, only=["chain"])
    assert r["ok"], r


def test_chain_ok_false_is_violation():
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain()}}},
                  {"chain": {"scenarios": _chain(ok_on=False)}},
                  tolerance=1.25, only=["chain"])
    assert not r["ok"] and any(v["metric"] == "chain.ok" for v in r["violations"]), r


def test_chain_gate_share_regression_detected():
    """闸占比上升（on/off 比值超容差）⟹ 说明闸本身变贵，不是状态路径变慢。"""
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain(on=20.0, off=10.0)}}},
                  {"chain": {"scenarios": _chain(on=40.0, off=10.0)}},
                  tolerance=1.25, only=["chain"])
    metrics = [v["metric"] for v in r["violations"]]
    assert "chain.gate_share" in metrics, r["violations"]


def test_chain_missing_scenario_is_violation():
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain()}}},
                  {"chain": {"scenarios": _chain(drop_off=True)}},
                  tolerance=1.25, only=["chain"])
    assert any(v["metric"] == "chain.scenario" for v in r["violations"]), r


def test_chain_new_scenario_warns_only():
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain()[:1]}}},
                  {"chain": {"scenarios": _chain()}},
                  tolerance=1.25, only=["chain"])
    assert r["ok"] and any(w["metric"] == "chain" for w in r["warnings"]), r


def test_chain_noise_surfaces_as_warning():
    r = C.compare({"benchmarks": {"chain": {"scenarios": _chain()}}},
                  {"chain": {"scenarios": _chain(noise="spread_cv=0.31 > 0.20")}},
                  tolerance=1.25, only=["chain"])
    assert r["ok"] and any(w["metric"] == "chain.noise" for w in r["warnings"]), r


def test_init_baseline_includes_chain(tmp_path):
    p = tmp_path / "chain.json"
    p.write_text(json.dumps({"scenarios": _chain(), "ok": True}), encoding="utf-8")
    out = tmp_path / "baseline.json"
    rc = C.main(["--init-baseline", str(out), "--chain", str(p), "--json"])
    assert rc == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert "chain" in got["benchmarks"], got


# ---- 绝对不变量（2026-12-25）：形状判据，不吃基线 / 不吃机器快慢 ----------------


def _inv_cur(**suites):
    doc = {"state": {"scenarios": []}, "satellite": {"scenarios": []},
           "gate": {"scenarios": []}, "runtime": {"scenarios": []},
           "chain": {"scenarios": []}}
    doc.update(suites)
    return doc


def test_invariant_tail_mult_within_shape_passes():
    cur = _inv_cur(state={"scenarios": [{"scenario": "w", "write_amp": 1.0,
                                         "latency": {"p50_ms": 10.0, "p99_ms": 90.0}}]})
    assert C.compare({}, cur)["ok"]


def test_invariant_tail_mult_red_when_exceeded():
    cur = _inv_cur(state={"scenarios": [{"scenario": "w", "write_amp": 1.0,
                                         "latency": {"p50_ms": 10.0, "p99_ms": 200.0}}]})
    r = C.compare({}, cur)
    assert not r["ok"] and any(v["metric"] == "inv.tail_mult" for v in r["violations"]), r


def test_invariant_tail_mult_noise_downgrades_to_warning():
    """噪声里的形态偏差只 WARN（不拿噪声判红），但必须露头。"""
    cur = _inv_cur(state={"scenarios": [{"scenario": "w",
                                         "latency": {"p50_ms": 10.0, "p99_ms": 200.0},
                                         "noise": "spread_cv=0.50 > 0.20"}]})
    r = C.compare({}, cur)
    assert r["ok"] and any(w["metric"] == "inv.tail_mult" for w in r["warnings"]), r


def test_invariant_tail_mult_no_ratio_downgrades_cross_env_only():
    """2027-01-01（nightly 实测）：跨环境 --no-ratio 下尾放大降 WARN；同环境仍判红。"""
    cur = _inv_cur(state={"scenarios": [{"scenario": "w32-p1024-s131072", "write_amp": 1.0,
                                         "latency": {"p50_ms": 10.0, "p99_ms": 200.0}}]})
    strict = C.compare({}, cur)
    assert not strict["ok"], strict
    cross = C.compare({}, cur, no_ratio=True)
    assert cross["ok"] and not cross["violations"], cross
    assert any(w["metric"] == "inv.tail_mult" for w in cross["warnings"]), cross
    # 同环境的其它硬形态判据（写放大）跨环境也不放行
    bad_amp = _inv_cur(state={"scenarios": [{"scenario": "w", "write_amp": 99.0,
                                             "latency": {"p50_ms": 10.0, "p99_ms": 20.0}}]})
    r_amp = C.compare({}, bad_amp, no_ratio=True)
    assert not r_amp["ok"] and any(v["metric"] == "inv.write_amp" for v in r_amp["violations"]), r_amp


def test_invariant_write_amp_red():
    cur = _inv_cur(state={"scenarios": [{"scenario": "w", "write_amp": 9.0}]})
    r = C.compare({}, cur)
    assert not r["ok"] and any(v["metric"] == "inv.write_amp" for v in r["violations"]), r


def test_invariant_gate_slope_superlinear_red_linear_passes():
    """4× 状态 ≤ 6× 成本（线性 + 常数项）放行；超线性判红。"""
    ok = _inv_cur(gate={"scenarios": [
        {"scenario": "upd-s131072-p64", "latency": {"p50_ms": 10.0}},
        {"scenario": "upd-s524288-p64", "latency": {"p50_ms": 40.0}}]})
    r_ok = C.compare({}, ok)
    assert r_ok["ok"], r_ok["violations"]
    bad = _inv_cur(gate={"scenarios": [
        {"scenario": "upd-s131072-p64", "latency": {"p50_ms": 10.0}},
        {"scenario": "upd-s524288-p64", "latency": {"p50_ms": 70.0}}]})
    r = C.compare({}, bad)
    assert not r["ok"] and any(v["metric"] == "inv.gate_slope" for v in r["violations"]), r


def test_invariant_satellite_amortize_red():
    """逐条 vs 批 100 的每条成本 < 20× ⟹ 批写没摊薄（口径前提被打破，判红）。"""
    cur = _inv_cur(satellite={"scenarios": [
        {"scenario": "finding-n200-b1-p1024", "latency": {"p50_ms": 100.0}},
        {"scenario": "finding-n1000-b100-p1024", "latency": {"p50_ms": 1000.0}}]})
    r = C.compare({}, cur)          # 每条 100ms vs 10ms ⟹ 10× < 20×
    assert not r["ok"] and any(v["metric"] == "inv.amortize" for v in r["violations"]), r


def test_invariant_chain_gate_share_absolute_cap():
    """闸占比的**绝对**上限（基线对比之外的第二道）：on 比 off 贵 3× ⟹ 红。"""
    cur = _inv_cur(chain={"scenarios": [
        {"scenario": "chain-admit-on", "latency": {"p95_ms": 30.0}},
        {"scenario": "chain-admit-off", "latency": {"p95_ms": 10.0}}]})
    r = C.compare({}, cur)
    assert not r["ok"] and any(v["metric"] == "inv.gate_share" for v in r["violations"]), r


def test_mechanism_attribution_attaches_ids():
    """违规项挂机制 id；无法归因的项不硬塞。"""
    res = {"violations": [{"metric": "inv.write_amp", "scenario": "w"}],
           "warnings": [{"metric": "x", "scenario": "unknown"}]}
    C._attribute(res, {"w": ["state-storage"]})
    assert res["violations"][0]["mechanisms"] == ["state-storage"]
    assert "mechanisms" not in res["warnings"][0]
    assert res["mechanisms"] == ["state-storage"]


# ---- P3（ECC-0DAD768C782C，2026-12-25）：µs 级指标的绝对容差底 ----------------
def test_ratio_abs_floor_micro_noise_downgrades():
    """两端 <1ms 且绝对差 ≤0.25ms ⟹ WARN（25% 相对容差小于实测噪声）。"""
    res = {"violations": [], "warnings": []}
    C._ratio("runtime.p95_ms", "route-resolve", 0.026, 0.033, 1.25, res)
    assert not res["violations"] and res["warnings"], res
    assert res["warnings"][0].get("abs_floor") is True


def test_ratio_abs_floor_real_jump_still_red():
    """绝对差 >0.25ms ⟹ 仍判红（µs 级翻倍不算回归就没有门了）。"""
    res = {"violations": [], "warnings": []}
    C._ratio("runtime.p95_ms", "rate-guard", 0.5, 0.9, 1.25, res)
    assert res["violations"] and not res["warnings"], res


def test_ratio_above_floor_unchanged():
    """毫秒级以上完全按原判据（绝对底不参与）。"""
    res = {"violations": [], "warnings": []}
    C._ratio("state.p99_ms", "w1", 100.0, 200.0, 1.25, res)
    assert res["violations"] and not res["warnings"], res
