#!/usr/bin/env python3
"""gk_postmerge_check.py — 合并后一键验收（canonical checks 一条命令，2026-12-24）。

背景：合并后的「canonical checks」此前靠人手工逐条串五条命令，漏跑一条就可能在 master
留 DRIFT（实测：`list_registry` 漏重算两次、facts 顺序错一次，靠补提交才闭合）。本脚本
= 那一串的**一键入口**：供 `gk_merge_cli` 合并提交后自动调用，也可在 master 上单独手跑。

设计边界：
  · 只**检查**不写（写侧归 `gk_merge_cli._sync_mech_docs` / `_sync_derived`）⟹ 只读、幂等；
  · 每项独立子进程；脚本缺席（导出树 / 测试假仓）⟹ 记 `skipped`，不算失败；
  · `doc_align` 项解析 `--summary` 头行 `doc-align: issues=N`（N==0 才算过；warn 不判红）。

用法：
  python3 scripts/gk_postmerge_check.py [<skill_dir>] [--json] [--only NAME[,NAME...]]
退出码：0 = 全部通过；1 = 有失败项；2 = 参数错。
"""
import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 校验面（name, 脚本相对路径, 参数）—— 与合并闸收尾的派生面收口同集合
CHECKS = (
    ("mech_docs", "scripts/gk_mechanism_docs.py", ["--check"]),
    ("facts", "scripts/gk_docgen_facts.py", ["check"]),
    ("repo_index", "scripts/gk_repo_index.py", ["--check"]),
    ("list_registry", "scripts/gk_list_registry.py", ["--check"]),
    ("doc_align", "scripts/gk_doc_align.py", ["--summary"]),
)
# 快档（`--fast`）：合并闸收尾用 —— 去掉最慢的 doc_align（实测 ~40-56s，其余四项并行 ~26s）。
FAST_NAMES = ("mech_docs", "facts", "repo_index", "list_registry")
_DOC_ALIGN_HEAD = re.compile(r"doc-align:\s*issues=(\d+)")


def _run_one(sd: Path, name: str, rel: str, args: list) -> dict:
    """跑单项检查 → `{name, ok, skipped, detail}`；脚本缺席 ⟹ skipped（ok=True）。"""
    p = sd / rel
    if not p.is_file():
        return {"name": name, "ok": True, "skipped": True, "detail": "脚本缺席"}
    try:
        r = subprocess.run([sys.executable, str(p), *args], cwd=str(sd),
                           capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        return {"name": name, "ok": False, "skipped": False,
                "detail": "%s: %s" % (type(e).__name__, e)}
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if name == "doc_align":
        m = _DOC_ALIGN_HEAD.search(r.stdout or "")
        ok = bool(m) and int(m.group(1)) == 0
        detail = m.group(0) if m else ""
    else:
        ok = r.returncode == 0
        detail = ""
    if not ok:
        tail = out[-300:]
        detail = (detail + " | " + tail) if detail else tail
    return {"name": name, "ok": ok, "skipped": False, "detail": detail}


def check(skill_dir: str = "", only=None, checks=None, fast: bool = False) -> dict:
    """跑全部（或 `only` / `fast` 选中的）合并后验收项 → 汇总 dict（`ok` 为真 ⟺ 无失败项）。

    2026-12-24（性能）：各项**并行**跑（5 个独立子进程）—— 串行合计 ≈ 96s（doc_align ~56s /
    list_registry ~26s / repo_index ~11s），并行后 ≈ 最慢一项。`fast=True` 只跑 `FAST_NAMES`
    （合并闸收尾用，不跑 doc_align）。
    """
    sd = Path(skill_dir).resolve() if skill_dir else ROOT
    sel = {str(x).strip() for x in (only or []) if str(x).strip()}
    if fast and not sel:
        sel = set(FAST_NAMES)
    chosen = [(n, r, a) for n, r, a in (checks if checks is not None else CHECKS)
              if (not sel or n in sel)]
    items = [None] * len(chosen)
    mw = max(1, min(len(chosen), 5))
    with concurrent.futures.ThreadPoolExecutor(max_workers=mw) as ex:
        futs = {ex.submit(_run_one, sd, n, r, a): i for i, (n, r, a) in enumerate(chosen)}
        for fu in concurrent.futures.as_completed(futs):
            items[futs[fu]] = fu.result()
    failed = [x["name"] for x in items if not x["ok"]]
    skipped = [x["name"] for x in items if x.get("skipped")]
    passed = [x["name"] for x in items if x["ok"] and not x.get("skipped")]
    detail = ("合并后验收通过 %d 项（跳过 %d）" % (len(passed), len(skipped)) if not failed
              else "合并后验收 FAIL：%s" % "、".join(failed))
    return {"ok": not failed, "passed": passed, "failed": failed,
            "skipped": skipped, "items": items, "detail": detail}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_postmerge_check.py")
    ap.add_argument("skill_dir", nargs="?", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--fast", action="store_true",
                    help="快档：跳过 doc_align（合并闸收尾用）")
    ns = ap.parse_args(argv)
    res = check(ns.skill_dir, only=ns.only.split(",") if ns.only else None, fast=ns.fast)
    if ns.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        for it in res["items"]:
            st = "PASS" if (it["ok"] and not it.get("skipped")) else (
                "SKIP" if it.get("skipped") else "FAIL")
            print("%-14s %s%s" % (it["name"], st,
                                  ("  " + it["detail"]) if it.get("detail") else ""))
        print(res["detail"])
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
