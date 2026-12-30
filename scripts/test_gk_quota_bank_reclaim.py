"""P3-b reclaim（2026-12-22）"""
import json

import gk_quota_bank as Q


def _state(tmp_path, acc=None):
    p = tmp_path / "s.state"
    p.write_text(json.dumps({"gate_data": {"quota_bank": {"accounts":
        acc if acc is not None else {"A": {"max": 10, "used": 0, "remaining": 10}}}}}),
        encoding="utf-8")
    return str(p)


def test_reclaim_settled_account(tmp_path):
    s = _state(tmp_path)
    out = Q.reclaim(s, "A", "owner", "季度清理")
    assert out["ok"] and out["accounts"] == 0 and out["cap"] == Q.ACCOUNT_CAP
    st = json.load(open(s, encoding="utf-8"))
    assert "A" not in st["gate_data"]["quota_bank"]["accounts"]


def test_reclaim_requires_operator_reason(tmp_path):
    s = _state(tmp_path)
    assert Q.reclaim(s, "A", "", "x")["error"] == "RECLAIM_ARGS_REQUIRED"


def test_reclaim_refuses_outstanding(tmp_path):
    s = _state(tmp_path, {"A": {"max": 10, "borrowed": 2}})
    assert Q.reclaim(s, "A", "owner", "x")["error"] == "OUTSTANDING_DEBT"


def test_reclaim_unknown_account(tmp_path):
    s = _state(tmp_path)
    assert Q.reclaim(s, "ghost", "owner", "x")["error"] == "ACCOUNT_NOT_FOUND"


def test_cli_reclaim(tmp_path):
    s = _state(tmp_path)
    assert Q.main(["reclaim", "--state", s, "--sid", "A",
                   "--operator", "o", "--reason", "r"]) == 0


def _full_bank(extra):
    """账户数恰好 `ACCOUNT_CAP`：1 个可贷出方 + 其余填充（P3-b 建户闸边界）。"""
    acc = {"A": {"max": 10, "used": 0, "remaining": 10}}
    acc.update(extra)
    i = 0
    while len(acc) < Q.ACCOUNT_CAP:
        acc["x%d" % i] = {"max": 0}
        i += 1
    return acc


def test_borrow_new_account_blocked_at_cap(tmp_path):
    """满额时借给**新** sid ⟹ ACCOUNT_CAP_REACHED（不再单调膨胀 state）。"""
    s = _state(tmp_path, _full_bank({}))
    out = Q.borrow(s, "A", "B", 1)
    assert out["error"] == "ACCOUNT_CAP_REACHED"
    assert out["cap"] == Q.ACCOUNT_CAP and out["accounts"] == Q.ACCOUNT_CAP


def test_borrow_existing_accounts_unaffected_at_cap(tmp_path):
    """满额但双方账户都已存在 ⟹ 照常借（闸只挡建户，不挡在途交易）。"""
    s = _state(tmp_path, _full_bank({"B": {"max": 0}}))
    out = Q.borrow(s, "A", "B", 1)
    assert out["ok"] is True and out["borrow"]["amount"] == 1


def test_reclaim_then_borrow_new_account(tmp_path):
    """回收一个已结清账户后腾出名额，新 sid 才借得进来。"""
    s = _state(tmp_path, _full_bank({}))
    assert Q.borrow(s, "A", "B", 1)["error"] == "ACCOUNT_CAP_REACHED"
    assert Q.reclaim(s, "x0", "owner", "腾名额")["ok"]
    assert Q.borrow(s, "A", "B", 1)["ok"] is True
