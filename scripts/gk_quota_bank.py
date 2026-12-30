#!/usr/bin/env python3
"""额度银行借贷（P3 最小实现，2026-12-21 owner 裁定）。

裁定（RFC：`docs/plans/2026-12-21-quota-bank-lending-rfc.md`）：
  · **闲置额度制**：单笔借出 ≤ `floor(lender.remaining × 50%)`；不设中央池；
  · **零利率 + 记账**：只记 `borrow` / `repay` / `quota_default` / `quota_unblock`；
  · **违约姿态**：冻结借出（`borrow_blocked`）+ 把借方 `max` 降回（扣未还额）；
    贷款方不回收额度（计损失），留 finding 供人工复核；
  · **记账式**：v0 账户落在 `gate_data.quota_bank.accounts[sid]`（不动各会话
    `edit_budget`，避免跨 state 非原子写；hook 抵扣接线另列 P3-b）；交易追加到既有
    提额账本（同锁、同封印）。

用法：
  python3 scripts/gk_quota_bank.py status --state <f> [--sid X]
  python3 scripts/gk_quota_bank.py borrow --state <f> --lender L --borrower B --amount N
                                          [--node N] [--due NODE]
  python3 scripts/gk_quota_bank.py repay  --state <f> --lender L --borrower B --amount N
                                          --repay-id ID
  python3 scripts/gk_quota_bank.py sweep  --state <f> --node N [--apply]
  python3 scripts/gk_quota_bank.py unblock --state <f> --sid X --operator OP --reason R
"""
import argparse
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_budget_ledger as L  # noqa: E402
import gk_state  # noqa: E402

MAX_FRACTION = 0.5
# P3-b：账户上限（超过须先 reclaim，防单 JSON state 单调膨胀）。**建户时强制**：
# 只有 `borrow` 新建账户的路径会撞线，已存在账户零影响。
ACCOUNT_CAP = 200
KIND_BORROW = "borrow"
KIND_REPAY = "repay"
KIND_DEFAULT = "quota_default"
KIND_UNBLOCK = "quota_unblock"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _bank(data: dict) -> dict:
    """→ `gate_data.quota_bank`（缺失即建；accounts 为 `{sid: account}`）。"""
    gd = data.setdefault("gate_data", {})
    bank = gd.setdefault("quota_bank", {})
    if not isinstance(bank.get("accounts"), dict):
        bank["accounts"] = {}
    return bank


def _account(bank: dict, sid: str) -> dict:
    """取/建账户；六类整数字段归一（`borrow_blocked` 单独布尔）。"""
    acc = bank["accounts"].setdefault(sid, {})
    for k in ("max", "used", "remaining", "borrowed", "lent", "defaulted"):
        acc[k] = int(acc.get(k) or 0)
    acc["borrow_blocked"] = bool(acc.get("borrow_blocked"))
    return acc


def _append(state_file: str, rec: dict, key_dir: str = "") -> dict:
    """追加一条交易并重算封印（与提额账本同锁/同封印；调用方须已持 `_budget_lock`）。"""
    p = L._logical_path(state_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return L._seal_now_unlocked(state_file, key_dir=key_dir)


def _records(state_file: str):
    return L.read_records(state_file)[0]


def debts(state_file: str, lender: str = "", borrower: str = "") -> list:
    """按 `(lender, borrower)` 汇总未还债务；`quota_default` 视为核销。"""
    agg = {}
    for r in _records(state_file):
        if r.get("kind") not in (KIND_BORROW, KIND_REPAY, KIND_DEFAULT):
            continue
        l, b = str(r.get("lender") or ""), str(r.get("borrower") or "")
        if lender and l != lender:
            continue
        if borrower and b != borrower:
            continue
        key = (l, b)
        cur = agg.setdefault(key, {"lender": l, "borrower": b, "outstanding": 0})
        amt = int(r.get("amount") or 0)
        if r.get("kind") == KIND_BORROW:
            cur["outstanding"] += amt
        else:
            cur["outstanding"] = max(0, cur["outstanding"] - amt)
    return [v for v in agg.values() if v["outstanding"] > 0]


def status(state_file: str, sid: str = "") -> dict:
    """只读总览：账户表 + 未还债务；给 `sid` 时附该账户余额。"""
    data = gk_state._read_state(state_file)
    if "error" in data:
        return {"ok": False, "error": data["error"]}
    bank = _bank(data)
    out = {"ok": True, "accounts": bank["accounts"], "debts": debts(state_file)}
    if sid:
        out["account"] = _account(bank, sid)
    return out


def borrow(state_file: str, lender: str, borrower: str, amount: int,
           node: str = "", due: str = "", key_dir: str = "") -> dict:
    """借出：`amount ≤ floor(lender.remaining × 50%)`；零利率；记 `borrow`。"""
    lender, borrower = str(lender or "").strip(), str(borrower or "").strip()
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return {"ok": False, "error": "INVALID_AMOUNT"}
    if not lender or not borrower or lender == borrower:
        return {"ok": False, "error": "INVALID_PARTIES"}
    if amount <= 0:
        return {"ok": False, "error": "INVALID_AMOUNT"}
    with L._budget_lock(state_file):
        data = gk_state._read_state(state_file)
        if "error" in data:
            return {"ok": False, "error": data["error"]}
        bank = _bank(data)
        # P3-b 建户闸（2026-12-22）：本次 borrow 需要新建的 sid 数 + 现有账户数 > ACCOUNT_CAP
        # ⟹ 拒绝，要求先 `reclaim` 已结清账户。无自动回收（防把在途借据一起清掉）。
        existing = bank.get("accounts") or {}
        pending = [s for s in (lender, borrower) if s not in existing]
        if len(existing) + len(pending) > ACCOUNT_CAP:
            return {"ok": False, "error": "ACCOUNT_CAP_REACHED",
                    "cap": ACCOUNT_CAP, "accounts": len(existing),
                    "detail": "先 reclaim 已结清账户再建户（P3-b 上限）"}
        la, ba = _account(bank, lender), _account(bank, borrower)
        if ba["borrow_blocked"]:
            return {"ok": False, "error": "BORROW_BLOCKED",
                    "detail": "借方有未清违约记录 ⟹ 先 unblock"}
        cap = int(la["remaining"] * MAX_FRACTION)
        if cap < 1:
            return {"ok": False, "error": "NO_IDLE_CAPACITY", "cap": cap,
                    "remaining": la["remaining"]}
        if amount > cap:
            return {"ok": False, "error": "OVER_LIMIT", "cap": cap, "amount": amount}
        la["remaining"] -= amount
        la["lent"] += amount
        ba["max"] += amount
        ba["remaining"] += amount
        ba["borrowed"] += amount
        rec = {"ts": _now(), "kind": KIND_BORROW, "source": "quota_bank",
               "lender": lender, "borrower": borrower, "amount": amount,
               "node": str(node or ""), "due": str(due or ""),
               "borrow_id": "qb-" + uuid.uuid4().hex[:12]}
        w = gk_state._write_state(data, state_file)
        if not w.get("ok", False):
            return {"ok": False, "error": "STATE_WRITE_FAILED", "detail": w}
        sealed = _append(state_file, rec, key_dir=key_dir)
        if not sealed.get("ok", True):
            return {"ok": False, "error": "SEAL_FAILED", "detail": sealed}
        return {"ok": True, "borrow": rec, "lender": la, "borrower": ba}


def repay(state_file: str, lender: str, borrower: str, amount: int,
          repay_id: str, key_dir: str = "") -> dict:
    """归还：幂等（同一 `repay_id` 重放 ⟹ `duplicate:true`，不再扣减）。"""
    lender, borrower = str(lender or "").strip(), str(borrower or "").strip()
    repay_id = str(repay_id or "").strip()
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return {"ok": False, "error": "INVALID_AMOUNT"}
    if not lender or not borrower or lender == borrower or not repay_id:
        return {"ok": False, "error": "INVALID_PARTIES_OR_ID"}
    with L._budget_lock(state_file):
        for r in _records(state_file):
            if r.get("kind") == KIND_REPAY and r.get("repay_id") == repay_id:
                return {"ok": True, "duplicate": True, "repay": r}
        owed = next((d["outstanding"] for d in debts(state_file, lender, borrower)), 0)
        if amount <= 0:
            return {"ok": False, "error": "INVALID_AMOUNT"}
        if amount > owed:
            return {"ok": False, "error": "REPAY_EXCEEDS_DEBT", "outstanding": owed}
        data = gk_state._read_state(state_file)
        if "error" in data:
            return {"ok": False, "error": data["error"]}
        bank = _bank(data)
        la, ba = _account(bank, lender), _account(bank, borrower)
        ba["max"] = max(0, ba["max"] - amount)
        ba["remaining"] = max(0, min(ba["remaining"], ba["max"] - ba["used"]))
        ba["borrowed"] = max(0, ba["borrowed"] - amount)
        la["remaining"] += amount
        la["lent"] = max(0, la["lent"] - amount)
        rec = {"ts": _now(), "kind": KIND_REPAY, "source": "quota_bank",
               "lender": lender, "borrower": borrower, "amount": amount,
               "repay_id": repay_id}
        w = gk_state._write_state(data, state_file)
        if not w.get("ok", False):
            return {"ok": False, "error": "STATE_WRITE_FAILED", "detail": w}
        sealed = _append(state_file, rec, key_dir=key_dir)
        if not sealed.get("ok", True):
            return {"ok": False, "error": "SEAL_FAILED", "detail": sealed}
        return {"ok": True, "repay": rec, "lender": la, "borrower": ba}


def sweep(state_file: str, node: str, apply: bool = False, key_dir: str = "") -> dict:
    """逾期核销：`due` 非空且 != 当前 node 的未还 borrow ⟹ 违约（冻结 + 降 max）。"""
    node = str(node or "").strip()
    with L._budget_lock(state_file):
        data = gk_state._read_state(state_file)
        if "error" in data:
            return {"ok": False, "error": data["error"]}
        bank = _bank(data)
        open_b = {}
        for r in _records(state_file):
            if r.get("kind") == KIND_BORROW:
                open_b[r.get("borrow_id")] = r
            elif r.get("kind") in (KIND_REPAY, KIND_DEFAULT) and r.get("borrow_id") in open_b:
                open_b.pop(r.get("borrow_id"), None)
        overdue = [r for r in open_b.values()
                   if str(r.get("due") or "") and str(r.get("due")) != node]
        if not overdue:
            return {"ok": True, "overdue": [], "applied": False}
        if not apply:
            return {"ok": True, "overdue": overdue, "applied": False}
        for r in overdue:
            amt = int(r.get("amount") or 0)
            ba = _account(bank, str(r.get("borrower") or ""))
            ba["max"] = max(0, ba["max"] - amt)
            ba["remaining"] = max(0, min(ba["remaining"], ba["max"] - ba["used"]))
            ba["borrowed"] = max(0, ba["borrowed"] - amt)
            ba["defaulted"] += amt
            ba["borrow_blocked"] = True
        recs = [{"ts": _now(), "kind": KIND_DEFAULT, "source": "quota_bank",
                 "lender": r.get("lender"), "borrower": r.get("borrower"),
                 "amount": int(r.get("amount") or 0),
                 "borrow_id": r.get("borrow_id"), "node": node} for r in overdue]
        w = gk_state._write_state(data, state_file)
        if not w.get("ok", False):
            return {"ok": False, "error": "STATE_WRITE_FAILED", "detail": w}
        for rec in recs:
            sealed = _append(state_file, rec, key_dir=key_dir)
            if not sealed.get("ok", True):
                return {"ok": False, "error": "SEAL_FAILED", "detail": sealed}
        return {"ok": True, "defaults": recs, "applied": True}


def unblock(state_file: str, sid: str, operator: str, reason: str,
            key_dir: str = "") -> dict:
    """人工解冻（必须可追责：operator + reason 均必填）。"""
    sid = str(sid or "").strip()
    operator, reason = str(operator or "").strip(), str(reason or "").strip()
    if not sid or not operator or not reason:
        return {"ok": False, "error": "UNBLOCK_ARGS_REQUIRED"}
    with L._budget_lock(state_file):
        data = gk_state._read_state(state_file)
        if "error" in data:
            return {"ok": False, "error": data["error"]}
        acc = _account(_bank(data), sid)
        acc["borrow_blocked"] = False
        rec = {"ts": _now(), "kind": KIND_UNBLOCK, "source": "quota_bank",
               "sid": sid, "operator": operator, "reason": reason}
        w = gk_state._write_state(data, state_file)
        if not w.get("ok", False):
            return {"ok": False, "error": "STATE_WRITE_FAILED", "detail": w}
        sealed = _append(state_file, rec, key_dir=key_dir)
        if not sealed.get("ok", True):
            return {"ok": False, "error": "SEAL_FAILED", "detail": sealed}
        return {"ok": True, "unblock": rec, "account": acc}


def reclaim(state_file: str, sid: str, operator: str, reason: str,
            key_dir: str = "") -> dict:
    """回收已结清账户（P3-b：operator+reason 必填；有未清借/贷 ⟹ 拒绝）。"""
    sid = str(sid or "").strip()
    operator, reason = str(operator or "").strip(), str(reason or "").strip()
    if not sid or not operator or not reason:
        return {"ok": False, "error": "RECLAIM_ARGS_REQUIRED"}
    with L._budget_lock(state_file):
        data = gk_state._read_state(state_file)
        if "error" in data:
            return {"ok": False, "error": data["error"]}
        bank = _bank(data)
        raw = (bank.get("accounts") or {}).get(sid)
        if raw is None:
            return {"ok": False, "error": "ACCOUNT_NOT_FOUND"}
        acc = _account(bank, sid)
        if acc["borrowed"] > 0 or acc["lent"] > 0:
            return {"ok": False, "error": "OUTSTANDING_DEBT", "account": acc}
        before = dict(acc)
        bank["accounts"].pop(sid, None)
        rec = {"ts": _now(), "kind": "quota_reclaim", "source": "quota_bank",
               "sid": sid, "operator": operator, "reason": reason,
               "reclaimed": before}
        w = gk_state._write_state(data, state_file)
        if not w.get("ok", False):
            return {"ok": False, "error": "STATE_WRITE_FAILED", "detail": w}
        sealed = _append(state_file, rec, key_dir=key_dir)
        if not sealed.get("ok", True):
            return {"ok": False, "error": "SEAL_FAILED", "detail": sealed}
        return {"ok": True, "reclaim": rec, "accounts": len(bank["accounts"]),
                "cap": ACCOUNT_CAP}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="额度银行借贷（P3 最小实现）")
    ap.add_argument("cmd", choices=("status", "borrow", "repay", "sweep", "unblock", "reclaim"))
    ap.add_argument("--state", required=True)
    ap.add_argument("--lender", default="")
    ap.add_argument("--borrower", default="")
    ap.add_argument("--amount", type=int, default=0)
    ap.add_argument("--node", default="")
    ap.add_argument("--due", default="")
    ap.add_argument("--repay-id", default="")
    ap.add_argument("--sid", default="")
    ap.add_argument("--operator", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        out = status(a.state, sid=a.sid)
    elif a.cmd == "borrow":
        out = borrow(a.state, a.lender, a.borrower, a.amount, node=a.node, due=a.due)
    elif a.cmd == "repay":
        out = repay(a.state, a.lender, a.borrower, a.amount, a.repay_id)
    elif a.cmd == "sweep":
        out = sweep(a.state, a.node, apply=a.apply)
    elif a.cmd == "reclaim":
        out = reclaim(a.state, a.sid, a.operator, a.reason)
    else:
        out = unblock(a.state, a.sid, a.operator, a.reason)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
