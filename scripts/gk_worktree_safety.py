#!/usr/bin/env python3
"""Worktree 安全网（2026-12-06，slot-4 事故）：已跟踪文件缺失检测 / 恢复 / 快照。

病象：2026-12-04 19:29，slot-4 工作树 `scripts/**`（824）+ `monitor-schemas/**`（31）
被外部 unlink，目录保留、无 reflog / 无 trash 记录 ⟹ 工作树与 HEAD 脱节且无提示。
本工具提供三条命令（stdlib only，只读 git 对象，不删任何文件）：
  · status   —— 扫描工作树，列出 ` D`（已跟踪但工作树缺失）文件；
  · restore  —— 从 HEAD 批量恢复缺失文件（默认 dry-run，`--apply` 才落刀）；
  · snapshot —— `git archive HEAD` 留可恢复制品（建议在任何清理前跑）。

用法：
  python3 scripts/gk_worktree_safety.py status  --repo <worktree> [--repo ...]
  python3 scripts/gk_worktree_safety.py restore --repo <worktree> [--apply]
  python3 scripts/gk_worktree_safety.py snapshot --repo <worktree> --out <file.tar>
"""
import argparse
import json
import os
import subprocess
import sys


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def missing(repo):
    """返回 `{"ok","repo","missing":[...],"count"}`；`git` 失败则 fail-loud。"""
    r = _git(repo, "status", "--porcelain", "-uno")
    if r.returncode != 0:
        return {"ok": False, "repo": repo, "error": (r.stderr or "").strip()[:300]}
    miss = [ln[3:] for ln in r.stdout.splitlines() if ln.startswith(" D ")]
    return {"ok": True, "repo": repo, "missing": miss, "count": len(miss)}


def restore(repo, apply=False, chunk=200):
    """从 HEAD 恢复缺失的已跟踪文件；默认 dry-run（`apply=True` 才写工作树）。"""
    st = missing(repo)
    if not st["ok"]:
        return st
    paths = st["missing"]
    if not apply:
        return {"ok": True, "repo": repo, "would_restore": paths,
                "count": len(paths), "applied": False}
    for i in range(0, len(paths), chunk):
        part = paths[i:i + chunk]
        r = _git(repo, "restore", "--worktree", "--", *part)
        if r.returncode != 0:
            return {"ok": False, "repo": repo, "error": (r.stderr or "").strip()[:400],
                    "restored": paths[:i]}
    return {"ok": True, "repo": repo, "restored": paths,
            "count": len(paths), "applied": True}


def snapshot(repo, out):
    """`git archive HEAD` → tar（恢复制品；不含未提交改动）。"""
    r = _git(repo, "archive", "--format=tar", "-o", out, "HEAD")
    if r.returncode != 0:
        return {"ok": False, "repo": repo, "error": (r.stderr or "").strip()[:400]}
    size = os.path.getsize(out) if os.path.exists(out) else 0
    return {"ok": True, "repo": repo, "out": out, "bytes": size}


def main(argv=None):
    """CLI 入口：status / restore / snapshot；任一 repo 失败 ⟹ exit 1。"""
    ap = argparse.ArgumentParser(description="worktree 缺失文件检测/恢复/快照")
    ap.add_argument("cmd", choices=("status", "restore", "snapshot"))
    ap.add_argument("--repo", required=True, action="append",
                    help="工作树路径（可多次传入）")
    ap.add_argument("--apply", action="store_true", help="restore 真落刀（默认 dry-run）")
    ap.add_argument("--out", default="", help="snapshot 输出 tar 路径")
    a = ap.parse_args(argv)
    results = []
    for repo in a.repo:
        if a.cmd == "status":
            results.append(missing(repo))
        elif a.cmd == "restore":
            results.append(restore(repo, apply=a.apply))
        elif not a.out:
            results.append({"ok": False, "repo": repo, "error": "--out required"})
        else:
            results.append(snapshot(repo, a.out))
    ok = all(x.get("ok") for x in results)
    print(json.dumps({"ok": ok, "results": results}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
