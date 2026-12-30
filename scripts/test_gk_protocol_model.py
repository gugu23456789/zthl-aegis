#!/usr/bin/env python3
"""test_gk_protocol_model.py — 协议模型检查器的红先臂（ATC 扩展 P0，2026-12-26）。

**为什么这些臂必须存在**：模型检查器最容易的失败形态是「空转」—— 图建得极小、动作全被拒，
于是「零 violation」成了假绿。故本文件分三层：
  ① **单源臂**：模型常量必须来自活实现（`gk_contracts` / `gk_merge_hook`），漂移即红；
  ② **非空转臂**：正确模型必须能走到正常合并（`merged != None`），否则零 violation 无意义；
  ③ **红队自检臂**：注入历史事故的修复前形态，检查器必须**恰好**报出对应不变量（不多不少）。

正本：`references/research-dissemination.md` §6。
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import gk_merge_hook as H            # noqa: E402
import gk_contracts as L             # noqa: E402
import gk_protocol_model as PM       # noqa: E402

REF = SCRIPT_DIR.parent / "references" / "research-dissemination.md"


@pytest.fixture(scope="module")
def baseline():
    """正确协议（无缺陷注入）的全局结果 —— 每文件只算一次（BFS 约 1s）。"""
    return PM.check()


def _invs(res):
    return {v["inv"] for v in res["violations"]}


def _adef(res):
    return {a["defects"][0] if a["defects"] else "": a for a in res["arms"]}


# ── ① 单源：模型常量必须来自活实现 ───────────────────────────────────────────

def test_status_classes_cover_real_state_machine():
    """真实 8 态必须全部归类；活跃集必须映射到 `active`（否则模型与实现对不上）。"""
    assert set(PM.TICKET_STATUSES) == set(L.TICKET_STATUSES)
    assert set(L.ACTIVE_STATUSES) <= {s for s, c in PM._STATUS_CLASS.items() if c == "active"}
    for cls in PM._STATUS_CLASS.values():
        assert cls in PM.CLASSES, "模型类不在 CLASSES 里：%s" % cls


def test_concentration_cap_and_main_refs_are_single_source():
    """集中度上限与主分支集合禁在本模块重写（必须是活实现的对象）。"""
    assert PM.CONCENTRATION_MAX_SHARE == float(L.CONCENTRATION_MAX_SHARE)
    assert PM.MAIN_REFS == tuple(H.MAIN_REFS)


def test_single_source_drift_is_fail_closed(monkeypatch):
    """真实状态机新增状态 ⟹ 断言必须抛（fail-closed，不许静默对不上）。"""
    monkeypatch.setattr(PM, "TICKET_STATUSES", tuple(L.TICKET_STATUSES) + ("shadow_banned",))
    with pytest.raises(RuntimeError):
        PM._assert_single_source()


# ── ② 非空转：正确模型必须零 violation，且图必须真的走过合并 ─────────────────

def test_correct_model_has_zero_violations(baseline):
    assert baseline["ok"] is True, baseline["violations"]
    assert baseline["violations"] == []
    assert baseline["states"] > 1000, "可达态过少 ⟹ 图被建空了：%d" % baseline["states"]


def test_correct_model_reaches_a_real_merge(baseline):
    """零 violation 只有在「正常路径可达」时才有意义（防全阻断式假绿）。"""
    happy = baseline["happy"]
    assert happy is not None, "没有任何状态走过 merge ⟹ 检查器在空转"
    assert happy["merged"] is not None and happy["merged"][0] == PM.DEFAULT_SOURCE, happy


def test_single_parent_merge_keeps_legacy_semantics():
    """单父写入不受来源绑定约束（历史票据语义不变：I2 只约束合并提交）。"""
    state = (("active", "none", "none", "none"), None, "merging", "held")
    nxt, verdict, reason = PM.step(state, ("merge", 0, "br_b", 1, True))
    assert verdict == "ALLOW", reason
    assert nxt[1] == ("br_b", 1, True), nxt[1]


def test_merge_branch_binding_blocks_behind_the_gate():
    """正确模型里「票据签 br_a、却合 br_b」必须被闸拒（这是 P0 的修复形态）。"""
    state = (("active", "none", "none", "none"), None, "merging", "held")
    nxt, verdict, reason = PM.step(state, ("merge", 0, "br_b", 2, True))
    assert nxt is None and verdict == "BLOCK", (nxt, verdict)
    assert reason == "TICKET_SOURCE_MISMATCH", reason


def test_unresolved_source_blocks_behind_the_gate():
    """正确模型里父解析不出必须 fail-closed（不是放行后补日志）。"""
    state = (("active", "none", "none", "none"), None, "merging", "held")
    nxt, verdict, reason = PM.step(state, ("merge", 0, PM.DEFAULT_SOURCE, 2, False))
    assert nxt is None and verdict == "BLOCK", (nxt, verdict)
    assert reason == "TICKET_SOURCE_UNRESOLVED", reason


# ── ③ 红队自检：注入修复前形态，检查器必须恰好命中 ───────────────────────────

def test_i1_single_active_counterexample():
    res = PM.check(defects=("single_active_unbound",))
    assert _invs(res) == {"I1"}, res["violations"]
    assert "≥2 张占用票" in res["violations"][0]["detail"]


def test_i2_ticket_source_counterexample_is_the_p0_incident():
    """P0 事故：票据写 br_a，合并却把 br_b 当 new^2 放行。"""
    res = PM.check(defects=("ticket_source_unbound",))
    assert _invs(res) == {"I2"}, res["violations"]
    trace = res["violations"][0]["trace"]
    assert any("new^2=br_b" in t and "父=2" in t for t in trace), trace
    assert trace[-1].startswith("merge("), trace


def test_i3_concentration_counterexample():
    res = PM.check(defects=("no_concentration_cap",))
    assert _invs(res) == {"I3"}, res["violations"]
    assert "集中度" in res["violations"][0]["detail"]


def test_i4_fail_closed_counterexample():
    res = PM.check(defects=("merge_on_unresolved",))
    assert _invs(res) == {"I4"}, res["violations"]
    assert "不可解析" in res["violations"][0]["detail"]


def test_i5_audit_reconstruct_counterexample():
    res = PM.check(defects=("drop_audit",))
    assert _invs(res) == {"I5"}, res["violations"]
    assert "重建终态" in res["violations"][0]["detail"]


def test_i6_abort_idempotent_counterexample():
    """P1 事故：第二次 `merge --abort` 返回 MERGE_BUSY。"""
    res = PM.check(defects=("abort_not_idempotent",))
    assert _invs(res) == {"I6"}, res["violations"]
    assert "MERGE_BUSY" in res["violations"][0]["detail"]


def test_self_test_all_arms_exact():
    """七臂自检：每臂「期望违规集 == 实得违规集」（多报也是错 ⟹ 归因必须干净）。"""
    res = PM.self_test()
    assert res["ok"] is True, [a for a in res["arms"] if not a["pass"]]
    assert len(res["arms"]) == 7


# ── ④ 审计面自身（I5 的细节：记录必须带 gate/摘要/判定/顺序）─────────────────

def test_audit_record_carries_required_fields():
    rec = PM._log_record(("merge", 0, PM.DEFAULT_SOURCE, 2, True), "ALLOW", "OK")
    assert rec["gate"] == "reference-transaction"
    assert len(rec["digest"]) == 16
    assert rec["verdict"] == "ALLOW" and rec["input"]["op"] == "merge"


def test_audit_replay_reconstructs_by_log_alone(baseline):
    """正确模型：任一可达态的日志重放 == 该态（独立于原状态，不是同义反复）。"""
    order, parent = PM.explore()
    for s in order[:200]:
        ok, detail = PM.check_i5(s, parent, frozenset())
        assert ok, "%r: %s" % (s, detail)


def test_audit_digest_is_input_sensitive():
    """输入变了摘要必须变（否则「输入摘要」这一列是装饰）。"""
    a = PM._log_record(("plan", 0), "ALLOW", "OK")
    b = PM._log_record(("plan", 1), "ALLOW", "OK")
    assert a["digest"] != b["digest"]


# ── ⑤ 入口与正本 ───────────────────────────────────────────────────────────

def _run_py(argv):
    return subprocess.run([sys.executable, str(SCRIPT_DIR / "gk_protocol_model.py"), *argv],
                          capture_output=True, text=True)


def test_entry_check_json_ok_and_exit_zero():
    r = _run_py(["check", "--json"])
    assert r.returncode == 0, (r.returncode, r.stderr[-500:])
    out = json.loads(r.stdout)
    assert out["ok"] is True and out["violations"] == []


def test_entry_check_json_violation_exits_one():
    r = _run_py(["check", "--json", "--defect", "ticket_source_unbound"])
    assert r.returncode == 1, (r.returncode, r.stderr[-500:])
    out = json.loads(r.stdout)
    assert out["ok"] is False and _invs(out) == {"I2"}


def test_entry_self_test_exits_zero():
    r = _run_py(["self-test"])
    assert r.returncode == 0, (r.returncode, r.stdout[-800:], r.stderr[-800:])
    assert "OK" in r.stdout


def test_default_subcommand_is_check():
    """无子命令 ⟹ 等价 `check`（别让「什么都不写」变成静默什么都不做）。"""
    r = _run_py([])
    assert r.returncode == 0, (r.returncode, r.stderr[-500:])
    assert "OK" in r.stdout and "可达状态" in r.stdout, r.stdout[-500:]


def test_reference_doc_declares_protocol_model():
    """正本必须登记本机制，且六条不变量口径可检索（文档↔代码不许漂）。"""
    assert REF.is_file(), "缺正本：%s" % REF
    txt = REF.read_text(encoding="utf-8")
    assert "<!-- GK-MECH:START id=protocol-model" in txt, "正本缺 GK-MECH 块（跑 --write）"
    for term in ("I1", "I2", "I3", "I4", "I5", "I6", "gk_protocol_model.py"):
        assert term in txt, "正本缺关键项：%s" % term


def test_contracts_is_single_literal_source():
    """契约字面量只许在 gk_contracts.py 赋值一次（否则「单源」只是别名，漂移随时复发）。

    2026-12-26 抽契约前的事实：票据状态机字面量在 gk_paper_lottery.py（私仓），于是公开面的
    模型必须 import 私仓才能跑 ⟹ 导出面 import 闭包断裂。抽到 gk_contracts 之后，若哪边又抄
    一份 `TICKET_STATUSES = (...)`，两边就重新具备各自漂移的空间，故用机检钉住「只许一处」。

    注意两条边界：① 只禁**字面量赋值**（`TICKET_STATUSES = ("a", ...)` / `= 0.5`），
    「从契约派生」（`= tuple(L.TICKET_STATUSES)`）是正当用法，不算重写；② 不禁字符串引用 ——
    模型自己的 `_STATUS_CLASS` 分类表里出现 `"under_investigation"` 合法且必要。
    """
    import ast
    names = {"TICKET_STATUSES", "ACTIVE_STATUSES", "CONCENTRATION_MAX_SHARE"}
    offenders = []
    for p in sorted(SCRIPT_DIR.glob("gk_*.py")):
        if p.name == "gk_contracts.py":
            continue
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
                continue
            v = node.value
            literal = isinstance(v, ast.Constant) or (
                isinstance(v, (ast.Tuple, ast.List))
                and all(isinstance(e, ast.Constant) for e in v.elts))
            if literal:
                offenders.append("%s:%d" % (p.name, node.lineno))
    assert offenders == [], "契约常量被重写（应只在 gk_contracts.py 赋值）：%s" % offenders
