#!/usr/bin/env python3
"""gk_release_cadence.py — 发版节奏判据 + 发版主题自动生成（2026-11-17）。

判据（单一事实源，无第二份计数）：
  · 基准提交 = `docs/oss/release-line.json` 最后一条的 `private_commit`；
    账本缺失时退回最近 tag（`git describe --tags --abbrev=0`）。
  · 领先提交数 = `git rev-list --count <base>..HEAD`。
  · 主题词 = commit 主题的 conventional type 分布 + 触碰面目录分布（**确定性**，不调模型）。

退出码：默认 0（只报告）；`--check` 时 1 = DUE、2 = OVERDUE（供定时任务/自理链路判读）。
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = "docs/oss/release-line.json"

_TYPE_CN = {
    "feat": "新能力", "fix": "修复", "docs": "文档", "test": "测试", "perf": "性能",
    "refactor": "重构", "chore": "杂务", "build": "构建", "ci": "流水线",
    "release": "发版", "merge": "合并", "revert": "回滚",
}
_AREA_CN = (
    ("scripts/test_", "测试"), ("scripts/", "机制"), ("references/", "正本"),
    ("docs/", "文档"), (".github/", "流水线"), ("RELEASE-NOTES/", "说明"),
)


def _git(*args, cwd=None):
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd or ROOT),
                           capture_output=True, text=True, timeout=60)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:  # noqa: BLE001
        return 1, "", str(e)


def last_release(repo=ROOT):
    """⟹ {"version": "vX.Y.Z", "commit": "<sha>"}；找不到 ⟹ version 空、commit 空。"""
    p = Path(repo) / LEDGER
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        rel = (data.get("releases") or [{}])[-1] or {}
        if rel.get("private_commit"):
            return {"version": str(rel.get("version") or ""),
                    "commit": str(rel["private_commit"])}
    except (OSError, ValueError):
        pass
    rc, tag, _ = _git("describe", "--tags", "--abbrev=0", cwd=repo)
    if rc == 0 and tag:
        rc2, sha, _ = _git("rev-list", "-n1", tag, cwd=repo)
        return {"version": tag, "commit": sha if rc2 == 0 else ""}
    return {"version": "", "commit": ""}


def ahead_of(repo=ROOT, base=""):
    if not base:
        return 0
    rc, out, _ = _git("rev-list", "--count", "%s..HEAD" % base, cwd=repo)
    try:
        return int(out) if rc == 0 else 0
    except ValueError:
        return 0


def _subjects(repo, base):
    rc, out, _ = _git("log", "--format=%s", "%s..HEAD" % base, cwd=repo)
    return [ln for ln in out.splitlines() if ln.strip()] if rc == 0 else []


def _type_of(subject):
    m = re.match(r"^([a-z]+)(?:\([^)]*\))?!?:", subject.strip())
    return m.group(1) if m else "other"


def _areas(repo, base):
    rc, out, _ = _git("diff", "--name-only", "%s..HEAD" % base, cwd=repo)
    counts = {}
    for rel in out.splitlines() if rc == 0 else []:
        for prefix, label in _AREA_CN:
            if rel.startswith(prefix):
                counts[label] = counts.get(label, 0) + 1
                break
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def theme(commits, areas, total=None):
    """⟹ 一句话主题（确定性）：`修复为主（57/103）· 触及 机制/正本/文档`。"""
    total = total if total is not None else len(commits)
    if not total:
        return "无待发提交"
    tcount = {}
    for s in commits:
        t = _type_of(s)
        tcount[t] = tcount.get(t, 0) + 1
    top_t, top_n = sorted(tcount.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    type_cn = _TYPE_CN.get(top_t, "混合")
    area_txt = "/".join(k for k, _ in areas[:3]) or "未识别"
    tail = ""
    if len(tcount) > 1:
        second = sorted(tcount.items(), key=lambda kv: (-kv[1], kv[0]))[1]
        tail = "，其次%s（%d）" % (_TYPE_CN.get(second[0], second[0]), second[1])
    return "%s为主（%d/%d）%s · 触及 %s" % (type_cn, top_n, total, tail, area_txt)


def next_minor(version):
    m = re.match(r"^v(\d+)\.(\d+)\.\d+$", version or "")
    return "v%s.%d.0" % (m.group(1), int(m.group(2)) + 1) if m else ""


def evaluate(repo=ROOT, warn=100, overdue=150):
    repo = Path(repo)
    rel = last_release(repo)
    base = rel["commit"]
    n = ahead_of(repo, base)
    commits = _subjects(repo, base) if base else []
    areas = _areas(repo, base) if base else []
    if not base:
        level = "UNKNOWN"
    elif n >= overdue:
        level = "OVERDUE"
    elif n >= warn:
        level = "DUE"
    else:
        level = "QUIET"
    return {
        "base_version": rel["version"], "base_commit": base,
        "ahead": n, "threshold_warn": warn, "threshold_overdue": overdue,
        "level": level, "theme": theme(commits, areas, n),
        "suggest_next_minor": next_minor(rel["version"]),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="发版节奏判据 + 主题自动生成")
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--warn", type=int, default=100, help="DUE 阈值（默认 100）")
    ap.add_argument("--overdue", type=int, default=150, help="OVERDUE 阈值（默认 150）")
    ap.add_argument("--check", action="store_true", help="按等级返回退出码（1/2）")
    ap.add_argument("--json", action="store_true", help="单行 JSON（缺省带缩进）")
    args = ap.parse_args(argv)
    rep = evaluate(args.repo, args.warn, args.overdue)
    print(json.dumps(rep, ensure_ascii=False, separators=(",", ":")) if args.json
          else json.dumps(rep, ensure_ascii=False, indent=2))
    if args.check:
        return {"DUE": 1, "OVERDUE": 2}.get(rep["level"], 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
