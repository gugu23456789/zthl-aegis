#!/usr/bin/env python3
"""gk_claim_facts.py — 对外声明数字的单源登记与校验（V2-T3，2027-01-01）。

为什么存在
==========
旧对外材料里流传过「9.1 万行」「Hook/Gate 113」「防伪造硬证据 23 项」「ECC 188」等数字：
它们要么是早期时点计数、要么在仓内查无单源（Q1 考古结论，见计划 §6.1）。没有单源 ⟹
改代码不会让外部数字变红 ⟹ 对外口径必然漂移。

本脚本 = 对外声明数字的**单一事实源**：
  · `references/claim-facts.json` 登记「键 → 当前值 + 取数来源」，由本脚本从活文件复算写出；
  · `--check` 复算全部键值并逐键比对，不一致即 FAIL 并点名键；
  · 同时扫描对外门面文档（README.md / README.en.md / SKILL.md）中的「N 项」写法：
    N 未在本清单登记 ⟹ FAIL（防再塞回一个拍脑袋数字）；
  · 四个旧数字列入 `retired`（status=retired），禁止对外引用，不再作为现行事实。

纪律
----
1. 只收**跨私有/导出树取值一致**的计数（避免公开树预检假红）；会随导出面变化的数
   （如机制总数）由 GK-FACTS 生成块持有，不在此重复登记。
2. 不猜：源文件缺失/坏 JSON ⟹ 该键不入表，`--check` 报缺键而不是静默通过。
3. 输出无时间戳（同输入 ⟹ 同输出），避免每次重写产生无意义 diff。

用法
----
    python3 scripts/gk_claim_facts.py --write [--root DIR]
    python3 scripts/gk_claim_facts.py --check [--root DIR]
"""
import argparse
import json
import re
from pathlib import Path

SCHEMA = "gk-claim-facts/1"
MANIFEST_REL = "references/claim-facts.json"
DOC_FILES = ("README.md", "README.en.md", "SKILL.md")
_NUM_ITEM_RX = re.compile(r"(?<![\w./-])(\d+)\s*项")
_FENCE_RX = re.compile(r"```.*?```", re.S)

# 取数来源说明（人读；值与来源一一对应，键集合由 compute 决定）
SOURCES = {
    "cli_lines": "gatekeeper-cli.sh 总行数",
    "cli_commands": "gatekeeper-cli.sh 中 ^_CMD_REG[ 注册行数",
    "selfcheck_checks": "scripts/gk_self_check.py 中 ^def check_ 函数数",
    "red_vectors": "references/red-vectors.json 的 vectors 条数",
    "intel_sources": "references/red-intel-sources.json 的 sources 条数",
    "sdk_verbs": "schema/gk-sdk-1.json 的 verbs 键数",
    "bench_invariants": "scripts/gk_bench_compare.py 的 _INV 阈值键数",
    "bench_suites": "references/bench-baseline.json 的套件数",
    "bench_scenarios": "references/bench-baseline.json 的 scenario 总数",
    "export_excluded": "references/oss-export-whitelist.json 四类排除项合计",
}

# Q1 考古结论（计划 §6.1）：四个旧数字无单源或已过时 ⟹ 退役，禁止继续对外引用
RETIRED = (
    {"claim": "9.1 万行", "status": "retired",
     "reason": "旧时点口径且全仓行数随私有/导出面变化、无稳定单源；对外材料移除或改引用 cli_lines"},
    {"claim": "Hook/Gate 113", "status": "retired",
     "reason": "仓内全历史 git log -S 查无单源（Q1 考古结论）"},
    {"claim": "防伪造硬证据 23 项", "status": "retired",
     "reason": "早期时点计数（疑为 monitor --local 早期检查项），非现行事实"},
    {"claim": "ECC 188", "status": "retired",
     "reason": "早期时点 ECC 总数（含 open/close），随并发合并持续变化，禁止当现事实"},
)


def _read(path: Path) -> str:
    """读文本；缺失/不可读返回空串（不猜）。"""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _load_json(path: Path):
    """读 JSON；缺失/坏格式返回 None（不猜）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compute(root="."):
    """从活文件复算对外声明数字；源缺失的键不入表（不猜）。"""
    root = Path(root)
    out = {}
    cli = _read(root / "gatekeeper-cli.sh")
    if cli:
        out["cli_lines"] = len(cli.splitlines())
        out["cli_commands"] = len(re.findall(r"(?m)^_CMD_REG\[", cli))
    selfcheck = _read(root / "scripts" / "gk_self_check.py")
    if selfcheck:
        out["selfcheck_checks"] = len(re.findall(r"(?m)^def check_", selfcheck))
    rv = _load_json(root / "references" / "red-vectors.json")
    if isinstance(rv, dict) and isinstance(rv.get("vectors"), list):
        out["red_vectors"] = len(rv["vectors"])
    ri = _load_json(root / "references" / "red-intel-sources.json")
    if isinstance(ri, dict) and isinstance(ri.get("sources"), list):
        out["intel_sources"] = len(ri["sources"])
    sdk = _load_json(root / "schema" / "gk-sdk-1.json")
    if isinstance(sdk, dict) and isinstance(sdk.get("verbs"), dict):
        out["sdk_verbs"] = len(sdk["verbs"])
    bc = _read(root / "scripts" / "gk_bench_compare.py")
    m = re.search(r"(?ms)^_INV\s*=\s*\{(.*?)^\}", bc)
    if m:
        out["bench_invariants"] = len(re.findall(r'(?m)^\s*"\w+"\s*:', m.group(1)))
    base = _load_json(root / "references" / "bench-baseline.json")
    if isinstance(base, dict):
        suites = scen = 0
        for payload in (base.get("benchmarks") or {}).values():
            if isinstance(payload, dict):
                suites += 1
                scen += len([s for s in (payload.get("scenarios") or [])
                             if isinstance(s, dict) and s.get("scenario")])
        out["bench_suites"] = suites
        out["bench_scenarios"] = scen
    wl = _load_json(root / "references" / "oss-export-whitelist.json")
    if isinstance(wl, dict):
        out["export_excluded"] = sum(len(wl.get(k) or []) for k in
                                     ("exclude_prefixes", "exclude_suffixes",
                                      "exclude_names", "exclude_globs"))
    return out


def check(root="."):
    """校验清单与活文件一致，并扫描对外文档的「N 项」是否均已登记；返回 (ok, detail)。"""
    root = Path(root)
    p = root / MANIFEST_REL
    if not p.is_file():
        return False, "缺 %s（跑 python3 scripts/gk_claim_facts.py --write）" % MANIFEST_REL
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, "claim-facts 不可解析：%s" % e
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return False, "claim-facts schema 异常：%r" % (data.get("schema") if isinstance(data, dict) else type(data))
    listed = data.get("facts")
    if not isinstance(listed, dict):
        return False, "claim-facts 缺 facts 字典"
    cur = compute(root)
    problems = []
    for key in sorted(set(cur) | set(listed)):
        if key not in listed:
            problems.append("%s: 清单缺键（实测=%r）" % (key, cur.get(key)))
        elif key not in cur:
            problems.append("%s: 清单有键但活文件不可复算" % key)
        elif listed.get(key) != cur[key]:
            problems.append("%s: 清单=%r 实测=%r" % (key, listed.get(key), cur[key]))
    allowed = {int(v) for v in cur.values() if isinstance(v, int) and not isinstance(v, bool)}
    for name in DOC_FILES:
        text = _read(root / name)
        if not text:
            continue
        text = _FENCE_RX.sub("", text)
        for lineno, line in enumerate(text.splitlines(), 1):
            for m in _NUM_ITEM_RX.finditer(line):
                n = int(m.group(1))
                if n not in allowed:
                    problems.append("%s:%d 出现「%d 项」但 %d 未在 claim-facts 注册"
                                    % (name, lineno, n, n))
    if problems:
        return False, "；".join(problems)[:400]
    return True, "claim-facts %d 键与活文件一致；对外文档「N 项」全部已登记" % len(cur)


def write(root="."):
    """从活文件重算并写 references/claim-facts.json；返回登记键数。"""
    root = Path(root)
    facts = compute(root)
    doc = {
        "schema": SCHEMA,
        "note": "对外声明数字单一事实源：由 scripts/gk_claim_facts.py --write 从活文件复算；"
                "--check 逐键比对并扫描 README/SKILL 的「N 项」。retired 为 Q1 考古退役旧数字，禁引用。",
        "recompute": "python3 scripts/gk_claim_facts.py --write",
        "sources": {k: SOURCES.get(k, "") for k in sorted(facts)},
        "facts": dict(sorted(facts.items())),
        "retired": list(RETIRED),
    }
    p = root / MANIFEST_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(facts)


def main(argv=None):
    """命令行入口：--write 生成登记清单，--check 校验清单与对外文档。"""
    ap = argparse.ArgumentParser(prog="gk_claim_facts.py")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    if a.write:
        n = write(a.root)
        print("wrote %s: %d facts" % (MANIFEST_REL, n))
        return 0
    if a.check:
        ok, detail = check(a.root)
        print(("OK " if ok else "FAIL ") + detail)
        return 0 if ok else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
