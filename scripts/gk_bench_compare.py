#!/usr/bin/env python3
"""gk_bench_compare.py — benchmark 版本基线对比（S5 / M5）。

口径：
  · **基线** = 上一版本的 full/quick 结果 + 环境指纹（`gk-bench-baseline/v1`）；
  · **当前** = 本轮 quick（CI）或 full（夜间）的三份 JSON；
  · **回归判定**（ratio ≤ `--tolerance`，缺省 1.25）：state 写放大 / p99、卫星写放大、
    gate 写放大、runtime 热点 p95/p99；基线里为 `null` 的指标（如 read 的 write_amp）跳过；
  · **runtime**（2026-12-24）：治理热点（路由 / 计划指针 / 速率闸 / 合并闸）此前只跑不进基线，
    ⟹ 「日常操作变慢」只能靠人看报告。现值纳入基线：`ok=false` 硬红（阈值在 bench 侧
    `gk_bench_runtime.THRESHOLDS`，不从基线读，避免自证）；p95/p99 超容差判回归
    （跨环境夜间作业用 `--no-ratio` 降 WARN）；基线有而当前缺该场景 ⟹ 红；新场景 ⟹ WARN；
  · **chain**（2026-12-25）：端到端链路（准入 on/off 双态 + 合并闸 + 纯 CPU 机检）。
    单点口径只能证明「写状态贵」，说明不了「装闸 vs 不装闸差多少」；chain 用同一段读写
    代码的两种开关态给出差值，并额外比 `chain.gate_share`（on/off 比值）——它上升意味着
    **闸本身**变贵，而不是状态路径变慢。`chain.noise`（spread_cv>0.2）只 WARN。
  · **硬失败**：任一场景 `success_ops < total_ops`、崩溃 `checksum_ok` 不全、`tmp_left > 0`；
  · 发布门 wall（doc-release / security-lint）缺省只 **WARN**（CI 抖动大），
    `--strict-release` 才升为失败。
  · **跨环境尾放大**（2027-01-01）：`--no-ratio` 模式下 `inv.tail_mult`（p99/p50）
    降级 WARN（共享 runner 调度抖动会打穿该形状判据）；同环境严格模式仍判红。
  · 新增场景没有基线 ⟹ WARN（不阻断），避免新基准一上来就红。

用法：
  python3 scripts/gk_bench_compare.py --baseline references/bench-baseline.json \
      --state cur-state.json --satellite cur-sat.json --gate cur-gate.json \
      --release cur-rel.json --runtime cur-runtime.json --json
  # 2026-12-26（owner 裁定「收敛成统一入口」）：一条命令采齐六套 + 比对/写基线，
  #   挡位口径只在 SUITE_SPEC 里定义一次（禁再手拼六条命令：漏挡位 = 静默少场景）。
  python3 scripts/gk_bench_compare.py --collect --mode full --baseline references/bench-baseline.json
  python3 scripts/gk_bench_compare.py --collect --mode full --out-dir dist/bench \
      --init-baseline references/bench-baseline.json
"""
import argparse
import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _repo_path(p: str) -> str:
    """仓库内文件（基线）相对路径按**技能根**解析，不按调用方 cwd。

    2026-12-27 实测（owner：「一键链总会有路径归一化漏洞」）：`cd /tmp` 后跑
    `gk_bench_compare.py --collect` 直接报「基线不存在: references/bench-baseline.json」
    —— 默认值是相对串，而一键链的 cwd 不由调用方保证。
    """
    return p if not p or os.path.isabs(p) else os.path.join(_ROOT, p)


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _env() -> dict:
    return {"os": platform.platform(), "python": platform.python_version(),
            "machine": platform.machine(), "cpu_count": os.cpu_count()}


def _git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:                       # noqa: BLE001 — 非 git 环境
        return ""


# 2026-11-08（owner 裁定「性能掉了要能区分原因」）：机制模块 —— 改动它们会直接改变
#   bench 探针测到的物理行为（写路径/锁/卫星/claim），是「机制变化」的判据面。
_MECH_MODULES = (
    "scripts/gk_json_utils.py", "scripts/gk_state.py", "scripts/gk_satellite.py",
    "scripts/gk_state_patch.py", "scripts/gk_state_wal.py", "scripts/gk_write_claims.py",
    "gatekeeper-cli.sh",
)


def _changed_since(base_head: str, repo: str = ".") -> list:
    """基线 commit → HEAD 改过的文件（无基线/无 git ⟹ 空）。"""
    if not base_head:
        return []
    try:
        out = subprocess.check_output(
            ["git", "-C", repo, "diff", "--name-only", "%s..HEAD" % base_head],
            text=True, stderr=subprocess.DEVNULL)
    except Exception:                       # noqa: BLE001 — 非 git / 基线不可达
        return []
    return [x.strip() for x in out.splitlines() if x.strip()]


def _has_amp_state(bench: dict) -> bool:
    for s in (((bench or {}).get("state") or {}).get("scenarios") or []):
        if "amp_per_state" in s:
            return True
    return False


def _p99(scenario: dict):
    """p99 读取：真实 bench 把延迟放在 `latency.p99_ms`；旧夹具/旧基线在顶层。

    2026-11-14 修正：原实现只读顶层键 ⟹ 真实 full/quick 报告的 p99 对比**恒为空操作**。
    """
    s = scenario or {}
    lat = s.get("latency") or {}
    v = lat.get("p99_ms")
    return s.get("p99_ms") if v is None else v


def _lat(scenario: dict, key: str):
    """任一分位读取（`latency.<key>` 优先，回落顶层）：runtime 的 p95 也走同一口径。"""
    s = scenario or {}
    v = (s.get("latency") or {}).get(key)
    return s.get(key) if v is None else v


# 绝对不变量（2026-12-25）：不吃基线、不吃机器快慢，只判**形状**。
#   背景 = 用户裁定「基准测试是用来抓痛点的，不是搞一堆固定时间开销」：
#   比值/斜率/摊薄比在三轮重采间的漂移远小于绝对毫秒，是能判红的部分。
_INV = {
    "tail_mult_max": 10.0,    # p99/p50 —— 尾放大（锁竞争/IO 抖动的可判形态）
    "write_amp_max": 8.0,     # state / satellite 写放大（1 次逻辑写实际落盘倍数）
    "gate_slope_max": 6.0,    # 4× state 的成本倍数上限（p50；线性≈4，超 6 判超线性）
    "amortize_min": 20.0,     # 逐条 vs 批 100 的每条成本比（批写必须摊薄 ≥20×）
    "gate_share_max": 2.0,    # chain admit-on/off 的 p95 比（宽松上界：只拦「闸贵一个量级」）
}
_GATE_RX = re.compile(r"^(.+)-s(\d+)(?:-p(\d+))?$")
_SAT_RX = re.compile(r"^(.+)-n(\d+)-b(\d+)-p(\d+)$")


def _invariants(cur: dict, res: dict, sections, *, no_ratio: bool = False) -> None:
    """按套件算绝对不变量；超限进 violations（带 `invariant: True` 便于区分回归项）。

    有 `noise` 标记（spread_cv>0.2）的场景降级 WARN —— 噪声里的形态偏差不判红，
    但持续出现会留在 warnings 里，逼人或加重复或改口径。

    2027-01-01（bench-nightly 实测）：跨环境（Windows 基线 vs ubuntu-24.04 runner）时
    `p99/p50` 尾放大对调度/IO 抖动敏感（实测 w32/w8 写场景 11.2–20.3x，但 success 全满、
    spread_cv 低），同一写场景在共享 runner 上不满足「机器无关」假设。`no_ratio=True`
    （`--no-ratio`，跨环境夜间作业/预检异环境）时把 tail_mult 降级 WARN；同环境严格模式
    仍判红（test_invariant_tail_mult_red_when_exceeded 守住）。
    """
    def add(metric, scenario, detail, soft=False):
        (res["warnings"] if soft else res["violations"]).append(
            {"metric": metric, "scenario": scenario, "detail": detail, "invariant": True})

    # ① 尾放大
    for suite in ("state", "satellite", "gate", "runtime", "chain"):
        if suite not in sections:
            continue
        for s in ((cur.get(suite) or {}).get("scenarios") or []):
            p50, p99 = _lat(s, "p50_ms"), _p99(s)
            if not p50 or not p99 or float(p50) <= 0:
                continue
            ratio = float(p99) / float(p50)
            if ratio > _INV["tail_mult_max"]:
                add("inv.tail_mult", s.get("scenario"),
                    "p99/p50=%.1fx > %.0fx（尾放大）" % (ratio, _INV["tail_mult_max"]),
                    soft=bool(s.get("noise")) or bool(no_ratio))
    # ② 写放大（gate 的 payload 极小 ⟹ 放大由 state 体积决定，不设同一上限）
    for suite in ("state", "satellite"):
        if suite not in sections:
            continue
        for s in ((cur.get(suite) or {}).get("scenarios") or []):
            amp = s.get("write_amp")
            if amp is None:
                continue
            if float(amp) > _INV["write_amp_max"]:
                add("inv.write_amp", s.get("scenario"),
                    "write_amp=%.2fx > %.1fx" % (float(amp), _INV["write_amp_max"]))
    # ③ gate 状态斜率：同 op+payload，512K 相对 128K 的 p50 倍数（4× 状态 ≤ 6× 成本）
    if "gate" in sections:
        groups = {}
        for s in ((cur.get("gate") or {}).get("scenarios") or []):
            m = _GATE_RX.match(str(s.get("scenario") or ""))
            p50 = _lat(s, "p50_ms")
            if not m or not p50:
                continue
            key = (m.group(1), m.group(3) or "-")
            groups.setdefault(key, {})[int(m.group(2))] = float(p50)
        for (op, pay), sizes in groups.items():
            small, big = sizes.get(131072), sizes.get(524288)
            if not small or not big:
                continue
            slope = big / small
            if slope > _INV["gate_slope_max"]:
                add("inv.gate_slope", "%s-p%s" % (op, pay),
                    "512K/128K 的 p50=%.1fx > %.1fx（4× 状态超线性）"
                    % (slope, _INV["gate_slope_max"]))
    # ④ satellite 摊薄：同 kind，b=1 的每条成本 / b=100 的每条成本
    if "satellite" in sections:
        per = {}
        for s in ((cur.get("satellite") or {}).get("scenarios") or []):
            m = _SAT_RX.match(str(s.get("scenario") or ""))
            p50 = _lat(s, "p50_ms")
            if not m or not p50:
                continue
            kind, batch = m.group(1), int(m.group(3))
            per[(kind, batch)] = float(p50) / max(batch, 1)
        for kind in {k for k, _ in per}:
            one, hundred = per.get((kind, 1)), per.get((kind, 100))
            if not one or not hundred:
                continue
            ratio = one / hundred
            if ratio < _INV["amortize_min"]:
                add("inv.amortize", "%s-b1/b100" % kind,
                    "逐条/批100 的每条成本=%.1fx < %.0fx（批写没摊薄 ⟹ 逐条不可用的前提被打破，"
                    "口径要重定）" % (ratio, _INV["amortize_min"]))
    # ⑤ chain：闸占比（绝对上限；基线对比仍在 chain.gate_share）
    if "chain" in sections:
        cmap = {s.get("scenario"): s for s in ((cur.get("chain") or {}).get("scenarios") or [])}
        on, off = cmap.get("chain-admit-on"), cmap.get("chain-admit-off")
        if on and off:
            pon, poff = _lat(on, "p95_ms"), _lat(off, "p95_ms")
            if pon and poff and float(poff) > 0:
                share = float(pon) / float(poff)
                if share > _INV["gate_share_max"]:
                    add("inv.gate_share", "admit-on/off",
                        "on/off p95=%.2fx > %.2fx（闸本身变贵）" % (share, _INV["gate_share_max"]),
                        soft=bool(on.get("noise") or off.get("noise")))


def _mech_map(cur: dict) -> dict:
    """bench 场景名 → 机制 id 列表（读 `references/mechanism-registry.json` 的 `bench.map`）。

    通配 `suite:*` 按本轮实际场景展开；registry 缺失/损坏 ⟹ 空表（归因是增强信息，不判红）。
    """
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                     "references", "mechanism-registry.json")
    try:
        reg = _load(p)
    except (OSError, ValueError):
        return {}
    bmap = ((reg.get("bench") or {}).get("map") or {})
    out = {}
    for mid, refs in bmap.items():
        for ref in (refs or []):
            suite, _, name = str(ref).partition(":")
            if name == "*":
                for s in ((cur.get(suite) or {}).get("scenarios") or []):
                    if s.get("scenario"):
                        out.setdefault(str(s["scenario"]), []).append(str(mid))
            elif name:
                out.setdefault(name, []).append(str(mid))
    return {k: sorted(set(v)) for k, v in out.items()}


def _attribute(res: dict, mmap: dict) -> None:
    """把红/WARN 项归因到机制（人一眼知道该找谁）；同时给出本轮涉及的机制清单。"""
    involved = set()
    for item in (res.get("violations") or []) + (res.get("warnings") or []):
        mids = mmap.get(str(item.get("scenario") or ""))
        if mids:
            item["mechanisms"] = mids
            involved.update(mids)
    res["mechanisms"] = sorted(involved)


def _amp_key(b: dict, c: dict) -> str:
    """两侧都有**正值** `amp_per_state` 时用它；否则回落兼容别名 `write_amp`。

    2026-11-14：amp_per_state 在 2 位小数时代会被舍成 0.0 ⟹ 不能拿 0 当分母；
    现在 bench 侧保留 4 位小数，且这里显式要求两侧 > 0 才切换口径。
    """
    bv = (b or {}).get("amp_per_state")
    cv = (c or {}).get("amp_per_state")
    try:
        if bv is not None and cv is not None and float(bv) > 0 and float(cv) > 0:
            return "amp_per_state"
    except (TypeError, ValueError):
        pass
    return "write_amp"


def _commits_since(base_head: str, repo: str = ".") -> int:
    """基线 commit 到 HEAD 的提交数（无基线/无 git ⟹ 0）。"""
    if not base_head:
        return 0
    try:
        out = subprocess.check_output(
            ["git", "-C", repo, "rev-list", "--count", "%s..HEAD" % base_head],
            text=True, stderr=subprocess.DEVNULL)
        return int(out.strip() or 0)
    except Exception:                       # noqa: BLE001 — 基线不可达
        return 0


def diagnose(res: dict, baseline: dict, current: dict, repo: str = ".") -> dict:
    """把 violations 归因成三类（2026-11-08，owner 裁定）。

    · `probe_mismatch`：两侧**口径字段**不同（如 `amp_per_state` 只在一侧存在）⟹ ratio 不可比，
      先统一口径再判回归（治「新机制与测试不匹配」）。
    · `mechanism_change`：基线以来**机制模块**有改动 ⟹ 先确认是否为有意变更；有意则重采基线。
    · `regression`：机制未变 + 口径一致 + 仍超阈 ⟹ 真退化（未优化/写放大回退），须定位。
    """
    base_head = (baseline or {}).get("git_head", "")
    changed = _changed_since(base_head, repo)
    mech = [m for m in _MECH_MODULES if m in changed]
    bb = ((baseline or {}).get("benchmarks") or {})
    cb = ((current or {}).get("benchmarks") or current or {})
    amp_state_mismatch = _has_amp_state(bb) != _has_amp_state(cb)
    items = []
    for v in res.get("violations", []):
        metric = str(v.get("metric", ""))
        if metric.startswith("state.write_amp") and amp_state_mismatch:
            kind = "probe_mismatch"
            hint = ("两侧写放大口径字段不一致（`amp_per_state` 仅一侧存在）⟹ 该 ratio 不可比；"
                    "先统一 bench 口径（或重采基线）再判回归")
        elif mech:
            kind = "mechanism_change"
            hint = ("基线以来机制模块有改动（%s）⟹ 先核对变更是否有意；有意则重采基线，"
                    "无意即为回归" % ", ".join(mech))
        else:
            kind = "regression"
            hint = "机制未变且口径一致 ⟹ 判为性能退化，须定位到具体写路径"
        items.append(dict(v, kind=kind, hint=hint))
    counts = {}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    return {"baseline_head": base_head, "changed_modules": mech,
            "probe_mismatch": amp_state_mismatch,
            "items": items, "counts": counts}



_ABS_FLOOR_MS = 1.0     # 亚毫秒指标的容差底线：两端都 <1ms 时不按比例判（噪声主导）
_ABS_DELTA_MS = 0.25    # 同上：绝对差 ≤0.25ms 视为噪声；>0.25ms 仍判红（真变大）


# 抗噪（2026-12-29）：尾部 p99 是「小样本 ≈ max」的分位 —— 每侧 ≥200 样本才有统计意义；
#   基线还带重复离散度（spread_cv_p99 / spread_cv）：1.25× 容差若小于实测噪声（如 cv=0.67
#   ⟹ 合理波动 ±1.3×），单次判红就只是抽签。判据改为：容差底 = max(tol, 1+2×cv)，
#   噪声内降级 WARN（标 noise_cv，可见不阻断），超噪声上界仍判红；样本不足降级 WARN（low_sample）。
_MIN_TAIL_SAMPLES = 200


def _count(s: dict) -> int:
    """场景样本数：`latency.count`（bench_common.percentiles 产出）；缺省 0。"""
    try:
        return int((s.get("latency") or {}).get("count") or s.get("count") or 0)
    except (TypeError, ValueError):
        return 0


def _ratio(label: str, scenario: str, base, cur, tol: float, res: dict,
           soft: bool = False, field: str = "", tail: bool = False,
           samples=None, noise_cv=None) -> None:
    if base in (None, 0) or cur is None:
        return
    if float(cur) <= float(base) * float(tol):
        return
    b, c = float(base), float(cur)
    item = {
        "metric": label, "scenario": scenario,
        "baseline": base, "current": cur,
        "detail": "%.2fx > %.2fx（baseline × %.2f）" % (c / b, float(tol), float(tol)),
    }
    if field:
        item["field"] = field
    # ① 小样本（仅尾分位）：p99 两侧都要 ≥ _MIN_TAIL_SAMPLES 才判红。
    #   仅当两侧都携带样本数时启用（旧夹具 / 旧基线无 count ⟹ 保持原行为，不静默放行）。
    if tail and samples is not None:
        given = [x for x in samples if x is not None]
        if given and len(given) == len(samples) and min(given) > 0:
            try:
                lo = min(int(x) for x in given)
            except (TypeError, ValueError):
                lo = _MIN_TAIL_SAMPLES
            if lo < _MIN_TAIL_SAMPLES:
                item["low_sample"] = lo
                item["detail"] += "（样本不足：%d < %d ⟹ p99≈max，降级 WARN）" % (
                    lo, _MIN_TAIL_SAMPLES)
                res["warnings"].append(item)
                return
    # ② 重复噪声底（仅尾分位）：超 tol 但在 1+2×cv 内 ⟹ 噪声内 WARN；超上界仍按红。
    if tail and noise_cv:
        eff = max(float(tol), 1.0 + 2.0 * float(noise_cv))
        if c <= b * eff:
            item["noise_cv"] = float(noise_cv)
            item["detail"] += ("（spread_cv=%.2f ⟹ 噪声上界 %.2fx 内，降级 WARN）"
                               % (float(noise_cv), eff))
            res["warnings"].append(item)
            return
    # P3（ECC-0DAD768C782C，2026-12-25）：µs 级指标的 25% 相对容差 **小于测量噪声**
    #   （同日 3 轮实测 cv 0.29–0.40）⟹ 两端都 <1ms 且绝对差 ≤0.25ms 时降级 WARN。
    #   超 0.25ms 仍判红：µs 级指标翻倍还不算回归的话，这个门就没有意义了。
    if (label.endswith("_ms") and b < _ABS_FLOOR_MS and c < _ABS_FLOOR_MS
            and (c - b) <= _ABS_DELTA_MS):
        item["detail"] += "（µs 级噪声：绝对差 %.3fms ≤ %.2fms，降级 WARN）" % (c - b, _ABS_DELTA_MS)
        item["abs_floor"] = True
        res["warnings"].append(item)
        return
    (res["warnings"] if soft else res["violations"]).append(item)


def compare(baseline: dict, current: dict, tolerance: float = 1.25,
            strict_release: bool = False, only=None, no_ratio: bool = False) -> dict:
    res = {"ok": True, "tolerance": tolerance, "violations": [], "warnings": []}
    bb = (baseline or {}).get("benchmarks") or {}
    sections = (set(only) if only
                else {"state", "satellite", "gate", "release", "runtime", "chain"})

    # state：写放大 / p99 / 失败数 / 崩溃残留
    if "state" in sections:
        bs = ((bb.get("state") or {}).get("scenarios") or [])
        cs = ((current.get("state") or {}).get("scenarios") or [])
        cur_state = {s.get("scenario"): s for s in cs if s.get("scenario")}
        for b in bs:
            name = b.get("scenario")
            c = cur_state.get(name)
            if not c:
                res["violations"].append({"metric": "state.scenario", "scenario": name,
                                          "detail": "当前结果缺该场景"})
                continue
            amp_key = _amp_key(b, c)
            _ratio("state.write_amp", name, b.get(amp_key), c.get(amp_key),
                   tolerance, res, no_ratio, field=amp_key)
            _ratio("state.p99_ms", name, _p99(b), _p99(c),
                   tolerance, res, no_ratio, tail=True,
                   samples=(_count(b), _count(c)),
                   noise_cv=(b.get("spread_cv_p99") or b.get("spread_cv")))
            if int(c.get("success_ops", 0) or 0) < int(c.get("total_ops", 0) or 0):
                res["violations"].append({
                    "metric": "state.failed", "scenario": name,
                    "current": int(c.get("total_ops", 0) or 0) - int(c.get("success_ops", 0) or 0),
                    "detail": "存在失败写（应 0）"})
        crash = (current.get("state") or {}).get("crash") or []
        if crash:
            bad_ck = [x for x in crash if not x.get("checksum_ok")]
            residue = sum(int(x.get("tmp_left") or 0) for x in crash)
            if bad_ck:
                res["violations"].append({"metric": "state.crash.checksum",
                                          "current": len(bad_ck),
                                          "detail": "崩溃后 checksum 不完整"})
            if residue:
                res["violations"].append({"metric": "state.crash.tmp_left",
                                          "current": residue,
                                          "detail": "崩溃后 .tmp 永久残留 > 0"})

    # satellite / gate：写放大 + ok
    for key, label in (("satellite", "satellite.write_amp"),
                       ("gate", "gate.write_amp")):
        if key not in sections:
            continue
        bmap = {s.get("scenario"): s
                for s in ((bb.get(key) or {}).get("scenarios") or [])
                if s.get("scenario")}
        for c in ((current.get(key) or {}).get("scenarios") or []):
            name = c.get("scenario")
            if not c.get("ok", True):
                res["violations"].append({"metric": label + ".ok", "scenario": name,
                                          "detail": "场景自身失败"})
            if name not in bmap:
                res["warnings"].append({"metric": label, "scenario": name,
                                        "detail": "无基线（新增场景）"})
                continue
            _ratio(label, name, bmap[name].get("write_amp"), c.get("write_amp"),
                   tolerance, res, no_ratio)

    # release：发布门 wall 只 WARN（CI 抖动），--strict-release 才判红
    if "release" in sections:
        bmap = {s.get("scenario"): s
                for s in ((bb.get("release") or {}).get("scenarios") or [])
                if s.get("scenario")}
        cmap = {s.get("scenario"): s
                for s in ((current.get("release") or {}).get("scenarios") or [])
                if s.get("scenario")}
        for name, c in cmap.items():
            b = bmap.get(name)
            if not b:
                res["warnings"].append({"metric": "release", "scenario": name,
                                        "detail": "无基线"})
                continue
            _ratio("release.wall_s", name, b.get("wall_s"), c.get("wall_s"),
                   tolerance, res, soft=not strict_release)
        for name in bmap:
            if name not in cmap:
                res["violations"].append({"metric": "release.scenario", "scenario": name,
                                          "detail": "当前结果缺该场景"})

    # runtime：热点 p95/p99 回归 + 场景 ok（阈值在 bench 侧，此处只比趋势与缺失）
    if "runtime" in sections:
        bmap = {s.get("scenario"): s
                for s in ((bb.get("runtime") or {}).get("scenarios") or [])
                if s.get("scenario")}
        seen = set()
        for c in ((current.get("runtime") or {}).get("scenarios") or []):
            name = c.get("scenario")
            seen.add(name)
            if not c.get("ok", True):
                res["violations"].append({
                    "metric": "runtime.ok", "scenario": name,
                    "detail": "p95 超阈或调用异常（见 bench 报告 errors）"})
            b = bmap.get(name)
            if not b:
                res["warnings"].append({"metric": "runtime", "scenario": name,
                                        "detail": "无基线（新增场景）"})
                continue
            _ratio("runtime.p95_ms", name, _lat(b, "p95_ms"), _lat(c, "p95_ms"),
                   tolerance, res, no_ratio)
            _ratio("runtime.p99_ms", name, _p99(b), _p99(c),
                   tolerance, res, no_ratio, tail=True,
                   samples=(_count(b), _count(c)),
                   noise_cv=(b.get("spread_cv_p99") or b.get("spread_cv")))
        for name in bmap:
            if name not in seen:
                res["violations"].append({"metric": "runtime.scenario", "scenario": name,
                                          "detail": "当前结果缺该场景"})

    # chain（2026-12-25）：端到端链路。除 p95/p99 回归外，额外比「闸占比」
    #   = admit-on.p95 / admit-off.p95。它上升说明**闸本身**变贵（而非状态路径），
    #   这正是单点口径看不出来、只能靠链路对给出的归因。
    if "chain" in sections:
        bmap = {s.get("scenario"): s
                for s in ((bb.get("chain") or {}).get("scenarios") or [])
                if s.get("scenario")}
        cmap = {s.get("scenario"): s
                for s in ((current.get("chain") or {}).get("scenarios") or [])
                if s.get("scenario")}
        seen = set()
        for name, c in cmap.items():
            seen.add(name)
            if not c.get("ok", True):
                res["violations"].append({
                    "metric": "chain.ok", "scenario": name,
                    "detail": "p95 超阈或调用异常（见 bench 报告 errors）"})
            if c.get("noise"):
                res["warnings"].append({"metric": "chain.noise", "scenario": name,
                                        "detail": c["noise"]})
            b = bmap.get(name)
            if not b:
                res["warnings"].append({"metric": "chain", "scenario": name,
                                        "detail": "无基线（新增场景）"})
                continue
            _ratio("chain.p95_ms", name, _lat(b, "p95_ms"), _lat(c, "p95_ms"),
                   tolerance, res, no_ratio)
            _ratio("chain.p99_ms", name, _p99(b), _p99(c),
                   tolerance, res, no_ratio, tail=True,
                   samples=(_count(b), _count(c)),
                   noise_cv=(b.get("spread_cv_p99") or b.get("spread_cv")))
        for name in bmap:
            if name not in seen:
                res["violations"].append({"metric": "chain.scenario", "scenario": name,
                                          "detail": "当前结果缺该场景"})
        b_on, b_off = bmap.get("chain-admit-on"), bmap.get("chain-admit-off")
        c_on, c_off = cmap.get("chain-admit-on"), cmap.get("chain-admit-off")
        if all(x is not None for x in (b_on, b_off, c_on, c_off)):
            base_share = _lat(b_on, "p95_ms") / max(_lat(b_off, "p95_ms"), 1e-9)
            cur_share = _lat(c_on, "p95_ms") / max(_lat(c_off, "p95_ms"), 1e-9)
            _ratio("chain.gate_share", "admit-on/off", base_share, cur_share,
                   tolerance, res, no_ratio)

    # state/satellite/gate/runtime/chain 顶层 ok
    for key in ("state", "satellite", "gate", "runtime", "chain"):
        if key not in sections:
            continue
        cur = current.get(key) or {}
        if cur and not cur.get("ok", True):
            res["violations"].append({"metric": key + ".ok", "detail": "报告 ok=false"})

    # 2026-11-08（owner 裁定「旧 benchmark 隔几个版本要评估是否过时」）：
    #   基线年龄 = `git_head` 到 HEAD 的提交数；超过 `stale_after_commits`（基线字段，
    #   缺省 150）⟹ WARN 建议重采。只提示、不阻断：过时 ≠ 结果错，但对比意义在衰减。
    base_head = (baseline or {}).get("git_head", "")
    age = _commits_since(base_head)
    limit = int((baseline or {}).get("stale_after_commits", 150) or 150)
    if age and age > limit:
        res["warnings"].append({
            "metric": "baseline.stale", "baseline": limit, "current": age,
            "detail": "基线已落后 %d 个提交（阈值 %d）⟹ 建议重采："
                      "`gk_bench_compare.py --init-baseline references/bench-baseline.json ...`"
                      % (age, limit)})

    # 绝对不变量（形状判据）+ 违规 → 机制归因（2026-12-25）
    _invariants(current, res, sections, no_ratio=no_ratio)
    _attribute(res, _mech_map(current))

    res["ok"] = not res["violations"]
    return res


def _sanitize(obj):
    """去掉本地运行目录（`state_dir`/`source_dir`）：基线会随公开包导出，禁带本机路径。"""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()
                if k not in ("state_dir", "source_dir")}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def _write_baseline(path: str, current: dict) -> dict:
    # 2026-11-14：重采基线不得丢掉人工维护字段（pending_checks / stale_after_commits）。
    prev = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                prev = json.load(f) or {}
        except (OSError, ValueError):
            prev = {}
    base = {
        "schema": "gk-bench-baseline/v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_head": _git_head(),
        "environment": _env(),
        "benchmarks": {k: _sanitize(current.get(k))
                       for k in ("state", "satellite", "gate", "release", "runtime", "chain")
                       if current.get(k) is not None},
    }
    for key in ("pending_checks", "stale_after_commits"):
        if key in prev:
            base[key] = prev[key]
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(base, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return base


# 六套 bench 的**唯一参数面**（2026-12-26，owner 裁定「收敛成统一入口」）。
#   原状每套自带一套挡位（state/satellite/gate/runtime 有 `--quick|--full|--smoke`，chain 只有
#   `--json`，release 只有 `--out-dir`）⟹ 采基线得手拼六条命令，任何一条漏挡位就**静默少场景**
#   （实测：chain 用 quick 采 ⟹ `chain-merge` 丢失 ⟹ registry 悬空、整个 merge 被前置闸拦下）。
#   现在这张表是唯一来源：`--collect` 按表逐套采、按表名装载，人不必记六个参数面。
SUITE_SPEC = (
    ("state", "gk_bench_state.py"),
    ("satellite", "gk_bench_satellite.py"),
    ("gate", "gk_bench_gate.py"),
    ("runtime", "gk_bench_runtime.py"),
    ("chain", "gk_bench_chain.py"),
    ("release", "gk_bench_release.py"),
)


def collect_suites(mode="full", out_dir="", only=None):
    """按 `SUITE_SPEC` 采齐六套（或 `only` 指定子集）→ `(current, meta)`；任一套不吐 JSON ⟹ RuntimeError。

    所有套件统一调用 `--<mode> --json [--out-dir]`（挡位口径只在这里定义一次）。
    套件 rc≠0 **不**算采集失败：release 的 `doc-release` 在公开树就是 rc=1（夜间按 `|| true`
    处理）；rc 记进 meta，场景级 `ok` 由 `compare` 判。
    """
    scripts = os.path.dirname(os.path.abspath(__file__))
    base = os.path.dirname(scripts)                      # 技能根
    # 子进程 cwd 固定为 scripts/（不继承调用方 cwd）；out_dir 相对时按技能根绝对化。
    # 2026-12-27：原先既继承 cwd 又把相对串原样传下去 ⟹ 从别的目录调 `--collect` 会把六份
    #   报告写到调用方目录（无报错、基线还照写）—— 典型「路径归一化」静默错位。
    out = out_dir if not out_dir or os.path.isabs(out_dir) else os.path.join(base, out_dir)
    current, meta = {}, {"mode": mode, "out_dir": out, "rc": {}, "scenarios": {}}
    # 2026-12-29（加速）：only 只采指定套件（配合 --reuse-suites 增量重采）；未知名 fail-loud。
    wanted = [str(x).strip() for x in (only or []) if str(x).strip()]
    names = [k for k, _ in SUITE_SPEC]
    unknown = [x for x in wanted if x not in names]
    if unknown:
        raise RuntimeError("--only-suites 未知套件: %s（可用: %s）" % (unknown, ",".join(names)))
    def _run_one(key, script):
        argv = [sys.executable, os.path.join(scripts, script), "--" + mode, "--json"]
        if out:
            argv += ["--out-dir", out]
        return key, script, subprocess.run(argv, cwd=scripts, capture_output=True, text=True)

    todo = [(k, s) for k, s in SUITE_SPEC if not wanted or k in wanted]
    # 2026-12-30（加速）：六套件互不共享状态（各自独立 JSON / 各自 out 文件）⟹ 并发采集缩短
    #   发版预检耗时；仍**严格全量**（不减套件、不减场景）。结果按 SUITE_SPEC 顺序装配
    #   （ex.map 保序）⟹ 确定性与串行一致。**默认串行**：2026-12-30 CI 实测并发 3 路把
    #   inv.tail_mult（p99/p50<=10）打穿 ⟹ 并发只作显式开关（GK_BENCH_JOBS=N），
    #   默认只走串行，保证绝对不变量不受调度噪声污染。
    try:
        jobs = int(os.environ.get("GK_BENCH_JOBS") or 0)
    except ValueError:
        jobs = 0
    if jobs <= 0:
        jobs = 1   # 默认串行（见上：并发会打穿 inv.tail_mult）
    jobs = max(1, min(jobs, len(todo) or 1))
    if jobs == 1:
        results = [_run_one(k, s) for k, s in todo]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            results = list(ex.map(lambda ks: _run_one(ks[0], ks[1]), todo))
    for key, script, p in results:
        meta["rc"][key] = p.returncode
        try:
            payload = json.loads(p.stdout)
        except ValueError:
            raise RuntimeError(
                "%s 未输出 JSON（rc=%d）：%s"
                % (script, p.returncode, (p.stdout or p.stderr or "").strip()[-300:]))
        rows = payload.get("scenarios") or []
        meta["scenarios"][key] = [str(s.get("scenario")) for s in rows if s.get("scenario")]
        current[key] = payload
    meta["parallel_jobs"] = jobs
    return current, meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_bench_compare.py")
    ap.add_argument("--baseline", default="references/bench-baseline.json")
    ap.add_argument("--state", default="")
    ap.add_argument("--satellite", default="")
    ap.add_argument("--gate", default="")
    ap.add_argument("--release", default="")
    ap.add_argument("--runtime", default="")
    ap.add_argument("--chain", default="",
                    help="端到端链路结果 JSON（gk_bench_chain.py --json）")
    ap.add_argument("--collect", action="store_true",
                    help="按内置套件表采齐六套（参数面单源），再比对/写基线")
    ap.add_argument("--mode", default="full", choices=("smoke", "quick", "full"),
                    help="--collect 的挡位（写基线不接受 smoke：场景集不全）")
    ap.add_argument("--out-dir", default="",
                    help="--collect 时把六套报告落盘（缺省只在内存）")
    ap.add_argument("--only-suites", default="",
                    help="--collect 只采这些套件（逗号分隔）；配合 --reuse-suites 做增量重采")
    ap.add_argument("--reuse-suites", action="store_true",
                    help="--init-baseline 时未提供的套件沿用现有基线（增量重采）")
    ap.add_argument("--init-baseline", default="",
                    help="用当前结果写基线（不比对）")
    ap.add_argument("--tolerance", type=float, default=1.25)
    ap.add_argument("--strict-release", action="store_true")
    ap.add_argument("--only", default="",
                    help="只比对这些段（逗号分隔：state,satellite,gate,release,runtime,chain）")
    ap.add_argument("--no-ratio", action="store_true",
                    help="跨环境运行时把 ratio 降级为 WARN（硬失败仍判红）")
    ap.add_argument("--diagnose", action="store_true",
                    help="对超阈项归因：probe_mismatch（口径不匹配）/ mechanism_change / regression")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    # 基线是**仓库内文件** ⟹ 相对路径按技能根解析（其余输入/输出仍按调用方 cwd，保持既有语义）。
    ns.baseline = _repo_path(ns.baseline)
    ns.init_baseline = _repo_path(ns.init_baseline)

    current = {}
    meta = {}
    if ns.collect:
        if ns.init_baseline and ns.mode == "smoke":
            print("基线不得用 --mode smoke 采（形态自检，场景集不全 ⟹ 覆盖矩阵悬空）",
                  file=sys.stderr)
            return 2
        only_suites = [x.strip() for x in str(ns.only_suites).split(",") if x.strip()]
        try:
            current, meta = collect_suites(ns.mode, ns.out_dir, only=only_suites)
        except RuntimeError as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
                  if ns.json else str(e), file=sys.stderr)
            return 2
    for key in ("state", "satellite", "gate", "release", "runtime", "chain"):
        p = getattr(ns, key)
        if p:
            current[key] = _load(p)

    if ns.init_baseline:
        if not current:
            print("没有任何 --state/--satellite/--gate/--release/--runtime/--chain/--collect 输入",
                  file=sys.stderr)
            return 2
        reused = []
        if ns.reuse_suites and os.path.isfile(ns.init_baseline):
            try:
                with open(ns.init_baseline, encoding="utf-8") as f:
                    prev = json.load(f) or {}
                for k, v in (prev.get("benchmarks") or {}).items():
                    if k not in current and v is not None:
                        current[k] = v
                        reused.append(k)
            except (OSError, ValueError):
                pass
        base = _write_baseline(ns.init_baseline, current)
        out = {"ok": True, "baseline": ns.init_baseline,
               "benchmarks": sorted(base["benchmarks"]), "reused": sorted(reused)}
        if meta:
            out["collect"] = meta
        print(json.dumps(out, ensure_ascii=False, indent=2) if ns.json else
              "OK baseline=%s (%s)" % (ns.init_baseline, ", ".join(out["benchmarks"])))
        return 0

    if not os.path.isfile(ns.baseline):
        print("基线不存在: %s（先 --init-baseline）" % ns.baseline, file=sys.stderr)
        return 2
    only = [x.strip() for x in str(ns.only).split(",") if x.strip()] or None
    baseline = _load(ns.baseline)
    res = compare(baseline, current, ns.tolerance, ns.strict_release,
                  only=only, no_ratio=ns.no_ratio)
    if meta:
        res["collect"] = meta
    if ns.diagnose:
        res["diagnosis"] = diagnose(res, baseline, current)
    if ns.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("ok=%s violations=%d warnings=%d"
              % (res["ok"], len(res["violations"]), len(res["warnings"])))
        for v in res["violations"]:
            print("  FAIL %s %s: %s" % (v.get("metric"), v.get("scenario", ""),
                                        v.get("detail", "")))
        for w in res["warnings"]:
            print("  WARN %s %s: %s" % (w.get("metric"), w.get("scenario", ""),
                                        w.get("detail", "")))
        dg = res.get("diagnosis") or {}
        for it in dg.get("items", []):
            print("  [%s] %s %s — %s" % (it.get("kind"), it.get("metric"),
                                          it.get("scenario", ""), it.get("hint", "")))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
