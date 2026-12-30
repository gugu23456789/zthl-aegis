#!/usr/bin/env python3
"""gk_bench_release.py — 发布门 benchmark（P2）。

测什么
======
发布门是每版必跑的**串行成本**（非热路径），两个场景：

  · `release-doc-release`   — `gk_doc_release.py --strict --summary`
    （facts + doc-align + claims 三件套的合并墙钟与 rc）
  · `release-security-lint` — `gk_ci_security_lint.py --json`
    （CI 最小权限 / SHA pin / persist-credentials / timeout / run 注入）

口径（2026-12-26 改：与其它五套**同形**）
==========================================
· 旧形态是 `results[{name,...}]`，而覆盖矩阵按 `scenarios[].scenario` 数场景 ⟹ 本套件恒
  「0 场景」，登记表只能给 `release-pipeline` 挂一个「补齐场景后移除」的豁免 —— 等于没有
  性能面。现在统一为 `scenarios[]`（行内含 `scenario`/`ok`/`latency`）：
  `gk_bench_compare.py --collect` 一次采齐六套，`gk_mechanism_docs` 也数得到场景。
· wall 是**单进程墙钟**（进程启动 + IO 主导）：`latency` 三档同值、`count=1`；多轮取中位
  去抖（`gk_bench_common.median_rows` 单一实现），`spread_cv` 超 0.20 标 `noise`（不判红）。
· 挡位与其它五套一致：`--smoke|--quick|--full`（默认 quick）+ `--repeat N`。
  发布门单轮 ≈25s，故 smoke/quick 默认 1 轮、full 默认 3 轮（夜里补中位样本）。
· `ok` 只表示该门 rc==0。公开树 `doc-release --strict` 会因导出面缺文档 rc=1（夜间作业
  按 `|| true` 处理）⟹ compare 侧只比 wall、不拿 ok 判红。

用法：
  python scripts/gk_bench_release.py --quick --json
  python scripts/gk_bench_release.py --full --out-dir dist/bench
"""
import argparse
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gk_bench_common as C  # noqa: E402

# 场景 → (argv, timeout_s)：两行都是发布流程里**真跑**的门，不是把一个门拆两半。
SCENARIOS = (
    ("release-doc-release", ["gk_doc_release.py", "--strict", "--summary"], 300),
    ("release-security-lint", ["gk_ci_security_lint.py", "--json"], 120),
)
# 挡位 → 默认轮次：单轮几十秒，只有 full 需要中位样本（quick/smoke 只保证形态可比）。
REPS = {"smoke": 1, "quick": 1, "full": 3}
NOISE_CV_WARN = 0.20


def _one(scenario, argv, timeout):
    """跑一个门 → 同形场景行（`latency` 三档同值：单次样本的分位就是它自己）。"""
    t0 = C.now()
    err_tail = ""
    try:
        p = subprocess.run([sys.executable] + argv, cwd=HERE, capture_output=True,
                           text=True, timeout=timeout)
        rc, out = p.returncode, (p.stdout or "")
        err_tail = (p.stderr or "")[-400:]
    except subprocess.TimeoutExpired as e:      # 超时 = 该门失败，不伪装成「测过」
        rc = 124
        raw = e.stdout or ""
        out = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        err_tail = "TimeoutExpired: %ss" % timeout
    wall = C.now() - t0
    wall_ms = C.pct_ms(wall)
    return {
        "scenario": scenario,
        "argv": argv,
        "ops": 1,
        "latency": {"count": 1, "p50_ms": wall_ms, "p95_ms": wall_ms, "p99_ms": wall_ms},
        "wall_s": round(wall, 4),
        "rc": rc,
        "stdout_bytes": len(out.encode("utf-8")),
        "stderr_tail": err_tail,
        "ok": rc == 0,
    }


def _markdown(result):
    """Markdown 表（与其它五套同列序：scenario 打头，便于人工横向对照）。"""
    rows = [[s["scenario"], s.get("runs", 1), s.get("wall_s"), s.get("rc"),
             s.get("stdout_bytes"), s.get("spread_cv", ""), s["ok"]]
            for s in result["scenarios"]]
    return "\n".join([
        "# gk_bench_release — %s（repeat=%d）"
        % (result["mode"], result["config"]["repeat"]), "",
        "发布门串行成本（非热路径）：挡位只改重复轮次，不改场景集合。"
        "`ok` = 该门 rc==0（公开树 doc-release 可能为 false，compare 只比 wall）。", "",
        C.md_table(["scenario", "runs", "wall_s", "rc", "stdout_bytes", "spread_cv", "ok"],
                   rows),
    ])


def main(argv=None):
    p = argparse.ArgumentParser(prog="gk_bench_release.py")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--repeat", type=int, default=0,
                   help="每场景重复轮次（0=按挡位默认：smoke/quick 1、full 3）")
    p.add_argument("--out-dir", default="")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    mode = "smoke" if a.smoke else ("full" if a.full else "quick")
    reps = int(a.repeat) if a.repeat > 0 else REPS[mode]
    runs = []
    for i in range(reps):
        rows = []
        for name, cmd, tmo in SCENARIOS:
            print("[bench-release] %s run %d/%d" % (name, i + 1, reps), file=sys.stderr)
            rows.append(_one(name, cmd, tmo))
        runs.append(rows)
    scenarios = C.median_rows(runs, noise_cv_warn=NOISE_CV_WARN)
    # `wall_s` 对齐中位：median_rows 逐分位取中位、不认任意字段 ⟹ 值仍单源自 `latency`
    for s in scenarios:
        s["wall_s"] = round(float((s.get("latency") or {}).get("p50_ms") or 0.0) / 1000.0, 4)
    result = {
        "ok": all(s["ok"] for s in scenarios),
        "mode": mode,
        "config": {"repeat": reps, "scenarios": [n for n, _, _ in SCENARIOS]},
        "scenarios": scenarios,
    }
    result["markdown"] = _markdown(result)
    if a.out_dir:
        jp, mp = C.write_report(result, a.out_dir, "gk_bench_release-" + mode)
        print("[bench-release] report=%s %s" % (jp, mp), file=sys.stderr)
    if a.json:
        print(json.dumps({k: v for k, v in result.items() if k != "markdown"},
                         ensure_ascii=False))
    else:
        print(result["markdown"])
        print()
        print(json.dumps({k: v for k, v in result.items() if k != "markdown"},
                         ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
