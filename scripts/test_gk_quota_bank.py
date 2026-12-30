"""P3 额度银行红队臂（2026-12-21 owner 裁定：闲置额度制 / 零利率 / 冻结+降 max）。

臂：
  ① 借还往返：lender.remaining↓ + lent↑；borrower.max/remaining/borrowed↑；归还复原；
  ② 超额/零额：>50% 闲置额度 ⟹ OVER_LIMIT；0 ⟹ INVALID_AMOUNT；
  ③ 重复归还：同一 `repay_id` 重放 ⟹ `duplicate:true`，账只扣一次；
  ④ 逾期违约：sweep 到期 ⟹ 冻结 + max 降回 + 后续 borrow 被 BORROW_BLOCKED；unblock 解冻。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_quota_bank as Q


def _state(tmp_path):
    """L 闲置 10；B 起始 0。"""
    p = tmp_path / "s.state"
    p.write_text(json.dumps({"gate_data": {"quota_bank": {"accounts": {
        "L": {"max": 10, "used": 0, "remaining": 10},
        "B": {"max": 0, "used": 0, "remaining": 0},
    }}}}), encoding="utf-8")
    return str(p)


def test_borrow_repay_roundtrip(tmp_path):
    s = _state(tmp_path)
    r = Q.borrow(s, "L", "B", 5, node="N1", due="N1")
    assert r["ok"], r
    assert (r["borrower"]["max"], r["borrower"]["remaining"],
            r["borrower"]["borrowed"]) == (5, 5, 5), r
    assert (r["lender"]["remaining"], r["lender"]["lent"]) == (5, 5), r
    rep = Q.repay(s, "L", "B", 5, "rp-1")
    assert rep["ok"], rep
    assert rep["borrower"]["max"] == 0 and rep["borrower"]["borrowed"] == 0, rep
    assert rep["lender"]["remaining"] == 10 and rep["lender"]["lent"] == 0, rep


def test_over_limit_and_zero(tmp_path):
    s = _state(tmp_path)
    assert Q.borrow(s, "L", "B", 6)["error"] == "OVER_LIMIT"
    assert Q.borrow(s, "L", "B", 0)["error"] == "INVALID_AMOUNT"
    assert Q.borrow(s, "L", "B", 5)["ok"]


def test_duplicate_repay_idempotent(tmp_path):
    s = _state(tmp_path)
    Q.borrow(s, "L", "B", 5)
    r1 = Q.repay(s, "L", "B", 5, "rp-x")
    assert r1["ok"] and not r1.get("duplicate"), r1
    r2 = Q.repay(s, "L", "B", 5, "rp-x")
    assert r2["ok"] and r2.get("duplicate") is True, r2
    assert Q.status(s)["accounts"]["L"]["remaining"] == 10, Q.status(s)


def test_overdue_blocks_and_lowers_max(tmp_path):
    s = _state(tmp_path)
    Q.borrow(s, "L", "B", 5, node="N1", due="N1")
    dry = Q.sweep(s, "N2")
    assert dry["applied"] is False and len(dry["overdue"]) == 1, dry
    got = Q.sweep(s, "N2", apply=True)
    assert got["ok"] and got["applied"], got
    b = Q.status(s)["accounts"]["B"]
    assert b["borrow_blocked"] is True and b["max"] == 0, b
    assert Q.borrow(s, "L", "B", 1)["error"] == "BORROW_BLOCKED"
    assert Q.unblock(s, "B", "owner", "reviewed")["ok"]
    assert Q.borrow(s, "L", "B", 2)["ok"], Q.status(s)  # L 仍剩 5 ⟹ cap=2
