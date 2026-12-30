#!/usr/bin/env python3
"""gk_merge_cli.py — 本仓**唯一**的合并入口（R0.24，2026-11-13）。

契约:
  - 输入: `--source <branch>`（必填）；`--target`（缺省 master/main）；`--repo`（缺省 = 主仓）
  - 可选: `--cleanup-source-remote`（合并成功后归档 tip + 删远端源分支 + `ls-remote` 校验；
    **预检失败连合并都不做**；保护分支 / `gk-pool/` / 与目标同名一律拒）
  - 输出: stdout JSON `{ok, decision, repo, source, target, gate, commit, source_cleanup, ...}`；
    rc 0=已合并 3=拒绝
  - 失败: 闸①/闸②/冲突/提交任一失败 ⟹ `git merge --abort` 回滚 + 删除票据 + rc 3（fail-closed）

单一事实源: 判据在 `gk_merge_guard.py`（禁第二实现）；票据在 `gk_merge_hook.py`（禁第二实现）。
本模块只做**编排**：单队列锁 → 脏 index 检查 → 闸① → `git merge --no-ff --no-commit`
→ 闸② → 机制正本重算 → 事实块重算 → 签票 → 提交（提交时由 reference-transaction 钩子验票）。

Usage:
  bash gatekeeper-cli.sh merge --source agent/session/<sid> [--target master]
  python3 scripts/gk_merge_cli.py --source <branch> --dry-run
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:                                  # Windows 原生解释器无 fcntl ⟹ 降级为无锁（单机串行仍靠人工）
    import fcntl
except ImportError:                   # pragma: no cover — 平台差异，不是逻辑分支
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gk_merge_guard as G  # noqa: E402
import gk_merge_hook as H   # noqa: E402

_FACTS = Path(__file__).resolve().parent / "gk_docgen_facts.py"   # 测试缝（真实生成器）
_MECH = Path(__file__).resolve().parent / "gk_mechanism_docs.py"  # 测试缝（机制正本生成器）
_AUTOGEN = Path(__file__).resolve().parent / "gk_mechanism_autogen.py"  # 机制自动吸收/扩展
_MECH_REGISTRY = "references/mechanism-registry.json"

_BLOCK_HINTS = {
    "MERGE_BUSY": "已有合并在进行（单队列）⟹ 等它结束；确认无残留可删 .git/gatekeeper-merge.lock",
    "MERGE_IN_PROGRESS": "工作区已在 merge 态（多半是上次被 SIGKILL 打断）⟹ 先 "
                         "`bash gatekeeper-cli.sh merge --abort` 清残留，再重跑合并",
    "ABORT_FAILED": "`git merge --abort` 失败（本地改动/未跟踪文件冲突）⟹ 按 git 提示处理后重试",
    "DIRTY_INDEX": "暂存面非空（可能是产物清理）⟹ 先单独提交或 `git restore --staged -- <paths>`",
    "MERGE_FAILED": "git 拒绝合并（冲突/未跟踪文件会被覆盖）⟹ 先解决上述文件再重试",
    "COMMIT_FAILED": "合并提交失败 ⟹ 检查 hook 输出；票据已删除，可重跑本命令",
    "MECH_DOCS_SYNC_FAILED": ("机制正本（GK-MECH 块）自动重算后复检仍 FAIL ⟹ 修登记表/正本标记或缺失脚本后重试"
                              "（`python3 scripts/gk_mechanism_docs.py --check --json` 看明细）"),
    "TARGET_NOT_FOUND": "目标分支不存在（--target master|main）",
    "SOURCE_NOT_FOUND": "源分支不存在（拼写 / 先 fetch）",
    "SOURCE_CLEANUP_PROTECTED": "保护分支 / gk-pool 前缀 / 与目标同名 ⟹ 禁止清理远端",
    "SOURCE_CLEANUP_NO_REMOTE": "远端不存在（--remote 拼写 / 未配置 origin）",
    "SOURCE_CLEANUP_CHECKED_OUT": "源分支正被检出 ⟹ 先切走再清理",
    "SOURCE_CLEANUP_NOT_MERGED": "合并后校验失败（源不在 HEAD 祖先链）⟹ 不删远端",
    "SOURCE_CLEANUP_ARCHIVE_FAILED": "归档 ref 写入失败 ⟹ 不删远端（先保证可恢复）",
    "SOURCE_CLEANUP_DELETE_FAILED": "远端删除失败（权限 / 网络 / 保护规则）",
    "SOURCE_CLEANUP_VERIFY_FAILED": "删除后远端仍存在该分支 ⟹ 校验失败",
}


def _git(repo: str, *args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def _block(code: str, **kw) -> dict:
    kw.update({"ok": False, "decision": "BLOCK", "code": code,
               "next": _BLOCK_HINTS.get(code, "")})
    return kw


def _staged_paths(repo: str) -> list:
    r = _git(repo, "diff", "--cached", "--name-only")
    return [x for x in (r.stdout or "").splitlines() if x.strip()]


def _facts_docs(repo: str) -> list:
    """事实块生成器的输出清单（**单源** = `gk_docgen_facts.DOCS`），只保留仓库内存在的。"""
    try:
        import gk_docgen_facts as F
        docs = list(getattr(F, "DOCS", ())) + [getattr(F, "_README", "")]
    except Exception:  # noqa: BLE001 — 生成器不可导入 ⟹ 用同源默认（与 DOCS 同值）
        docs = ["SKILL.md", "references/architecture-overview.md", "references/README.md"]
    return [d for d in dict.fromkeys(docs) if d and (Path(repo) / d).exists()]


def _mech_docs(repo: str) -> list:
    """机制登记表里的正本文档路径（失败恢复面用；登记表读不到 / 坏掉 ⟹ []）。"""
    try:
        reg = json.loads((Path(repo) / _MECH_REGISTRY).read_text(encoding="utf-8"))
        docs = [str(m.get("doc") or "") for m in (reg.get("mechanisms") or [])
                if isinstance(m, dict)]
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    return [d for d in dict.fromkeys(docs) if d and (Path(repo) / d).is_file()]


def _run_mech(repo: str, *args):
    """跑机制正本生成器（subprocess，测试缝在 `_MECH`）；不可执行 ⟹ None。"""
    try:
        return subprocess.run([sys.executable, str(_MECH), *args, "--json",
                               "--skill-dir", repo], capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError):
        return None


def _run_repo_script(repo: str, rel: str, *args):
    """跑仓库内脚本（缺文件 ⟹ None；调用方按跳过处理）。"""
    p = Path(repo) / rel
    if not p.is_file():
        return None
    try:
        return subprocess.run([sys.executable, str(p), *args], cwd=repo,
                              capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError):
        return None


def _dirty_paths(repo: str) -> tuple:
    """当前合并工作区的可恢复路径：返回 (tracked_dirty, untracked)。"""
    st = _git(repo, "status", "--porcelain")
    dirty, untracked = [], []
    for line in (st.stdout or "").splitlines():
        if len(line) < 4:
            continue
        code, path = line[:2], line[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if code == "??":
            untracked.append(path)
        elif code[1] != " ":
            dirty.append(path)
    return sorted(dict.fromkeys(dirty)), sorted(dict.fromkeys(untracked))


# 文档派生面（生成物）清单：脚本相对路径 · 写参 · 查参。
_DERIVED = (("scripts/gk_docgen_facts.py", ("--write",), ("check",)),
            ("scripts/gk_repo_index.py", ("--write",), ("--check",)),
            ("scripts/gk_list_registry.py", ("--write",), ("--check",)))


def _derived_maybe_stale(repo: str) -> bool:
    """派生面是否**可能**漂移：暂存面触及 `scripts/` 或有新增/删除/改名文件。

    纯文档内容改动不改 FILES.md（只列文件名）与 list-registry（只从脚本派生）⟹ 可跳过整段
    派生面重算（省去每次合并约 26s 的子进程）。`git diff` 失败/异常 ⟹ **保守判 True**。
    """
    r = _git(repo, "diff", "--cached", "--name-status")
    if r.returncode != 0:
        return True
    for line in (r.stdout or "").splitlines():
        parts = [x for x in line.split("\t") if x]
        if len(parts) < 2:
            continue
        st = parts[0]
        path = parts[-1]
        if st[:1] in ("A", "D", "R") or path.startswith("scripts/"):
            return True
    return False


def _sync_derived(repo: str) -> dict:
    """文档派生面一致性收口（GK-FACTS / repo-index / list-registry）—— **无条件**跑。

    2026-12-24（实测两次合并后 master `list_registry --check` DRIFT）：原实现把派生面重算
    只放在 `_sync_mech_docs` 的**漂移分支**，而早退分支（mech 未漂移）直接 return ⟹ 只改
    常量/函数名而未触发机制漂移的合并，派生面生成物滞后（`gk_paper_spec.KNOWN_CHECKERS`
    与 `gk_merge_cli._PROTECTED_*` 均如此漏出，靠人工 `--write` + 二次合并才补回）。
    语义：逐项 `--check`（**并行**子进程：实测串行 ≈ 38s → 并行 ≈ 最慢项 26s），**非零才**
    `--write` 并复检（未漂移不重写 = 幂等）；改动的文件显式 `git add`；脚本不存在（导出树/
    测试假仓）⟹ 跳过该项；本批未触 `scripts/` 且无增删文件 ⟹ 直接跳过（见 `_derived_maybe_stale`）。
    返回 `{"ok", "issues", "changed"}`；`issues` 非空 ⟹ `ok=False`（调用方 fail-closed）。
    """
    if not _derived_maybe_stale(repo):
        return {"ok": True, "issues": [], "changed": []}
    before, _ = _dirty_paths(repo)
    issues = []
    need_write = [(rel, wargs, cargs) for rel, wargs, cargs in _DERIVED
                  if (Path(repo) / rel).is_file()]
    if any(Path(repo).joinpath(rel).is_file() for rel, _, _ in need_write):
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(_run_repo_script, repo, rel, *cargs): (rel, wargs, cargs)
                    for rel, wargs, cargs in need_write}
            stale = []
            for fu in concurrent.futures.as_completed(futs):
                r = fu.result()
                if r is not None and r.returncode != 0:
                    stale.append(futs[fu])
        for rel, wargs, cargs in stale:
            w = _run_repo_script(repo, rel, *wargs)
            r2 = _run_repo_script(repo, rel, *cargs)
            if w is None or r2 is None or r2.returncode != 0:
                _tail = ((r2.stdout or r2.stderr) if r2 is not None else "脚本不可执行")
                issues.append("%s 重写后复检仍失败：%s" % (rel, (_tail or "")[:200]))
    after, _ = _dirty_paths(repo)
    changed = sorted(set(after) - set(before))
    if changed:
        _git(repo, "add", "--", *changed)
    return {"ok": not issues, "issues": issues, "changed": changed}


def _sync_mech_docs(repo: str) -> dict:
    """合并后同步机制正本与文档派生面（2026-12-22；2026-12-23 加 autogen 全自动）。

    1. `--check --staged` 先行（未漂移/无未登记新脚本 ⟹ 不写，幂等）；
    2. 失败时跑 `gk_mechanism_autogen.py`：自动吸收（既有机制家族）或自动扩展
       （类正本追加机制节 / 无类匹配新建类正本），owner 无需手工改 registry/正本；
    3. `gk_mechanism_docs --write` 填 GK-MECH 块；随后统一重算事实块 / 文件索引 / 列表登记，
       消除“新增脚本/新类正本后 FILES/README 漏刷新”；
    4. 所有复检（mech/docgen_facts/repo_index/list_registry）通过后才 `git add` 入库；
       任一失败 ⟹ 清理未跟踪产物 + 返回 `ok=False`（调用方 restore + abort + BLOCK）。
    """
    if not (Path(repo) / _MECH_REGISTRY).is_file():
        return {"ok": True, "skipped": True, "drift": False, "changed": [],
                "detail": "无机制登记表 ⟹ 跳过"}
    chk = _run_mech(repo, "--check", "--staged")
    if chk is None:
        return {"ok": False, "drift": False, "changed": [], "detail": "机制正本脚本不可执行"}
    if chk.returncode == 0:
        # 2026-12-24（owner 裁定）：正本**散文**漂移只出非阻断提示（`warnings`），
        #   随 heartbeat 打出；不进 `ok` ⟹ 不阻断合并。
        try:
            co = json.loads(chk.stdout or "{}")
        except (ValueError, TypeError):
            co = {}
        warns = [str(x) for x in (co.get("warnings") or [])]
        # 2026-12-24（早退回补）：派生面重算**不依赖** mech 是否漂移 —— 只改常量/函数名时
        #   mech 闸通过但 `list_registry` 等生成物已滞后，故这里也无条件收口派生面。
        dv = _sync_derived(repo)
        if not dv["ok"]:
            return {"ok": False, "drift": True, "changed": dv["changed"], "warnings": warns,
                    "detail": ("派生面重算失败：" + "；".join(dv["issues"]))[:500]}
        if dv["changed"]:
            return {"ok": True, "drift": True, "changed": dv["changed"], "warnings": warns,
                    "detail": "正本未漂移；派生面已重算并入暂存 %d 份：%s" % (
                        len(dv["changed"]), "、".join(dv["changed"])[:200])}
        return {"ok": True, "drift": False, "changed": [], "warnings": warns,
                "detail": ("未漂移" if not warns else
                           "未漂移；正本待补 %d 条：%s" % (len(warns), warns[0][:200]))}

    auto = {"absorbed": 0, "expanded": 0, "created_docs": []}
    repo_ag = Path(repo) / "scripts" / "gk_mechanism_autogen.py"
    ag_script = repo_ag if repo_ag.is_file() else _AUTOGEN
    if ag_script.is_file():
        try:
            ag = subprocess.run([sys.executable, str(ag_script), "--repo", repo, "--json"],
                                capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError):
            ag = None
        if ag is not None:
            try:
                ao = json.loads(ag.stdout or "{}")
            except (ValueError, TypeError):
                ao = {}
            if ag.returncode != 0 or not ao.get("ok"):
                for d in ao.get("created_docs") or []:
                    try:
                        os.unlink(Path(repo) / str(d))
                    except OSError:
                        pass
                return {"ok": False, "drift": False,
                        "changed": [str(x) for x in (ao.get("changed") or [])],
                        "detail": ("机制正本自动吸收/扩展失败：" +
                                   ("；".join(ao.get("issues") or []) or
                                    (ag.stderr or ag.stdout or "")[:400]))[:500]}
            auto = {"absorbed": len(ao.get("absorbed") or []),
                    "expanded": len(ao.get("expanded") or []),
                    "created_docs": [str(x) for x in (ao.get("created_docs") or [])]}

    wr = _run_mech(repo, "--write")
    if wr is None or wr.returncode != 0:
        return {"ok": False, "drift": True, "changed": auto.get("created_docs") or [],
                "detail": ("机制正本 --write 失败：" +
                           ((wr.stderr or wr.stdout) if wr else "脚本不可执行"))[:500]}
    try:
        mech_changed = [str(x) for x in (json.loads(wr.stdout or "{}").get("changed") or [])]
    except (ValueError, TypeError, AttributeError):
        mech_changed = []

    # 统一收口派生面（check 先行，非零才 write；脚本不存在＝非技能仓/测试假仓 ⟹ 跳过）
    dv = _sync_derived(repo)
    dirty, untracked = _dirty_paths(repo)
    all_changed = sorted(dict.fromkeys(mech_changed + dirty + dv["changed"]))
    stage_list = sorted(dict.fromkeys(all_changed + untracked))

    def _fail(detail: str) -> dict:
        for u in untracked:
            try:
                os.unlink(Path(repo) / u)
            except OSError:
                pass
        return {"ok": False, "drift": True, "changed": all_changed, "detail": detail[:500]}

    chk2 = _run_mech(repo, "--check", "--staged")
    if chk2 is None or chk2.returncode != 0:
        return _fail("写入后复检仍 FAIL：" +
                     ((chk2.stderr or chk2.stdout) if chk2 else "脚本不可执行"))
    if not dv["ok"]:
        return _fail("派生面重算失败：" + "；".join(dv["issues"]))
    if stage_list:
        _git(repo, "add", "--", *stage_list)
    detail = "已重算并入库 %d 份（自动吸收 %d / 自动扩展 %d）" % (
        len(stage_list), auto.get("absorbed") or 0, auto.get("expanded") or 0)
    return {"ok": True, "drift": True, "changed": stage_list, "detail": detail}


def _sync_anchors(repo: str) -> dict:
    """合并后自动重钉锚漂移**安全档**（2026-12-24，用户裁定 A+B 的 A 面）。

    只动「无歧义」条目：① 声明符号在目标文件唯一命中（`hits_total==1`）；② 合并前
    blob（`--base-rev HEAD`）该锚所在行的原文在当前文件唯一命中（且旧行仍含锚的 probe
    word，防把旧漂移误钉到随机行）。改动的 `docs/plans/*.md` 显式入暂存、随本次合并
    提交；失败/无改动均**不阻断**合并（锚是文档卫生面，非门禁面）。
    仓库无该脚本（导出树 / 测试假仓）⟹ skipped。
    """
    script = Path(repo) / "scripts" / "gk_anchor_rebase.py"
    if not script.is_file():
        return {"ok": True, "skipped": True, "edits": 0, "changed": [],
                "detail": "无锚重钉脚本 ⟹ 跳过"}
    try:
        r = subprocess.run([sys.executable, str(script), repo, "--auto", "--apply",
                            "--base-rev", "HEAD", "--json"],
                           cwd=repo, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "skipped": False, "edits": 0, "changed": [],
                "detail": "%s: %s" % (type(e).__name__, e)}
    try:
        out = json.loads(r.stdout or "{}")
    except (ValueError, TypeError):
        out = {}
    applied = [x for x in (out.get("results") or []) if x.get("status") == "applied"]
    changed = sorted({str(x.get("doc")) for x in applied if x.get("doc")})
    if changed:
        _git(repo, "add", "--", *[str(Path("docs/plans") / d) for d in changed])
    detail = ("自动重钉 %d 条（%d 份文档）" % (len(applied), len(changed))
              if applied else ("未发现可自动判定的锚" if out.get("ok", r.returncode == 0)
                               else "自动重钉失败（不阻断）：%s" % (r.stdout or r.stderr or "")[:200]))
    return {"ok": bool(out.get("ok", r.returncode == 0)), "skipped": False,
            "edits": len(applied), "changed": changed, "detail": detail}


def _postmerge_check(repo: str) -> dict:
    """合并后一键验收（canonical checks 一条命令，2026-12-24 P2）。

    在合并提交落盘**之后**跑：不阻断（提交已在），只把结果回显进 JSON / heartbeat 供人复核；
    仓库无 `scripts/gk_postmerge_check.py`（导出树 / 测试假仓）⟹ skipped。
    2026-12-25：传 `--fast` 快档 —— 跳过最慢的 `doc_align`（实测 26-56s，合并闸只留四项快检
    并行 ≈ 最慢项 repo_index 10s；完整五项的 doc_align 由人工/发版预检另行覆盖）。
    """
    script = Path(repo) / "scripts" / "gk_postmerge_check.py"
    if not script.is_file():
        return {"ok": True, "skipped": True, "detail": "无合并后验收脚本 ⟹ 跳过"}
    try:
        r = subprocess.run([sys.executable, str(script), repo, "--fast", "--json"],
                           cwd=repo, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "skipped": False,
                "detail": "%s: %s" % (type(e).__name__, e)}
    try:
        d = json.loads(r.stdout or "{}")
    except (ValueError, TypeError):
        d = {}
    if not isinstance(d, dict) or not d:
        return {"ok": False, "skipped": False,
                "detail": "合并后验收输出不可解析：%s" % (r.stdout or r.stderr or "")[:200]}
    return {"ok": bool(d.get("ok")), "skipped": False,
            "passed": d.get("passed") or [], "failed": d.get("failed") or [],
            "detail": d.get("detail") or ""}


# ── 源远端分支清理（2026-11-14，方案 A）──────────────────────────────────
# 病象：合并侧有 R0.24 闸①/闸② + 票据（写 master 的唯一入口），但「删源远端分支」此前是裸
# `git push --delete` ⟹ 治理不对称。本闸 = 合并前置闸的**对偶**：归档 → 判据 → 删除 → 校验，
# 且全部在**同一把单队列锁**内完成（合并成功后立刻收口；预检失败则连合并都不做）。
# 保护名单与 `git-workflow` 的硬编码一致；`gk-pool/` 前缀与 `gk_worktree_reclaim` 的硬保护一致。
_PROTECTED_BRANCHES = frozenset({"main", "master", "develop", "release", "production"})
_PROTECTED_PREFIXES = ("gk-pool/",)


def _cleanup_precheck(repo: str, source: str, target: str, remote: str) -> tuple:
    """合并前预检（fail-fast）：返回 `(plan, block_code)`。

    `remote_exists=False` 属**幂等**：远端已无该分支 ⟹ 跳过删除，但仍归档 + 校验。
    """
    s = str(source or "").strip()
    if not s:
        return None, "SOURCE_NOT_FOUND"
    if s in _PROTECTED_BRANCHES or s.startswith(_PROTECTED_PREFIXES) or s == target:
        return None, "SOURCE_CLEANUP_PROTECTED"
    if _git(repo, "rev-parse", "--verify", "-q", "refs/heads/" + s).returncode != 0:
        return None, "SOURCE_NOT_FOUND"
    if _git(repo, "remote", "get-url", remote).returncode != 0:
        return None, "SOURCE_CLEANUP_NO_REMOTE"
    cur = (_git(repo, "symbolic-ref", "--short", "-q", "HEAD").stdout or "").strip()
    if cur == s:
        return None, "SOURCE_CLEANUP_CHECKED_OUT"
    ls = _git(repo, "ls-remote", "--heads", remote, "refs/heads/" + s)
    return {"remote": remote, "branch": s,
            "remote_exists": bool((ls.stdout or "").strip())}, ""


def _cleanup_after_merge(repo: str, plan: dict, src_sha: str) -> dict:
    """合并成功后收口：归档 tip → 删远端分支 → `ls-remote` 校验（任一步失败即停）。"""
    res = {"ok": True, "remote": plan.get("remote", ""), "branch": plan.get("branch", ""),
           "archived_ref": "", "deleted": False, "verified": False}
    if not src_sha:
        return dict(res, ok=False, code="SOURCE_CLEANUP_NOT_MERGED", detail="源 sha 不可解析")
    if _git(repo, "merge-base", "--is-ancestor", src_sha, "HEAD").returncode != 0:
        return dict(res, ok=False, code="SOURCE_CLEANUP_NOT_MERGED")
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    ref = "refs/gk-archive/merged/%s/%s" % (plan["branch"], ts)
    ar = _git(repo, "update-ref", ref, src_sha)
    if ar.returncode != 0:
        return dict(res, ok=False, code="SOURCE_CLEANUP_ARCHIVE_FAILED",
                    detail=(ar.stderr or "").strip()[:500])
    res["archived_ref"] = ref
    if plan.get("remote_exists"):
        d = _git(repo, "push", plan["remote"], "--delete", plan["branch"])
        if d.returncode != 0:
            return dict(res, ok=False, code="SOURCE_CLEANUP_DELETE_FAILED",
                        detail=(d.stderr or d.stdout or "").strip()[:800])
        res["deleted"] = True
    ls = _git(repo, "ls-remote", "--heads", plan["remote"], "refs/heads/" + plan["branch"])
    if (ls.stdout or "").strip():
        return dict(res, ok=False, code="SOURCE_CLEANUP_VERIFY_FAILED")
    res["verified"] = True
    return res


def abort(repo: str = "", progress=None) -> tuple:
    """自愈：清理「被 SIGKILL 打断」的合并残留（P1，ECC-6DE099B5F384，2026-12-25）。

    修的是**中断后的可恢复性**，不是「防止被杀」：执行面会在任意时刻 SIGKILL（实测
    `闸② SAFE` 后 8–10s 命中，也出现过长任务在 ~70 分钟被回收），所以 `--abort` 必须
    幂等，并且只在**没有活着的合并进程**时动手 —— 否则会删掉别人正在用的票据。
    存活判据 = 同一把 `.git/gatekeeper-merge.lock` 的 flock（拿不到 ⟹ MERGE_BUSY）。

    动作（按序）：merge 态 ⟹ `git merge --abort`；残留一次性票据 ⟹ 删除。
    锁文件本身不删：flock 已随进程释放，文件残留只是噪声（下次合并会复用）。
    """
    repo = G.norm_repo(repo or G._default_repo())
    out = {"ok": False, "decision": "ABORT", "repo": repo, "actions": []}
    cd = H.common_dir(repo)
    if not cd:
        return 3, dict(out, **_block("TARGET_NOT_FOUND", detail="git common dir 不可解析"))
    lock_path = os.path.join(cd, "gatekeeper-merge.lock")
    lock_f = open(lock_path, "a+")
    try:
        if fcntl is not None:
            fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_f.close()
        return 3, dict(out, **_block("MERGE_BUSY"))
    try:
        in_merge = _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode == 0
        if in_merge:
            r = _git(repo, "merge", "--abort")
            if r.returncode != 0:
                return 3, dict(out, **_block("ABORT_FAILED",
                                             detail=(r.stderr or r.stdout or "").strip()[:1200]))
            out["actions"].append("git merge --abort")
        tp = H.ticket_path(cd)
        if os.path.exists(tp):
            try:
                os.unlink(tp)
                out["actions"].append("删除未消费票据")
            except OSError as e:
                return 3, dict(out, **_block("ABORT_FAILED", detail="删票据失败：%s" % e))
        if not out["actions"]:
            out.update({"ok": True, "decision": "NOTHING_TO_ABORT",
                        "detail": "不在 merge 态、无残留票据 ⟹ 无需 abort"})
            return 0, out
        out.update({"ok": True, "decision": "ABORTED"})
        return 0, out
    finally:
        lock_f.close()


def run(source: str, target: str = "", repo: str = "", dry_run: bool = False,
        allow_index_deletions: bool = False, message: str = "",
        allow_source_deletions: bool = False, progress=None,
        cleanup_source_remote: bool = False, remote: str = "origin") -> tuple:
    """执行一次受闸合并；返回 `(rc, payload)`。

    `progress(msg)`：**心跳**（走 stderr，不污染 stdout 的 JSON）。调用方空闲超时看的是
    「有没有输出」，不是「跑了多久」⟹ 每步一行比调大超时更可靠（2026-11-13）。
    """
    t0 = time.time()

    def hb(msg: str) -> None:
        if progress:
            progress("[merge] %6.1fs %s" % (time.time() - t0, msg))

    repo = G.norm_repo(repo or G._default_repo())
    tgt = G._target(repo, target)
    out = {"ok": False, "decision": "BLOCK", "repo": repo, "source": source, "target": tgt}
    hb("start source=%s target=%s repo=%s" % (source, tgt, repo))
    if not tgt:
        return 3, dict(out, **_block("TARGET_NOT_FOUND"))
    cd = H.common_dir(repo)
    if not cd:
        return 3, dict(out, **_block("TARGET_NOT_FOUND", detail="git common dir 不可解析"))
    lock_path = os.path.join(cd, "gatekeeper-merge.lock")
    lock_f = open(lock_path, "w")
    try:
        if fcntl is not None:
            fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_f.close()
        return 3, dict(out, **_block("MERGE_BUSY"))
    hb("单队列锁 ok")
    try:
        if _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode == 0:
            return 3, dict(out, **_block("MERGE_IN_PROGRESS"))
        staged = _staged_paths(repo)
        if staged:
            return 3, dict(out, **_block("DIRTY_INDEX", files=staged[:20], count=len(staged)))
        hb("暂存面干净")
        cleanup_plan = None
        if cleanup_source_remote:
            cleanup_plan, why = _cleanup_precheck(repo, source, tgt, remote)
            if why:
                return 3, dict(out, **_block(why))
            out["source_cleanup"] = dict(cleanup_plan, planned=True)
            hb("源远端分支清理预检 ok（%s）"
               % ("远端存在" if cleanup_plan["remote_exists"] else "远端已无"))
        pre = G.check(repo, source, tgt, allow_source_deletions=allow_source_deletions)
        out["gate"] = pre
        hb("闸① %s" % (pre.get("decision") or "BLOCK"))
        if not pre.get("ok"):
            return 3, dict(out, decision=pre.get("decision") or "BLOCK",
                           reasons=pre.get("reasons"))
        if dry_run:
            out.update({"ok": True, "decision": "DRY_RUN"})
            return 0, out
        mg = _git(repo, "merge", "--no-ff", "--no-commit", source)
        if mg.returncode != 0:
            _git(repo, "merge", "--abort")
            return 3, dict(out, **_block("MERGE_FAILED",
                                         detail=(mg.stderr or mg.stdout or "").strip()[:1500]))
        hb("git merge ok（未提交）")
        st = G.check_staged_merge(repo, "HEAD",
                                  allow_index_deletions=allow_index_deletions)
        out["staged_gate"] = st
        hb("闸② %s" % (st.get("decision") or "BLOCK"))
        if not st.get("ok"):
            _git(repo, "merge", "--abort")
            return 3, dict(out, decision=st.get("decision") or "BLOCK",
                           reasons=st.get("reasons"))
        # 2026-12-22（机制正本自动刷新）：GK-MECH 块此前只有人工 `--write` / 发版预检 `--check`，
        #   ⟹ 机制一改就静默滞后。与 GK-FACTS 同款：先 check，漂移才 write，复检通过后 changed
        #   文档显式入暂存进同一合并提交；复检仍失败 ⟹ 恢复工作区 + abort + BLOCK（fail-closed）。
        # 2026-12-24（ECC-02950E71A537，顺序修正）：机制正本**必须先于** GK-FACTS 重算 ——
        #   它会新增 `references/*.md`（如 measure.md），而事实块的「references 公开 md」与
        #   README 索引都按该集合计数 ⟹ 原顺序（facts 先、mech 后）会把旧文件集的事实块
        #   提交进 master，合并后 `docgen --check` 立刻 FAIL（实测 ba1756a1，需补 0bd8af96）。
        ms = _sync_mech_docs(repo)
        out["mech_docs"] = ms
        hb("机制正本：%s" % (ms.get("detail") or ""))
        if not ms.get("ok"):
            _restore = ms.get("changed") or _mech_docs(repo)
            if _restore:
                _git(repo, "checkout", "--", *_restore)
            _git(repo, "merge", "--abort")
            return 3, dict(out, **_block("MECH_DOCS_SYNC_FAILED",
                                         detail=ms.get("detail") or ""))
        # 2026-12-24（锚自动刷新，A+B 的 A 面）：合并位移后自动重钉「无歧义」锚（符号唯一
        #   命中 / 合并前 blob 行原文在当前文件唯一命中）；改动随本次合并提交入暂存。
        #   失败/无改动均不阻断合并（锚属文档卫生面，非门禁面）。
        asr = _sync_anchors(repo)
        out["anchor_sync"] = asr
        hb("锚自动重钉：%s" % (asr.get("detail") or "无改动"))
        if any(r.get("code") == "FACTS_REBUILD_REQUIRED" for r in pre.get("reasons") or []):
            hb("合并触达事实源 ⟹ 重算 GK-FACTS")
            # 先 `check`：未漂移就不重写（写侧会 import 子代理 SDK，冷缓存在 9p 上可拖到分钟级 ⟹
            # 2026-11-17 实测三次合并均卡死在此步）。真的漂移才 `--write`。
            chk = subprocess.run([sys.executable, str(_FACTS), "check"],
                                 capture_output=True, text=True)
            if chk.returncode != 0:
                subprocess.run([sys.executable, str(_FACTS),
                                "--write", "--skill-dir", repo], capture_output=True, text=True)
            else:
                hb("事实块未漂移 ⟹ 跳过重写")
            # 生成物必须**显式入暂存**：`git commit` 只提交 index，未 add 的重算结果会残留在
            # 工作区 ⟹ 事实块与代码不同步（2026-11-13 实测：合并后 `git status` 恒脏、
            # 下一次合并被 "local changes would be overwritten" 挡死）。清单单源 = 生成器 DOCS。
            _docs = _facts_docs(repo)
            if _docs:
                _git(repo, "add", "--", *_docs)
                hb("事实块入暂存 %d 份" % len(_docs))
        old = (_git(repo, "rev-parse", tgt).stdout or "").strip()
        src_sha = (_git(repo, "rev-parse", source).stdout or "").strip()
        hb("签票 + 提交合并")
        H.write_ticket(cd, "refs/heads/" + tgt, old, src_sha)
        msg = message or ("merge: %s → %s（合并前置闸 R0.24）" % (source, tgt))
        cm = _git(repo, "commit", "-m", msg)
        if cm.returncode != 0:
            try:
                os.unlink(H.ticket_path(cd))
            except OSError:
                pass
            return 3, dict(out, **_block("COMMIT_FAILED",
                                         detail=(cm.stderr or cm.stdout or "").strip()[:1500]))
        try:                              # 钩子已消费；未装钩子时这里兜底清票（防陈旧票重放）
            os.unlink(H.ticket_path(cd))
        except OSError:
            pass
        if cleanup_plan is not None:
            sc = _cleanup_after_merge(repo, cleanup_plan, src_sha)
            out["source_cleanup"] = sc
            hb("源远端分支清理：%s" % ("ok" if sc.get("ok") else sc.get("code")))
        # 2026-12-24（P2 一键收束）：合并提交后跑一次 canonical checks（不阻断 —— 提交已落，
        #   失败只标红供人复核/补提交）。
        pm = _postmerge_check(repo)
        out["postmerge"] = pm
        hb("合并后验收：%s" % (pm.get("detail") or ""))
        out.update({"ok": True, "decision": "MERGED",
                    "commit": (_git(repo, "rev-parse", "HEAD").stdout or "").strip(),
                    "ahead": pre.get("ahead"), "behind": pre.get("behind")})
        hb("done commit=%s" % out["commit"][:12])
        return 0, out
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(lock_f, fcntl.LOCK_UN)
        finally:
            lock_f.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_merge_cli.py", description="受闸合并（唯一入口）")
    ap.add_argument("--source", default="", help="待合并分支（--abort 时不需要）")
    ap.add_argument("--abort", action="store_true",
                    help="自愈：清掉被 SIGKILL 打断的合并（merge 态 + 残留票据）")
    ap.add_argument("--target", default="", help="目标分支（缺省 master/main）")
    ap.add_argument("--repo", default="", help="仓库路径（缺省 = 主仓）")
    ap.add_argument("--dry-run", action="store_true", help="只跑闸①，不动仓库")
    ap.add_argument("--allow-index-deletions", action="store_true",
                    help="显式承认暂存面删除（透传闸②）")
    ap.add_argument("--allow-deletions", action="store_true",
                    help="显式承认 source 的删除属预期清理（透传闸①2）")
    ap.add_argument("--message", default="", help="合并提交信息（缺省自动生成）")
    ap.add_argument("--cleanup-source-remote", action="store_true",
                    help="合并成功后归档 tag-ref 并删除远端源分支（保护分支/gk-pool 拒绝）")
    ap.add_argument("--remote", default="origin", help="远端名（--cleanup-source-remote 用；默认 origin）")
    ap.add_argument("--quiet", action="store_true", help="关闭心跳（默认每步一行到 stderr）")
    ns = ap.parse_args(argv)

    def _progress(msg: str) -> None:
        """心跳走 **stderr**：stdout 必须保持单个 JSON（调用方按 JSON 解析）。"""
        if not ns.quiet:
            sys.stderr.write(msg + "\n")
            sys.stderr.flush()

    if ns.abort:
        rc, payload = abort(ns.repo, progress=None if ns.quiet else _progress)
        print(json.dumps(payload, ensure_ascii=False))
        return rc
    if not ns.source:
        ap.error("--source 必填（或改用 --abort 清残留）")
    rc, payload = run(ns.source, ns.target, ns.repo, ns.dry_run,
                      ns.allow_index_deletions, ns.message, ns.allow_deletions,
                      progress=_progress,
                      cleanup_source_remote=ns.cleanup_source_remote, remote=ns.remote)
    print(json.dumps(payload, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
