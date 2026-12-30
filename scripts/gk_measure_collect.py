#!/usr/bin/env python3
"""gk_measure_collect.py — 实测事实聚合器（2026-12-24，证据轴素材链）。

为什么需要
----------
`gk_paper_spec` 的 `evidence` 轴匹配的是**量化测量**（实测/秒/latency/bench），而活的
`.gatekeeper.state.test-gate-log.jsonl` 不在入库面（CI 干净环境里没有它）。若让
`gk_docgen_facts` 直读活日志，生成块在 CI 与本地必然不同 ⟹ `docgen --check` 永久漂移
（等于给发布门装了个永久红）。

故此处先做**聚合**：把日志压成入库的 `references/measurements.json`
（schema `gk-measurements/1`，条目 `{key,value,unit,source,ts}`），生成器只确定性地读它 ——
素材可被信号筛选，同时保持可复现（同输入 ⟹ 同输出，含时间戳都取自日志本身）。

纪律
----
1. **只读**日志；除 `--write` 指定的目标文件外不写任何路径。
2. **确定性**：条目顺序固定、浮点统一 `round(_, 2)`、`ts` 取日志内时间（不取 `now()`）。
3. **不猜**：坏行/未知 schema 只计数（`skipped`），不猜字段；无有效样本 ⟹ exit 2 fail-loud。

用法
----
    python scripts/gk_measure_collect.py --from-log .gatekeeper.state.test-gate-log.jsonl
    python scripts/gk_measure_collect.py --from-log <log> --write [--out references/measurements.json]
    python scripts/gk_measure_collect.py --check [--max-age-days 90]
    # 一键链（2026-12-26）：采集 → 基线 → measurements → 事实块 → 覆盖矩阵 → 复检
    python scripts/gk_measure_collect.py --sync [--mode full] [--no-collect]

来源
----
- `--from-log` 的 test-gate 日志（活文件，不在入库面）→ 聚合后入库；
- `references/bench-baseline.json`（**入库**，`created_at` 即测量时间）→ 每套件聚合值
  （场景数 / wall_s / ops_s / p99_ms / write_amp 的 max）。
`--check` 做两件事：① 陈旧条目（`ts` 超过 `--max-age-days`，默认 90 天）② 基准源漂移
（与基线文件重算不一致 ⟹ 该重新 `--write`）。两者都是"标记 + 非零退出"，不自动改文件。
"""
from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCHEMA = "gk-measurements/1"
LOG_SCHEMA = "gk-test-gate/1"
MODES = ("full", "subset")
_SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT = _SKILL_DIR / "references" / "measurements.json"
BENCH_BASELINE = _SKILL_DIR / "references" / "bench-baseline.json"
# 陈旧阈值：测量条目超过该天数即视为「长期未更新」（可 --max-age-days 覆盖）。
MEASURE_STALE_DAYS_DEFAULT = 90


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_runs(log_path: str):
    """读 JSONL → (runs, skipped)。坏行与非本 schema 行只计数，不中断。"""
    runs, skipped = [], 0
    with open(log_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                d = json.loads(s)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(d, dict) or d.get("schema") != LOG_SCHEMA:
                skipped += 1
                continue
            runs.append(d)
    return runs, skipped


def aggregate(runs):
    """按 mode 聚合：样本数 / 墙钟中位与最大 / 预算 / 最近一次用例结果。"""
    entries = []
    for mode in MODES:
        sel = [r for r in runs if r.get("mode") == mode]
        if not sel:
            continue
        last = sel[-1]
        ts = str(last.get("ts") or "")
        src = "test-gate-log(mode=%s)" % mode
        walls = [w for w in (_num(r.get("wall_s")) for r in sel) if w is not None]
        if walls:
            entries.append({"key": "test_gate.%s.runs" % mode, "value": len(sel),
                            "unit": "次", "source": src, "ts": ts})
            entries.append({"key": "test_gate.%s.wall_s.median" % mode,
                            "value": round(statistics.median(walls), 2),
                            "unit": "s", "source": src, "ts": ts})
            entries.append({"key": "test_gate.%s.wall_s.max" % mode,
                            "value": round(max(walls), 2),
                            "unit": "s", "source": src, "ts": ts})
        budget = _num(last.get("budget_s"))
        if budget is not None:
            entries.append({"key": "test_gate.%s.budget_s" % mode,
                            "value": round(budget, 2),
                            "unit": "s", "source": src, "ts": ts})
        for field in ("passed", "failed", "errors"):
            n = _num(last.get(field))
            if n is not None:
                entries.append({"key": "test_gate.%s.%s" % (mode, field),
                                "value": int(n), "unit": "个", "source": src, "ts": ts})
    return entries


def _iso_epoch(s):
    """ISO8601（含 `Z` / `±hh:mm`）→ epoch；非法 ⟹ None（不猜）。"""
    txt = str(s or "").strip()
    if not txt:
        return None
    try:
        return datetime.fromisoformat(txt.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def bench_entries(baseline_path: str) -> list:
    """`references/bench-baseline.json` → 每套件的**聚合**测量（场景数 / max 指标 / 基线时间）。

    只取聚合值（不逐场景灌条目）：论文要量级与尾延迟，逐场景明细留在基线文件里。
    `ts` 取基线 `created_at`（不是聚合时间）⟹ 同输入同输出，且能反映「何时测的」。
    """
    try:
        d = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ts = str(d.get("created_at") or "")
    entries = [{"key": "bench.baseline_at", "value": ts[:10], "unit": "",
                "source": "references/bench-baseline.json#created_at", "ts": ts}]
    for suite, payload in sorted((d.get("benchmarks") or {}).items()):
        if not isinstance(payload, dict):
            continue
        sc = [s for s in (payload.get("scenarios") or []) if isinstance(s, dict)]
        if not sc:
            continue
        src = "references/bench-baseline.json#%s" % suite
        entries.append({"key": "bench.%s.scenarios" % suite, "value": len(sc),
                        "unit": "个", "source": src, "ts": ts})
        for metric, unit, getter in (
            ("wall_s.max", "s", lambda s: s.get("wall_s")),
            ("ops_s.max", "ops/s", lambda s: s.get("ops_s")),
            ("p99_ms.max", "ms", lambda s: (s.get("latency") or {}).get("p99_ms")),
            ("write_amp.max", "x", lambda s: s.get("write_amp")),
        ):
            vals = [v for v in (_num(getter(s)) for s in sc) if v is not None]
            if vals:
                entries.append({"key": "bench.%s.%s" % (suite, metric),
                                "value": round(max(vals), 3), "unit": unit,
                                "source": src, "ts": ts})
    return entries


def build(log_path: str, skill_dir: str = "") -> dict:
    """日志（+可选基准基线）→ `gk-measurements/1` 载荷（纯函数，同输入同输出）。"""
    runs, skipped = load_runs(log_path)
    entries = aggregate(runs)
    if skill_dir:
        base = Path(skill_dir) / "references" / "bench-baseline.json"
        entries = entries + bench_entries(str(base))
    return {
        "schema": SCHEMA,
        "generated_by": "scripts/gk_measure_collect.py",
        "source": {
            "file": os.path.basename(str(log_path)),
            "schema": LOG_SCHEMA,
            "lines": len(runs),
            "skipped": skipped,
            "first_ts": str(runs[0].get("ts") or "") if runs else "",
            "last_ts": str(runs[-1].get("ts") or "") if runs else "",
        },
        "entries": entries,
    }


def check(payload: dict, *, baseline_path: str = "", max_age_days: int = MEASURE_STALE_DAYS_DEFAULT,
          now: float | None = None, expect_suites: str = "") -> dict:
    """刷新检查（只读）：① 陈旧条目（ts 超龄）② 基准源漂移 ③ 套件集合增删（2026-12-24）。

    三项都返回清单而非直接抛：调用方按需当门用（exit 1），也可只做标记。
    `expect_suites`（逗号分隔）非空时核对基线 `benchmarks` 键集合：缺 = 新套件没滚进基线，
    多 = 基线残留已不跑的套件 —— 发版必须维护「增删」，不能只刷新时间戳。
    """
    t = float(now if now is not None else datetime.now().timestamp())
    stale, no_ts = [], []
    for e in (payload.get("entries") or []):
        ep = _iso_epoch(e.get("ts"))
        if ep is None:
            no_ts.append({"key": e.get("key"), "ts": e.get("ts")})
            continue
        age = int((t - ep) // 86400)
        if age > int(max_age_days):
            stale.append({"key": e.get("key"), "ts": e.get("ts"), "age_days": age})
    drift = []
    if baseline_path:
        merged = {(e.get("key"), str(e.get("value"))) for e in (payload.get("entries") or [])}
        for e in bench_entries(baseline_path):
            if (e["key"], str(e["value"])) not in merged:
                drift.append({"key": e["key"], "value": e["value"]})
    suites = {"missing": [], "extra": []}
    want = [s.strip() for s in str(expect_suites or "").split(",") if s.strip()]
    if want:
        have = set()
        if baseline_path:
            try:
                d = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
                have = set((d.get("benchmarks") or {}).keys())
            except (OSError, ValueError):
                have = set()
        else:
            have = {str(e.get("key", "")).split(".")[1]
                    for e in (payload.get("entries") or [])
                    if str(e.get("key", "")).startswith("bench.")
                    and str(e.get("key", "")).count(".") >= 2}
        suites = {"missing": sorted(set(want) - have), "extra": sorted(have - set(want))}
    return {"ok": not stale and not drift and not no_ts
            and not suites["missing"] and not suites["extra"],
            "stale": stale, "no_ts": no_ts, "drift": drift, "suites": suites,
            "max_age_days": int(max_age_days), "entries": len(payload.get("entries") or [])}


def _run(script: str, args, root: Path):
    """跑一个子脚本 → `(rc, 末行摘要)`；输出不吞（失败时人能看见原因）。"""
    p = subprocess.run([sys.executable, str(Path(root) / "scripts" / script)] + list(args),
                       cwd=str(root), capture_output=True, text=True)
    lines = [x for x in (p.stdout or "").strip().splitlines() if x.strip()]
    tail = (lines[-1][:300] if lines else (p.stderr or "").strip()[-300:])
    return p.returncode, tail


def path_shape_issue(root) -> str:
    """路径形态 ↔ 解释器平台不匹配 → 返回原因；正常返回 ""（编排层入口 fail-loud）。

    为什么（2026-12-27，owner：「一键链总会有些奇怪的路径归一化漏洞」）：
    编排层用**自己的** `sys.executable` 起子进程，但路径可能来自另一侧 —— Windows Python 收到
    `/mnt/c/…` 打不开、WSL Python 收到 `C:\\…` 也一样。更糟的是编排器对「文件不存在」的处置
    是**静默 skip**（无 test-gate 日志 / 未配论文仓都这么设计）⟹ 形态不匹配会伪装成「跑过了，
    只是没数据」。这里把形态不匹配升级成显式失败，避免一键链静默空转。
    """
    s = str(root)
    if os.name == "nt":
        if s.startswith("/") and not s.startswith("//"):
            return "Windows 解释器收到 POSIX 路径 %r（应传盘符/UNC 形态）" % s
        return ""
    if re.match(r"^[A-Za-z]:[\\/]", s):
        return "POSIX 解释器收到 Windows 盘符路径 %r（应传 /mnt/<盘>/…）" % s
    return ""


# 只读映射族（2026-12-26）：没有写面 —— 红队向量表与 SDK 契约都是**人工登记**，
#   「刷新」无从谈起（代码是真相、登记表是声明）。纳入 sync 的方式 = 每次跑一遍复检，
#   悬空/漂移当场露头；脚本不在本树（导出/裁剪包）时显式 skip，不算失败。
_READONLY_CHECKS = (
    ("check:red-vectors", "gk_red_vectors.py", ["check"]),
    ("check:sdk-contract", "gk_sdk_gate_align.py", ["--json"]),
    # 2026-12-27：跨平台一致性（裸解释器 / cwd 契约 / 相对路径字面量 / 双源归一）。
    ("check:xplat", "gk_xplat_audit.py", ["--json"]),
    # 2026-12-27：SDK gap 门禁化 P0（--strict：未豁免 high / 悬空豁免 ⟹ rc=1）。
    ("check:sdk-gap", "gk_sdk_gap.py", ["--strict"]),
    # 2026-12-27：SDK 调用审计 sidecar 只读体检（P7 / S2c：坏行 FAIL / 超限或超龄 WARN）。
    ("check:sdk-log", "gk_sdk_log.py", ["check", "--json"]),
)


def interp_selfcheck() -> dict:
    """解释器自证：本进程 vs 仓内解析结果（`gk_accept_py.resolve()`，与 `py_resolve.sh` 同序）。

    2026-12-27（owner：「检查这些一键链是不是都正确运行在 Windows/WSL 解释器，而不是裸奔
    系统 Python」）：编排层全用 `sys.executable` 起子进程，这只保证**同一个**解释器，不保证
    它是**该用的那个**。`match=False` 只记 WARN 不判红 —— 两侧合法解释器都可能跑通，判红会
    误伤 CI matrix；但「谁在跑」必须落成显式事实，不能靠推断。
    """
    me = os.path.realpath(sys.executable)
    try:
        sd = str(_SKILL_DIR / "scripts")
        if sd not in sys.path:
            sys.path.insert(0, sd)
        import gk_accept_py
        want = gk_accept_py.resolve()
    except Exception:  # noqa: BLE001 — 边界：解析器不可用 ⟹ 不猜
        return {"path": me, "resolved": "", "match": None}
    return {"path": me, "resolved": str(want or ""),
            "match": bool(want) and os.path.realpath(str(want)) == me}


def sync(skill_dir: str = "", log: str = "", mode: str = "full",
         out_dir: str = "dist/bench", collect: bool = True,
         paper_dir: str = "", paper_id: str = "") -> dict:
    """一键链：采集 → 基线 → measurements → 事实块 → 覆盖矩阵 → 复检（顺序固定）。

    为什么需要（2026-12-26，owner 质询「这些映射同步是自动的吗 / 缺一键链？」）
    ------------------------------------------------------------------
    合并路径只自动刷**派生物**（GK-FACTS / GK-MECH / FILES.md / list-registry），而
    `references/bench-baseline.json` 与 `references/measurements.json` 是**人刷**（禁 CI
    改基线）。于是顺序一错就静默漂移：基线滚了不重算 measurements ⟹ 事实表留着上一版数字；
    不重算覆盖矩阵 ⟹ registry 的 `suite:scenario` 悬空、合并前置闸拦下整次合并。本函数把
    这条链收敛成一次调用，顺序写死：基线 → 测量 → 事实块 → 覆盖矩阵 → 逐项复检。
    """
    root = Path(skill_dir) if skill_dir else _SKILL_DIR
    # 形态校验覆盖**所有**外部路径入口：本树根 + 跨仓 `--paper-dir`（2026-12-27 纳入）。
    #   前者错了整条链空转，后者错了论文桥会把「打不开」当 facts-absent 的 skip —— 同型漏洞。
    shape = [("skill_dir", str(root))]
    if paper_dir:
        shape.append(("paper_dir", paper_dir))
    shape_bad = [(n, path_shape_issue(v)) for n, v in shape]
    shape_bad = [(n, m) for n, m in shape_bad if m]
    if shape_bad:
        # 形态不匹配必须 fail-loud：继续跑只会把「打不开」伪装成 skip（日志/论文仓都这么跳过）。
        return {"ok": False, "failed": ["path-shape"], "mode": mode, "log": "",
                "steps": [{"step": "path-shape", "script": "", "rc": 2,
                           "tail": "%s: %s" % (n, m)} for n, m in shape_bad]}
    steps = []

    def step(name: str, script: str, args) -> int:
        rc, tail = _run(script, args, root)
        steps.append({"step": name, "script": script, "rc": rc, "tail": tail})
        return rc

    # 谁在跑：显式落账（不匹配只 WARN，见 interp_selfcheck 的判据说明）。
    interp = interp_selfcheck()
    if interp["match"] is False:
        steps.append({"step": "interp-source", "script": "", "rc": 0,
                      "tail": "WARN：本进程 %s ≠ 解析结果 %s（系统 Python 裸奔风险）"
                              % (interp["path"], interp["resolved"])})

    # 传给子进程的路径一律**绝对化**：相对串只对「当前 cwd」成立，编排层不该赌 cwd 是谁。
    out_abs = out_dir if not out_dir or os.path.isabs(out_dir) else str(root / out_dir)
    base_abs = str(root / "references" / "bench-baseline.json")
    if collect:
        step("collect+baseline", "gk_bench_compare.py",
             ["--collect", "--mode", mode, "--out-dir", out_abs,
              "--init-baseline", base_abs, "--json"])
    log_path = Path(log) if log else Path(str(root / ".gatekeeper.state") + ".test-gate-log.jsonl")
    if log_path.is_file():
        step("measurements", "gk_measure_collect.py",
             ["--from-log", str(log_path), "--write"])
    else:
        # 无日志 = 无 test-gate 样本：显式记 skip（不是失败，但必须被看见）。
        steps.append({"step": "measurements", "script": "gk_measure_collect.py", "rc": 0,
                      "tail": "skip：无 test-gate 日志（%s）" % log_path})
    step("facts", "gk_docgen_facts.py", ["--write"])
    step("coverage", "gk_mechanism_docs.py", ["--write"])
    for name, script, args in (("check:facts", "gk_docgen_facts.py", ["check"]),
                               ("check:coverage", "gk_mechanism_docs.py",
                                ["--check", "--json"]),
                               ("check:measurements", "gk_measure_collect.py", ["--check"])):
        step(name, script, args)
    # 复检二：只读映射族（红队向量 / SDK 契约）—— 无写面，只能每次验。
    for name, script, args in _READONLY_CHECKS:
        if not (root / "scripts" / script).is_file():
            steps.append({"step": name, "script": script, "rc": 0,
                          "tail": "skip：脚本不在本树（导出/裁剪包）"})
            continue
        step(name, script, args)
    # 复检三：论文事实包（跨仓）。未配 --paper-dir ⟹ 显式 skip（论文仓不在本树是常态）。
    if paper_dir:
        # 2026-12-29：默认不再写死某篇稿 id（公开面残留清理）；仅显式 --paper-id 时透传。
        _pf_args = ["check", "--paper-dir", paper_dir]
        if paper_id:
            _pf_args = ["check", "--paper-id", paper_id, "--paper-dir", paper_dir]
        step("check:paper-facts", "gk_paper_bridge.py", _pf_args)
    else:
        steps.append({"step": "check:paper-facts", "script": "gk_paper_bridge.py", "rc": 0,
                      "tail": "skip：未配 --paper-dir（论文仓不在本树）"})
    failed = [s["step"] for s in steps if s["rc"] != 0]
    return {"ok": not failed, "failed": failed, "steps": steps,
            "log": str(log_path), "mode": mode, "interp": interp}


def merge_prev(payload: dict, prev_path: str) -> dict:
    """本次聚合**缺的口径**保留上一次条目（刷新不得抹掉别的 mode/套件）。

    为什么（2026-12-26 实测）：`--write` 原先整体覆盖 ⟹ 只要这一轮日志里没有 `mode=full`
    样本，`test_gate.full.*` 六条就整组消失（事实表那三行变 `—`，而且 `--check` 无从发现
    「曾经测过」）。测量是账本：**没有新样本 ≠ 从没测过**；陈旧仍由 `--check --max-age-days`
    按保留的 `ts` 抓出来（不刷新时间戳，不给旧数据续命）。
    """
    try:
        prev = json.loads(Path(prev_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return payload
    cur = {e.get("key") for e in (payload.get("entries") or [])}
    keep = [e for e in (prev.get("entries") or [])
            if isinstance(e, dict) and e.get("key") and e["key"] not in cur]
    if not keep:
        return payload
    out = dict(payload)
    out["entries"] = list(payload.get("entries") or []) + keep
    out["carried_over"] = sorted(str(e["key"]) for e in keep)
    return out


def write_payload(payload: dict, out_path: str) -> None:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _usage() -> str:
    return ("usage: gk_measure_collect.py --from-log <test-gate-log.jsonl> "
            "[--skill-dir <dir>] [--write] [--out <path>] [--carry-from <prev.json>] | "
            "gk_measure_collect.py --check [--out <path>] [--max-age-days N] [--baseline <path>]"
            " [--expect-suites state,satellite,gate,release,runtime,chain] | "
            "gk_measure_collect.py --sync [--mode quick|full] [--no-collect]"
            " [--out-dir dist/bench] [--log <test-gate-log.jsonl>]"
            " [--paper-dir <论文仓>] [--paper-id <id>]")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    from_log, out, skill_dir, baseline = "", str(DEFAULT_OUT), str(_SKILL_DIR), ""
    do_write, do_check, max_age = False, False, MEASURE_STALE_DAYS_DEFAULT
    expect_suites = ""
    carry_from = ""
    paper_dir, paper_id = "", ""
    do_sync, sync_mode, sync_out, sync_log, sync_collect = False, "full", "dist/bench", "", True
    i = 0
    try:
        while i < len(args):
            a = args[i]
            if a == "--from-log":
                from_log, i = args[i + 1], i + 2
            elif a == "--carry-from":
                carry_from, i = args[i + 1], i + 2
            elif a == "--paper-dir":
                paper_dir, i = args[i + 1], i + 2
            elif a == "--paper-id":
                paper_id, i = args[i + 1], i + 2
            elif a == "--out":
                out, i = args[i + 1], i + 2
            elif a == "--out-dir":
                sync_out, i = args[i + 1], i + 2
            elif a == "--mode":
                sync_mode, i = args[i + 1], i + 2
            elif a == "--log":
                sync_log, i = args[i + 1], i + 2
            elif a == "--no-collect":
                sync_collect, i = False, i + 1
            elif a == "--sync":
                do_sync, i = True, i + 1
            elif a == "--skill-dir":
                skill_dir, i = args[i + 1], i + 2
            elif a == "--baseline":
                baseline, i = args[i + 1], i + 2
            elif a == "--max-age-days":
                max_age, i = int(args[i + 1]), i + 2
            elif a == "--expect-suites":
                expect_suites, i = args[i + 1], i + 2
            elif a == "--write":
                do_write, i = True, i + 1
            elif a == "--check":
                do_check, i = True, i + 1
            else:
                print(json.dumps({"ok": False, "error": "未知参数 %s（%s）" % (a, _usage())},
                                 ensure_ascii=False))
                return 2
    except (IndexError, ValueError):
        print(json.dumps({"ok": False, "error": "参数缺值/非法（%s）" % _usage()}, ensure_ascii=False))
        return 2
    if do_sync:
        res = sync(skill_dir=skill_dir, log=sync_log, mode=sync_mode,
                   out_dir=sync_out, collect=sync_collect,
                   paper_dir=paper_dir, paper_id=paper_id)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ok"] else 1
    if do_check:
        if not os.path.isfile(out):
            print(json.dumps({"ok": False, "error": "测量文件不存在: %s（先 --write）" % out},
                             ensure_ascii=False))
            return 2
        try:
            payload = json.loads(Path(out).read_text(encoding="utf-8"))
        except ValueError as e:
            print(json.dumps({"ok": False, "error": "测量文件 JSON 非法: %s" % e},
                             ensure_ascii=False))
            return 2
        res = check(payload, baseline_path=(baseline or str(Path(skill_dir) / "references"
                                                            / "bench-baseline.json")),
                    max_age_days=max_age, expect_suites=expect_suites)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ok"] else 1
    if not from_log:
        print(json.dumps({"ok": False, "error": "缺 --from-log（%s）" % _usage()}, ensure_ascii=False))
        return 2
    if not os.path.isfile(from_log):
        print(json.dumps({"ok": False, "error": "日志不存在: %s" % from_log}, ensure_ascii=False))
        return 2
    payload = build(from_log, skill_dir=skill_dir)
    if not payload["entries"]:
        print(json.dumps({"ok": False, "error": "日志内无有效样本（schema=%s）" % LOG_SCHEMA,
                          "source": payload["source"]}, ensure_ascii=False))
        return 2
    if do_write:
        # 刷新 = 增量收口：本次没采到的口径（如本轮无 full 样本）沿用上一条，不整组抹掉。
        payload = merge_prev(payload, carry_from or out)
        write_payload(payload, out)
        print(json.dumps({"ok": True, "out": str(out), "entries": len(payload["entries"]),
                          "carried_over": payload.get("carried_over") or [],
                          "source": payload["source"]}, ensure_ascii=False))
        return 0
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
