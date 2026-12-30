"""test_gk_sdk_propose.py — propose 级三动词（S3，2026-12-22）

锁三条：
  ① 三动词响应全部过 schema（tier=propose）；
  ② `release.preflight` 与 `run_all()` 对拍；`chain.plan` 空步骤可返回（不抛）；
  ③ **只读不变量**：调用前后 state 的 mtime + sha256 不变；`key.rotate.propose`
     显式 `GATE_REQUIRED`（禁静默占位）。
"""
import hashlib
import json
import os

import pytest

import gk_sdk
import gk_sdk_schema as S


def _state(tmp_path):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")
    return str(p)


def _digest(p):
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return (round(os.path.getmtime(p), 6), h)


class TestEnvelopes:
    def test_three_propose_verbs_validate(self, tmp_path):
        c = gk_sdk.Client(state_file=_state(tmp_path), repo=".")
        for env in (c.release_preflight(), c.key_rotate_propose(), c.chain_plan("demo")):
            assert S.validate(env["verb"], env)["ok"], env


class TestParity:
    def test_release_preflight_matches_run_all(self):
        import gk_release_preflight as rp
        env = gk_sdk.Client(repo=".").release_preflight()
        assert env["ok"]
        # run_all 含时间相关字段 ⟹ 对拍**检查项 id 序列**（稳定面），不对拍整 dict。
        want = rp.run_all()
        assert [c.get("id") for c in env["data"]["result"].get("checks", [])] == \
               [c.get("id") for c in want.get("checks", [])]

    def test_chain_plan_empty_steps(self):
        env = gk_sdk.Client(repo=".").chain_plan("demo", [])
        assert S.validate("chain.plan", env)["ok"], env

    def test_key_rotate_explicit_gate_required(self):
        env = gk_sdk.Client(repo=".").key_rotate_propose()
        assert env["ok"] is False and env["error"] == "GATE_REQUIRED"


class TestReadOnly:
    def test_state_untouched(self, tmp_path):
        st = _state(tmp_path)
        before = _digest(st)
        c = gk_sdk.Client(state_file=st, repo=".")
        c.release_preflight()
        c.key_rotate_propose()
        c.chain_plan("demo", [])
        assert _digest(st) == before, "propose 级调用不得改 state（mtime/hash 均须不变）"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
