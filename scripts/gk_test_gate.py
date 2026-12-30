#!/usr/bin/env python3
"""gk_test_gate.py — 测试执行**统一中台**（唯一入口）+ 总时长红线 + 基线自修剪（2026-12-23）。

## 问题（本轮实测）

`scripts/_accept_cli.sh` 本身够好（xdist 并行 / `--dist loadfile` / 看门狗 / NEW-FIXED 基线
diff / `--full` 互斥锁），但它**不是强制入口**：任何调用方都能直接 `pytest` 或自搓
`for` 循环串行全量 ⟹ ① 无总时长红线（实测被人肉串行跑了 244 min）；② 红条不进基线、
静默累积（一次全量 19 条 NEW 全是历史漂移）；③ 绕过行为无记录。

## 定位（禁第二实现）

本模块 = **编排层**：执行器仍委托 `scripts/_accept_cli.sh`（并行度、看门狗、基线 diff
全在那边，单源），这里只加三件它没有的东西：

  ① **总时长红线**：`--budget-s`（默认 1800s，env `GK_TEST_BUDGET_S` 可覆盖）。
     超时 = **红**（exit 3），不是"还没跑完"；超时即 kill 进程组，报告落账。
  ② **结构化报告**：每次 run 追加一行到 `<state>.test-gate-log.jsonl`，最新一份另存
     `<state>.test-gate.latest.json`（`status`/`budget` 读它）。
  ③ **自动刷新（自修剪，单向）**：见下。

## 自动刷新语义（正本，单向安全）

· `auto`（默认，**仅 `--mode full` 生效**）：把本次 `_accept_cli.sh` 实测 **FIXED** 的条目
  从 `scripts/_accept_baseline.txt` **删除**（它们已实测通过 ⟹ 留着就是噪音）。
  **绝不**把 NEW 写进基线 —— 新增红必须走 finding 分诊（`gk_finding register`），
  否则基线会变成"把回归洗白"的橡皮擦（这是本机制的红线，改语义须走 plan 评审）。
· `off`：完全不碰基线。
· `force`：委托 `_accept_cli.sh --snapshot` 重建基线；须显式 env
  `GK_TEST_GATE_ALLOW_SNAPSHOT=1`，否则 exit 2（防误刷掩盖差异）。

## 唯一性（配套闸，不靠自觉）

`scripts/pre_tool_hook.py` 的 Gate R0.16b：命令位出现裸 `pytest` / `python -m pytest` 而
未声明 `GK_TEST_VIA_GATE=1`、也未走 `_accept_cli.sh` / 本模块 / `ci_smoke.sh` ⟹ BLOCK。

## 用法

  python3 scripts/gk_test_gate.py run --full [--budget-s 1800] [--refresh auto|off|force]
  python3 scripts/gk_test_gate.py run --files scripts/test_a.py scripts/test_b.py
  python3 scripts/gk_test_gate.py run --changed
  python3 scripts/gk_test_gate.py status [--json]
  python3 scripts/gk_test_gate.py budget [--json]

退出码：0 无新增失败且在预算内；1 有 NEW（真回归）；2 环境/参数错；3 **超预算**（红）。
"""
import argparse
import datetime
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
ACCEPT = SKILL_DIR / "scripts" / "_accept_cli.sh"
BASELINE = SKILL_DIR / "scripts" / "_accept_baseline.txt"
DEFAULT_BUDGET_S = 1800
SCHEMA = "gk-test-gate/1"
EXIT_OK, EXIT_RED, EXIT_ENV, EXIT_BUDGET = 0, 1, 2, 3


def _state_path() -> str:
    """报告落点跟随生效 state（与 hook/CLI 同源）；缺省 = 技能根 `.gatekeeper.state`。"""
    st = (os.environ.get("STATE_FILE") or "").strip()
    if st:
        return st
    return str(SKILL_DIR / ".gatekeeper.state")


def _report_paths() -> tuple[Path, Path]:
    base = _state_path()
    return Path(base + ".test-gate-log.jsonl"), Path(base + ".test-gate.latest.json")


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _budget_from_env() -> int:
    raw = (os.environ.get("GK_TEST_BUDGET_S") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return DEFAULT_BUDGET_S


def build_argv(mode: str, files) -> list:
    """accept 调用面（禁第二实现：选面/并行/看门狗全在 `_accept_cli.sh`）。"""
    argv = ["bash", str(ACCEPT)]
    if mode == "full":
        argv.append("--full")
    elif mode == "changed":
        argv.append("--changed")
    elif mode == "subset":
        if not files:
            raise ValueError("subset 模式必须给出 --files")
        argv.extend(list(files))
    else:
        raise ValueError("未知 mode: %r（full|changed|subset）" % mode)
    return argv


def parse_output(out: str) -> dict:
    """解析 accept 的 **NEW / FIXED / 假阳性 / 计数** 四块（形态见 `_accept_cli.sh` 打印面）。

    2026-12-23（修解析缺陷，实测）：`_accept_cli.sh` 会打印**两行**摘要 —— 主段
    `[accept] 1 failed, 8038 passed ...` 与 `[accept] (serial 段) 2 passed, 8115 deselected ...`
    （后者是并行红臂的**串行复核**，只跑极少文件）。原实现按"后一行覆盖"⟹ 全量报告取到
    串行段 ⟹ `passed=2` 失真（`failed` 也被清）。修法：serial 段单独记 `serial_summary`，
    **不参与**主计数；主计数仍以最后一条非 serial 的 `[accept] <计数>` 为准。
    """
    res = {"new": [], "fixed": [], "false_positive": [], "passed": 0, "failed": 0,
           "errors": 0, "summary": "", "serial_summary": ""}
    sec = None
    for ln in out.splitlines():
        s = ln.strip()
        if "✗ NEW 失败" in s:
            sec = "new"
            continue
        if "FIXED（基线里已修好" in s:
            sec = "fixed"
            continue
        if "假阳性" in s and "复核" in s:
            sec = "false_positive"
            continue
        if s.startswith("[accept]"):
            sec = None
            if "(serial 段)" in s:
                res["serial_summary"] = s
                continue
            m = re.search(r"(\d+) failed,\s*(\d+) passed", s)
            if m:
                res["failed"], res["passed"] = int(m.group(1)), int(m.group(2))
                res["summary"] = s
            else:
                m = re.search(r"(\d+) passed", s)
                if m:
                    res["passed"] = int(m.group(1))
                    res["summary"] = s
            # errors 与 failed/passed 可同现（`1 failed, 112 passed, 8 errors`）
            m2 = re.search(r"(\d+) error", s)
            if m2:
                res["errors"] = int(m2.group(1))
            continue
        if sec and ln.startswith("  ") and s:
            res[sec].append(s)
    return res


def prune_baseline(path: Path, fixed_ids) -> list:
    """自修剪：只删除**实测已通过**（FIXED）的基线条目；头部注释与其余行逐字保留。"""
    ids = {x for x in (fixed_ids or []) if x}
    if not ids or not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    keep, removed = [], []
    for ln in lines:
        if ln.startswith("#") or not ln.strip():
            keep.append(ln)
        elif ln.strip() in ids:
            removed.append(ln.strip())
        else:
            keep.append(ln)
    if not removed:
        return []
    path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    return removed


def _snapshot_allowed() -> bool:
    return (os.environ.get("GK_TEST_GATE_ALLOW_SNAPSHOT") or "").strip() == "1"


def _write_report(rep: dict) -> None:
    log, latest = _report_paths()
    try:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    except OSError:
        pass
    try:
        latest.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def cmd_run(args) -> int:
    mode = args.mode
    budget = max(1, int(args.budget_s or _budget_from_env()))
    refresh = args.refresh or "auto"
    if refresh not in ("auto", "off", "force"):
        print(json.dumps({"ok": False, "error": "refresh 非法: %r" % refresh}))
        return EXIT_ENV
    if refresh == "force" and not _snapshot_allowed():
        print(json.dumps({"ok": False, "error": "refresh=force 须显式 GK_TEST_GATE_ALLOW_SNAPSHOT=1"
                          "（防误刷基线掩盖回归）", "exit": EXIT_ENV}))
        return EXIT_ENV
    try:
        argv = build_argv(mode, args.files)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return EXIT_ENV
    if refresh == "force":
        argv = ["bash", str(ACCEPT), "--snapshot"]

    env = dict(os.environ)
    env["GK_TEST_GATE"] = "1"          # 让下游（hook 子进程）认出"已在闸内"
    t0 = time.time()
    timed_out = False
    try:
        p = subprocess.run(argv, cwd=str(SKILL_DIR), env=env, capture_output=True,
                           text=True, timeout=budget, start_new_session=True)
        out = (p.stdout or "") + (p.stderr or "")
        rc = p.returncode
    except subprocess.TimeoutExpired as e:
        timed_out = True
        out = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes)
               else (e.stdout or ""))
        out += ((e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes)
                else (e.stderr or ""))
        rc = -1
    except OSError as e:
        print(json.dumps({"ok": False, "error": "accept 启动失败: %s" % e}))
        return EXIT_ENV
    wall = round(time.time() - t0, 2)

    parsed = parse_output(out)
    refreshed = []
    if refresh == "auto" and mode == "full" and not timed_out:
        refreshed = prune_baseline(BASELINE, parsed["fixed"])

    if timed_out:
        verdict, code = "BUDGET_EXCEEDED", EXIT_BUDGET
    elif parsed["new"]:
        verdict, code = "NEW_FAILURES", EXIT_RED
    elif rc not in (0, 1):
        verdict, code = "ENV_ERROR", EXIT_ENV
    else:
        verdict, code = "OK", EXIT_OK

    rep = {"schema": SCHEMA, "ts": _now(), "mode": mode, "argv": argv[1:],
           "selection": [f for f in (args.files or [])],
           "budget_s": budget, "wall_s": wall, "verdict": verdict, "exit": code,
           "accept_rc": rc, "passed": parsed["passed"], "failed": parsed["failed"],
           "errors": parsed["errors"], "summary": parsed["summary"],
           "new": parsed["new"], "fixed": parsed["fixed"],
           "false_positive": parsed["false_positive"], "baseline_refreshed": refreshed,
           "refresh": refresh, "bypass": False}
    _write_report(rep)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False))
    else:
        print(out.rstrip())
        print(json.dumps({"ok": code == EXIT_OK, "verdict": verdict, "exit": code,
                          "wall_s": wall, "budget_s": budget,
                          "new": len(parsed["new"]), "fixed": len(parsed["fixed"]),
                          "baseline_refreshed": len(refreshed)}, ensure_ascii=False))
    return code


def _latest() -> dict:
    _log, latest = _report_paths()
    try:
        return json.loads(latest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cmd_status(args) -> int:
    rep = _latest()
    if args.json:
        print(json.dumps(rep or {"ok": False, "error": "no_report"}, ensure_ascii=False))
        return 0 if rep else EXIT_ENV
    if not rep:
        print("test-gate: 无历史报告（先跑 `python3 scripts/gk_test_gate.py run --full`）")
        return EXIT_ENV
    print("test-gate: %s | %s | wall=%ss / budget=%ss | passed=%s failed=%s new=%d" % (
        rep.get("mode"), rep.get("verdict"), rep.get("wall_s"), rep.get("budget_s"),
        rep.get("passed"), rep.get("failed"), len(rep.get("new") or [])))
    return 0 if rep.get("verdict") == "OK" else EXIT_RED


def cmd_budget(args) -> int:
    rep = _latest()
    out = {"default_budget_s": _budget_from_env(),
           "last_budget_s": rep.get("budget_s"), "last_wall_s": rep.get("wall_s"),
           "last_verdict": rep.get("verdict"),
           "headroom_s": (rep.get("budget_s") - rep.get("wall_s")
                          if rep.get("budget_s") and rep.get("wall_s") is not None else None)}
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("budget: default=%ss last=%ss wall=%ss headroom=%ss verdict=%s" % (
            out["default_budget_s"], out["last_budget_s"], out["last_wall_s"],
            out["headroom_s"], out["last_verdict"]))
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(json.dumps({"ok": False, "error": "usage: run|status|budget",
                          "schema": SCHEMA}))
        return EXIT_ENV
    cmd, rest = argv[0], argv[1:]
    if cmd == "run":
        ap = argparse.ArgumentParser(prog="gk_test_gate.py run")
        ap.add_argument("--full", dest="mode", action="store_const", const="full")
        ap.add_argument("--changed", dest="mode", action="store_const", const="changed")
        ap.add_argument("--files", nargs="+", default=[])
        ap.add_argument("--budget-s", type=int, default=0)
        ap.add_argument("--refresh", default="auto")
        ap.add_argument("--json", action="store_true")
        a = ap.parse_args(rest)
        if not a.mode:
            a.mode = "subset" if a.files else "changed"
        return cmd_run(a)
    if cmd == "status":
        ap = argparse.ArgumentParser(prog="gk_test_gate.py status")
        ap.add_argument("--json", action="store_true")
        return cmd_status(ap.parse_args(rest))
    if cmd == "budget":
        ap = argparse.ArgumentParser(prog="gk_test_gate.py budget")
        ap.add_argument("--json", action="store_true")
        return cmd_budget(ap.parse_args(rest))
    print(json.dumps({"ok": False, "error": "未知子命令: %r（run|status|budget）" % cmd}))
    return EXIT_ENV


if __name__ == "__main__":
    raise SystemExit(main())
