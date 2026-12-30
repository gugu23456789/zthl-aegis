#!/usr/bin/env python3
"""test_gk_state_binding.py — `set-binding`（worktree+branch 原子绑定 + 属主校验）契约臂。

红先对照（2026-12-23，ECC-CB6714E69884）：`set-binding` / `cmd_set_binding` 落地前本模块
`getattr` 即失败（6 臂全红）。

病象回顾：两个绑定键由两次 `set-top` 分别加锁写 ⟹ 并发会话交错落成
「worktree=别人槽 + branch=我的分支」的混合对，下游 Gate 3/4 按错树判权。
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gk_state_patch as SP  # noqa: E402
import gk_state  # noqa: E402
import gk_worktree_owner as OWN  # noqa: E402


def _state(tmp_path):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"worktree": "/old/wt", "branch": "old-branch",
                             "gate_data": {}}), encoding="utf-8")
    return str(p)


def _read(p):
    """读**权威态**（checkpoint + WAL replay）—— 直接 `json.load` 文件会看不到刚写的 WAL。"""
    return gk_state._read_state(p)


@pytest.fixture()
def owner_allow(monkeypatch):
    monkeypatch.setattr(OWN, "check", lambda *a, **k: {"decision": "allow", "reason": "owned"})
    monkeypatch.setattr(OWN, "caller_identities", lambda *a, **k: ["sid-1"])


@pytest.fixture()
def owner_deny(monkeypatch):
    monkeypatch.setattr(OWN, "check",
                        lambda *a, **k: {"decision": "deny", "reason": "other_session"})
    monkeypatch.setattr(OWN, "caller_identities", lambda *a, **k: ["sid-1"])


class TestAtomicBinding:
    def test_both_keys_in_one_transaction(self, tmp_path, owner_allow, monkeypatch):
        calls = []
        orig = SP.update_state

        def _counting(state, fn, *a, **k):
            calls.append(1)
            return orig(state, fn, *a, **k)

        monkeypatch.setattr(SP, "update_state", _counting)
        p = _state(tmp_path)
        out = SP.cmd_set_binding(p, "/new/wt", "new-branch")
        assert out["ok"] is True and out["worktree"] == "/new/wt"
        assert len(calls) == 1, "必须单事务写两键（两次锁窗口 = 并发混合对的根因）"
        st = _read(p)
        assert (st["worktree"], st["branch"]) == ("/new/wt", "new-branch")

    def test_empty_branch_keeps_old(self, tmp_path, owner_allow):
        p = _state(tmp_path)
        out = SP.cmd_set_binding(p, "/new/wt", "")
        assert out["ok"] is True
        st = _read(p)
        assert st["worktree"] == "/new/wt" and st["branch"] == "old-branch"


class TestOwnerGate:
    def test_foreign_worktree_refused(self, tmp_path, owner_deny):
        p = _state(tmp_path)
        before = _read(p)
        out = SP.cmd_set_binding(p, "/other/slot-0", "my-branch")
        assert out["ok"] is False and out["error"] == "BINDING_OWNER_MISMATCH"
        assert _read(p) == before, "拒绝时不得落盘"

    def test_force_overrides(self, tmp_path, owner_deny):
        p = _state(tmp_path)
        out = SP.cmd_set_binding(p, "/other/slot-0", "my-branch", force=True)
        assert out["ok"] is True and out["forced"] is True
        assert _read(p)["worktree"] == "/other/slot-0"

    def test_owner_check_unavailable_is_fail_open_but_marked(self, tmp_path, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError("owner module down")

        monkeypatch.setattr(OWN, "check", _boom)
        p = _state(tmp_path)
        out = SP.cmd_set_binding(p, "/any/wt", "b")
        assert out["ok"] is True and out["owner_check"] == "unavailable"

    def test_empty_worktree_rejected(self, tmp_path):
        out = SP.cmd_set_binding(_state(tmp_path), "", "b")
        assert out["ok"] is False

    def test_set_top_binding_is_denied(self, tmp_path):
        """2026-12-23 收口：绑定键不再经 `set-top` 写（告警 → **拒写**），state 逐字不变。"""
        p = _state(tmp_path)
        before = _read(p)
        for key, val in (("worktree", '"/single/wt"'), ("branch", '"feature/x"')):
            out = SP.cmd_set_top(p, key, val)
            assert out["ok"] is False, out
            assert out.get("error") == "SET_TOP_BINDING_DENIED", out
            assert "set-binding" in (out.get("hint") or ""), out
        assert _read(p) == before, "拒写仍改了 state（fail-closed 被破坏）"
