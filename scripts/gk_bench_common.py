#!/usr/bin/env python3
"""gk_bench_common.py — benchmark 共用面（真实文件、真实 IO 计数、无 mock）。

仅服务 `gk_bench_state.py` / `gk_bench_satellite.py`：
- `io_write_bytes()`：进程级实际写字节（Windows `GetProcessIoCounters`；Linux `/proc/self/io`）
- `percentiles()`：p50/p95/p99（线性插值）
- `init_state()` / `state_status()` / `jsonl_status()`：benchmark 自校验
- `md_table()` / `write_report()`：JSON + Markdown 输出

不引入任何第三方依赖；不改变运行时行为。
"""
import ctypes
import glob
import json
import math
import os
import statistics
import time
from pathlib import Path


def now():
    return time.perf_counter()


def pct_ms(seconds):
    return round(float(seconds) * 1000.0, 3)


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


def io_write_bytes():
    """当前进程累计写入字节；不可用 ⟹ None（调用方退化为文件体积估算）。"""
    if os.name == "nt":
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.GetProcessIoCounters.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(_IO_COUNTERS)]
            kernel32.GetProcessIoCounters.restype = ctypes.c_int
            counters = _IO_COUNTERS()
            handle = kernel32.GetCurrentProcess()
            if kernel32.GetProcessIoCounters(handle, ctypes.byref(counters)):
                return int(counters.WriteTransferCount)
        except Exception:  # noqa: BLE001 — 边界：无计数器即退化
            return None
        return None
    try:
        with open("/proc/self/io", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("write_bytes:"):
                    return int(line.split()[1])
    except OSError:
        return None
    return None


def collect_rounds(collect, repeat, warmup=1):
    """采 `repeat` 轮，先**丢弃** `warmup` 轮预热再计入（2026-12-26，p99 止血 A）。

    为什么：发布预检固定按 state → gate → satellite 顺序跑同一份代码，冷缓存全落在第一个
    套件上；而 p99 只有 3 轮样本，冷启动那一轮就能把分位顶穿 —— 实测同一提交隔几分钟从
    「真回归」翻成「明显更好」（state p99 15.884ms vs 基线 21.505ms）。也就是说原先测到的
    是「谁先跑」，不是机制性能。预热轮不交给 `median_rows`，避免冷启动混进中位。
    """
    for _ in range(max(0, int(warmup))):
        collect()
    return [collect() for _ in range(max(1, int(repeat)))]


def median_rows(runs, noise_cv_warn=0.20):
    """多轮场景结果 → 单轮（2026-12-25）：按 `scenario` 名对齐，逐分位取中位。

    为什么必须多轮：单次采集等于随机数 —— 同一套件三次重采，state p99 走
    563.7 → 774.6 → 569.2（±35%），写放大 6.32× → 5.24×。凡是要进基线/论文的数字
    都要中位，并同时带出离散度：`spread_cv` = p95 相对极差，超 `noise_cv_warn`
    写 `noise` 提示（**不判红**：环境抖动不该阻断发版，但必须被看见）。

    `runs` 是「每一轮」的 scenario 列表（即 `[collect() for _ in range(n)]`），
    返回形态与原单轮完全一致，调用方无需改渲染/比对逻辑。
    """
    if not runs:
        return []
    if len(runs) == 1:
        return [dict(s) for s in runs[0]]
    order, by = [], {}
    for run in runs:
        for s in run:
            name = s.get("scenario")
            if name not in by:
                order.append(name)
                by[name] = []
            by[name].append(s)
    out = []
    for name in order:
        rows = by[name]
        head = dict(rows[0])
        lat = dict(head.get("latency") or {})
        for k in ("p50_ms", "p95_ms", "p99_ms"):
            vals = sorted((r.get("latency") or {}).get(k) for r in rows
                          if (r.get("latency") or {}).get(k) is not None)
            if vals:
                lat[k] = vals[len(vals) // 2]
        lat["count"] = sum((r.get("latency") or {}).get("count", 0) for r in rows)
        head["latency"] = lat
        head["runs"] = len(rows)
        p95s = [v for v in ((r.get("latency") or {}).get("p95_ms") for r in rows) if v]
        if len(p95s) > 1 and min(p95s) > 0:
            cv = round((max(p95s) - min(p95s)) / (sum(p95s) / len(p95s)), 4)
            head["spread_cv"] = cv
            if cv > noise_cv_warn:
                head["noise"] = ("spread_cv=%.2f > %.2f ⟹ 该场景需更多重复（--repeat）"
                                 % (cv, noise_cv_warn))
        # 2026-12-29：p99 的跨轮离散度单列（尾分位噪声远大于 p95；compare 的噪声底用它）。
        p99s = [v for v in ((r.get("latency") or {}).get("p99_ms") for r in rows) if v]
        if len(p99s) > 1 and min(p99s) > 0:
            head["spread_cv_p99"] = round(
                (max(p99s) - min(p99s)) / (sum(p99s) / len(p99s)), 4)
        head["ok"] = all(r.get("ok", True) for r in rows)
        errs = []
        for r in rows:
            for e in (r.get("errors") or []):
                if e not in errs:
                    errs.append(e)
        if errs:
            head["errors"] = errs[:5]
        out.append(head)
    return out


def repeat_of(mode, repeat):
    """`--repeat` 解析：显式值优先；否则 smoke=1（快），quick/full=3（可算离散度）。"""
    if repeat and int(repeat) > 0:
        return int(repeat)
    return 1 if mode == "smoke" else 3


def percentiles(values):
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return {"count": 0}
    def pick(p):
        if len(vals) == 1:
            return vals[0]
        k = (len(vals) - 1) * p
        lo, hi = math.floor(k), math.ceil(k)
        if lo == hi:
            return vals[int(k)]
        return vals[lo] * (hi - k) + vals[hi] * (k - lo)
    return {
        "count": len(vals),
        "min_ms": pct_ms(vals[0]),
        "p50_ms": pct_ms(pick(0.50)),
        "p95_ms": pct_ms(pick(0.95)),
        "p99_ms": pct_ms(pick(0.99)),
        "max_ms": pct_ms(vals[-1]),
        "mean_ms": pct_ms(statistics.fmean(vals)),
    }


def safe_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def init_state(path, target_bytes=128 * 1024, label="bench"):
    """创建真实 state（canon 形态），返回实际字节数。

    payload 用 ASCII `x`，不会因 JSON 转义改变体积；目标体积是近似值。
    """
    import gk_json_utils as JU
    target = max(1024, int(target_bytes))
    payload = "x" * max(0, target - 1024)
    data = {
        "stage": "BENCH",
        "gate_data": {
            "project_type": "bench",
            "bench": {"seq": 0, "payload": payload, "writer": 0, "label": label},
        },
    }
    data["_checksum"] = JU._state_checksum(data)
    if not JU.dump_state(path, data):
        raise RuntimeError("init_state failed: %s" % path)
    return safe_size(path)


def state_status(path):
    """校验 state JSON + `_checksum`，返回 seq/字节数/临时残留（WAL-aware）。"""
    import gk_json_utils as JU
    d = JU.read_state_file(path)                  # checkpoint + `<path>.wal` replay
    if "error" in d:
        return {"ok": False, "error": d["error"], "bytes": safe_size(path)}
    got = d.pop("_checksum", None)
    want = JU._state_checksum(d)
    gd = d.get("gate_data") or {}
    b = gd.get("bench") if isinstance(gd.get("bench"), dict) else {}
    return {
        "ok": got == want,
        "checksum": got,
        "checksum_ok": got == want,
        "seq": int(b.get("seq", 0) or 0),
        "bytes": safe_size(path),
        "tmp_left": len(glob.glob(path + ".*.tmp")),
    }


def jsonl_status(path):
    """逐行 JSON 校验（卫星片 / 侧车）；返回行数与首个坏行。"""
    if not os.path.isfile(path):
        return {"exists": False, "lines": 0, "torn": 0, "ok": True}
    lines = 0
    bad = None
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            lines += 1
            try:
                json.loads(line)
            except Exception as e:  # noqa: BLE001 — 边界：benchmark 自校验
                bad = {"line": i, "error": "%s: %s" % (type(e).__name__, e)}
                break
    return {"exists": True, "lines": lines, "torn": (1 if bad else 0),
            "ok": bad is None, "bad": bad}


def md_table(headers, rows):
    def cell(v):
        if v is None:
            return ""
        return str(v).replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(cell(h) for h in headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(cell(v) for v in row) + " |")
    return "\n".join(out)


def write_report(result, out_dir, stem):
    """把 JSON + Markdown 写到 `out_dir`；返回两个路径。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jp = out / (stem + ".json")
    mp = out / (stem + ".md")
    jp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    md = result.get("markdown") or ""
    mp.write_text(md + "\n", encoding="utf-8")
    return str(jp), str(mp)
