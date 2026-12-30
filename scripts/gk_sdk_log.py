#!/usr/bin/env python3
"""gk_sdk_log.py — SDK 调用审计 sidecar（P7 / S2c，2026-12-27）。

为什么有它
==========
`gk-sdk/1` 此前只有响应里的 `evidence_id`（纯哈希、零落盘）⟹ 调用方拿不出「我用 SDK 跑过什么」的
运行证据，也无法回答「有没有人真在用」。本模块把每次动词调用落成一条**脱敏**记录，与
edit-log / budget-log / step-log / watch-log 同族（sidecar，不进 `gate_data`，不写 state 本体）：

  · 落点：`<state>.sdk-log.jsonl`；归档：`<state>.sdk-log-archive.jsonl`；
  · 默认脱敏：只记 `request_digest`（sha256 前 16）+ `request_shape`（键 → 类型:长度），**不落 payload**；
  · 可关：`GK_SDK_LOG=0` 关闭；`GK_SDK_LOG_LEVEL=digest|full|off`（`full` = 额外记 `request` 原值）；
  · 写失败**永不**影响调用结果（调用方只多一行 stderr WARN）；
  · 维护（轮转 / 归档按段丢弃）挂 `audit --state` 的 maintenance 槽（禁新增 CLI 命令）；
  · 只读体检 = `audit_status()`（`self-check` 的 `check_sdk_log` 与 `--sync` 的 `check:sdk-log` 共用单源）。

判据 / 常量
===========
`SDK_LOG_MAX_LINES = 5000`（主文件超限 ⟹ 最旧行进归档，主文件留一半）；
`SDK_LOG_ARCHIVE_MAX_LINES = 20000` / `SDK_LOG_ARCHIVE_MAX_AGE_DAYS = 90`（归档按**段**丢最旧前缀）。

用法
====
  python3 scripts/gk_sdk_log.py check  [--state <state>] [--json]
  python3 scripts/gk_sdk_log.py rotate [--state <state>] [--max-lines N] [--keep N] [--json]
  python3 scripts/gk_sdk_log.py purge  [--state <state>] [--max-age-days D] [--max-lines N] [--json]
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import socket
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
SUFFIX = ".sdk-log.jsonl"
ARCHIVE_SUFFIX = ".sdk-log-archive.jsonl"
LOCK_SUFFIX = ".sdk-log.lock"

SDK_LOG_MAX_LINES = 5000
SDK_LOG_ARCHIVE_MAX_LINES = 20000
SDK_LOG_ARCHIVE_MAX_AGE_DAYS = 90

# 记录字段（五臂测试与 `check` 共用；新增字段必须追加在此，禁漂移）。
RECORD_FIELDS = (
    "ts", "ts_epoch", "verb", "tier", "ok", "error", "evidence_id", "request_id",
    "request_digest", "request_shape", "latency_ms", "caller", "pid", "host", "sid",
    "sdk_version",
)

# `evidence.get`（S2b）回传的白名单字段：**永不**含 `request` 原值（「证明跑过」而不「复述内容」）。
EVIDENCE_FIELDS = (
    "ts", "ts_epoch", "verb", "tier", "ok", "error", "evidence_id", "request_id",
    "request_digest", "request_shape", "latency_ms", "caller", "sdk_version",
)


def log_path(state_file: str) -> Path:
    return Path(str(state_file) + SUFFIX)


def archive_path(state_file: str) -> Path:
    return Path(str(state_file) + ARCHIVE_SUFFIX)


def lock_path(state_file: str) -> Path:
    return Path(str(state_file) + LOCK_SUFFIX)


def enabled() -> bool:
    """总开关：`GK_SDK_LOG=0` 关闭；其余一律开（默认开）。"""
    return os.environ.get("GK_SDK_LOG", "1") != "0"


def log_level() -> str:
    """级别：`digest`（默认）/ `full` / `off`；非法值回落 `digest`（不猜、不放水）。"""
    lv = str(os.environ.get("GK_SDK_LOG_LEVEL", "digest") or "digest").strip().lower()
    return lv if lv in ("digest", "full", "off") else "digest"


@contextlib.contextmanager
def _lock(state_file: str):
    """跨进程互斥（flock）；非 POSIX 降级无锁（与 edit-log / budget-log 同口径）。"""
    lp = lock_path(state_file)
    try:
        f = open(lp, "a+")
    except OSError:
        yield
        return
    try:
        try:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        except Exception:  # noqa: BLE001 — 非 POSIX：降级无锁
            pass
        yield
    finally:
        try:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception:  # noqa: BLE001
            pass
        f.close()


def _digest(request):
    """请求体 → 确定性摘要（sha256 前 16）；不落明文。"""
    try:
        blob = json.dumps(request, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), default=str).encode("utf-8")
    except (TypeError, ValueError):
        blob = repr(request).encode("utf-8", "replace")
    return hashlib.sha256(blob).hexdigest()[:16]


def _shape_of(request) -> dict:
    """请求形状：键 → 类型或 `类型:长度`（**不落值**）。"""
    if request is None:
        return {}
    if not isinstance(request, dict):
        return {"_": type(request).__name__}
    out = {}
    for k, v in request.items():
        if isinstance(v, str):
            out[str(k)] = "str:%d" % len(v)
        elif isinstance(v, (list, tuple, dict, set)):
            out[str(k)] = "%s:%d" % (type(v).__name__, len(v))
        else:
            out[str(k)] = type(v).__name__
    return out


def _caller() -> str:
    """第一个不属于 `gk_sdk` / `gk_sdk_log` 的栈帧 → 调用方文件名（可追溯「谁在用」）。"""
    try:
        f = sys._getframe(1)
    except Exception:  # noqa: BLE001
        return ""
    while f is not None:
        mod = str(f.f_globals.get("__name__") or "")
        if not (mod == "gk_sdk" or mod.startswith("gk_sdk.") or mod == "gk_sdk_log"):
            fn = str(f.f_globals.get("__file__") or f.f_code.co_filename or "")
            return os.path.basename(fn) if fn else mod
        f = f.f_back
    return ""


def status(state_file) -> dict:
    """给 `capabilities` 自曝的日志态（关闭不许静默）。"""
    lv = log_level()
    sf = str(state_file or "")
    return {"enabled": bool(enabled() and lv != "off" and sf),
            "level": lv,
            "path": str(log_path(sf)) if sf else ""}


def record(state_file, verb: str, tier: str = "", ok: bool = False, error=None,
           evidence_id: str = "", request_id: str = "", latency_ms=None,
           request=None, level=None):
    """落一条调用记录（append + flock）。**永不抛出**；被关闭/不可写 ⟹ 返回 None。"""
    try:
        if not state_file:
            return None
        lv = (level or log_level()).lower()
        if lv == "off" or not enabled():
            return None
        now = time.time()
        rec = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "ts_epoch": round(now, 3),
            "verb": str(verb or ""),
            "tier": str(tier or ""),
            "ok": bool(ok),
            "error": error,
            "evidence_id": str(evidence_id or ""),
            "request_id": str(request_id or ""),
            "request_digest": _digest(request) if request is not None else "",
            "request_shape": _shape_of(request),
            "latency_ms": round(float(latency_ms), 3) if latency_ms is not None else None,
            "caller": _caller(),
            "pid": os.getpid(),
            "host": socket.gethostname() or "",
            "sid": os.environ.get("GK_SESSION_ID", ""),
            "sdk_version": "gk-sdk/1",
        }
        if lv == "full" and request is not None:
            rec["request"] = request
        p = log_path(state_file)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with _lock(state_file):
            with open(p, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
        return rec
    except Exception as e:  # noqa: BLE001 — 日志失败不得影响调用结果
        try:
            print("gk_sdk_log: write skipped: %s" % e, file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        return None


def find_evidence(state_file, request_id: str = "", evidence_id: str = "") -> dict:
    """回查（S2b，2026-12-27）：按 `request_id` / `evidence_id` 在主/归档 sdk-log 里找单条脱敏记录。

    → `{"found": bool, "record": {...}|None, "matches": int, "disabled": bool}`。
    纪律：
      · 日志被关（`GK_SDK_LOG=0` 或 `GK_SDK_LOG_LEVEL=off`）⟹ `disabled=True`（调用方转
        `STATE_UNAVAILABLE`，禁 `ok=true` 伪装）；
      · 未命中 ⟹ `found=False`（调用方转 `STATE_UNAVAILABLE`，不是 `INTERNAL`）；
      · 只返回 `EVIDENCE_FIELDS` 白名单字段 —— **永不**回传 `request` 原值；
      · 同 `request_id` 多次调用取**最新**一条（读序：归档 → 主文件，后者覆盖），`matches` 给总数。
    """
    out = {"found": False, "record": None, "matches": 0, "disabled": False}
    rid = str(request_id or "").strip()
    eid = str(evidence_id or "").strip()
    if not rid and not eid:
        return out
    if not enabled() or log_level() == "off":
        out["disabled"] = True
        return out
    hits = []
    for path in (archive_path(state_file), log_path(state_file)):
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for ln in raw.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            if rid and str(rec.get("request_id") or "") != rid:
                continue
            if eid and str(rec.get("evidence_id") or "") != eid:
                continue
            hits.append(rec)
    if not hits:
        return out
    rec = hits[-1]
    out["found"] = True
    out["matches"] = len(hits)
    out["record"] = {k: rec.get(k) for k in EVIDENCE_FIELDS if k in rec}
    return out


def rotate_sdk_log(state_file, max_lines: int = SDK_LOG_MAX_LINES, keep=None) -> dict:
    """轮转归档：主文件超 `max_lines` ⟹ 最旧行进 archive，主文件留最近 `keep`（默认一半）。"""
    p = log_path(state_file)
    if not p.is_file():
        return {"ok": True, "archived": 0, "kept": 0}
    try:
        with _lock(state_file):
            lines = [ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()
                     if ln.strip()]
            if len(lines) <= int(max_lines):
                return {"ok": True, "archived": 0, "kept": len(lines)}
            k = int(keep) if keep is not None else max(1, int(max_lines) // 2)
            old, tail = lines[:-k], lines[-k:]
            with open(archive_path(state_file), "a", encoding="utf-8", newline="\n") as fh:
                for ln in old:
                    fh.write(ln + "\n")
            p.write_text("\n".join(tail) + "\n", encoding="utf-8", newline="\n")
    except OSError as e:
        return {"ok": False, "error": "rotate_failed: %s" % e, "archived": 0, "kept": 0}
    return {"ok": True, "archived": len(old), "kept": len(tail)}


def purge_sdk_log_archive(state_file, max_age_days: int = SDK_LOG_ARCHIVE_MAX_AGE_DAYS,
                          max_lines: int = SDK_LOG_ARCHIVE_MAX_LINES, now=None) -> dict:
    """归档清理：按**段**丢最旧前缀（超龄的头部 + 超出 max_lines 的头部）。

    append-only 不改单行；只丢「连续最旧前缀」⟹ 丢多少 = 头部满足条件的连续行数。
    坏行留在原处（不计入丢弃），由 `audit_status` 判 FAIL 暴露。
    """
    ap = archive_path(state_file)
    if not ap.is_file():
        return {"ok": True, "dropped": 0, "kept": 0}
    try:
        with _lock(state_file):
            lines = [ln for ln in ap.read_text(encoding="utf-8", errors="replace").splitlines()
                     if ln.strip()]
            if not lines:
                return {"ok": True, "dropped": 0, "kept": 0}
            cut = (float(now) if now is not None else time.time()) - float(max_age_days) * 86400.0
            n_old = 0
            for ln in lines:
                try:
                    rec = json.loads(ln)
                    ts = float((rec or {}).get("ts_epoch"))
                except (ValueError, TypeError):
                    break
                if ts < cut:
                    n_old += 1
                else:
                    break
            over = max(0, len(lines) - int(max_lines))
            drop = min(len(lines), max(n_old, over))
            tail = lines[drop:]
            tmp = Path(str(ap) + ".tmp.%d" % os.getpid())
            tmp.write_text(("\n".join(tail) + "\n") if tail else "", encoding="utf-8", newline="\n")
            os.replace(str(tmp), str(ap))
    except (OSError, ValueError) as e:
        return {"ok": False, "error": "purge_failed: %s" % e, "dropped": 0, "kept": 0}
    return {"ok": True, "dropped": drop, "kept": len(tail)}


def _scan(path: Path, now: float) -> dict:
    info = {"exists": path.is_file(), "lines": 0, "bad": 0, "bytes": 0,
            "oldest_ts_epoch": None, "oldest_age_days": None}
    if not path.is_file():
        return info
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        info["error"] = str(e)
        info["bad"] = 1
        return info
    info["bytes"] = len(raw.encode("utf-8"))
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    info["lines"] = len(lines)
    for ln in lines:
        try:
            rec = json.loads(ln)
            if not isinstance(rec, dict):
                raise ValueError("record not object")
            ts = rec.get("ts_epoch")
            if ts is not None:
                ts = float(ts)
                if info["oldest_ts_epoch"] is None or ts < info["oldest_ts_epoch"]:
                    info["oldest_ts_epoch"] = ts
        except (ValueError, TypeError):
            info["bad"] += 1
    if info["oldest_ts_epoch"] is not None:
        info["oldest_age_days"] = round(max(0.0, (now - info["oldest_ts_epoch"]) / 86400.0), 2)
    return info


def audit_status(state_file) -> dict:
    """只读体检（`self-check` / `--sync` check:sdk-log 共用单源）。

    缺日志 = 尚无 SDK 调用 ⟹ PASS（不是失败）；坏行 ⟹ FAIL（日志损坏）；
    主文件/归档超限、归档最老条超龄 ⟹ WARN（待 rotate / purge）。
    """
    now = time.time()
    main = _scan(log_path(state_file), now)
    arch = _scan(archive_path(state_file), now)
    status_ = "PASS"
    notes = []
    if main["bad"] or arch["bad"]:
        status_ = "FAIL"
        notes.append("坏行：主 %d / 归档 %d" % (main["bad"], arch["bad"]))
    if main["lines"] > SDK_LOG_MAX_LINES:
        status_ = "WARN" if status_ == "PASS" else status_
        notes.append("主文件 %d 行 > 上限 %d（待 rotate）" % (main["lines"], SDK_LOG_MAX_LINES))
    if arch["lines"] > SDK_LOG_ARCHIVE_MAX_LINES:
        status_ = "WARN" if status_ == "PASS" else status_
        notes.append("归档 %d 行 > 上限 %d（待 purge）" % (arch["lines"], SDK_LOG_ARCHIVE_MAX_LINES))
    if (arch["oldest_age_days"] is not None
            and arch["oldest_age_days"] > SDK_LOG_ARCHIVE_MAX_AGE_DAYS):
        status_ = "WARN" if status_ == "PASS" else status_
        notes.append("归档最老 %.1f 天 > %d 天（待 purge）"
                     % (arch["oldest_age_days"], SDK_LOG_ARCHIVE_MAX_AGE_DAYS))
    if not notes:
        if not main["exists"]:
            notes.append("尚无 SDK 调用（sdk-log 不存在）")
        else:
            notes.append("entries=%d archive=%d" % (main["lines"], arch["lines"]))
    return {"ok": status_ != "FAIL", "status": status_, "detail": "；".join(notes),
            "entries": main["lines"], "archive_entries": arch["lines"],
            "bad_lines": main["bad"] + arch["bad"],
            "oldest_age_days": main["oldest_age_days"],
            "archive_oldest_age_days": arch["oldest_age_days"]}


def usage_counts(state_file) -> dict:
    """聚合 sdk-log（归档 + 主文件）的调用计数（S7 F 判据 / `gk_sdk_gap` 消费；只读）。

    → `{"available","entries","ok","fail","bad","by_verb"}`；`available` = 日志文件存在。
    """
    by_verb = {}
    ok_n = fail_n = total = bad = 0
    for path in (archive_path(state_file), log_path(state_file)):
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for ln in raw.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except ValueError:
                bad += 1
                continue
            if not isinstance(rec, dict):
                bad += 1
                continue
            v = str(rec.get("verb") or "")
            if v:
                by_verb[v] = by_verb.get(v, 0) + 1
            total += 1
            if rec.get("ok"):
                ok_n += 1
            else:
                fail_n += 1
    return {"available": bool(log_path(state_file).is_file() or archive_path(state_file).is_file()),
            "entries": total, "ok": ok_n, "fail": fail_n, "bad": bad,
            "by_verb": by_verb}


def _default_state() -> str:
    return os.environ.get("STATE_FILE") or str(_ROOT / ".gatekeeper.state")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_sdk_log.py", description="SDK 调用审计 sidecar（P7）")
    ap.add_argument("command", choices=("check", "rotate", "purge"))
    ap.add_argument("--state", default="")
    ap.add_argument("--max-lines", type=int, default=0)
    ap.add_argument("--keep", type=int, default=0)
    ap.add_argument("--max-age-days", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    st = ns.state or _default_state()
    if ns.command == "check":
        out = audit_status(st)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out["ok"] else 1
    if ns.command == "rotate":
        kw = {}
        if ns.max_lines:
            kw["max_lines"] = ns.max_lines
        if ns.keep:
            kw["keep"] = ns.keep
        out = rotate_sdk_log(st, **kw)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get("ok") else 1
    kw = {}
    if ns.max_age_days:
        kw["max_age_days"] = ns.max_age_days
    if ns.max_lines:
        kw["max_lines"] = ns.max_lines
    out = purge_sdk_log_archive(st, **kw)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
