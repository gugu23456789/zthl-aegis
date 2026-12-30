#!/usr/bin/env python3
"""sdk_quickstart.py — `gk-sdk/1` 最小参考客户端（A3，2026-12-22）

验收（P6 A3）：WSL / Windows 双形态可跑；**零额外依赖**（仅 stdlib + 本仓模块）；
5 分钟内完成一次 read + evaluate 调用。

用法：`python3 examples/sdk_quickstart.py`
输出：每步一行（动词/ok/error/evidence），末行一个 JSON 汇总；rc 0 = 全部通过。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (ROOT, os.path.join(ROOT, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gk_sdk              # noqa: E402 — 仓库根 import（不打包、不写 pyproject）
import gk_sdk_schema as S  # noqa: E402 — 契约单源

FIX = os.path.join(ROOT, "examples", "fixtures")


def main():
    c = gk_sdk.Client(state_file=os.path.join(FIX, "quickstart_state.json"), repo=ROOT)
    calls = [
        ("state.get", lambda: c.state_get("gate_data.demo")),
        ("finding.list", lambda: c.finding_list()),
        ("plan.lint", lambda: c.plan_lint(os.path.join(FIX, "quickstart_plan.md"))),
    ]
    all_ok = True
    for verb, fn in calls:
        env = fn()
        check = S.validate(verb, env)
        ok = bool(env.get("ok")) and bool(check.get("ok"))
        all_ok = all_ok and ok
        print("[%-13s] ok=%-5s error=%-8s evidence=%s"
              % (verb, env.get("ok"), env.get("error"), str(env.get("evidence_id"))[:8]))
    print(json.dumps({"ok": all_ok, "steps": len(calls)}, ensure_ascii=False))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
