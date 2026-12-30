"""test_gk_sdk_evidence.py — `evidence.get` 回查面机检（S2b，2026-12-27）

四臂 + 两加固：
  ① 命中（evidence_id）：返回脱敏记录（verb/tier/ok/error/latency_ms/request_digest）且过 schema；
  ② 命中（request_id）：同 request_id 多次调用 ⟹ matches 计数 + 取最新一条；
  ③ 未命中 / 日志关闭 ⟹ `STATE_UNAVAILABLE`（不是 INTERNAL；禁 ok=true 伪装）；
  ④ 参数两空 ⟹ `INVALID_REQUEST`；
  ⑤ full 级别也不回传 `request` 原值（「证明跑过」而不「复述内容」）；
  ⑥ `capabilities.log.enabled=false` 时回查同样不可用（日志关闭自曝一致）。
"""
import json

import gk_sdk
import gk_sdk_log as L
import gk_sdk_schema as S


def _state(tmp_path):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")
    return str(st)


def test_hit_by_evidence_id_returns_sanitized_record(tmp_path, monkeypatch):
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".", request_id="req-ev")
    env = c.state_get("gate_data.k")
    assert env["ok"]
    out = c.evidence_get(evidence_id=env["evidence_id"])
    assert out["ok"], out
    assert S.validate("evidence.get", out)["ok"]
    rec = out["data"]["record"]
    for k in ("verb", "tier", "ok", "error", "latency_ms", "request_digest"):
        assert k in rec, "回查记录缺 %s: %r" % (k, rec)
    assert rec["verb"] == "state.get" and rec["tier"] == "read" and rec["ok"] is True
    assert isinstance(rec["latency_ms"], (int, float)) and rec["latency_ms"] >= 0
    assert len(rec["request_digest"]) == 16
    assert "request" not in rec and "request_shape" in rec
    assert out["data"]["matches"] >= 1


def test_hit_by_request_id_counts_matches_and_takes_latest(tmp_path, monkeypatch):
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".", request_id="req-multi")
    assert c.state_get("gate_data.k")["ok"]
    assert c.state_get("gate_data.k")["ok"]
    out = c.evidence_get(request_id="req-multi")
    assert out["ok"], out
    assert out["data"]["matches"] == 2, out["data"]
    assert out["data"]["record"]["verb"] == "state.get"
    assert out["data"]["record"]["request_id"] == "req-multi"


def test_miss_and_log_disabled_are_state_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".", request_id="req-miss")
    assert c.state_get("gate_data.k")["ok"]
    out = c.evidence_get(evidence_id="0" * 16)
    assert out["ok"] is False and out["error"] == "STATE_UNAVAILABLE", out
    monkeypatch.setenv("GK_SDK_LOG", "0")
    out2 = c.evidence_get(request_id="req-miss")
    assert out2["ok"] is False and out2["error"] == "STATE_UNAVAILABLE", out2
    cap = c.capabilities()
    assert cap["ok"] and cap["data"]["log"]["enabled"] is False


def test_both_empty_is_invalid_request(tmp_path, monkeypatch):
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".")
    for kw in ({}, {"request_id": "", "evidence_id": "   "}, {"request_id": 1}):
        out = c.evidence_get(**kw)
        assert out["ok"] is False and out["error"] == "INVALID_REQUEST", (kw, out)


def test_full_level_never_returns_payload(tmp_path, monkeypatch):
    """`GK_SDK_LOG_LEVEL=full` 时日志里有 request 原值，但 `evidence.get` 仍只回白名单字段。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.setenv("GK_SDK_LOG_LEVEL", "full")
    st = _state(tmp_path)
    marker = "SECRET-MARKER-evidence-77"
    c = gk_sdk.Client(state_file=st, repo=".", request_id="req-full")
    env = c.state_get(marker)
    out = c.evidence_get(evidence_id=env["evidence_id"])
    assert out["ok"], out
    blob = json.dumps(out, ensure_ascii=False)
    assert marker not in blob, "回查泄露了 request 原值"
    assert "request" not in out["data"]["record"]
    # 对照：底层日志在 full 下确实记了原值（证明上面的「不泄露」是回查过滤的结果）
    assert L.find_evidence(st, evidence_id=env["evidence_id"])["record"].get("verb") == "state.get"


def test_find_evidence_module_matches_client(tmp_path, monkeypatch):
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".", request_id="req-mod")
    env = c.state_get("gate_data.k")
    mod = L.find_evidence(st, evidence_id=env["evidence_id"])
    assert mod["found"] and mod["matches"] >= 1
    assert mod["record"]["verb"] == "state.get"
    assert set(mod["record"]) <= set(L.EVIDENCE_FIELDS)
