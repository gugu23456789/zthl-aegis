#!/usr/bin/env python3
"""gk_token_ledger.py — token_usage 的 stage 级汇总基线（T1a 第一步，2027-01-01）。

为什么存在
==========
`subagent_runner.py` 早已把每次子代理的 `token_usage`（raw/hit/miss/completion/reasoning/
cost/rounds/calls + prefix_changes）写进 `docs/analysis/subagent/<subagent_id>.json`，
`gk_moa_aggregate` 也只在**单批**内按臂看 cache 摘要。跨 run / 跨阶段没有统一基线：
"质询到底花多少、命中率多高、哪个阶段贵"只能靠手工 grep。

本脚本做**第一段**（用户 2027-01-01 指定）：只做汇总，不改运行行为：
  · 扫描已有子代理报告（默认 `docs/analysis/subagent/*.json`），只取含非空
    `token_usage.calls` 的报告（缺 usage 的报告只计数，不猜 0）；
  · 按 **stage** 聚合报告数 / calls / raw / hit / miss / completion / reasoning /
    cache_hit_ratio / prefix_changes，并按本地当量口径重算成本占比
    （`cost_eq = miss + round(hit*hit_ratio) + round(completion*output_ratio)`；
    hit_ratio 默认取 `GK_PRICE_HIT_RATIO` 或 0.02，output_ratio 默认 1.0 —— 与
    `subagent_runner._BudgetHooks` 同源）；
  · stage 归属：报告带显式 `stage` 字段则优先；历史报告按 `task`/`mode` 规则推断
    （`stage_source=inferred`，规则集中在 classify_stage，输出 `other` 不硬猜）；
  · `--write` 写基线 JSON，`--check` 校验基线内部自洽（失败臂可测）。

用法
----
    python3 scripts/gk_token_ledger.py --write [--from DIR] [--out FILE]
    python3 scripts/gk_token_ledger.py --check [--out FILE]
    python3 scripts/gk_token_ledger.py --json [--from DIR]
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

SCHEMA = "gk-token-ledger/1"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "docs" / "analysis" / "subagent"
DEFAULT_OUT = ROOT / "docs" / "analysis" / "token-ledger-baseline.json"

_STAGE_RULES_NOTE = (
    "优先用显式 stage（report.stage 或 token_usage.stage；2027-01-01 起由 state.stage 透传）；"
    "历史报告无显式字段则按 task/mode 规则推断"
    "（plan-refinement / paper-review / red / audit / other），stage_source=inferred"
)


def _price_ratios(hit_ratio=None, output_ratio=None):
    """取本地当量定价系数：显式参数 > env `GK_PRICE_*` > 默认 0.02 / 1.0（与 runner 同源）。"""
    if hit_ratio is None:
        hit_ratio = float(os.environ.get("GK_PRICE_HIT_RATIO", "0.02") or 0.02)
    if output_ratio is None:
        output_ratio = float(os.environ.get("GK_PRICE_OUTPUT_RATIO", "1.0") or 1.0)
    return float(hit_ratio), float(output_ratio)


def classify_stage(report):
    """判定报告所属 stage：返回 (stage, source)；source ∈ explicit|inferred。"""
    if not isinstance(report, dict):
        return "other", "inferred"
    explicit = str(report.get("stage") or "").strip()
    if not explicit:
        tu = report.get("token_usage")
        if isinstance(tu, dict):
            explicit = str(tu.get("stage") or "").strip()
    if explicit:
        return explicit, "explicit"
    task = str(report.get("task") or "").strip()
    mode = str(report.get("mode") or "").strip().lower()
    head = task.splitlines()[0][:220] if task else ""
    if (mode == "plan-refinement" or task.startswith("plan-refinement")
            or task.startswith("【preflight 证据摘要】")):
        return "plan-refinement", "inferred"
    if head.startswith("你是 ") and any(k in head for k in ("审稿人", "Research Track", "reviewer", "Reviewer")):
        return "paper-review", "inferred"
    if ("攻击链" in head or "红队" in head or "RED-" in head
            or task.startswith("基于 L10")):
        return "red", "inferred"
    if "audit --all" in head.lower() or head.startswith("审计") or "审计署" in head:
        return "audit", "inferred"
    return "other", "inferred"


def _as_int(v):
    """健壮取非负整数：bool/坏值视为 0（不猜）。"""
    if isinstance(v, bool):
        return 0
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def _new_bucket():
    """空 stage 桶（固定字段集合，保证输出可复算）。"""
    return {
        "reports": 0,
        "calls": 0,
        "rounds": 0,
        "raw": 0,
        "hit": 0,
        "miss": 0,
        "completion": 0,
        "reasoning": 0,
        "prefix_changes": 0,
        "reported_cost_eq": 0,
        "miss_eq": 0,
        "hit_eq": 0,
        "completion_eq": 0,
    }


def _finalize_bucket(b):
    """给桶补派生比例/成本占比（除零返回 None，不造 0）。"""
    out = dict(b)
    denom = b["hit"] + b["miss"]
    out["cache_hit_ratio"] = round(b["hit"] / denom, 4) if denom else None
    out["prefix_change_rate"] = round(b["prefix_changes"] / b["rounds"], 4) if b["rounds"] else None
    cost = b["miss_eq"] + b["hit_eq"] + b["completion_eq"]
    out["recomputed_cost_eq"] = cost
    out["cost_share"] = {
        "miss": round(b["miss_eq"] / cost, 4) if cost else None,
        "hit": round(b["hit_eq"] / cost, 4) if cost else None,
        "completion": round(b["completion_eq"] / cost, 4) if cost else None,
    }
    return out


def load_reports(from_dir):
    """读目录下全部子代理报告 JSON；坏文件跳过并计数（不静默吞）。"""
    d = Path(from_dir)
    files = sorted(glob.glob(str(d / "*.json"))) if d.is_dir() else []
    reports, bad = [], 0
    for p in files:
        try:
            obj = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            bad += 1
            continue
        if not isinstance(obj, dict):
            bad += 1
            continue
        reports.append(obj)
    return reports, len(files), bad


def aggregate(reports, hit_ratio=None, output_ratio=None):
    """按 stage 汇总 token_usage；只统计含非空 usage.calls 的报告（其余只计数）。"""
    hit_ratio, output_ratio = _price_ratios(hit_ratio, output_ratio)
    stages = {}
    with_usage = 0
    for rep in reports:
        tu = rep.get("token_usage")
        if not isinstance(tu, dict) or not isinstance(tu.get("calls"), list) or not tu["calls"]:
            continue
        with_usage += 1
        stage, source = classify_stage(rep)
        b = stages.setdefault(stage, _new_bucket())
        b["reports"] += 1
        b["calls"] += len(tu["calls"])
        b["rounds"] += _as_int(tu.get("rounds"))
        b["raw"] += _as_int(tu.get("raw"))
        hit = _as_int(tu.get("hit"))
        miss = _as_int(tu.get("miss"))
        comp = _as_int(tu.get("completion"))
        b["hit"] += hit
        b["miss"] += miss
        b["completion"] += comp
        b["reasoning"] += _as_int(tu.get("reasoning"))
        b["prefix_changes"] += _as_int(tu.get("prefix_changes"))
        b["reported_cost_eq"] += _as_int(tu.get("cost"))
        # 按 runner 同源公式（逐报告取整，再求和），并拆出三分量用于占比
        b["miss_eq"] += miss
        b["hit_eq"] += int(round(hit * hit_ratio))
        b["completion_eq"] += int(round(comp * output_ratio))
    return {
        "schema": SCHEMA,
        "generated_by": "scripts/gk_token_ledger.py",
        "source_glob": "docs/analysis/subagent/*.json",
        "pricing": {
            "hit_ratio": hit_ratio,
            "output_ratio": output_ratio,
            "formula": "cost_eq = miss + round(hit*hit_ratio) + round(completion*output_ratio)",
            "unit": "当量 token（非 USD；与 subagent_runner._BudgetHooks 同源）",
        },
        "stage_rules": _STAGE_RULES_NOTE,
        "summary": {
            "scanned_reports": len(reports),
            "with_token_usage": with_usage,
            "stages": len(stages),
        },
        "stages": {k: _finalize_bucket(v) for k, v in sorted(stages.items())},
    }


def build(from_dir=None, hit_ratio=None, output_ratio=None):
    """扫描目录并构造基线文档（不写盘）。"""
    reports, scanned, bad = load_reports(from_dir or DEFAULT_DIR)
    doc = aggregate(reports, hit_ratio, output_ratio)
    doc["source"] = {"dir": "docs/analysis/subagent", "json_files": scanned, "unreadable": bad}
    return doc


def check(path=None):
    """校验基线 JSON 内部自洽；返回 (ok, detail)。"""
    p = Path(path) if path else DEFAULT_OUT
    if not p.is_file():
        return False, "缺基线文件 %s（先跑 --write）" % p
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, "基线不可解析：%s" % e
    if not isinstance(d, dict) or d.get("schema") != SCHEMA:
        return False, "schema 异常：%r" % (d.get("schema") if isinstance(d, dict) else type(d))
    stages = d.get("stages")
    if not isinstance(stages, dict):
        return False, "缺 stages 字典"
    problems = []
    total_reports = 0
    for name, b in stages.items():
        if not isinstance(b, dict):
            problems.append("%s: 非对象段" % name)
            continue
        total_reports += _as_int(b.get("reports"))
        req = ("reports", "calls", "rounds", "raw", "hit", "miss",
               "completion", "reasoning", "prefix_changes",
               "reported_cost_eq", "recomputed_cost_eq")
        miss_keys = [k for k in req if k not in b]
        if miss_keys:
            problems.append("%s: 缺字段 %s" % (name, ",".join(miss_keys)))
            continue
        c = _as_int(b.get("recomputed_cost_eq"))
        sums = (_as_int(b.get("miss_eq")) + _as_int(b.get("hit_eq"))
                + _as_int(b.get("completion_eq")))
        if sums != c:
            problems.append("%s: 成本三分量之和 %d != recomputed_cost_eq %d"
                            % (name, sums, c))
        denom = _as_int(b.get("hit")) + _as_int(b.get("miss"))
        exp_ratio = round(_as_int(b.get("hit")) / denom, 4) if denom else None
        if b.get("cache_hit_ratio") != exp_ratio:
            problems.append("%s: cache_hit_ratio=%r 与 hit/(hit+miss)=%r 不一致"
                            % (name, b.get("cache_hit_ratio"), exp_ratio))
        share = b.get("cost_share") if isinstance(b.get("cost_share"), dict) else {}
        if c:
            for key, val in (("miss", _as_int(b.get("miss_eq"))),
                             ("hit", _as_int(b.get("hit_eq"))),
                             ("completion", _as_int(b.get("completion_eq")))):
                exp = round(val / c, 4)
                if share.get(key) != exp:
                    problems.append("%s: cost_share.%s=%r != %r" % (name, key, share.get(key), exp))
    exp_with = (d.get("summary") or {}).get("with_token_usage")
    if exp_with is not None and total_reports != _as_int(exp_with):
        problems.append("summary.with_token_usage=%r 与各 stage reports 合计 %d 不一致"
                        % (exp_with, total_reports))
    if problems:
        return False, "；".join(problems)[:400]
    return True, "token-ledger 基线自洽（%d stages / %d reports）" % (len(stages), total_reports)


def write(out=None, from_dir=None, hit_ratio=None, output_ratio=None):
    """生成并写基线 JSON；返回写入后的文档。"""
    p = Path(out) if out else DEFAULT_OUT
    doc = build(from_dir, hit_ratio, output_ratio)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def main(argv=None):
    """命令行入口：--write 生成基线，--check 校验自洽，--json 只输出不写盘。"""
    ap = argparse.ArgumentParser(prog="gk_token_ledger.py")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--from", dest="from_dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--hit-ratio", type=float, default=None)
    ap.add_argument("--output-ratio", type=float, default=None)
    a = ap.parse_args(argv)
    if a.check:
        ok, detail = check(a.out or None)
        print(("OK " if ok else "FAIL ") + detail)
        return 0 if ok else 1
    if a.write:
        doc = write(a.out or None, a.from_dir or None, a.hit_ratio, a.output_ratio)
        print("wrote %s: stages=%d reports=%d" % (
            a.out or "docs/analysis/token-ledger-baseline.json",
            len(doc.get("stages") or {}),
            (doc.get("summary") or {}).get("with_token_usage", 0)))
        return 0
    if a.json:
        print(json.dumps(build(a.from_dir or None, a.hit_ratio, a.output_ratio),
                         ensure_ascii=False, indent=1))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
