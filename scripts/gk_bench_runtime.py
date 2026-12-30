#!/usr/bin/env python3
"""gk_bench_runtime.py — 治理热点微基准（路由 / 计划指针 / 速率闸 / SDK 封套 / SDK 日志 / 状态校验 / 证据回查 / 合并闸）。

为什么存在（2026-11-14）
========================
state / satellite / gate 三套 bench 只覆盖**持久化写路径**；2026-11 新增的热点是
「每次工具调用 / 每次派发」都会走的治理面：

  · `gk_route_center.pick_active_worktree` —— 唯一路由链（纯函数，四级优先级）；
  · `pre_tool_hook._pointer_plan_draft`   —— 指针计划定稿门（每次编辑判定一次）；
  · `gk_worktree_pool.rate_guard`         —— 热池派发限流（每次分配记一笔）；
  · `gk_merge_guard.check`                —— 合并前置闸（每次合并全扫，full 才跑）。

这些路径退化不会体现在 state 写放大上，但会直接拖慢日常操作，因此单独成表。

2026-12-29 追加 SDK 两条（本版最大新增面，实测依据见 `bench.map` 的 `sdk-contract`）：
  · `gk_sdk.Client.call` 的**成功封套**路径（`_finish` → 契约校验 + evidence 哈希）——
    旧实现每次调用都读盘解析 `schema/gk-sdk-1.json`（WSL /mnt/c p50 9.9ms，占一次
    `state.get` 的 96%），契约快照后 p50 0.37ms（其中 0.25ms 是 state 读，已是本场景地板）；
  · `gk_sdk_log.record`（每次调用一条脱敏日志）——跨平台差 170×（WSL 0.07ms /
    Windows 12ms），故与封套分开测、阈值按平台上界给。
原 `sdk-contract` 的 waiver 写的是「契约层无运行期热路径」，与上面的实测不符 ⟹ 本套件接管。

本工具**只读 / 只写临时目录**，不改 state、不碰真池、不执行合并。

口径
====
- 延迟 = 单次调用 wall（perf_counter），取 p50/p95/p99；
- 阈值写在本文件（**不**从基线读，避免自证）；`ok=false` 只看 p95 超阈或调用异常；
- quick 跑前五条（毫秒级；`sdk-log-append` 在 Windows 上每次约 12ms）；full 追加合并闸
  全扫（秒级）；smoke 用于 CI 冒烟。
- `sdk-envelope` 先热身一次再计时：首次调用含契约冷解析（/mnt/c 上 9.5ms），smoke 的小样本
  会被冷启动吃掉；热身失败直接判错（不伪装成功）。
- 两条 SDK 场景各自把 `GK_SDK_LOG` 钉成确定值（封套=关、日志=开 + digest 级），退出即恢复，
  禁污染调用方 shell。

用法
====
  python scripts/gk_bench_runtime.py --quick --json
  python scripts/gk_bench_runtime.py --full --out-dir dist/bench
"""
import argparse
import contextlib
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
import gk_route_center as RC  # noqa: E402
import gk_worktree_pool as WP  # noqa: E402
import pre_tool_hook as HK  # noqa: E402

# 阈值（毫秒）：先给宽松上界，只拦「数量级退化」；收紧须有实测依据。
THRESHOLDS = {
    "route-resolve": 5.0,
    "plan-pointer": 100.0,
    "rate-guard": 50.0,
    # SDK 封套（日志关）：契约快照后 p95 = 1.2ms（/mnt/c，含 state 读 0.6ms）；
    #   退回「每次读盘」则 p50 9.9 / p95 21ms ⟹ 20ms 就是那条线（实测，不是拍的）。
    "sdk-envelope": 20.0,
    # SDK 日志落盘：WSL 0.17ms / Windows 27ms（实时扫描 + flock）⟹ 按平台上界给 200ms，
    #   只拦「fsync / 整文件重写 / 每次重建目录」这类数量级退化。
    "sdk-log-append": 200.0,
    # 可信执行（2026-12-29）：准入前状态完整性校验（_verify_checksum 读+重算）；
    #   32KB 状态 WSL 亚毫秒级 ⟹ 50ms 只拦数量级退化（如每次全量重解析/跨盘复制）。
    "state-verify": 50.0,
    # 可验证治理（2026-12-29）：evidence 回查（按 request_id 扫 sdk-log，脱敏白名单回传）；
    #   WSL 亚毫秒级，Windows 实时扫描可到十毫秒级 ⟹ 100ms 上界。
    "evidence-lookup": 100.0,
    "merge-guard": 120000.0,
}

_PLAN_STEM = "2026-11-03-next-version-performance-mainline"   # 真实 frozen 计划
_WORKTREES = ["/bench/main", "/bench/wt1", "/bench/wt2", "/bench/wt3",
              "/bench/wt4", "/bench/wt5", "/bench/wt6", "/bench/wt7"]


def _timeit(fn, n):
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


def _row(name, lat, errs, threshold_ms, detail=""):
    p = C.percentiles(lat)
    p95 = p.get("p95_ms")
    ok = not errs and p95 is not None and float(p95) <= float(threshold_ms)
    return {
        "scenario": name,
        "ops": len(lat),
        "latency": p,
        "threshold_ms": threshold_ms,
        "ok": bool(ok),
        "errors": errs[:5],
        "detail": detail,
    }


def run_route(n):
    """场景 `route-resolve`：`pick_active_worktree` 按 state 命中指定槽（命中即通过）。"""
    def call():
        r = RC.pick_active_worktree(state_worktree=_WORKTREES[2], cwd=_WORKTREES[4],
                                    worktrees=_WORKTREES, main_repo=_WORKTREES[0])
        if r.get("source") != "state" or r.get("worktree") != _WORKTREES[2]:
            raise RuntimeError("route 结果不符: %r" % (r,))
    lat, errs = _timeit(call, n)
    return _row("route-resolve", lat, errs, THRESHOLDS["route-resolve"],
                "pick_active_worktree（state 命中）")


def run_plan_pointer(n):
    """场景 `plan-pointer`：frozen 计划不得被判 draft（判据路径 + META 解析）。"""
    def call():
        # 真实计划文件存在且 frozen ⟹ 必须返回 False（判据路径 + META 解析）
        if HK._pointer_plan_draft(_PLAN_STEM):
            raise RuntimeError("frozen 计划被误判为 draft")
    lat, errs = _timeit(call, n)
    return _row("plan-pointer", lat, errs, THRESHOLDS["plan-pointer"],
                "pre_tool_hook._pointer_plan_draft")


def run_rate_guard(n):
    """场景 `rate-guard`：`gk_worktree_pool.rate_guard` 在临时池根下的限流热路径。"""
    tmp = Path(tempfile.mkdtemp(prefix="gk_bench_rate_"))
    base = 1_700_000_000.0

    def call():
        # now 每次跳 1h：窗口内恒为空 ⟹ 走「读 + 追加」完整路径（不触发 limited 短路）
        nonlocal_i = call.i
        r = WP.rate_guard(tmp, "bench-sid", now=base + nonlocal_i * 3600.0)
        call.i += 1
        if r.get("limited"):
            raise RuntimeError("rate_guard 误判 limited: %r" % (r,))
    call.i = 0
    lat, errs = _timeit(call, n)
    return _row("rate-guard", lat, errs, THRESHOLDS["rate-guard"],
                "gk_worktree_pool.rate_guard（临时池根）")


_SDK_STATE_BYTES = 32 * 1024


@contextlib.contextmanager
def _env_guard(**pairs):
    """临时覆盖环境变量（场景内确定化；退出即恢复，禁污染调用方 shell）。"""
    old = {k: os.environ.get(k) for k in pairs}
    os.environ.update({k: str(v) for k, v in pairs.items()})
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def run_sdk_envelope(n):
    """SDK 成功封套：`Client.call("state.get")` → 动词 → `_finish`（契约校验 + evidence 哈希）。"""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import gk_sdk
    tmp = tempfile.mkdtemp(prefix="gk_bench_sdk_env_")
    st = os.path.join(tmp, "state.json")
    C.init_state(st, target_bytes=_SDK_STATE_BYTES, label="sdk")
    # 日志成本由 sdk-log-append 单列：这里关日志，测的才是封套本身（不混两项）。
    with _env_guard(GK_SDK_LOG="0"):
        client = gk_sdk.Client(state_file=st)
        warm = client.call("state.get", path="stage")   # 冷解析（契约首读）不进分位
        if not warm.get("ok"):
            return _row("sdk-envelope", [], ["warmup: %r" % (warm.get("error"),)],
                        THRESHOLDS["sdk-envelope"], "热身失败（成功封套路径不可用）")

        def call():
            r = client.call("state.get", path="stage")
            if not r.get("ok"):
                raise RuntimeError("sdk 封套失败: %r" % (r.get("error"),))
        lat, errs = _timeit(call, n)
    return _row("sdk-envelope", lat, errs, THRESHOLDS["sdk-envelope"],
                "Client.call(state.get) → _finish（契约校验 + evidence_id；日志关）")


def run_sdk_log_append(n):
    """SDK 调用审计落盘：`gk_sdk_log.record`（脱敏摘要 + flock + append）。"""
    import gk_sdk_log as L
    tmp = tempfile.mkdtemp(prefix="gk_bench_sdk_log_")
    st = os.path.join(tmp, "state.json")
    with open(st, "w", encoding="utf-8") as fh:
        json.dump({"stage": "bench"}, fh)
    with _env_guard(GK_SDK_LOG="1", GK_SDK_LOG_LEVEL="digest"):
        def call():
            rec = L.record(st, "state.get", tier="read", ok=True, evidence_id="0" * 16,
                           request_id="bench", request={"path": "stage"})
            if not rec:
                raise RuntimeError("sdk-log 未落盘（record 返回 None）")
        lat, errs = _timeit(call, n)
    return _row("sdk-log-append", lat, errs, THRESHOLDS["sdk-log-append"],
                "gk_sdk_log.record（digest 级 + flock，临时 state）")


def run_state_verify(n):
    """可信执行：准入前的状态完整性校验（`gk_state._verify_checksum`，只读）。"""
    import gk_state as GS
    tmp = tempfile.mkdtemp(prefix="gk_bench_state_verify_")
    st = os.path.join(tmp, "state.json")
    C.init_state(st, target_bytes=_SDK_STATE_BYTES, label="verify")
    warm = GS._verify_checksum(st)
    if warm.get("error") or warm.get("ok") is False:
        return _row("state-verify", [], ["warmup: %r" % (warm,)], THRESHOLDS["state-verify"],
                    "热身失败（校验路径不可用）")

    def call():
        v = GS._verify_checksum(st)
        if v.get("error") or v.get("ok") is False:
            raise RuntimeError("verify 失败: %r" % (v,))
    lat, errs = _timeit(call, n)
    return _row("state-verify", lat, errs, THRESHOLDS["state-verify"],
                "gk_state._verify_checksum（准入前完整性校验）")


def run_evidence_lookup(n):
    """可验证治理：按 request_id 回查 SDK 调用证据（`gk_sdk_log.find_evidence`）。"""
    import gk_sdk_log as L
    tmp = tempfile.mkdtemp(prefix="gk_bench_evidence_")
    st = os.path.join(tmp, "state.json")
    with open(st, "w", encoding="utf-8") as fh:
        json.dump({"stage": "bench"}, fh)
    with _env_guard(GK_SDK_LOG="1", GK_SDK_LOG_LEVEL="digest"):
        for i in range(20):
            L.record(st, "state.get", tier="read", ok=True,
                     evidence_id="%016d" % i, request_id="ev-%d" % i,
                     request={"path": "stage"})
        warm = L.find_evidence(st, request_id="ev-10")
        if warm.get("disabled") or not warm.get("found"):
            return _row("evidence-lookup", [], ["warmup: 证据回查未命中"],
                        THRESHOLDS["evidence-lookup"], "热身失败（证据回查不可用）")

        def call():
            r = L.find_evidence(st, request_id="ev-10")
            if r.get("disabled") or not r.get("found"):
                raise RuntimeError("evidence 回查未命中")
        lat, errs = _timeit(call, n)
    return _row("evidence-lookup", lat, errs, THRESHOLDS["evidence-lookup"],
                "gk_sdk_log.find_evidence（脱敏证据回查）")


def run_merge_guard():
    """full 专用：对「上一 tag → HEAD」跑一次 pre-merge 闸（只读 git 命令）。"""
    src = ""
    try:
        out = subprocess.check_output(["git", "-C", str(ROOT), "tag", "--sort=-v:refname"],
                                      text=True, stderr=subprocess.DEVNULL)
        tags = [x.strip() for x in out.splitlines() if x.strip()]
        src = tags[0] if tags else ""
    except Exception:  # noqa: BLE001 — 非 git 环境
        src = ""
    if not src:
        return {"scenario": "merge-guard", "ops": 0, "latency": {"count": 0},
                "threshold_ms": THRESHOLDS["merge-guard"], "ok": True,
                "errors": [], "detail": "无 tag（跳过全扫）"}
    import gk_merge_guard as MG
    t0 = C.now()
    errs = []
    try:
        r = MG.check(str(ROOT), src, "HEAD")
        if not r.get("decision"):
            errs.append("merge guard 无 decision: %r" % (r,))
    except Exception as e:  # noqa: BLE001
        errs.append("%s: %s" % (type(e).__name__, e))
    wall_ms = C.pct_ms(C.now() - t0)
    ok = not errs and wall_ms <= float(THRESHOLDS["merge-guard"])
    return {"scenario": "merge-guard", "ops": 1,
            "latency": {"count": 1, "p50_ms": wall_ms, "p95_ms": wall_ms, "p99_ms": wall_ms},
            "threshold_ms": THRESHOLDS["merge-guard"], "ok": bool(ok),
            "errors": errs[:5], "detail": "%s..HEAD 一次全扫" % src}


def _markdown(result):
    rows = [[s["scenario"], s["ops"], s["latency"].get("p50_ms"),
             s["latency"].get("p95_ms"), s["latency"].get("p99_ms"),
             s["threshold_ms"], s["ok"], s["detail"]] for s in result["scenarios"]]
    return "\n".join([
        "# gk_bench_runtime — %s" % result["mode"], "",
        "治理热点（路由 / 计划指针 / 速率闸 / SDK 封套 / SDK 日志 / 状态校验 / 证据回查 / 合并闸）；"
        "阈值见本文件 `THRESHOLDS`（毫秒）。", "",
        C.md_table(["scenario", "ops", "p50_ms", "p95_ms", "p99_ms",
                    "threshold_ms", "ok", "detail"], rows),
    ])


def main(argv=None):
    """运行时 bench 入口：解析挡位/轮次，逐场景采样并输出表格或 JSON。"""
    p = argparse.ArgumentParser(prog="gk_bench_runtime.py")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--out-dir", default="")
    p.add_argument("--json", action="store_true")
    p.add_argument("--repeat", type=int, default=0,
                   help="采样轮次（0=按挡位：smoke 1 / quick|full 3）；多轮取分位中位并记 spread_cv")
    a = p.parse_args(argv)
    if a.smoke:
        mode, n_route, n_plan, n_rate, do_merge = "smoke", 5, 3, 5, False
        n_sdk_env, n_sdk_log, n_verify, n_evidence = 5, 5, 5, 5
    elif a.full:
        mode, n_route, n_plan, n_rate, do_merge = "full", 5000, 200, 500, True
        n_sdk_env, n_sdk_log, n_verify, n_evidence = 2000, 500, 1000, 500
    else:
        mode, n_route, n_plan, n_rate, do_merge = "quick", 2000, 100, 300, False
        n_sdk_env, n_sdk_log, n_verify, n_evidence = 500, 200, 300, 200
    def _collect():
        rows = [run_route(n_route), run_plan_pointer(n_plan), run_rate_guard(n_rate),
                run_sdk_envelope(n_sdk_env), run_sdk_log_append(n_sdk_log),
                run_state_verify(n_verify), run_evidence_lookup(n_evidence)]
        if do_merge:
            rows.append(run_merge_guard())
        return rows

    repeat = C.repeat_of(mode, a.repeat)
    scenarios = C.median_rows([_collect() for _ in range(repeat)])
    result = {
        "ok": all(s["ok"] for s in scenarios),
        "mode": mode,
        "config": {"route_ops": n_route, "plan_ops": n_plan, "rate_ops": n_rate,
                   "sdk_envelope_ops": n_sdk_env, "sdk_log_ops": n_sdk_log,
                   "state_verify_ops": n_verify, "evidence_lookup_ops": n_evidence,
                   "merge_guard": do_merge, "repeat": repeat},
        "scenarios": scenarios,
    }
    result["markdown"] = _markdown(result)
    if a.out_dir:
        jp, mp = C.write_report(result, a.out_dir, "gk_bench_runtime-" + mode)
        print("[bench-runtime] report=%s %s" % (jp, mp), file=sys.stderr)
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
