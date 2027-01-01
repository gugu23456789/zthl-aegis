#!/usr/bin/env python3
"""gk_wall_profile.py — CLI 分发 / 链站 wall 的 stage 与命令级汇总基线（T1a，2027-01-01）。

数据源（均为薄埋点旁挂 JSONL，不改 stdout/exit/计费）：
  · CLI 分发：<STATE_FILE>.cli-wall.jsonl
    字段 {ts, stage, cmd, target, wall_ms, exit}；stage 由 state.stage 读出，缺省归 unknown。
  · 链站：<STATE_FILE>.chain-wall.jsonl
    字段 {ts, chain, node, wall_ms, cpu_ms, maxrss_kb, rc, ok}；cpu/内存为尽力而为（平台缺失为 null）。

默认扫描技能根下 .gatekeeper.state*.cli-wall.jsonl / .gatekeeper.state*.chain-wall.jsonl；
也可用 --cli-wall / --chain-wall 显式指定（文件或目录，可重复）。

产出：docs/analysis/wall-profile-baseline.json（schema gk-wall-profile/1）
  · cli.by_stage[stage]（含 commands 命令级）+ cli.by_command
  · chain.by_chain / chain.by_node
  · signals：失败清单 / top 慢项 / 重复 target（用于发现无效流程摩擦与循环）
  · --check   自洽校验（层级合计/失败率/分位单调）
  · --compare 与基线对比漂移（p95 / wall 总和 / 失败率 / 新增失败项）；有漂移 exit 1

用法：
    python3 scripts/gk_wall_profile.py --write [--root DIR]
    python3 scripts/gk_wall_profile.py --check [--baseline FILE]
    python3 scripts/gk_wall_profile.py --compare [--baseline FILE] [--p95-drift 2.0]
    python3 scripts/gk_wall_profile.py --json
"""
import argparse
import json
import sys
from pathlib import Path

SCHEMA = "gk-wall-profile/1"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "docs" / "analysis" / "wall-profile-baseline.json"


def _num(v, default=None):
    """稳健取数值（bool 不算数字）；非法返回 default。"""
    if isinstance(v, bool):
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _pct(vals, p):
    """线性插值分位数（p 为 0..100）；空返回 None，保留 1 位小数。"""
    if not vals:
        return None
    s = sorted(float(x) for x in vals)
    if len(s) == 1:
        return round(s[0], 1)
    k = (len(s) - 1) * (float(p) / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    if lo == hi:
        return round(s[lo], 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def _bucket(values, fails, sums=None):
    """把样本列表压成统一桶（calls/sum/p50/p95/p99/max/fail_rate + 可选 cpu/maxrss）。"""
    calls = len(values)
    total = round(sum(values), 1) if values else 0.0
    out = {
        "calls": calls,
        "exit_nonzero": int(fails),
        "fail_rate": round(fails / calls, 4) if calls else None,
        "wall_ms_sum": total,
        "wall_ms_mean": round(total / calls, 1) if calls else None,
        "wall_ms_p50": _pct(values, 50),
        "wall_ms_p95": _pct(values, 95),
        "wall_ms_p99": _pct(values, 99),
        "wall_ms_max": round(max(values), 1) if values else None,
    }
    if sums:
        out.update({k: v for k, v in sums.items() if v is not None})
    return out


def _discover(root, suffix):
    """发现根目录下 .gatekeeper.state*.suffix 日志（默认可能多个域状态）。"""
    root = Path(root)
    pat = ".gatekeeper.state*" + suffix
    return sorted(str(p) for p in root.glob(pat) if p.is_file())


def _expand(paths, root, suffix):
    """把 --cli-wall/--chain-wall 的文件或目录参数展开为文件列表（空则自动发现）。"""
    out = []
    if not paths:
        return _discover(root, suffix)
    for p in paths:
        q = Path(p)
        if q.is_dir():
            out.extend(sorted(str(x) for x in q.glob(".gatekeeper.state*" + suffix) if x.is_file()))
        elif q.is_file():
            out.append(str(q))
    return sorted(set(out))


def _read_jsonl(files):
    """逐行读 JSONL；返回 (records, bad_lines, file_counts)。"""
    recs, bad = [], 0
    counts = {}
    for f in files:
        n = 0
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        obj = json.loads(s)
                    except ValueError:
                        bad += 1
                        continue
                    if not isinstance(obj, dict):
                        bad += 1
                        continue
                    recs.append(obj)
                    n += 1
        except OSError:
            bad += 1
        counts[Path(f).name] = n
    return recs, bad, counts


def _load_cli(recs):
    """把 CLI wall 原始记录规整为 {stage,cmd,target,wall_ms,exit} 列表。"""
    rows = []
    for r in recs:
        w = _num(r.get("wall_ms"))
        if w is None or w < 0:
            continue
        stage = str(r.get("stage") or "").strip() or "unknown"
        cmd = str(r.get("cmd") or "").strip() or "unknown"
        target = str(r.get("target") or "").strip()
        try:
            ex = int(r.get("exit") or 0)
        except (TypeError, ValueError):
            ex = 0
        rows.append({"stage": stage, "cmd": cmd, "target": target, "wall_ms": w, "exit": ex})
    return rows


def _load_chain(recs):
    """把链站墙钟原始记录规整为 {chain,node,wall_ms,cpu_ms,maxrss_kb,rc,ok} 列表。"""
    rows = []
    for r in recs:
        w = _num(r.get("wall_ms"))
        if w is None or w < 0:
            continue
        chain = str(r.get("chain") or "").strip() or "unknown"
        node = str(r.get("node") or "").strip() or "unknown"
        rows.append({
            "chain": chain, "node": node, "wall_ms": w,
            "cpu_ms": _num(r.get("cpu_ms")),
            "maxrss_kb": _num(r.get("maxrss_kb")),
            "rc": int(r.get("rc") or 0) if str(r.get("rc") or 0).lstrip("-").isdigit() else 0,
            "ok": bool(r.get("ok")),
        })
    return rows


def _aggregate_cli(rows):
    """聚合 CLI wall：stage 级（内嵌命令级）+ 跨 stage 的 by_command + 重复 target 信号。"""
    by_stage = {}
    by_cmd = {}
    by_target = {}
    for r in rows:
        st = r["stage"]
        cmd = r["cmd"]
        sm = by_stage.setdefault(st, {"values": [], "fails": 0, "commands": {}})
        sm["values"].append(r["wall_ms"])
        if r["exit"] != 0:
            sm["fails"] += 1
        cm = sm["commands"].setdefault(cmd, {"values": [], "fails": 0})
        cm["values"].append(r["wall_ms"])
        if r["exit"] != 0:
            cm["fails"] += 1
        cb = by_cmd.setdefault(cmd, {"values": [], "fails": 0})
        cb["values"].append(r["wall_ms"])
        if r["exit"] != 0:
            cb["fails"] += 1
        tk = (st, cmd, r["target"])
        tm = by_target.setdefault(tk, {"calls": 0, "fails": 0, "wall": 0.0})
        tm["calls"] += 1
        tm["fails"] += 1 if r["exit"] != 0 else 0
        tm["wall"] += r["wall_ms"]
    stages_out = {}
    for st in sorted(by_stage):
        sm = by_stage[st]
        cmds = {}
        for cmd in sorted(sm["commands"]):
            cm = sm["commands"][cmd]
            cmds[cmd] = _bucket(cm["values"], cm["fails"])
        b = _bucket(sm["values"], sm["fails"])
        b["commands"] = cmds
        stages_out[st] = b
    cmds_out = {c: _bucket(v["values"], v["fails"]) for c, v in sorted(by_cmd.items())}
    repeats = [{"stage": k[0], "cmd": k[1], "target": k[2], "calls": v["calls"],
                "exit_nonzero": v["fails"], "wall_ms_sum": round(v["wall"], 1)}
               for k, v in by_target.items() if v["calls"] >= 3]
    repeats.sort(key=lambda x: (-x["calls"], -x["wall_ms_sum"]))
    return stages_out, cmds_out, repeats[:15]


def _aggregate_chain(rows):
    """聚合链站 wall：chain / node 两级（含 cpu_ms 与 maxrss 高水位）。"""
    by_node = {}
    by_chain = {}
    for r in rows:
        ck = r["chain"]
        nk = ck + "|" + r["node"]
        for box in (by_chain.setdefault(ck, {"values": [], "fails": 0, "nodes": {}}),
                    by_node.setdefault(nk, {"values": [], "fails": 0, "cpu": [], "rss": [], "chain": ck, "node": r["node"]})):
            box["values"].append(r["wall_ms"])
            if not r["ok"]:
                box["fails"] += 1
        nm = by_node[nk]
        if r["cpu_ms"] is not None:
            nm["cpu"].append(r["cpu_ms"])
        if r["maxrss_kb"] is not None:
            nm["rss"].append(r["maxrss_kb"])
        by_chain[ck]["nodes"].setdefault(r["node"], None)
    nodes_out = {}
    for nk in sorted(by_node):
        nm = by_node[nk]
        b = _bucket(nm["values"], nm["fails"])
        b.update({"chain": nm["chain"], "node": nm["node"]})
        if nm["cpu"]:
            b["cpu_ms_p95"] = _pct(nm["cpu"], 95)
            b["cpu_ms_sum"] = round(sum(nm["cpu"]), 1)
            b["cpu_wall_ratio_p95"] = round((b["cpu_ms_p95"] or 0) / max(b["wall_ms_p95"] or 1, 1), 4)
        if nm["rss"]:
            b["maxrss_kb_max"] = round(max(nm["rss"]), 1)
        nodes_out[nk] = b
    chains_out = {}
    for ck in sorted(by_chain):
        cm = by_chain[ck]
        b = _bucket(cm["values"], cm["fails"])
        b["nodes"] = sorted(cm["nodes"])
        chains_out[ck] = b
    return chains_out, nodes_out


def _signals(cli_stages, chain_nodes):
    """从汇总桶提取摩擦信号：失败项、最慢项（stage/cmd 与 node）。"""
    failing = []
    slow = []
    for st, b in cli_stages.items():
        if b.get("exit_nonzero"):
            failing.append({"stage": st, "calls": b["calls"], "exit_nonzero": b["exit_nonzero"],
                            "fail_rate": b["fail_rate"], "wall_ms_sum": b["wall_ms_sum"]})
        for cmd, cb in (b.get("commands") or {}).items():
            if cb.get("exit_nonzero"):
                failing.append({"stage": st, "cmd": cmd, "calls": cb["calls"],
                                "exit_nonzero": cb["exit_nonzero"], "fail_rate": cb["fail_rate"]})
            slow.append({"stage": st, "cmd": cmd, "wall_ms_sum": cb.get("wall_ms_sum"),
                         "wall_ms_p95": cb.get("wall_ms_p95")})
    for nk, nb in chain_nodes.items():
        if nb.get("exit_nonzero"):
            failing.append({"chain": nb.get("chain"), "node": nb.get("node"),
                            "calls": nb["calls"], "exit_nonzero": nb["exit_nonzero"]})
        slow.append({"chain": nb.get("chain"), "node": nb.get("node"),
                     "wall_ms_sum": nb.get("wall_ms_sum"), "wall_ms_p95": nb.get("wall_ms_p95")})
    slow.sort(key=lambda x: -(x.get("wall_ms_sum") or 0))
    failing.sort(key=lambda x: (-(x.get("exit_nonzero") or 0), -(x.get("wall_ms_sum") or 0)))
    return {"failing": failing[:15], "slowest": slow[:10]}


def build(cli_wall=None, chain_wall=None, root=None):
    """扫描日志并构建基线文档（不写盘）。"""
    r = Path(root) if root else ROOT
    cfiles = _expand(cli_wall, r, ".cli-wall.jsonl")
    chfiles = _expand(chain_wall, r, ".chain-wall.jsonl")
    crecs, cbad, ccounts = _read_jsonl(cfiles)
    hrecs, hbad, hcounts = _read_jsonl(chfiles)
    cli_rows = _load_cli(crecs)
    chain_rows = _load_chain(hrecs)
    cli_stages, cli_cmds, repeats = _aggregate_cli(cli_rows)
    chain_chains, chain_nodes = _aggregate_chain(chain_rows)
    return {
        "schema": SCHEMA,
        "generated_by": "scripts/gk_wall_profile.py",
        "sources": {
            "cli_wall_files": len(cfiles),
            "cli_records": len(cli_rows),
            "cli_bad_lines": cbad,
            "cli_files": ccounts,
            "chain_wall_files": len(chfiles),
            "chain_records": len(chain_rows),
            "chain_bad_lines": hbad,
            "chain_files": hcounts,
        },
        "cli": {
            "by_stage": cli_stages,
            "by_command": cli_cmds,
            "total": _bucket([x["wall_ms"] for x in cli_rows],
                             sum(1 for x in cli_rows if x["exit"] != 0)),
            "repeat_targets": repeats,
        },
        "chain": {"by_chain": chain_chains, "by_node": chain_nodes},
        "signals": _signals(cli_stages, chain_nodes),
    }


def _sum_check(name, total, parts, key, problems):
    """校验层级分项合计 == 上级合计（浮点按 0.1 容差）。"""
    s = sum((p.get(key) or 0) for p in parts)
    t = total.get(key) or 0
    if abs(s - t) > 0.15:
        problems.append("%s: %s 分项合计 %s != 合计 %s" % (name, key, s, t))


def check(path=None):
    """校验基线内部自洽；返回 (ok, detail)。"""
    p = Path(path) if path else DEFAULT_OUT
    if not p.is_file():
        return False, "缺基线文件 %s（先跑 --write）" % p
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, "基线不可解析：%s" % e
    if not isinstance(d, dict) or d.get("schema") != SCHEMA:
        return False, "schema 异常：%r" % (d.get("schema") if isinstance(d, dict) else type(d))
    problems = []
    cli = d.get("cli") or {}
    total = cli.get("total") or {}
    stages = cli.get("by_stage") or {}
    cmds = cli.get("by_command") or {}
    for st, b in stages.items():
        if not isinstance(b, dict):
            problems.append("by_stage.%s 非对象" % st)
            continue
        if b.get("calls") != (b.get("calls") or 0) or not isinstance(b.get("calls"), int):
            problems.append("by_stage.%s calls 非法" % st)
        _sum_check("by_stage.%s" % st, b, list((b.get("commands") or {}).values()),
                   "calls", problems)
        _sum_check("by_stage.%s" % st, b, list((b.get("commands") or {}).values()),
                   "wall_ms_sum", problems)
    _sum_check("by_stage", total, list(stages.values()), "calls", problems)
    _sum_check("by_stage", total, list(stages.values()), "wall_ms_sum", problems)
    _sum_check("by_command", total, list(cmds.values()), "calls", problems)
    _sum_check("by_command", total, list(cmds.values()), "wall_ms_sum", problems)
    for name, b in list(cmds.items()) + [("total", total)]:
        vals = [b.get(k) for k in ("wall_ms_p50", "wall_ms_p95", "wall_ms_p99", "wall_ms_max")]
        vals = [v for v in vals if isinstance(v, (int, float))]
        if vals != sorted(vals):
            problems.append("cli.%s 分位不单调: %r" % (name, vals))
    chain = d.get("chain") or {}
    nodes = chain.get("by_node") or {}
    chains = chain.get("by_chain") or {}
    for ck, cb in chains.items():
        related = [nb for nb in nodes.values() if isinstance(nb, dict) and nb.get("chain") == ck]
        _sum_check("by_chain.%s" % ck, cb, related, "calls", problems)
        _sum_check("by_chain.%s" % ck, cb, related, "wall_ms_sum", problems)
    if problems:
        return False, "；".join(problems)[:400]
    return True, "wall-profile 基线自洽（%d stages / %d commands / %d chain nodes）" % (
        len(stages), len(cmds), len(nodes))


def compare(baseline_path=None, cli_wall=None, chain_wall=None, root=None,
            p95_drift=2.0, wall_drift=2.0, fail_rate_delta=0.2):
    """与基线对比漂移；返回 (ok, detail, result_doc)。"""
    bp = Path(baseline_path) if baseline_path else DEFAULT_OUT
    if not bp.is_file():
        return False, "缺基线文件 %s" % bp, {}
    try:
        base = json.loads(bp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, "基线不可解析：%s" % e, {}
    cur = build(cli_wall, chain_wall, root)
    drifts = []

    def _cmp_bucket(scope, label, bb, cb):
        if (cb.get("wall_ms_p95") or 0) > 0 and (bb.get("wall_ms_p95") or 0) > 0:
            r = cb["wall_ms_p95"] / bb["wall_ms_p95"]
            if r > float(p95_drift):
                drifts.append({"scope": scope, "target": label, "kind": "p95_drift",
                               "baseline": bb["wall_ms_p95"], "current": cb["wall_ms_p95"],
                               "ratio": round(r, 2)})
        if (bb.get("wall_ms_sum") or 0) > 0 and (cb.get("wall_ms_sum") or 0) > 0:
            r = cb["wall_ms_sum"] / bb["wall_ms_sum"]
            if r > float(wall_drift):
                drifts.append({"scope": scope, "target": label, "kind": "wall_sum_drift",
                               "baseline": bb["wall_ms_sum"], "current": cb["wall_ms_sum"],
                               "ratio": round(r, 2)})
        fr = cb.get("fail_rate")
        bfr = bb.get("fail_rate") or 0.0
        if fr is not None and fr > 0 and (fr - bfr) > float(fail_rate_delta):
            drifts.append({"scope": scope, "target": label, "kind": "fail_rate_drift",
                           "baseline": bfr, "current": fr})

    for st, cb in (cur["cli"]["by_stage"] or {}).items():
        bb = (base.get("cli", {}).get("by_stage") or {}).get(st)
        if bb is None:
            if cb.get("exit_nonzero"):
                drifts.append({"scope": "cli_stage", "target": st, "kind": "new_failing_stage",
                               "exit_nonzero": cb["exit_nonzero"]})
            continue
        _cmp_bucket("cli_stage", st, bb, cb)
        for cmd, ccb in (cb.get("commands") or {}).items():
            bcb = (bb.get("commands") or {}).get(cmd)
            if bcb is None:
                if ccb.get("exit_nonzero"):
                    drifts.append({"scope": "cli_cmd", "target": st + "|" + cmd,
                                   "kind": "new_failing_cmd", "exit_nonzero": ccb["exit_nonzero"]})
                continue
            _cmp_bucket("cli_cmd", st + "|" + cmd, bcb, ccb)
    for ck, cb in (cur["chain"]["by_chain"] or {}).items():
        bb = (base.get("chain", {}).get("by_chain") or {}).get(ck)
        if bb is None:
            continue
        _cmp_bucket("chain", ck, bb, cb)
    ok = not drifts
    detail = ("无漂移（对比 %d stages / %d chain）" % (
        len(cur["cli"]["by_stage"]), len(cur["chain"]["by_chain"]))) if ok else (
        "；".join("%s %s %s" % (x["scope"], x["target"], x["kind"]) for x in drifts[:6])[:400])
    return ok, detail, {"ok": ok, "drifts": drifts, "current": cur}


def write(out=None, cli_wall=None, chain_wall=None, root=None):
    """生成并写 wall 基线 JSON；返回文档。"""
    p = Path(out) if out else DEFAULT_OUT
    doc = build(cli_wall, chain_wall, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def main(argv=None):
    """命令行入口：--write 生成基线，--check 自洽校验，--compare 漂移对比，--json 打印。"""
    ap = argparse.ArgumentParser(prog="gk_wall_profile.py")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--cli-wall", action="append", default=[])
    ap.add_argument("--chain-wall", action="append", default=[])
    ap.add_argument("--p95-drift", type=float, default=2.0)
    ap.add_argument("--wall-drift", type=float, default=2.0)
    ap.add_argument("--fail-rate-delta", type=float, default=0.2)
    a = ap.parse_args(argv)
    root = a.root or None
    if a.check:
        ok, detail = check(a.baseline or None)
        print(("OK " if ok else "FAIL ") + detail)
        return 0 if ok else 1
    if a.compare:
        ok, detail, doc = compare(a.baseline or None, a.cli_wall or None,
                                  a.chain_wall or None, root, a.p95_drift,
                                  a.wall_drift, a.fail_rate_delta)
        print(("OK " if ok else "FAIL ") + detail)
        if a.json:
            print(json.dumps(doc, ensure_ascii=False, indent=1))
        return 0 if ok else 1
    if a.write:
        doc = write(a.out or None, a.cli_wall or None, a.chain_wall or None, root)
        print("wrote %s: stages=%d cli_records=%d chain_records=%d" % (
            a.out or "docs/analysis/wall-profile-baseline.json",
            len(doc["cli"]["by_stage"]), doc["sources"]["cli_records"],
            doc["sources"]["chain_records"]))
        return 0
    if a.json:
        print(json.dumps(build(a.cli_wall or None, a.chain_wall or None, root),
                         ensure_ascii=False, indent=1))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
