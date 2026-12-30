"""test_gk_sdk_log.py — SDK 调用审计 sidecar 机检（P7 / S2c，2026-12-27）

钉住（五臂 + 维护 + 体检）：
  ① 默认写：每次动词调用落一条，字段集齐（RECORD_FIELDS），caller/latency 有值；
  ② 错误也写：`_err` 路径（如 STATE_UNAVAILABLE）同样落盘，ok=false + error 码；
  ③ 关得掉：`GK_SDK_LOG=0` / `GK_SDK_LOG_LEVEL=off` ⟹ 不写；capabilities 自曝 enabled=false；
  ④ 脱敏：digest 级别不落明文（request 里的 marker 不出现在日志文本），只留形状；
  ⑤ 轮转阈值精确：恰好 max_lines 行不轮转；多一行 ⟹ 旧行进归档、主文件留一半；
  ⑥ 归档按段丢弃（超龄 + 超行数）；体检缺日志 PASS / 坏行 FAIL；CLI `check` rc 与 JSON。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import gk_sdk
import gk_sdk_log as L
import gk_sdk_schema as S
import gk_self_check as SC

HERE = Path(__file__).resolve().parent


def _state(tmp_path):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")
    return str(st)


def _lines(st):
    p = L.log_path(st)
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_default_writes_record_with_all_fields(tmp_path, monkeypatch):
    """① 默认写 + 字段齐（七字段以上全在）；latency 有值、caller 是调用方文件名。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    env = gk_sdk.Client(state_file=st, repo=".", request_id="req-1").state_get("gate_data.k")
    assert env["ok"]
    recs = _lines(st)
    assert len(recs) == 1, recs
    r = recs[0]
    for k in L.RECORD_FIELDS:
        assert k in r, "缺记录字段 %s: %r" % (k, r)
    assert r["verb"] == "state.get" and r["tier"] == "read" and r["ok"] is True
    assert r["error"] is None
    assert r["evidence_id"] == env["evidence_id"]
    assert r["request_id"] == "req-1"
    assert len(r["request_digest"]) == 16
    assert r["request_shape"].get("path") == "str:11"
    assert isinstance(r["latency_ms"], (int, float)) and r["latency_ms"] >= 0
    assert r["caller"].endswith("test_gk_sdk_log.py"), r["caller"]
    assert r["pid"] == os.getpid()
    assert r["sdk_version"] == "gk-sdk/1"


def test_error_path_is_logged(tmp_path, monkeypatch):
    """② `_err` 路径也写：ok=false + 固定错误码，evidence_id 对得上。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = str(tmp_path / "missing.state")
    with open(st, "w", encoding="utf-8") as fh:
        fh.write("{not-json")
    env = gk_sdk.Client(state_file=st, repo=".").state_get("gate_data.k")
    assert env["ok"] is False and env["error"]
    recs = _lines(st)
    assert recs, "错误调用也必须留痕"
    last = recs[-1]
    assert last["ok"] is False and last["error"] == env["error"]
    assert last["evidence_id"] == env["evidence_id"]


def test_disabled_by_env_and_capabilities_self_report(tmp_path, monkeypatch):
    """③ `GK_SDK_LOG=0` ⟹ 不写；capabilities 必须自曝 log.enabled=false（禁静默关闭）。"""
    monkeypatch.setenv("GK_SDK_LOG", "0")
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".")
    assert c.state_get("gate_data.k")["ok"]
    assert not L.log_path(st).exists(), "GK_SDK_LOG=0 仍写了日志"
    cap = c.capabilities()
    assert cap["ok"] and S.validate("capabilities", cap)["ok"]
    assert cap["data"]["log"]["enabled"] is False
    assert cap["data"]["log"]["level"] == "digest"
    assert not L.log_path(st).exists()


def test_level_off_disables_and_full_keeps_request(tmp_path, monkeypatch):
    """③b `GK_SDK_LOG_LEVEL=off` 不写；`full` 才记 request 原值（opt-in）。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.setenv("GK_SDK_LOG_LEVEL", "off")
    st = _state(tmp_path)
    c = gk_sdk.Client(state_file=st, repo=".")
    c.state_get("gate_data.k")
    assert not L.log_path(st).exists()
    monkeypatch.setenv("GK_SDK_LOG_LEVEL", "full")
    c.state_get("gate_data.k")
    recs = _lines(st)
    assert recs and recs[-1].get("request") == {"path": "gate_data.k"}


def test_digest_level_has_no_plaintext(tmp_path, monkeypatch):
    """④ digest 级别：marker 不出现在日志文本里，只留 digest + shape。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.setenv("GK_SDK_LOG_LEVEL", "digest")
    st = _state(tmp_path)
    secret = "SECRET-MARKER-9f3a7c"
    gk_sdk.Client(state_file=st, repo=".").state_get(secret)
    raw = L.log_path(st).read_text(encoding="utf-8")
    assert secret not in raw, "digest 级别泄露了明文"
    rec = json.loads(raw.splitlines()[-1])
    assert rec["request_digest"] and secret not in rec["request_digest"]
    assert rec["request_shape"]["path"] == "str:%d" % len(secret)


def test_rotation_threshold_exact(tmp_path):
    """⑤ 恰好 max_lines 行不轮转；多一行 ⟹ 旧行进归档、主文件留 keep（默认一半）。"""
    st = _state(tmp_path)
    for _ in range(4):
        L.record(st, verb="x", tier="read", ok=True, latency_ms=1)
    r0 = L.rotate_sdk_log(st, max_lines=4, keep=2)
    assert r0["archived"] == 0 and r0["kept"] == 4
    L.record(st, verb="x", tier="read", ok=True, latency_ms=1)
    r1 = L.rotate_sdk_log(st, max_lines=4, keep=2)
    assert r1["archived"] == 3 and r1["kept"] == 2
    arch = [json.loads(x) for x in
            L.archive_path(st).read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(arch) == 3 and len(_lines(st)) == 2


def test_purge_drops_oldest_prefix_by_age_and_cap(tmp_path):
    """⑥ 归档按段丢最旧前缀：超龄头部 + 超 max_lines 头部；保留最后一条最新记录。"""
    st = _state(tmp_path)
    now = 1_800_000_000.0

    def line(ts):
        return json.dumps({"ts_epoch": ts, "verb": "x"})

    ap = L.archive_path(st)
    ap.write_text("\n".join([line(now - 200 * 86400), line(now - 100 * 86400),
                             line(now - 10 * 86400), line(now)]) + "\n", encoding="utf-8")
    out = L.purge_sdk_log_archive(st, max_age_days=90, max_lines=100, now=now)
    assert out["dropped"] == 2 and out["kept"] == 2, out
    left = [json.loads(x)["ts_epoch"] for x in
            ap.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert left == [now - 10 * 86400, now], left
    out2 = L.purge_sdk_log_archive(st, max_age_days=9999, max_lines=1, now=now)
    assert out2["dropped"] == 1 and out2["kept"] == 1, out2


def test_self_check_and_cli_check(tmp_path, monkeypatch):
    """体检单源：缺日志 PASS；正常 PASS；坏行 FAIL；CLI `check` 与之一致。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    r = SC.check_sdk_log(st)
    assert r["status"] == "PASS", r
    L.record(st, verb="x", tier="read", ok=True)
    assert SC.check_sdk_log(st)["status"] == "PASS"
    with open(L.log_path(st), "a", encoding="utf-8") as fh:
        fh.write("{not json}\n")
    assert SC.check_sdk_log(st)["status"] == "FAIL"
    p = subprocess.run([sys.executable, str(HERE / "gk_sdk_log.py"), "check",
                        "--state", st, "--json"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 1, (p.stdout, p.stderr)
    data = json.loads(p.stdout)
    assert data["status"] == "FAIL" and data["bad_lines"] == 1


def test_capabilities_reports_log_status_when_enabled(tmp_path, monkeypatch):
    """③ 的正面：默认开时 capabilities.log = {enabled:true, level:digest, path:...}。"""
    monkeypatch.delenv("GK_SDK_LOG", raising=False)
    monkeypatch.delenv("GK_SDK_LOG_LEVEL", raising=False)
    st = _state(tmp_path)
    cap = gk_sdk.Client(state_file=st, repo=".").capabilities()
    assert cap["ok"] and S.validate("capabilities", cap)["ok"]
    log = cap["data"]["log"]
    assert log["enabled"] is True and log["level"] == "digest"
    assert log["path"].endswith(".sdk-log.jsonl")
    # capabilities 自己也是一次调用 ⟹ 也留一条
    recs = _lines(st)
    assert recs and recs[-1]["verb"] == "capabilities"
