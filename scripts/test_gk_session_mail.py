#!/usr/bin/env python3
"""gk_session_mail（会话间 mailbox）红先臂集（2026-12-23 · 方案 B）。"""
import io
import json
import os
import sys
import contextlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_session_mail as M  # noqa: E402


def _st(tmp_path):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"gate_data": {}}), encoding="utf-8")
    return str(p)


def test_post_only_target_sees_it_and_atomic(tmp_path):
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "sid-b", "question", "hello", thread="t1", now=1000.0)
    assert r["ok"] and r["id"].startswith("m-"), r
    assert len(M.inbox(st, "sid-b", now=1001.0)) == 1
    assert M.inbox(st, "sid-a", now=1001.0) == []
    # 原子落盘：不留 .tmp 残留
    for p in tmp_path.rglob("*"):
        assert not p.name.endswith(".tmp"), p


def test_all_messages_lists_live_boxes_dedup_and_skips_expired(tmp_path):
    st = _st(tmp_path)
    a = M.post(st, "sid-a", "sid-b", "question", "q1", now=1000.0)
    b = M.post(st, "sid-a", "*", "notice", "n1", now=1001.0)
    M.post(st, "sid-a", "sid-b", "question", "old", ttl_s=1, now=10.0)
    got = M.all_messages(st, now=1002.0)
    assert [m["id"] for m in got] == [a["id"], b["id"]], got


def test_broadcast_seen_by_all_and_ack_is_per_session(tmp_path):
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "*", "notice", "slot-0 released", now=1000.0)
    assert len(M.inbox(st, "sid-a", now=1001.0)) == 1
    assert len(M.inbox(st, "sid-b", now=1001.0)) == 1
    a = M.ack(st, "sid-a", r["id"])
    assert a["ok"], a
    assert M.inbox(st, "sid-a", now=1001.0) == [], "ack 后本会话不应再看到"
    assert len(M.inbox(st, "sid-b", now=1001.0)) == 1, "他会话的广播不受影响"
    a2 = M.ack(st, "sid-b", "m-nonexistent")
    assert a2["ok"] is False and a2["reason"] == "not_found", a2


def test_ttl_expiry_and_sweep_archives(tmp_path):
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "sid-b", "notice", "short lived", ttl_s=10, now=1000.0)
    assert len(M.inbox(st, "sid-b", now=1009.0)) == 1
    assert M.inbox(st, "sid-b", now=1011.0) == [], "过期应不可见"
    sw = M.sweep(st, now=1011.0)
    assert sw["expired"] == 1, sw
    exp = tmp_path / "_mail" / "_expired" / "sid-b" / (r["id"] + ".json")
    assert exp.is_file(), "过期消息应归档到 _expired（可审计）"
    assert M.inbox(st, "sid-b", now=1001.0) == []


def test_capacity_cap_drops_oldest_and_logs(tmp_path):
    st = _st(tmp_path)
    ids = []
    for i in range(5):
        ids.append(M.post(st, "sid-a", "sid-c", "notice", "msg %d" % i,
                          now=1000.0 + i)["id"])
    sw = M.sweep(st, now=1010.0, max_per_inbox=2)
    assert sw["dropped"] == 3, sw
    left = [m["id"] for m in M.inbox(st, "sid-c", now=1010.0)]
    assert left == ids[-2:], "应保留最新 2 条"
    log = tmp_path / "_mail" / "sid-c" / "dropped.log"
    assert log.is_file()
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines) == 3 and all(x.get("reason") == "capacity" for x in lines), lines


def test_bad_params_fail_loud(tmp_path):
    st = _st(tmp_path)
    for bad in ("../escape", "a/b", "", "x" * 200):
        try:
            M.post(st, "sid-a", bad, "notice", "x")
            raise AssertionError("应拒绝非法 --to %r" % bad)
        except M.MailError:
            pass
    try:
        M.post(st, "sid-a", "sid-b", "bogus", "x")
        raise AssertionError("应拒绝非法 type")
    except M.MailError:
        pass
    try:
        M.post(st, "sid-a", "sid-b", "notice", "   ")
        raise AssertionError("应拒绝空 body")
    except M.MailError:
        pass


def test_cli_roundtrip_post_inbox_ack(tmp_path):
    st = _st(tmp_path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["post", st, "--from", "sid-a", "--to", "sid-b",
                     "--type", "question", "--body", "ready?", "--thread", "iso"])
    assert rc == 0, buf.getvalue()
    mid = json.loads(buf.getvalue())["id"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["inbox", st, "--sid", "sid-b"])
    assert rc == 0
    rows = json.loads(buf.getvalue())["messages"]
    assert [m["id"] for m in rows] == [mid] and rows[0]["body"] == "ready?"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["ack", st, "--sid", "sid-b", "--id", mid])
    assert rc == 0 and json.loads(buf.getvalue())["ok"] is True
    assert M.inbox(st, "sid-b") == []


def test_body_size_limit_counts_bytes(tmp_path):
    """正文上限按 UTF-8 字节计；被拒时不落盘。"""
    st = _st(tmp_path)
    assert M.post(st, "sid-a", "sid-b", "notice", "a" * M.MAIL_BODY_MAX, now=1000.0)["ok"]
    try:
        M.post(st, "sid-a", "sid-b", "notice", "a" * (M.MAIL_BODY_MAX + 1), now=1000.1)
        raise AssertionError("应拒绝超限 body")
    except M.MailError:
        pass
    try:
        M.post(st, "sid-a", "sid-b", "notice", "汉" * (M.MAIL_BODY_MAX // 2 + 10), now=1000.2)
        raise AssertionError("多字节字符应按字节计")
    except M.MailError:
        pass
    assert len(list((tmp_path / "_mail" / "sid-b").glob("*.json"))) == 1, "被拒的消息不得落盘"


def test_envelope_compact_schema_ref_digest(tmp_path):
    """信封：紧凑 JSON + schema + 指针字段（长内容不搬全文）。"""
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "sid-b", "claim", "claim registry lock", thread="t-plan",
               ref="docs/plans/x.md@c1044652#L12-L30", digest="sha256:abc", now=1000.0)
    raw = Path(r["path"]).read_text(encoding="utf-8")
    assert "\n" not in raw, "紧凑 JSON 不应有换行"
    m = json.loads(raw)
    assert m["schema"] == "gk-mail/1"
    assert m["ref"].endswith("#L12-L30") and m["digest"] == "sha256:abc"
    assert m["auth"]["alg"] == "hmac-sha256" and m["auth"]["sid"] == "sid-a"


def test_from_verified_true_tampered_and_spoofed(tmp_path):
    """发送方校验：正常 true；篡改/冒名 false，但仍可读（不拒收）。"""
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "sid-b", "notice", "hi", now=1000.0)
    assert M.inbox(st, "sid-b", now=1001.0)[0]["from_verified"] is True

    p = Path(r["path"])
    m = json.loads(p.read_text(encoding="utf-8"))
    m["body"] = "tampered"
    p.write_text(json.dumps(m, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    rows = M.inbox(st, "sid-b", now=1001.0)
    assert rows and rows[0]["from_verified"] is False, "篡改后应判 false"

    other = M.post(st, "sid-c", "sid-b", "notice", "spoof", now=1002.0)
    p2 = Path(other["path"])
    m2 = json.loads(p2.read_text(encoding="utf-8"))
    m2["from"] = "sid-a"
    p2.write_text(json.dumps(m2, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    spoof = [x for x in M.inbox(st, "sid-b", now=1003.0) if x["id"] == other["id"]][0]
    assert spoof["from_verified"] is False, "改 from 后 auth.sid 不匹配应判 false"


def test_broadcast_has_separate_cap(tmp_path):
    """广播箱走独立配额，不占用普通收件箱上限。"""
    st = _st(tmp_path)
    for i in range(4):
        M.post(st, "sid-a", "*", "notice", "b%d" % i, now=1000.0 + i)
    M.post(st, "sid-a", "sid-b", "notice", "m1", now=1000.0)
    M.post(st, "sid-a", "sid-b", "notice", "m2", now=1001.0)
    sw = M.sweep(st, now=1010.0, max_per_inbox=2, max_broadcast=3)
    assert sw["dropped"] == 1, sw
    assert len(list((tmp_path / "_mail" / "_broadcast").glob("*.json"))) == 3
    assert len(list((tmp_path / "_mail" / "sid-b").glob("*.json"))) == 2
    log = tmp_path / "_mail" / "_broadcast" / "dropped.log"
    reasons = [json.loads(x)["reason"] for x in log.read_text(encoding="utf-8").splitlines() if x]
    assert reasons == ["broadcast_capacity"], reasons


def test_sweep_drops_oversized_legacy(tmp_path):
    """历史脏消息（超新上限）由 sweep 兜底清除并留痕。"""
    st = _st(tmp_path)
    r = M.post(st, "sid-a", "sid-b", "notice", "ok", now=1000.0)
    p = Path(r["path"])
    m = json.loads(p.read_text(encoding="utf-8"))
    m["body"] = "y" * (M.MAIL_BODY_MAX + 10)
    p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    sw = M.sweep(st, now=1010.0)
    assert sw["oversized"] == 1, sw
    assert not p.exists()


def test_peers_lists_boxes_with_unread(tmp_path):
    """peers：只读列出有箱的 sid 与未读数。"""
    st = _st(tmp_path)
    M.post(st, "sid-a", "sid-b", "notice", "hi", now=1000.0)
    M.post(st, "sid-a", "*", "notice", "all", now=1001.0)
    rows = {x["sid"]: x for x in M.peers(st, now=1002.0)}
    assert rows["sid-b"]["unread"] == 1
    assert rows["*"]["unread"] == 1
    assert rows["sid-b"]["last_ts"].endswith("Z")


def test_cli_peers_and_ref_roundtrip(tmp_path):
    """CLI：peers 子命令与 --ref/--digest 透传。"""
    st = _st(tmp_path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["post", st, "--from", "sid-a", "--to", "sid-b", "--type", "claim",
                     "--body", "claim lock", "--ref", "docs/plans/x.md#L1-L2",
                     "--digest", "sha256:zz"])
    assert rc == 0, buf.getvalue()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["peers", st])
    assert rc == 0
    got = json.loads(buf.getvalue())["peers"]
    assert got[0]["sid"] == "sid-b" and got[0]["unread"] == 1
    msg = M.inbox(st, "sid-b")[0]
    assert msg["ref"] == "docs/plans/x.md#L1-L2" and msg["digest"] == "sha256:zz"


# ── 投递追踪 track + 回执 ack --receipt（2026-12-24，ECC-6DF22F4E5753）─────────

def test_track_reports_delivered_acked_expired(tmp_path):
    """三态：未读=delivered、已读=acked（带首次已读时间）、过期未读=expired。"""
    st = _st(tmp_path)
    a = M.post(st, "sid-a", "sid-b", "question", "q1", now=1000.0)
    b = M.post(st, "sid-a", "sid-b", "question", "q2", ttl_s=10, now=1000.0)
    assert M.ack(st, "sid-b", a["id"])["ok"]
    tr = M.track(st, now=5000.0)
    rows = {r["id"]: r for r in tr["messages"]}
    assert rows[a["id"]]["state"] == "acked", rows[a["id"]]
    assert rows[a["id"]]["acked_by"] == ["sid-b"] and rows[a["id"]]["acked_at"].endswith("Z")
    assert rows[b["id"]]["state"] == "expired", rows[b["id"]]
    assert tr["counts"] == {"delivered": 0, "acked": 1, "expired": 1}, tr["counts"]


def test_track_delivered_and_filter_by_sid(tmp_path):
    """未过期未读 = delivered；`--sid` 只保留发往该会话的消息。"""
    st = _st(tmp_path)
    a = M.post(st, "sid-a", "sid-b", "question", "q", now=1000.0)
    M.post(st, "sid-a", "sid-c", "question", "other", now=1000.0)
    tr = M.track(st, sid="sid-b", now=1001.0)
    assert [r["id"] for r in tr["messages"]] == [a["id"]], tr["messages"]
    assert tr["messages"][0]["state"] == "delivered"
    assert tr["messages"][0]["from_verified"] is True


def test_track_broadcast_acked_by_is_per_session(tmp_path):
    """广播逐会话独立已读 ⟹ acked_by 是列表（不是布尔）。"""
    st = _st(tmp_path)
    m = M.post(st, "sid-a", "*", "notice", "b", now=1000.0)
    assert M.ack(st, "sid-b", m["id"])["ok"]
    assert M.ack(st, "sid-c", m["id"])["ok"]
    rows = {r["id"]: r for r in M.track(st, now=1001.0)["messages"]}
    assert rows[m["id"]]["acked_by"] == ["sid-b", "sid-c"]
    assert rows[m["id"]]["state"] == "acked"


def test_ack_receipt_lands_in_sender_box_and_is_idempotent(tmp_path):
    """回执必须落到**原发件人**箱，且同一 id 不重复发（幂等）。"""
    st = _st(tmp_path)
    m = M.post(st, "sid-a", "sid-b", "question", "q", thread="t", now=1000.0)
    r = M.ack(st, "sid-b", m["id"], receipt=True)
    assert r["ok"] and r["receipt"]["ok"], r
    box = M.inbox(st, "sid-a", now=1001.0)
    assert len(box) == 1 and box[0]["reply_to"] == m["id"], box
    assert box[0]["type"] == "notice" and box[0]["thread"] == "t"
    r2 = M.ack(st, "sid-b", m["id"], receipt=True)
    assert r2["receipt"]["duplicate"] is True, r2
    assert len(M.inbox(st, "sid-a", now=1002.0)) == 1, "回执必须幂等"


def test_receipt_not_sent_for_a_reply(tmp_path):
    """不对「回执的回执」再回执（禁回执链）。"""
    st = _st(tmp_path)
    m = M.post(st, "sid-a", "sid-b", "question", "q", now=1000.0)
    rid = M.ack(st, "sid-b", m["id"], receipt=True)["receipt"]["id"]
    r2 = M.ack(st, "sid-a", rid, receipt=True)
    assert r2["ok"] and r2["receipt"]["ok"] is False
    assert r2["receipt"]["reason"] == "is_reply", r2


def test_cli_track_and_receipt(tmp_path):
    """CLI 面：`track` + `ack --receipt` 端到端。"""
    st = _st(tmp_path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["post", st, "--from", "sid-a", "--to", "sid-b",
                     "--type", "question", "--body", "q"])
    assert rc == 0, buf.getvalue()
    mid = json.loads(buf.getvalue())["id"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["ack", st, "--sid", "sid-b", "--id", mid, "--receipt"])
    assert rc == 0 and json.loads(buf.getvalue())["receipt"]["ok"] is True
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["track", st, "--sid", "sid-a"])
    out = json.loads(buf.getvalue())
    assert rc == 0 and out["ok"] is True, out
    assert [m["reply_to"] for m in out["messages"]] == [mid], out
