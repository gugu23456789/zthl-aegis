#!/usr/bin/env python3
"""gk_bench_chain.py — 端到端链路微基准（准入 / 无门禁对照 / 合并闸 / 机检）。

为什么存在（2026-12-25）
========================
现有五套只测**单点**：state 测写放大、satellite 测附属文件、gate 测原子更新、
release 测出包、runtime 测治理热点。共同缺口是**没有一条「一次动作走完全链」的场景**，
于是只能拿单点数字去论证端到端代价 —— ATC R1 明确把「baseline 弱 / workload 不对」
列为拒稿理由，这一套就是补那个洞。

四个场景（只改一处变量，其余完全相同）
  · chain-admit-on  ：校验（`_verify_checksum`）→ 闸判定（`register_check`）→ 读 state
                      → 改 `gate_data` → 写 state（含 checksum 重算）
  · chain-admit-off ：同上但**跳过**上面两步 ⟹ 与 on 的差 = 闸本身，和 = 状态路径
  · chain-merge     ：真 tag..HEAD 跑一次合并前置闸（`gk_merge_guard.check`），秒级
  · chain-review    ：纯 CPU 机检（`gk_paper_neighbors.check_registries`）作为「非状态路径」对照

口径
====
- 复用**真实模块**（`gk_state` / `gk_node_guard` / `gk_merge_guard` / `gk_paper_neighbors`），
  禁造影子实现；state 文件写在 tempdir，不碰真 state、不碰真池、不执行合并；
- 延迟 = 单次 op 的 wall（perf_counter），取 p50/p95/p99；
- 阈值写死在本文件（**不**从基线读，避免自证）；`ok=false` 只看 p95 超阈或调用异常；
- `--repeat N`：同场景重复 N 轮取**中位**（与 `gk_bench_compare` 的中位口径对齐），
  并记录 `runs` 与 `spread_cv`（p95 的相对极差）——单次采集等于随机数，三次重采
  state p99 走 563.7→774.6→569.2 就是教训。merge 场景强制 repeat=1（秒级全扫）。
- 挡位只改**强度**，不改**场景集合**（唯一例外：smoke 不跑 merge 全扫）：
  quick/full 都必须产出 `chain-merge`，否则基线少场景 ⟹ registry 的 `chain:chain-merge`
  悬空、合并前置闸拦下整次合并（2026-12-26 实测事故）。

用法
====
  python scripts/gk_bench_chain.py --quick --json
  python scripts/gk_bench_chain.py --full --repeat 3 --out-dir dist/bench
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(HERE).parent
sys.path.insert(0, HERE)

import gk_bench_common as C  # noqa: E402

# 阈值（毫秒）：先给宽松上界，只拦「数量级退化」；收紧须有实测依据。
THRESHOLDS = {
    "chain-admit-on": 100.0,
    "chain-admit-off": 100.0,
    "chain-merge": 180000.0,
    "chain-review": 5000.0,
}
# 强制单次的场景（秒级全扫，重复会让 full 变成十分钟级）
REPEAT_OVERRIDE = {"chain-merge": 1}
# 多轮采集中位后，p95 相对极差超过该值 ⟹ 标 noise（提示加重复次数，不判红）
NOISE_CV_WARN = 0.20
NODE = "ECO-VERIFY"          # standing 路线上的真实节点（register_check 可判）
STATE_BYTES = 128 * 1024


def _row(name, lat, errs, threshold_ms, detail="", runs=1):
    """汇总一次场景 → 与其它 bench 同形的行（scenario/ops/latency/ok/detail）。"""
    p = C.percentiles(lat) if lat else {"count": 0}
    lat_ms = {}
    if p.get("count"):
        # C.percentiles 已返回毫秒键（p50_ms/p95_ms/p99_ms），直接透传，禁二次换算
        lat_ms = {"count": p["count"], "p50_ms": p["p50_ms"],
                  "p95_ms": p["p95_ms"], "p99_ms": p["p99_ms"]}
    ok = not errs and (not p.get("count") or lat_ms.get("p95_ms", 0.0) <= float(threshold_ms))
    return {"scenario": name, "ops": p.get("count", 0), "latency": lat_ms,
            "threshold_ms": float(threshold_ms), "ok": bool(ok),
            "errors": errs[:5], "detail": detail, "runs": runs}


def _timeit(fn, n):
    """跑 n 次，返回 (latencies, errors)；异常即记错并停（不伪装成功）。"""
    lat, errs = [], []
    for _ in range(int(n)):
        t0 = C.now()
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — benchmark 记录失败，不伪装成功
            errs.append("%s: %s" % (type(e).__name__, e))
            break
        lat.append(C.now() - t0)
    return lat, errs


def _state_file(tmpdir):
    """在临时目录造一个**真实形态**的 state（含 `_checksum`，可被 gk_state 读写）。"""
    p = os.path.join(tmpdir, "state.json")
    C.init_state(p, target_bytes=STATE_BYTES, label="chain")
    return p


def run_admit(state_path, ops=50, with_gate=True):
    """准入链路：闸关时跳到「只读→改→写」，与闸开共享完全相同的读写代码。"""
    import gk_state as S
    import gk_node_guard as NG

    def one():
        if with_gate:
            info = NG.register_check(NODE)
            if not info.get("ok"):
                raise RuntimeError("UNKNOWN_NODE: %s" % info.get("error"))
            ver = S._verify_checksum(state_path)
            if ver.get("error"):
                raise RuntimeError("checksum: %s" % ver["error"])
        st = S._read_state(state_path)
        if st.get("error"):
            raise RuntimeError("read: %s" % st["error"])
        gd = st.setdefault("gate_data", {})
        gd["chain_probe"] = int(gd.get("chain_probe", 0)) + 1
        r = S._write_state(st, state_path)
        if r.get("error"):
            raise RuntimeError("write: %s" % r["error"])

    name = "chain-admit-on" if with_gate else "chain-admit-off"
    lat, errs = _timeit(one, ops)
    return _row(name, lat, errs, THRESHOLDS[name],
                detail="node=%s gate=%s state=%dKB" % (NODE, "on" if with_gate else "off",
                                                       STATE_BYTES // 1024))


def run_merge():
    """合并闸全扫：上一 tag → HEAD（无 tag 时显式跳过，不伪装成功）。"""
    try:
        out = subprocess.check_output(["git", "-C", str(ROOT), "tag", "--sort=-v:refname"],
                                      text=True, stderr=subprocess.DEVNULL)
        tags = [x.strip() for x in out.splitlines() if x.strip()]
        src = tags[0] if tags else ""
    except Exception:  # noqa: BLE001 — 非 git 环境
        src = ""
    if not src:
        return {"scenario": "chain-merge", "ops": 0, "latency": {"count": 0},
                "threshold_ms": THRESHOLDS["chain-merge"], "ok": True,
                "errors": [], "detail": "无 tag（跳过全扫）", "runs": 1}
    import gk_merge_guard as MG
    t0 = C.now()
    errs = []
    try:
        r = MG.check(str(ROOT), src, "HEAD")
        if not r.get("decision"):
            errs.append("merge guard 无 decision: %r" % (r,))
    except Exception as e:  # noqa: BLE001
        errs.append("%s: %s" % (type(e).__name__, e))
    lat = [C.now() - t0]
    return _row("chain-merge", lat, errs, THRESHOLDS["chain-merge"],
                detail="%s..HEAD 一次全扫" % src)


def run_review(ops=5):
    """非状态路径对照：同赛道近邻集检查（纯 CPU，不写盘）。

    2026-12-29（导出面闭包臂）：`gk_paper_neighbors` 属导出排除面（双盲投稿事实面）⟹
    公开包无该模块时**显式跳过**（ops=0 + detail 写明），不伪装测过、不抛穿 bench。
    """
    try:
        import gk_paper_neighbors as PN
    except ImportError:
        return _row("chain-review", [], [], THRESHOLDS["chain-review"],
                    detail="跳过：gk_paper_neighbors 不在公开面（导出排除）")
    lat, errs = [], []
    for _ in range(int(ops)):
        t0 = C.now()
        try:
            res = PN.check_registries()
            if not res.get("ok"):
                errs.append("neighbors: %s" % (res.get("errors") or [])[:2])
                break
        except Exception as e:  # noqa: BLE001
            errs.append("%s: %s" % (type(e).__name__, e))
            break
        lat.append(C.now() - t0)
    return _row("chain-review", lat, errs, THRESHOLDS["chain-review"],
                detail="paper-neighbors check（无写盘）")


def _median_row(rows):
    """单场景多轮 → 一行：委托 `gk_bench_common.median_rows`（单一实现，禁双份逻辑）。

    注意形状：`rows` 是**同一场景**的 N 次重复，所以每轮只含一行
    （`[[r] for r in rows]`），否则会被当成「一轮里有 N 个场景」而走直通分支。
    """
    return C.median_rows([[r] for r in rows], noise_cv_warn=NOISE_CV_WARN)[0] if rows else {}


def _markdown(result):
    rows = [[s["scenario"], s["ops"], s["latency"].get("p50_ms"),
             s["latency"].get("p95_ms"), s["latency"].get("p99_ms"),
             s["threshold_ms"], s.get("runs", 1), s.get("spread_cv", ""),
             s["ok"], s["detail"]] for s in result["scenarios"]]
    return "\n".join([
        "# gk_bench_chain — %s（repeat=%d）" % (result["mode"], result["config"]["repeat"]), "",
        "端到端链路：admit-on / admit-off 只差「是否执行闸判定」⟹ 差值是闸本身；"
        "merge 与 review 分别是「秒级全扫」与「纯 CPU」对照。阈值见 `THRESHOLDS`（毫秒）。", "",
        C.md_table(["scenario", "ops", "p50_ms", "p95_ms", "p99_ms", "threshold_ms",
                    "runs", "spread_cv", "ok", "detail"], rows),
    ])


# 挡位 → 强度 + 是否跑 merge 全扫。**场景集合**本身就是覆盖判据（registry 的 `chain:*`
#   按基线里的场景名展开）⟹ 除 smoke（形态自检，不跑秒级全扫）外，quick/full 必须同集合：
#   quick 漏掉 chain-merge 会让基线少一个场景 ⟹ 登记表悬空、merge 前置闸直接拦（2026-12-26
#   实测就是这么红的：`[merge-gate] bench 场景悬空：chain:chain-merge`）。
MODES = {
    "smoke": {"ops": 3, "review": 1, "merge": False, "repeat": 1},
    "quick": {"ops": 20, "review": 3, "merge": True, "repeat": 3},
    "full": {"ops": 60, "review": 10, "merge": True, "repeat": 3},
}


def scenario_names(mode):
    """该挡位产出的场景名（唯一可机检的场景集合定义，供 `--collect`/测试对齐）。"""
    names = ["chain-admit-on", "chain-admit-off", "chain-review"]
    return names + ["chain-merge"] if MODES[mode]["merge"] else names


def main(argv=None):
    """链式场景 bench 入口：解析挡位/轮次，跑 admit→review→merge 链路并输出表格或 JSON。"""
    p = argparse.ArgumentParser(prog="gk_bench_chain.py")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--repeat", type=int, default=0,
                   help="每场景重复轮次（0=按挡位默认：smoke 1 / quick 3 / full 3）")
    p.add_argument("--out-dir", default="")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    mode = "smoke" if a.smoke else ("full" if a.full else "quick")
    m = MODES[mode]
    ops, n_review, do_merge = m["ops"], m["review"], m["merge"]
    repeat = int(a.repeat) if a.repeat > 0 else m["repeat"]
    plan = [("chain-admit-on", lambda d: run_admit(d, ops, True)),
            ("chain-admit-off", lambda d: run_admit(d, ops, False)),
            ("chain-review", lambda d: run_review(n_review))]
    if do_merge:
        plan.append(("chain-merge", lambda d: run_merge()))
    with tempfile.TemporaryDirectory(prefix="gk-bench-chain-") as tmp:
        state_path = _state_file(tmp)
        scenarios = []
        for name, fn in plan:
            reps = REPEAT_OVERRIDE.get(name, repeat)
            rows = []
            for i in range(reps):
                print("[bench-chain] %s run %d/%d" % (name, i + 1, reps), file=sys.stderr)
                rows.append(fn(state_path))
            scenarios.append(_median_row(rows))
    result = {
        "ok": all(s["ok"] for s in scenarios),
        "mode": mode,
        "config": {"ops_per_scenario": ops, "review_ops": n_review,
                   "merge": do_merge, "repeat": repeat,
                   "repeat_override": REPEAT_OVERRIDE, "state_bytes": STATE_BYTES,
                   "node": NODE},
        "scenarios": scenarios,
    }
    result["markdown"] = _markdown(result)
    if a.out_dir:
        jp, mp = C.write_report(result, a.out_dir, "gk_bench_chain-" + mode)
        print("[bench-chain] report=%s %s" % (jp, mp), file=sys.stderr)
    if a.json:
        print(json.dumps({k: v for k, v in result.items() if k != "markdown"},
                         ensure_ascii=False))
    else:
        print(result["markdown"])
        print()
        print(json.dumps({k: v for k, v in result.items() if k != "markdown"},
                         ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
