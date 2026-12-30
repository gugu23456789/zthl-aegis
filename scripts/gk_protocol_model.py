#!/usr/bin/env python3
"""gk_protocol_model.py — 协议不变量显式状态模型检查（ATC 扩展 P0，2026-12-26）。

**为什么要它**（ATC 论文口径里的洞）
``papers/atc2027`` 现有三节只主张「门控成本 + 可审计性」，核心命题是「决定可重建性的是
门控顺序，不是门控数量」。但**顺序为什么重要**此前只有案例、没有可机检的论证：论文说
「X 之后审计面塌了」，读者只能信叙述。本模块把门控协议抽成**有限状态机**，用显式状态
BFS 穷举可达态 —— 于是「某条不变量坏了」变成一个**可复算的反例轨迹**，而不是断言。

**建模对象**（真实、不是玩具：常量全部从活实现读，禁在本模块重写数字）
  1. 票据状态机 —— `gk_contracts.TICKET_STATUSES` / `ACTIVE_STATUSES` /
     `CONCENTRATION_MAX_SHARE`（单源；真实状态机改了就 import 期报错，见 `_assert_single_source`）。
  2. 主树写入闸 —— `gk_merge_hook.MAIN_REFS` 的语义（合并提交 ≥2 父 ⟹ 票据 `source` 必须
     等于 `new^2`；解析不出父 ⟹ fail-closed）。
  3. 合并锁生命周期 —— `begin` / `merge` / `abort`，用来表达 `merge --abort` 的幂等性。

**六条不变量**（对 `references/research-dissemination.md` §6 的「审计契约」）
  I1 同 paper 至多一张占用票（`planned`/`active` 合起来算占用）
  I2 合并提交（≥2 父）的 new^2 == 票据 source
  I3 **准入面**：被放行的建票不得把 venue 集中度推过 `CONCENTRATION_MAX_SHARE`
     （总票数 ≥2 才判，与活实现同口径）
  I4 来源不可解析 ⟹ 必须 fail-closed（不得落库）
  I5 审计可重建：从日志重放能重建终态，且每次状态变更都留 gate/输入摘要/判定/顺序
  I6 abort 幂等 + 锁归零：`abort∘abort == abort`，`aborted` 不得残留 merge 锁

**缺陷注入 = 红队自检**（`--defect`）：把历史事故的**修复前形态**装回模型，检查器必须
自己把它找出来；找不到说明检查器是空转的。可注入面见 `DEFECTS`。

**边界（明确不做，避免过度承诺）**
  1. 抽象而非精化：票据状态机 8 态压成 4 类（`planned`/`active`/`accepted`/`closed`），
     I1 的反例态用 `dual` 代表「同 paper ≥2 张占用票」。这是**有损抽象**，故本模块只
     能证伪、不能证真 —— 它给出「协议允许走到坏状态」，不给「实现一定遵守协议」。
  2. 不收并发交错：模型是**顺序**语义；`flock` 活锁只在「锁状态」这一维近似（I6）。
  3. 不碰真实 state / 不写盘 / 不联网：纯函数 + 内存图，可重复。

用法::

  python scripts/gk_protocol_model.py check                  # 正确协议：应零 violation
  python scripts/gk_protocol_model.py check --json
  python scripts/gk_protocol_model.py check --defect ticket_source_unbound   # 复现 P0
  python scripts/gk_protocol_model.py self-test              # 7 臂红队自检（含正确模型零违规）
"""
import argparse
import hashlib
import json
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import gk_merge_hook as H        # noqa: E402
import gk_contracts as L         # noqa: E402  契约面（可导出）；勿改回私仓 gk_paper_lottery

# ── 单一事实源：常量一律从活实现取，禁在本模块重写 ──────────────────────────
TICKET_STATUSES = tuple(L.TICKET_STATUSES)
ACTIVE_STATUSES = tuple(L.ACTIVE_STATUSES)
CONCENTRATION_MAX_SHARE = float(L.CONCENTRATION_MAX_SHARE)
MAIN_REFS = tuple(H.MAIN_REFS)

# 真实状态 → 模型状态类（8 态压缩；`_assert_single_source` 保证全覆盖）
_STATUS_CLASS = {
    "planned": "planned",
    "submitted": "active",
    "under_review": "active",
    "under_investigation": "active",
    "accepted": "accepted",
    "rejected": "closed",
    "withdrawn": "closed",
    "retracted": "closed",
}


def _assert_single_source():
    """真实状态机 → 模型状态类的**全覆盖断言**（fail-closed：漂移即 import 失败）。

    这是本模型「不是玩具」的锚点：`gk_paper_lottery` 增删票据状态或改活跃集时，这里立刻红，
    逼人回来同步抽象，而不是让模型静默地和实现对不上。
    """
    missing = [s for s in TICKET_STATUSES if s not in _STATUS_CLASS]
    if missing:
        raise RuntimeError("票据状态机新增状态未归类（模型需同步）：%s" % missing)
    bad = [s for s in ACTIVE_STATUSES if _STATUS_CLASS.get(s) != "active"]
    if bad:
        raise RuntimeError("ACTIVE_STATUSES 与模型活跃类不一致：%s" % bad)
    if not any(r.endswith("/master") for r in MAIN_REFS):
        raise RuntimeError("MAIN_REFS 里没有主分支（模型假设已变）：%s" % (MAIN_REFS,))


_assert_single_source()

CLASSES = ("none", "planned", "active", "accepted", "closed", "dual")
OCCUPYING = ("planned", "active", "dual")

# ── 抽象配置（四论文 / 三 venue；三 venue 是 I3 可判的最小结构）────────────────
PAPERS = ("p1", "p2", "p3", "p4")
PAPER_VENUE = {"p1": "v1", "p2": "v1", "p3": "v2", "p4": "v3"}
BRANCHES = ("br_a", "br_b")
DEFAULT_SOURCE = "br_a"     # 票据签发给这条源分支（真实系统 = ticket.source）
# (父数, 父是否可解析)；单父形态保留，用来验「历史票据语义不变」
MERGE_FORMS = ((2, True), (2, False), (1, True))
INITIAL = (("none",) * len(PAPERS), None, "idle", "free")

DEFECTS = {
    "single_active_unbound": "I1 修复前：同 paper 已占用仍可再建票（无单活跃票闸）",
    "ticket_source_unbound": "I2 修复前：verify_and_consume 不校验 ticket.source（P0 事故）",
    "no_concentration_cap": "I3 修复前：建票不看 venue 集中度",
    "merge_on_unresolved": "I4 修复前：new 不可解析仍放行（fail-open）",
    "drop_audit": "I5 修复前：合并不写审计记录（状态变了但无痕）",
    "abort_not_idempotent": "I6 修复前：第二次 merge --abort 返回 MERGE_BUSY（P1 事故）",
}


# 单槽位改写：tickets 是定长不可变元组，改写第 i 位（不原地改，保证状态可哈希去重）
def _set(tickets, i, value):
    return tickets[:i] + (value,) + tickets[i + 1:]


# 集中度计数（与 gk_paper_lottery.compute_hedge 同口径：total ≥2 才判 > 上限）
def concentration(tickets):
    """→ `(counts, total)`；`dual` 计 2 张（它代表同 paper 两张占用票）。"""
    counts, total = {}, 0
    for i, st in enumerate(tickets):
        if st in OCCUPYING:
            n = 2 if st == "dual" else 1
            vid = PAPER_VENUE[PAPERS[i]]
            counts[vid] = counts.get(vid, 0) + n
            total += n
    return counts, total


# 集中度闸的纯判据（新增一张票后是否越界）；返回 True = 越界须拒
def _exceeds(tickets):
    counts, total = concentration(tickets)
    if total < 2:
        return False
    return any(n / total > CONCENTRATION_MAX_SHARE for n in counts.values())


# 候选动作生成：只列「有可能放行」的动作，把不可能的分支挡在 BFS 之外（省时，不改语义）
def actions(state, defects=frozenset()):
    """列出该状态下**可尝试**的动作（只是候选；放行与否在 `step` 里判）。"""
    tickets, merged, _phase, _lock = state
    acts = [("begin",), ("abort",)]
    for i, st in enumerate(tickets):
        if st in ("none", "closed"):
            acts.append(("plan", i))
        elif "single_active_unbound" in defects and st in ("planned", "active"):
            # 缺陷态要能**尝试**违规建票，否则反例不可达（检查器就成了空转）
            acts.append(("plan", i))
        if st == "planned":
            acts += [("submit", i), ("close", i)]
        elif st == "active":
            acts += [("close", i), ("accept", i), ("reject", i)]
            if merged is None:
                for br in BRANCHES:
                    for parents, resolvable in MERGE_FORMS:
                        acts.append(("merge", i, br, parents, resolvable))
    return acts


# 单步迁移（纯函数）：唯一决定「放行 / 拒绝」的地方；缺陷注入只改这里的分支
def step(state, action, defects=frozenset()):
    """→ `(new_state|None, verdict, reason)`；`None` 表示被闸拒绝（状态不变）。"""
    tickets, merged, phase, lock = state
    op = action[0]

    if op == "begin":
        if phase == "merging":
            return None, "BLOCK", "MERGE_BUSY"
        return (tickets, merged, "merging", "held"), "ALLOW", "OK"

    if op == "abort":
        if phase == "merging":
            return (tickets, merged, "aborted", "free"), "ALLOW", "OK"
        if phase == "aborted":
            if "abort_not_idempotent" in defects:
                return None, "BLOCK", "MERGE_BUSY"
            return (tickets, merged, "aborted", "free"), "ALLOW", "OK"
        return None, "BLOCK", "MERGE_NOT_IN_PROGRESS"

    i = action[1]
    cur = tickets[i]

    if op == "plan":
        if cur in ("none", "closed"):
            nxt = _set(tickets, i, "planned")
            if "no_concentration_cap" not in defects and _exceeds(nxt):
                return None, "BLOCK", "CONCENTRATION_CAP"
            return (nxt, merged, phase, lock), "ALLOW", "OK"
        if "single_active_unbound" in defects and cur in ("planned", "active"):
            nxt = _set(tickets, i, "dual")
            if "no_concentration_cap" not in defects and _exceeds(nxt):
                return None, "BLOCK", "CONCENTRATION_CAP"
            return (nxt, merged, phase, lock), "ALLOW", "I1_DEFECT"
        return None, "BLOCK", "TICKET_ALREADY_OCCUPYING"

    if op == "submit":
        if cur != "planned":
            return None, "BLOCK", "NOT_PLANNED"
        return (_set(tickets, i, "active"), merged, phase, lock), "ALLOW", "OK"

    if op == "close":
        if cur not in ("planned", "active"):
            return None, "BLOCK", "NOT_OCCUPYING"
        return (_set(tickets, i, "closed"), merged, phase, lock), "ALLOW", "OK"

    if op == "accept":
        if cur != "active":
            return None, "BLOCK", "NOT_ACTIVE"
        return (_set(tickets, i, "accepted"), merged, phase, lock), "ALLOW", "OK"

    if op == "reject":
        if cur != "active":
            return None, "BLOCK", "NOT_ACTIVE"
        return (_set(tickets, i, "closed"), merged, phase, lock), "ALLOW", "OK"

    if op == "merge":
        _op, idx, branch, parents, resolvable = action
        if phase != "merging":
            return None, "BLOCK", "MERGE_NOT_IN_PROGRESS"
        if tickets[idx] != "active":
            return None, "BLOCK", "NO_ACTIVE_TICKET"
        if not resolvable and "merge_on_unresolved" not in defects:
            return None, "BLOCK", "TICKET_SOURCE_UNRESOLVED"
        if parents >= 2 and branch != DEFAULT_SOURCE and "ticket_source_unbound" not in defects:
            return None, "BLOCK", "TICKET_SOURCE_MISMATCH"
        return (tickets, (branch, parents, resolvable), "idle", "free"), "ALLOW", "OK"

    raise ValueError("未知动作：%r" % (action,))


# ── 不变量 ─────────────────────────────────────────────────────────────────
# I1：同 paper 至多一张占用票（`dual` 是该违例的可表示形态）
def inv_i1(state):
    """I1 同 paper 至多一张占用票。"""
    bad = [PAPERS[i] for i, s in enumerate(state[0]) if s == "dual"]
    if bad:
        return False, "同 paper 出现 ≥2 张占用票：%s" % ", ".join(bad)
    return True, ""


# I2：合并提交（≥2 父）的源父必须等于票据 source（P0 事故的判据）
def inv_i2(state):
    """I2 合并提交（≥2 父）的 new^2 == 票据 source。"""
    merged = state[1]
    if not merged:
        return True, ""
    branch, parents, _res = merged
    if parents >= 2 and branch != DEFAULT_SOURCE:
        return False, "合并提交（%d 父）的 new^2=%s ≠ 票据 source=%s" % (
            parents, branch, DEFAULT_SOURCE)
    return True, ""


# I3 准入面：建票闸不得放进越界组合（**不**判状态面 —— 撤票会反向造出越界，见模块头「边界」）
def check_i3_admission(order, defects):
    """I3 准入不变量：任何被放行的 `plan` 都不得把组合推过集中度上限。

    返回 `(ok, detail, witness_state, witness_action)`；`witness` 供调用方渲染反例轨迹。
    """
    defects = frozenset(defects)
    for s in order:
        for a in actions(s, defects):
            ns, verdict, _r = step(s, a, defects)
            if verdict != "ALLOW" or a[0] != "plan":
                continue
            if not _exceeds(ns[0]):
                continue
            counts, total = concentration(ns[0])
            return (False,
                    "被放行的建票把 venue 集中度推过上限：%s（总 %d 张，上限 %.0f%%）" % (
                        ", ".join("%s=%d" % (v, counts[v]) for v in sorted(counts)), total,
                        CONCENTRATION_MAX_SHARE * 100),
                    s, a)
    return True, "", None, None


# I4：来源不可解析必须 fail-closed（宁可拒绝，也不放过无证据的写入）
def inv_i4(state):
    """I4 来源不可解析 ⟹ 必须 fail-closed（不得落库）。"""
    merged = state[1]
    if not merged:
        return True, ""
    branch, _parents, resolvable = merged
    if not resolvable:
        return False, "来源不可解析仍合并（%s）：应 TICKET_SOURCE_UNRESOLVED 拒绝" % branch
    return True, ""


# I6 状态面：abort 后锁必须归零；merging 必须持锁（互斥不能靠自觉）
def inv_i6(state):
    """I6（状态面）abort 后不得残留 merge 锁；merging 必须持锁。"""
    phase, lock = state[2], state[3]
    if phase in ("idle", "aborted") and lock != "free":
        return False, "phase=%s 仍持有 merge 锁（活锁残留）" % phase
    if phase == "merging" and lock != "held":
        return False, "phase=merging 未持锁（互斥失效）"
    return True, ""


STATE_INVARIANTS = (
    ("I1", "同 paper 至多一张占用票", inv_i1),
    ("I2", "合并提交源父 == 票据 source", inv_i2),
    ("I4", "来源不可解析 ⟹ fail-closed", inv_i4),
    ("I6", "abort 幂等 + 锁归零", inv_i6),
)


# ── 探索 ───────────────────────────────────────────────────────────────────
# 显式状态 BFS：穷举可达图；出队序 = 轨迹长度序 ⟹ 首个命中即最短反例
def explore(defects=frozenset()):
    """显式状态 BFS（穷举可达图）→ `(order, parent)`。

    `order` = BFS 出队顺序（父在前）⟹ 第一次命中某不变量的状态即**最短轨迹**的终点；
    `parent[s] = (prev, action)` 是该状态的 BFS 树父指针（I5 重放要用轨迹）。
    """
    defects = frozenset(defects)
    parent = {INITIAL: None}
    order = [INITIAL]
    q = deque([INITIAL])
    while q:
        s = q.popleft()
        for a in actions(s, defects):
            ns, _verdict, _reason = step(s, a, defects)
            if ns is None or ns in parent:
                continue
            parent[ns] = (s, a)
            order.append(ns)
            q.append(ns)
    return order, parent


# 沿 BFS 父指针回溯出轨迹（动作序列），供反例渲染与 I5 重放
def trace_of(state, parent):
    """BFS 树上的轨迹（动作序列，从 INITIAL 起）。"""
    out, cur = [], state
    while parent.get(cur):
        prev, a = parent[cur]
        out.append(a)
        cur = prev
    out.reverse()
    return out


# 动作的人类可读渲染（反例轨迹要能一眼看懂，否则「可审计」只是口号）
def render_action(action):
    """动作 → 一行人类可读文本（反例轨迹的渲染面）。"""
    op = action[0]
    if op in ("plan", "submit", "close", "accept", "reject"):
        return "%s(%s)" % (op, PAPERS[action[1]])
    if op == "merge":
        return "merge(%s, new^2=%s, 父=%d, 可解析=%s)" % (
            PAPERS[action[1]], action[2], action[3], action[4])
    return op + "()"


# 动作归属的门（审计记录的第一列；与真实门名对齐）
def _gate_of(op):
    """动作 → 所属门名（票据类 = paper-lottery；合并/锁类 = reference-transaction）。"""
    return "paper-lottery" if op in ("plan", "submit", "close", "accept", "reject") \
        else "reference-transaction"


# 审计记录构造（gate / 输入摘要 / 判定 / 原因；顺序由调用方赋 seq）
def _log_record(action, verdict, reason):
    """构造一条审计记录：gate / 输入摘要 / 判定 / 原因（seq 由调用方补）。"""
    payload = {"op": action[0], "args": list(action[1:])}
    return {
        "gate": _gate_of(action[0]),
        "input": payload,
        "digest": hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16],
        "verdict": verdict,
        "reason": reason,
    }


# I5 路径面：日志重放必须能独立重建终态（可重建性的机检形态）
def check_i5(state, parent, defects):
    """I5 审计可重建：日志重放能重建终态，且每条记录字段齐备。"""
    defects = frozenset(defects)
    # ① 沿轨迹走一遍，同时产出「系统真实写下的日志」
    cur, log, seq = INITIAL, [], 0
    for a in trace_of(state, parent):
        ns, verdict, reason = step(cur, a, defects)
        if "drop_audit" in defects and a[0] == "merge" and verdict == "ALLOW":
            cur = ns                       # 状态变了，但没留痕
            continue
        rec = _log_record(a, verdict, reason)
        seq += 1
        rec["seq"] = seq
        log.append(rec)
        if verdict == "ALLOW":
            cur = ns
    # ② 只拿日志重放（不看原状态 —— 否则「可重建」是同义反复）
    replay = INITIAL
    for rec in log:
        if not (rec.get("gate") and rec.get("digest") and rec.get("verdict") and "seq" in rec):
            return False, "审计记录字段不全（gate/digest/verdict/seq）：%r" % (rec,)
        if rec["verdict"] != "ALLOW":
            continue
        payload = rec["input"]
        nxt, _v, _r = step(replay, (payload["op"], *payload["args"]), defects)
        if nxt is None:
            return False, "日志重放被拒（日志与实际执行不一致）：%r" % (rec,)
        replay = nxt
    if replay != state:
        return False, "审计日志无法重建终态：重放=%r ≠ 实际=%r" % (replay, state)
    return True, ""


# I6 关系面：abort∘abort == abort（对每个可达态验二次 abort 存在且是自环）
def check_i6_relational(order, defects):
    """I6（关系面）`abort∘abort == abort`：二次 abort 必须存在且是自环。"""
    defects = frozenset(defects)
    for s in order:
        if s[2] not in ("merging", "aborted"):
            continue
        once, v1, _r1 = step(s, ("abort",), defects)
        if v1 != "ALLOW":
            continue
        twice, v2, r2 = step(once, ("abort",), defects)
        if v2 != "ALLOW":
            return False, "abort 非幂等：第二次 abort 被拒（%s；phase=%s）" % (r2, once[2])
        if twice != once:
            return False, "abort 非幂等：abort∘abort ≠ abort（%r → %r）" % (once, twice)
    return True, ""


# 总判据：状态面 5 条 + 路径面 I5 + 关系面 I6，统一成 {ok, states, violations}
def check(defects=(), limit=1):
    """跑全部不变量 → `{ok, states, violations, defects[, happy]}`。

    `limit` = 每条不变量最多留几个反例（默认 1 = 最短轨迹）；`0` = 不限。
    """
    defects = frozenset(defects)
    order, parent = explore(defects)
    violations = []

    for inv_id, label, fn in STATE_INVARIANTS:
        hits = 0
        for s in order:
            ok, detail = fn(s)
            if ok:
                continue
            violations.append({"inv": inv_id, "label": label, "detail": detail,
                               "trace": [render_action(a) for a in trace_of(s, parent)]})
            hits += 1
            if limit and hits >= limit:
                break

    ok3, detail3, ws, wa = check_i3_admission(order, defects)
    if not ok3:
        violations.append({"inv": "I3", "label": "建票准入不得越界",
                           "detail": detail3,
                           "trace": [render_action(x) for x in trace_of(ws, parent)]
                                    + [render_action(wa)]})

    hits = 0
    for s in order:
        ok, detail = check_i5(s, parent, defects)
        if ok:
            continue
        violations.append({"inv": "I5", "label": "审计日志可重建终态", "detail": detail,
                           "trace": [render_action(a) for a in trace_of(s, parent)]})
        hits += 1
        if limit and hits >= limit:
            break

    ok6, detail6 = check_i6_relational(order, defects)
    if not ok6:
        witness = next((s for s in order if s[2] in ("merging", "aborted")), INITIAL)
        violations.append({"inv": "I6", "label": "abort 幂等", "detail": detail6,
                           "trace": [render_action(a) for a in trace_of(witness, parent)]})

    out = {"ok": not violations, "states": len(order), "defects": sorted(defects),
           "violations": violations}
    happy = next((s for s in order if s[1] is not None), None)
    out["happy"] = render_happy(happy) if happy is not None else None
    return out


# 正常路径见证：证明图不是「所有动作都被拒」的空转（否则零 violation 是假绿）
def render_happy(state):
    """正常路径的最小见证（证明模型不是「全部动作都被拒」的空转图）。"""
    if state is None:
        return None
    merged = state[1]
    return {"tickets": list(state[0]), "merged": list(merged) if merged else None,
            "phase": state[2], "lock": state[3]}


# ── 红队自检（--self-test）─────────────────────────────────────────────────
SELF_TEST_ARMS = (
    ((), set(), "正确协议 ⟹ 零 violation"),
    (("single_active_unbound",), {"I1"}, "关闭单活跃票闸 ⟹ I1 反例"),
    (("ticket_source_unbound",), {"I2"}, "不校验 ticket.source ⟹ I2 反例（P0）"),
    (("no_concentration_cap",), {"I3"}, "建票不看集中度 ⟹ I3 反例"),
    (("merge_on_unresolved",), {"I4"}, "不可解析仍放行 ⟹ I4 反例"),
    (("drop_audit",), {"I5"}, "合并不留痕 ⟹ I5 反例"),
    (("abort_not_idempotent",), {"I6"}, "abort 非幂等 ⟹ I6 反例（P1）"),
)


# 七臂自检：每臂判「期望违规集」是否**恰好**命中（不多不少 ⟹ 反例是真归因，不是撞出来的）
def self_test():
    """逐臂跑；每臂判「期望的违规集」是否**恰好**命中（不多不少）。"""
    arms = []
    for defects, expect, note in SELF_TEST_ARMS:
        res = check(defects=defects, limit=1)
        got = {v["inv"] for v in res["violations"]}
        arms.append({"defects": list(defects), "note": note, "expect": sorted(expect),
                     "got": sorted(got), "pass": got == expect,
                     "states": res["states"], "violations": res["violations"]})
    return {"ok": all(a["pass"] for a in arms), "arms": arms}


# 机读输出（--json）：ok 即退出码 0，有 violation 即 1（供 CI/accept 直接复用）
def _emit(obj):
    """打印 JSON 并按 `ok` 给退出码（0 = 全绿 / 1 = 有 violation）。"""
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return 0 if obj.get("ok") else 1


# 入口：check（默认）/ self-test 两个子命令，均支持 --json
def main(argv=None):
    """CLI 入口：`check`（默认）/ `self-test`，均可 `--json`。"""
    ap = argparse.ArgumentParser(description="协议不变量显式状态模型检查")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="跑不变量（默认）")
    p.add_argument("--defect", action="append", default=[], choices=sorted(DEFECTS))
    p.add_argument("--limit", type=int, default=1, help="每条不变量留几个反例（0=不限）")
    p.add_argument("--json", action="store_true")
    q = sub.add_parser("self-test", help="红队自检（7 臂）")
    q.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "self-test":
        res = self_test()
        if a.json:
            return _emit(res)
        for arm in res["arms"]:
            print("%s %-28s expect=%s got=%s  %s" % (
                "PASS" if arm["pass"] else "FAIL", ",".join(arm["defects"]) or "(none)",
                ",".join(arm["expect"]) or "-", ",".join(arm["got"]) or "-", arm["note"]))
        print("OK" if res["ok"] else "NOT OK")
        return 0 if res["ok"] else 1

    # 无子命令 = `check` 缺省；此时 argparse 不会挂子命令自己的参数 ⟹ 用 getattr 取缺省
    res = check(defects=getattr(a, "defect", []) or (), limit=getattr(a, "limit", 1))
    if getattr(a, "json", False):
        return _emit(res)
    print("可达状态 %d；缺陷 %s；violation %d" % (
        res["states"], ",".join(res["defects"]) or "(none)", len(res["violations"])))
    for v in res["violations"]:
        print("  ✗ [%s] %s" % (v["inv"], v["detail"]))
        print("    最短轨迹：%s" % " → ".join(v["trace"]))
    if res["happy"]:
        print("  正常路径见证：%s" % json.dumps(res["happy"], ensure_ascii=False))
    print("OK" if res["ok"] else "NOT OK")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
