#!/usr/bin/env python3
"""gk_branch_guard.py — 分支删除判定的**单源适配器**（2026-12-23，对账 ECC-85CB0095D25E）。

背景：删除判定曾散在三处 —— gatekeeper `apply-worktree --reclaim`、git-workflow
`branch cleanup`、`branch-delete-safety-check.sh`，且后两者分别写死 `main`（本仓主干是
master ⟹ 已合并判定恒失败）。本模块**不新增第二实现**：保护名单 / 补丁等价 / 检出判定
全部复用 `gk_worktree_reclaim` 的既有函数，只补「默认主干探测」与跨技能稳定 JSON
（`gk-branch-guard/1`）。

判据（fail-closed）：
  · protected   精确名 `master/main/trunk/develop` + 前缀 `gk-pool/`
  · merged      `merge-base --is-ancestor <b> <base>`
  · patch_equiv `git cherry <base> <b>` 全 `-`（或空）
  · checked_out 被任一 worktree 检出（含主树）
  · safe        not protected and not checked_out and (merged or patch_equiv)

CLI：
  gk_branch_guard.py check --repo R --branch B
  gk_branch_guard.py list  --repo R [--safe-only]
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_worktree_reclaim as _wr  # noqa: E402 — 单源：复用既有判据

SCHEMA = "gk-branch-guard/1"
DEFAULT_BASES = ("main", "master", "trunk")


def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", str(repo)] + list(args),
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return r.returncode, (r.stdout or "").strip()


def default_base(repo):
    """默认主干：main → master → trunk → 当前 HEAD（存在性探测，禁写死）。"""
    for name in DEFAULT_BASES:
        rc, _ = _git(repo, "show-ref", "--verify", "--quiet", "refs/heads/" + name)
        if rc == 0:
            return name
    rc, out = _git(repo, "symbolic-ref", "--short", "-q", "HEAD")
    return out if rc == 0 and out else "HEAD"


def protected(branch):
    """该分支是否受保护（判据单源 = gk_worktree_pool.is_protected_branch）。"""
    return bool(_wr.is_protected_branch(branch))


def assess(repo, branch, base=""):
    """单支判定 → {schema, branch, base, protected, merged, patch_equiv, checked_out,
    safe, reason}。`checked_out` 含主树与所有 linked worktree（git 语义）。"""
    base = base or default_base(repo)
    rc, exists = _git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch)
    rec = {"schema": SCHEMA, "branch": branch, "base": base,
           "exists": rc == 0 and bool(exists),
           "protected": protected(branch), "merged": False, "patch_equiv": False,
           "checked_out": branch in _wr._checked_out_branches(repo),
           "safe": False, "reason": ""}
    if not rec["exists"]:
        rec["reason"] = "BRANCH_NOT_FOUND"
        return rec
    if rec["protected"]:
        rec["reason"] = "PROTECTED"
        return rec
    if rec["checked_out"]:
        rec["reason"] = "CHECKED_OUT"
        return rec
    rc, _ = _git(repo, "merge-base", "--is-ancestor", branch, base)
    rec["merged"] = rc == 0
    if not rec["merged"]:
        # 单源复用：`_patch_equivalent(repo, branch)`（内部 `git cherry <repo HEAD> <branch>`）
        rec["patch_equiv"] = bool(_wr._patch_equivalent(repo, branch))
    rec["safe"] = rec["merged"] or rec["patch_equiv"]
    if not rec["safe"]:
        rec["reason"] = "NOT_MERGED"
    return rec


def list_branches(repo, safe_only=False):
    """列出全部本地分支的判定记录（safe_only ⟹ 只保留可安全删除的）。"""
    rc, out = _git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    if rc != 0:
        return {"schema": SCHEMA, "base": default_base(repo), "branches": [],
                "error": "GIT_FAILED"}
    recs = [assess(repo, b) for b in out.splitlines() if b.strip()]
    if safe_only:
        recs = [r for r in recs if r["safe"]]
    return {"schema": SCHEMA, "base": default_base(repo), "branches": recs}


def main(argv=None):
    """分支守卫 CLI 入口：check（单支判定）/ list（全量判定）。"""
    p = argparse.ArgumentParser(description="分支删除判定单源（gk-branch-guard/1）")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--repo", required=True)
    c.add_argument("--branch", required=True)
    c.add_argument("--base", default="")
    li = sub.add_parser("list")
    li.add_argument("--repo", required=True)
    li.add_argument("--safe-only", action="store_true")
    li.add_argument("--base", default="")
    ns = p.parse_args(argv)
    if ns.cmd == "check":
        out = assess(ns.repo, ns.branch, base=ns.base)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out["exists"] else 1
    out = list_branches(ns.repo, safe_only=ns.safe_only)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
