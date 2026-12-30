#!/usr/bin/env python3
"""gk_session_mail.py — 会话间 mailbox（文件消息面，跨进程可用；2026-12-23）

为什么需要
----------
会话之间的「通信」此前只有共享文件（`state` / `.gatekeeper.session*` / 池租约），
没有消息语义（收件人 / 类型 / 优先级 / 线程 / 回执）。`state.worktree` 单指针被当信道用
⟹ 并发会话互相覆盖造成死锁（见 docs/plans/2026-12-23-session-isolation-and-inter-session-bus.md）。

形态（参考 Orca ADE 的 agent 间消息、ANP/AgentNet 的 post/dial，只借语义不引服务）
----------------------------------------------------------------------------------
    <state_dir>/_mail/
      _broadcast/            # 群发（to="*"）
      <sid>/                 # 每个会话的收件箱
      <sid>/.ack/<msg_id>    # 已读标记
      _expired/              # 过期/超限归档（可审计）

消息 = 一个 JSON 文件，原子落盘（写 `.tmp` → `os.replace`）。

硬纪律（对齐方案 B）：
  1. **不是事实源**：消息是瞬态；丢消息只影响「何时知道」，不影响「知道什么」。
  2. **必须有出口**：每条带 `ttl_s`；`ack` 写标记；`sweep` 移过期/超限 → `_expired/`。
  3. **容量上限**：单收件箱超 `MAIL_MAX`（默认 500）按 ts 最旧丢弃并写 `dropped.log`。
  4. **不绕过治理**：消息只是通知/请求，不能携带自动执行的写指令。

CLI：
    gk_session_mail.py post   <state_file> --from <sid> --to <sid|*> --type <t> --body <文本>
                                           [--priority p0|p1|p2] [--thread X] [--reply-to id]
                                           [--ttl-s N] [--ref <指针>] [--digest <sha256:…>]
    gk_session_mail.py inbox  <state_file> --sid <sid> [--no-broadcast]
    gk_session_mail.py peers  <state_file>
    gk_session_mail.py track  <state_file> [--sid <sid>] [--live-only]
    gk_session_mail.py ack    <state_file> --sid <sid> --id <msg_id> [--receipt]
    gk_session_mail.py sweep  <state_file> [--now <epoch>] [--max-per-inbox N] [--max-broadcast N]

信封格式 `gk-mail/1`：紧凑 JSON（无 indent），正文 ≤ `GK_MAIL_BODY_MAX`（默认 8KB），
长内容用 `ref` 传指针（`path@commit#Lx-Ly`）而不是搬全文；`auth` 为 HMAC-SHA256
（密钥 `_mail/.keys/<sid>.key`，0600），收件视图给 `from_verified`。
诚实边界：密钥同机同用户可读，只防误标/低门槛冒名，不防同机恶意进程。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

MAIL_DIRNAME = "_mail"
BROADCAST_DIR = "_broadcast"
EXPIRED_DIR = "_expired"
ACK_DIRNAME = ".ack"
KEY_DIRNAME = ".keys"

MAIL_TYPES = ("question", "answer", "claim", "release", "notice")
MAIL_PRIORITIES = ("p0", "p1", "p2")
MAIL_SCHEMA = "gk-mail/1"
MAIL_MAX = 500
MAIL_MAX_BROADCAST = 200
MAIL_BODY_MAX = 8192          # 信令面：正文只放摘要，全文用 --ref 传指针
MAIL_TTL_DEFAULT = 3600
MAIL_TTL_MAX = 7 * 24 * 3600

_SID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class MailError(ValueError):
    """mailbox 参数/形态错误（fail-loud）。"""


def mail_root(state_file: str) -> Path:
    """消息根目录：env `GK_MAIL_DIR` 优先，否则 `<state 所在目录>/_mail`。"""
    env = str(os.environ.get("GK_MAIL_DIR", "")).strip()
    if env:
        return Path(env)
    return Path(os.path.abspath(state_file)).parent / MAIL_DIRNAME


def _check_sid(sid: str, what: str = "sid") -> str:
    s = str(sid or "").strip()
    if not _SID_RE.match(s) or s in (".", ".."):
        raise MailError(f"{what} 非法：{sid!r}（须匹配 [A-Za-z0-9][A-Za-z0-9._-]{{0,127}}）")
    return s


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _body_max() -> int:
    return _env_int("GK_MAIL_BODY_MAX", MAIL_BODY_MAX)


def _msg_ts(m: dict) -> float:
    try:
        return float(m.get("ts_epoch") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _key_path(root: Path, sid: str) -> Path:
    return root / KEY_DIRNAME / (sid + ".key")


def _sid_key(root: Path, sid: str, *, create: bool = False):
    """取（或首次生成）该 sid 的本地 HMAC 密钥；create=False 时缺失返回 None。

    诚实边界：密钥与消息同机同用户可读 ⟹ 本机制只防「CLI 误标/低门槛冒名」，
    不防同机恶意进程。真正的裁决权仍归 git 与 state（见计划 §9.4）。
    """
    p = _key_path(root, sid)
    if p.is_file():
        data = p.read_bytes()
        if len(data) >= 16:
            return data
    if not create:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    data = os.urandom(32)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)
    return data


def _mac(msg: dict, key: bytes) -> str:
    payload = {k: v for k, v in msg.items() if k != "auth"}
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")
    return hmac.new(key, blob, hashlib.sha256).hexdigest()


def _verified(root: Path, m: dict) -> bool:
    a = m.get("auth")
    if not isinstance(a, dict) or a.get("alg") != "hmac-sha256":
        return False
    sid = str(m.get("from") or "")
    if str(a.get("sid") or "") != sid:
        return False
    key = _sid_key(root, sid, create=False)
    if not key:
        return False
    return hmac.compare_digest(str(a.get("mac") or ""), _mac(m, key))


def _expired(m: dict, now: float) -> bool:
    try:
        ttl = float(m.get("ttl_s") or 0)
    except (TypeError, ValueError):
        ttl = 0.0
    return now > (_msg_ts(m) + ttl)


def _ack_marker(root: Path, sid: str, msg_id: str) -> Path:
    return root / sid / ACK_DIRNAME / str(msg_id)


def _is_acked(root: Path, sid: str, msg_id: str) -> bool:
    return _ack_marker(root, sid, msg_id).is_file()


def _read_msg(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 坏文件不崩（防御式只读）
        return None


def _write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # 紧凑序列化（无 indent）：信令面按字节计费，空格/换行都是税
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, path)


def post(state_file: str, from_sid: str, to_sid: str, mtype: str, body: str,
         *, priority: str = "p2", thread: str = "", reply_to: str = "",
         ttl_s: int = MAIL_TTL_DEFAULT, ref: str = "", digest: str = "",
         now: float | None = None) -> dict:
    """投递一条消息（原子落盘）；返回 `{ok, id, to, path}`。

    正文只放摘要（≤ `GK_MAIL_BODY_MAX`，默认 8KB）；长内容用 `ref` 传指针
    （如 `docs/plans/x.md@c1044652#L12-L30`），避免把计划全文搬进信封。
    """
    fs = _check_sid(from_sid, "--from")
    to = str(to_sid or "").strip()
    if to != "*":
        to = _check_sid(to, "--to")
    if mtype not in MAIL_TYPES:
        raise MailError(f"--type 非法 {mtype!r}（须 ∈ {list(MAIL_TYPES)}）")
    if priority not in MAIL_PRIORITIES:
        raise MailError(f"--priority 非法 {priority!r}（须 ∈ {list(MAIL_PRIORITIES)}）")
    text = str(body or "").strip()
    if not text:
        raise MailError("--body 不能为空")
    nbytes = len(text.encode("utf-8"))
    limit = _body_max()
    if nbytes > limit:
        raise MailError(f"--body 超长（{nbytes} > {limit} 字节）；长内容请用 --ref 传指针")
    ref_s = str(ref or "").strip()
    if len(ref_s) > 512 or "\n" in ref_s:
        raise MailError("--ref 非法（须 ≤512 字符且不含换行）")
    dg = str(digest or "").strip()
    try:
        ttl = int(ttl_s)
    except (TypeError, ValueError):
        raise MailError(f"--ttl-s 须为整数（当前 {ttl_s!r}）")
    if ttl < 1 or ttl > MAIL_TTL_MAX:
        raise MailError(f"--ttl-s={ttl} 越界（1..{MAIL_TTL_MAX}）")
    ts = float(now if now is not None else time.time())
    msg_id = "m-%d-%s" % (int(ts * 1000), uuid.uuid4().hex[:6])
    msg = {
        "schema": MAIL_SCHEMA,
        "id": msg_id, "from": fs, "to": to, "type": mtype, "priority": priority,
        "thread": str(thread or ""), "reply_to": str(reply_to or "") or None,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)),
        "ts_epoch": ts, "ttl_s": ttl, "body": text,
    }
    if ref_s:
        msg["ref"] = ref_s
    if dg:
        msg["digest"] = dg
    root = mail_root(state_file)
    key = _sid_key(root, fs, create=True)
    msg["auth"] = {"alg": "hmac-sha256", "sid": fs, "mac": _mac(msg, key)}
    box = root / (BROADCAST_DIR if to == "*" else to)
    path = box / (msg_id + ".json")
    _write_atomic(path, msg)
    return {"ok": True, "id": msg_id, "to": to, "path": str(path)}


def _iter_box(box: Path):
    if not box.is_dir():
        return
    for p in sorted(box.iterdir()):
        if p.is_file() and p.name.endswith(".json"):
            m = _read_msg(p)
            if isinstance(m, dict) and m.get("id"):
                yield p, m


def inbox(state_file: str, sid: str, *, include_broadcast: bool = True,
          now: float | None = None) -> list:
    """收件箱视图：本会话目录 + （可选）广播；剔除过期与已 ack；按优先级→时间排序。"""
    s = _check_sid(sid, "--sid")
    root = mail_root(state_file)
    t = float(now if now is not None else time.time())
    boxes = [root / s]
    if include_broadcast:
        boxes.append(root / BROADCAST_DIR)
    seen, out = set(), []
    for box in boxes:
        for _p, m in _iter_box(box):
            mid = str(m["id"])
            if mid in seen:
                continue
            if _expired(m, t) or _is_acked(root, s, mid):
                continue
            seen.add(mid)
            mm = dict(m)
            mm["from_verified"] = _verified(root, m)
            out.append(mm)
    out.sort(key=lambda m: (MAIL_PRIORITIES.index(m.get("priority", "p2"))
                            if m.get("priority") in MAIL_PRIORITIES else 9,
                            _msg_ts(m)))
    return out


def all_messages(state_file: str, *, now: float | None = None) -> list:
    """全部活跃收件箱（含广播）的未过期消息（只读；按 ts 升序；同 id 去重）。"""
    root = mail_root(state_file)
    t = float(now if now is not None else time.time())
    seen, out = set(), []
    if not root.is_dir():
        return out
    for box in sorted(p for p in root.iterdir() if p.is_dir()):
        if box.name in (EXPIRED_DIR, ACK_DIRNAME):
            continue
        for _p, m in _iter_box(box):
            mid = str(m["id"])
            if mid in seen or _expired(m, t):
                continue
            seen.add(mid)
            out.append(m)
    out.sort(key=_msg_ts)
    return out


def peers(state_file: str, *, now: float | None = None) -> list:
    """会话发现（只读）：列出存在收件箱的 sid。

    事实源 = `_mail/<sid>/` 目录名与箱内消息；**不解析池租约**（避免第二事实源）。
    `total` 含过期未清的历史文件，`unread` 只算未过期且未 ack。
    """
    root = mail_root(state_file)
    t = float(now if now is not None else time.time())
    out = []
    if not root.is_dir():
        return out
    for box in sorted(p for p in root.iterdir() if p.is_dir()):
        name = box.name
        if name in (EXPIRED_DIR, ACK_DIRNAME, KEY_DIRNAME) or name.startswith("."):
            continue
        msgs = list(_iter_box(box))
        last = max([_msg_ts(m) for _p, m in msgs], default=0.0)
        if name == BROADCAST_DIR:
            sid = "*"
            unread = sum(1 for _p, m in msgs if not _expired(m, t))
        else:
            sid = name
            unread = sum(1 for _p, m in msgs
                         if not _expired(m, t) and not _is_acked(root, name, str(m["id"])))
        out.append({
            "sid": sid, "unread": unread, "total": len(msgs),
            "last_ts_epoch": last,
            "last_ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last)) if last else "",
        })
    out.sort(key=lambda r: (r["last_ts_epoch"], r["sid"]), reverse=True)
    return out


def ack(state_file: str, sid: str, msg_id: str, *, receipt: bool = False) -> dict:
    """标记已读（写 `.ack/<id>` 标记；适配广播：逐会话独立标记）。

    `receipt=True`（2026-12-24，ECC-6DF22F4E5753）：写标记后向原发件人投一条回执
    （`notice` + `reply_to=<id>`），补上「发件人黑盒」这一缺口。回执**幂等**（同一 id 已有
    回执则不重发），且不对「回执的回执」再回执（原消息本身带 `reply_to` ⟹ 直接跳过）。
    """
    s = _check_sid(sid, "--sid")
    mid = str(msg_id or "").strip()
    if not mid or "/" in mid or "\\" in mid or ".." in mid:
        raise MailError(f"--id 非法：{msg_id!r}")
    root = mail_root(state_file)
    found = None
    for box in (root / s, root / BROADCAST_DIR):
        for _p, m in _iter_box(box):
            if str(m.get("id")) == mid:
                found = m
                break
        if found is not None:
            break
    if found is None:
        return {"ok": False, "acked": False, "id": mid, "reason": "not_found"}
    marker = _ack_marker(root, s, mid)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    out = {"ok": True, "acked": True, "id": mid}
    if receipt:
        out["receipt"] = _send_receipt(root, state_file, s, found)
    return out


def _send_receipt(root: Path, state_file: str, sid: str, msg: dict) -> dict:
    """向原消息 `from` 投回执（幂等；不生成回执链）。"""
    sender = str(msg.get("from") or "")
    mid = str(msg.get("id") or "")
    if not sender or sender == sid:
        return {"ok": False, "reason": "self_or_unknown_sender"}
    if msg.get("reply_to"):
        return {"ok": False, "reason": "is_reply"}
    for _p, m in _iter_box(root / sender):
        if str(m.get("reply_to") or "") == mid:
            return {"ok": True, "id": str(m.get("id") or ""), "duplicate": True}
    r = post(state_file, sid, sender, "notice", "回执：%s 已读" % mid,
             priority="p2", thread=str(msg.get("thread") or ""),
             reply_to=mid, ttl_s=MAIL_TTL_DEFAULT)
    return {"ok": True, "id": r.get("id"), "to": sender, "duplicate": False}


def track(state_file: str, *, sid: str = "", now: float | None = None,
          include_expired: bool = True) -> dict:
    """投递追踪（**只读**）：delivered / acked / expired 三态 + 首次已读时间。

    数据面 = 全部收件箱 + （默认）`_expired/` 归档；已读证据 = 各箱 `.ack/<id>` 标记
    （广播逐会话独立 ⟹ `acked_by` 是列表，`acked_at` 取**最早**一次标记时间）。
    """
    root = mail_root(state_file)
    t = float(now if now is not None else time.time())
    want = _check_sid(sid, "--sid") if str(sid or "").strip() else ""
    boxes = []
    if root.is_dir():
        boxes = [p for p in sorted(root.iterdir())
                 if p.is_dir() and p.name not in (EXPIRED_DIR, ACK_DIRNAME, KEY_DIRNAME)
                 and not p.name.startswith(".")]
    sources = [(b, m) for b in boxes for _p, m in _iter_box(b)]
    if include_expired:
        arch = root / EXPIRED_DIR
        if arch.is_dir():
            for b in sorted(p for p in arch.iterdir() if p.is_dir()):
                sources += [(b, m) for _p, m in _iter_box(b)]
    receipts = {str(m.get("reply_to")) for _b, m in sources if m.get("reply_to")}
    rows, seen = [], set()
    for box, m in sources:
        mid = str(m.get("id") or "")
        if not mid or mid in seen:
            continue
        to = str(m.get("to") or box.name)
        if want and to != "*" and want not in (to, box.name):
            continue
        seen.add(mid)
        acked_by, first = [], None
        for hb in (boxes if to == "*" else [box]):
            mk = _ack_marker(root, hb.name, mid)
            if mk.is_file():
                acked_by.append(hb.name)
                mt = mk.stat().st_mtime
                first = mt if first is None else min(first, mt)
        state = "acked" if acked_by else ("expired" if _expired(m, t) else "delivered")
        rows.append({
            "id": mid, "from": m.get("from"), "to": to, "type": m.get("type"),
            "priority": m.get("priority"), "thread": m.get("thread") or "",
            "ts": m.get("ts"), "age_s": round(t - _msg_ts(m), 1),
            "ttl_s": m.get("ttl_s"), "state": state,
            "reply_to": str(m.get("reply_to") or ""),
            "acked_by": sorted(acked_by),
            "acked_at": (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(first))
                         if first else ""),
            "receipt": mid in receipts,
            "from_verified": _verified(root, m),
        })
    rows.sort(key=lambda r: (str(r.get("ts") or ""), r["id"]))
    counts = {k: sum(1 for r in rows if r["state"] == k)
              for k in ("delivered", "acked", "expired")}
    return {"ok": True, "now": t, "counts": counts, "messages": rows}


def sweep(state_file: str, *, now: float | None = None,
          max_per_inbox: int = MAIL_MAX,
          max_broadcast: int | None = None) -> dict:
    """出口：过期归档 + 超长/超限丢弃。

    - 过期 → `_expired/`（可审计）
    - body 超 `GK_MAIL_BODY_MAX` → 丢（reason=oversized），处理历史脏消息
    - 普通收件箱超 `max_per_inbox` → 丢最旧（reason=capacity）
    - 广播箱走独立配额 `max_broadcast`（默认 `MAIL_MAX_BROADCAST`，env
      `GK_MAIL_MAX_BROADCAST` 可覆盖），不再套用单箱上限（M2 广播误伤），
      超限仍按用户裁定丢最旧（reason=broadcast_capacity）。
    """
    root = mail_root(state_file)
    t = float(now if now is not None else time.time())
    mb = (_env_int("GK_MAIL_MAX_BROADCAST", MAIL_MAX_BROADCAST)
          if max_broadcast is None else int(max_broadcast))
    expired_n, dropped_n, oversized_n = 0, 0, 0
    if not root.is_dir():
        return {"ok": True, "expired": 0, "dropped": 0, "oversized": 0}
    limit = _body_max()

    def _log_drop(box: Path, mid, reason: str) -> None:
        try:
            with open(box / "dropped.log", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": t, "dropped": mid, "reason": reason},
                                    ensure_ascii=False) + "\n")
        except OSError:
            pass

    for box in sorted(p for p in root.iterdir() if p.is_dir()):
        if box.name in (EXPIRED_DIR, ACK_DIRNAME, KEY_DIRNAME):
            continue
        live = []
        for p, m in _iter_box(box):
            if _expired(m, t):
                dst = root / EXPIRED_DIR / box.name / p.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    dst = dst.with_name(dst.stem + "-" + uuid.uuid4().hex[:6] + ".json")
                os.replace(p, dst)
                expired_n += 1
                continue
            if len(str(m.get("body") or "").encode("utf-8")) > limit:
                _log_drop(box, m.get("id"), "oversized")
                os.remove(p)
                oversized_n += 1
                continue
            live.append((p, m))
        cap = mb if box.name == BROADCAST_DIR else max_per_inbox
        reason = "broadcast_capacity" if box.name == BROADCAST_DIR else "capacity"
        if cap > 0 and len(live) > cap:
            live.sort(key=lambda pm: _msg_ts(pm[1]))
            for p, m in live[:len(live) - cap]:
                _log_drop(box, m.get("id"), reason)
                dropped_n += 1
                os.remove(p)
    return {"ok": True, "expired": expired_n, "dropped": dropped_n, "oversized": oversized_n}


def _usage() -> str:
    return ("usage: gk_session_mail.py <post|inbox|peers|track|ack|sweep> <state_file> "
            "[--from sid --to sid|* --type t --body text --ref <path@commit#Lx-Ly> "
            "--digest sha256:... --sid sid --id msg_id --max-broadcast N "
            "--receipt --live-only ...]")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        print(json.dumps({"ok": False, "error": _usage()}, ensure_ascii=False))
        return 1
    cmd, state_file = args[0], args[1]
    rest = args[2:]
    kv, flags = {}, set()
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in ("--no-broadcast", "--receipt", "--live-only"):
            flags.add(a)
            i += 1
        elif a.startswith("--"):
            if i + 1 >= len(rest):
                print(json.dumps({"ok": False, "error": f"{a} 缺值（{_usage()}）"},
                                 ensure_ascii=False))
                return 2
            kv[a], i = rest[i + 1], i + 2
        else:
            print(json.dumps({"ok": False, "error": f"未知位置参数 {a}（{_usage()}）"},
                             ensure_ascii=False))
            return 2
    try:
        if cmd == "post":
            out = post(state_file, kv.get("--from", ""), kv.get("--to", ""),
                       kv.get("--type", "notice"), kv.get("--body", ""),
                       priority=kv.get("--priority", "p2"), thread=kv.get("--thread", ""),
                       reply_to=kv.get("--reply-to", ""),
                       ttl_s=int(kv.get("--ttl-s", MAIL_TTL_DEFAULT)),
                       ref=kv.get("--ref", ""), digest=kv.get("--digest", ""))
        elif cmd == "inbox":
            out = {"ok": True, "sid": kv.get("--sid", ""),
                   "messages": inbox(state_file, kv.get("--sid", ""),
                                     include_broadcast="--no-broadcast" not in flags)}
        elif cmd == "peers":
            out = {"ok": True, "peers": peers(state_file)}
        elif cmd == "track":
            out = track(state_file, sid=kv.get("--sid", ""),
                        now=float(kv["--now"]) if "--now" in kv else None,
                        include_expired="--live-only" not in flags)
        elif cmd == "ack":
            out = ack(state_file, kv.get("--sid", ""), kv.get("--id", ""),
                      receipt="--receipt" in flags)
        elif cmd == "sweep":
            out = sweep(state_file, now=float(kv["--now"]) if "--now" in kv else None,
                        max_per_inbox=int(kv.get("--max-per-inbox", MAIL_MAX)),
                        max_broadcast=(int(kv["--max-broadcast"])
                                       if "--max-broadcast" in kv else None))
        else:
            print(json.dumps({"ok": False, "error": f"unknown cmd {cmd}（{_usage()}）"},
                             ensure_ascii=False))
            return 2
    except (MailError, ValueError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
