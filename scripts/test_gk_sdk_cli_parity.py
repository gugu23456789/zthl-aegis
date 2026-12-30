"""test_gk_sdk_cli_parity.py — CLI 对拍 + 默认契约 + 过滤面（S1/S2 收口，2026-12-22）

锁五条：
  ① `plan.lint` 的 CLI（`--json-compact`）与 SDK 的 findings **数量/级别序列一致**；
  ② `state_file` 默认契约：Client() 读 env `STATE_FILE`；
  ③ `finding.list(status=...)` 与底层过滤结果一致；
  ④ 锚签名：x-source 指向非函数符号 ⟹ `--check` 红；
  ⑤ `x-status` 非允许值 ⟹ `--check` 红。
"""
import json
import os
import subprocess
import sys

import gk_sdk
import gk_sdk_schema as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 2026-12-29：私仓计划在 `docs/`（属导出排除面）⟹ 公开树退回随包夹具计划（同一对拍判据）。
PLAN = os.path.join(ROOT, "docs", "plans", "2026-11-05-sdk-ification-plan.md")
if not os.path.isfile(PLAN):
    PLAN = os.path.join(ROOT, "examples", "fixtures", "quickstart_plan.md")


def _state(tmp_path, rows):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"gate_data": rows}), encoding="utf-8")
    return str(p)


def test_cli_plan_lint_matches_sdk():
    env = gk_sdk.Client(repo=ROOT).plan_lint(PLAN)
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "gk_plan_lint.py"),
                           PLAN, "--json-compact", "--repo", ROOT],
                          capture_output=True, text=True)
    cli = json.loads(proc.stdout.strip() or "[]")
    sdk = env["data"]["findings"]
    assert [(f["check"], f["level"]) for f in cli] == [(f["check"], f["level"]) for f in sdk]


def test_state_file_env_default(tmp_path, monkeypatch):
    st = _state(tmp_path, {"k": 7})
    monkeypatch.setenv("STATE_FILE", st)
    env = gk_sdk.Client(repo=ROOT).state_get("gate_data.k")
    assert env["ok"] and env["data"]["value"] == 7


def test_finding_status_filter(tmp_path, monkeypatch):
    import gk_finding
    rows = [{"id": "a", "status": "open"}, {"id": "b", "status": "closed"},
            {"id": "c", "status": "open"}]
    monkeypatch.setattr(gk_finding, "load_findings_union", lambda st: rows)
    c = gk_sdk.Client(state_file=_state(tmp_path, {}), repo=ROOT)
    got = c.finding_list(status="open")["data"]["findings"]
    assert got == [r for r in rows if r["status"] == "open"]


def test_anchor_requires_function_definition():
    s = S.load_schema()
    s["verbs"]["state.get"]["x-source"] = "scripts/gk_sdk_schema.py::SCHEMA_ID"
    out = S.check(s)
    assert out["ok"] is False
    assert any("def" in i for i in out["issues"]), out["issues"]


def test_x_status_enum_enforced():
    s = S.load_schema()
    s["verbs"]["state.get"]["x-status"] = "broken"
    out = S.check(s)
    assert out["ok"] is False
    assert any("x-status" in i for i in out["issues"]), out["issues"]


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
