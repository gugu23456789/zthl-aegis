#!/usr/bin/env python3
"""§18.2 判据 c6 红先臂：技能自指 + `worktree_needed=false` 缺域须报 **high**（2026-10-04）。

缺陷（缺口①/②）：`gk_plan_lint.check_meta` 的 `state_domain` 机检门原**只**挂
`worktree_needed=true` 或 `target_repo` 指他仓 ⟹ 技能自指（`target_repo: skill`）+
`worktree_needed=false` 的子计划**不要求域** ⟹ 并发会话共享 base state（抢锁 +
多域台账分裂，实测交集仅 21/113），且级别仅 `medium` 非阻断。

修法：新增 `self_skill` 分支 —— 技能自指 + 非 wt + 缺域 ⟹ 报 **high**。

臂（HEAD 必红：无该 high finding）：
  · `self_skill_no_wt_missing_domain_is_high` 正臂
  · `declared_domain_no_finding` 零回归：已声明域 → 不产该 finding
  · `foreign_repo_missing_domain_is_medium` 对照：跨仓仍走原 medium（不误升 high）
"""
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import gk_plan_lint as PL  # noqa: E402


def _doc(target_repo="skill", wt="false", domain=""):
    lines = ["<!-- META", "phases: R-X", "target_repo: %s" % target_repo,
             "project_type: skill", "worktree_needed: %s" % wt]
    if domain:
        lines.append("state_domain: %s" % domain)
    lines.append("-->")
    lines.append("# x")
    return "\n".join(lines) + "\n"


def _domain_findings(doc):
    fs = []
    PL.check_meta(doc, fs)
    return [f for f in fs if "state_domain" in f[2]]


def test_self_skill_no_wt_missing_domain_is_high():
    fs = _domain_findings(_doc("skill", "false"))
    assert fs and fs[0][1] == "high", fs


def test_declared_domain_no_finding():
    assert _domain_findings(_doc("skill", "false", "skill.foo")) == []


def test_foreign_repo_missing_domain_is_medium():
    fs = _domain_findings(_doc("other-repo", "false"))
    assert fs and fs[0][1] == "medium", fs


# ── PW-13 域路由预演（`ECC-CF5656FAAD53`）红先臂 ─────────────────────────────
#   缺陷：`check_dispatch_readiness` 的路由预演调 `rc.resolve_state(skill_dir=repo)` 时
#   **未传计划声明的 `state_domain`** ⟹ 1b 域解析步不触发（`domain=""`）⟹ cwd/state 不在
#   目标域时 `source=current` ⟹ 任何声明 `state_domain` 的计划**恒 medium**（实测把真实计划
#   挡在 PW-SN 外）。修法：把 `domain=dom` 透传给路由中枢（保住「域 state 缺失 ⟹ 仍 medium」）。
_DOM = "skill.2026-12-27-fixture-domain"
_PLAN_BODY = "正文仅描述既有实现。"   # task 同文 ⟹ 语料可证，隔离 ① 下发门的 novel_phrase 面


def _plan_with_domain(repo, domain=None, name="plan.md"):
    lines = ["<!-- META", "phases: R-X", "target_repo: skill", "project_type: skill"]
    if domain:
        lines.append("state_domain: %s" % domain)
    lines += ["-->", "# x", "", _PLAN_BODY]
    p = Path(repo) / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(p)


def _iso_env(monkeypatch):
    """隔离宿主 env：显式 state / 指针 / 计划覆盖一律清掉，域路由开关置 1。"""
    for k in ("STATE_FILE", "STATE_FILE_EXPLICIT", "PLAN_POINTER", "GK_CMD_TARGET_PLAN",
              "GK_SESSION_ID", "GK_PLAN_FILE", "GATEKEEPER_STATE_ROOTS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GK_STATE_DOMAIN_ROUTE", "1")


def _dispatch_findings(plan, repo):
    fs = []
    PL.check_dispatch_readiness(plan, str(repo), fs, task=_PLAN_BODY)
    return fs


def _route_findings(fs):
    """状态域路由预演那一条（与 ① 下发门 finding 区分开）。"""
    return [f for f in fs if f[0] == PL.CHECK_PW_DISPATCH and "状态域路由预演" in f[2]]


def test_domain_state_present_is_clean(tmp_path, monkeypatch):
    """臂 a：域化 state 存在 + 计划声明同一域 ⟹ 无 PW-DISPATCH 域路由 finding。

    HEAD 必红：未传 domain ⟹ 1b 不触发 ⟹ source=current ⟹ 恒 medium。
    """
    _iso_env(monkeypatch)
    (Path(tmp_path) / (".gatekeeper.state." + _DOM)).write_text(
        json.dumps({"r_phase": "R-X", "stage": "STAGE_0", "gate_data": {}}), encoding="utf-8")
    plan = _plan_with_domain(tmp_path, _DOM)
    fs = _dispatch_findings(plan, tmp_path)
    assert _route_findings(fs) == [], fs


def test_domain_state_missing_is_medium(tmp_path, monkeypatch):
    """臂 b：声明域但域 state 不存在 ⟹ 仍 medium（fail-closed，不放宽成恒绿），
    detail 须同时带 `state_domain` 与 `source`。"""
    _iso_env(monkeypatch)
    plan = _plan_with_domain(tmp_path, _DOM)
    fs = _dispatch_findings(plan, tmp_path)
    rs = _route_findings(fs)
    assert rs and all(lv == "medium" for _, lv, _ in rs), fs
    detail = rs[0][2]
    assert _DOM in detail and "state_domain" in detail and "source=" in detail, detail


def test_no_declared_domain_no_route_finding(tmp_path, monkeypatch):
    """臂 c：计划无 `state_domain` ⟹ 不产生 PW-DISPATCH finding（零回归）。"""
    _iso_env(monkeypatch)
    plan = _plan_with_domain(tmp_path, None)
    fs = _dispatch_findings(plan, tmp_path)
    assert [f for f in fs if f[0] == PL.CHECK_PW_DISPATCH] == [], fs
