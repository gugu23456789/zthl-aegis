"""test_gk_sdk_limits.py — 类型/枚举 + 超时/资源上限（S1 回补，2026-12-22）

锁四条：
  ① 封套类型与模式：ok 非布尔、evidence_id 非 16 hex ⟹ INVALID_REQUEST；
  ② data/request 类型：findings 非数组、path 非字符串、steps 非数组 ⟹ INVALID_REQUEST；
  ③ 超时：极小 timeout ⟹ TIMEOUT（协作式，返回后判定）；
  ④ 资源上限：max_items 越界 ⟹ RESOURCE_LIMIT；负值 ⟹ INVALID_REQUEST。
"""
import json

import pytest

import gk_sdk
import gk_sdk_schema as S


def _state(tmp_path):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")
    return str(p)


def test_envelope_types():
    bad = {"ok": "yes", "verb": "state.get", "tier": "read", "data": None,
           "error": None, "evidence_id": "e" * 16, "request_id": "r"}
    assert S.validate("state.get", bad)["error"] == "INVALID_REQUEST"
    bad["ok"] = True
    bad["evidence_id"] = "ZZZ"
    assert S.validate("state.get", bad)["error"] == "INVALID_REQUEST"
    bad["evidence_id"] = "e" * 16
    bad["data"] = {}
    assert S.validate("state.get", bad)["error"] == "INVALID_REQUEST"  # data 缺 value


def test_data_and_request_types():
    bad = {"ok": True, "verb": "finding.list", "tier": "read",
           "data": {"findings": {}}, "error": None,
           "evidence_id": "e" * 16, "request_id": "r"}
    assert S.validate("finding.list", bad)["error"] == "INVALID_REQUEST"
    assert S.validate_request("state.get", {"path": 1})["error"] == "INVALID_REQUEST"
    assert S.validate_request("chain.plan", {"name": "x", "steps": "a"})["error"] == "INVALID_REQUEST"


def test_timeout_is_cooperative(tmp_path):
    c = gk_sdk.Client(state_file=_state(tmp_path), repo=".", timeout=1e-9)
    env = c.state_get("gate_data.k")
    assert env["ok"] is False and env["error"] == "TIMEOUT"
    assert S.validate("state.get", env)["ok"]


def test_resource_limit(tmp_path, monkeypatch):
    import gk_finding
    monkeypatch.setattr(gk_finding, "load_findings_union", lambda st: [{"id": i} for i in range(5)])
    c = gk_sdk.Client(state_file=_state(tmp_path), repo=".", max_items=2)
    env = c.finding_list()
    assert env["ok"] is False and env["error"] == "RESOURCE_LIMIT"
    neg = gk_sdk.Client(state_file=_state(tmp_path), repo=".", max_items=-1)
    assert neg.finding_list()["error"] == "INVALID_REQUEST"


def test_normal_still_passes(tmp_path):
    c = gk_sdk.Client(state_file=_state(tmp_path), repo=".", timeout=60)
    assert S.validate("state.get", c.state_get("gate_data.k"))["ok"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
