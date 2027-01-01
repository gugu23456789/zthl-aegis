#!/usr/bin/env python3
"""test_gk_t1a_instrumentation.py — T1a state.stage 透传 + CLI/链站 wall 薄埋点测试。"""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "gatekeeper-cli.sh"


def _fixture(tmp_path: Path):
    """最小 state + 捕获 GK_SUBAGENT_STAGE 的桩解释器。"""
    state = tmp_path / "st.json"
    state.write_text(json.dumps({
        "stage": "ECO-VERIFY", "r_phase": "R1", "branch": "master", "worktree": "",
        "gate_data": {"project_type": "standing"},
    }, ensure_ascii=False), encoding="utf-8")
    cap = tmp_path / "stage_capture.txt"
    stub = tmp_path / "stub.sh"
    stub.write_text("#!/bin/sh\nprintf '%s' \"$GK_SUBAGENT_STAGE\" > \"$GK_STAGE_CAPTURE\"\nread -r _x || true\necho STUB_CALLED\nexit 0\n",
                    encoding="utf-8")
    stub.chmod(0o755)
    nogx = tmp_path / "no-gitnexus"
    nogx.mkdir(exist_ok=True)
    return state, stub, cap, nogx


def _env(tmp_path: Path, state, stub, cap, nogx, wall_log=None):
    """与既有派发桩测试同形的最小环境；外挂墙钟日志到 tmp_path。"""
    env = dict(os.environ)
    for k in ("GK_BATCH_PLAN", "GK_BATCH_NARROW", "GK_BATCH_EPOCH", "GK_ARM_GROUP",
              "GK_ARM_DELTA", "GK_ILLEGAL_ALARM_LOG", "GK_ILLEGAL_DISPATCH_KILL",
              "GK_DEFAULT_REASON", "GK_SUBAGENT_STAGE"):
        env.pop(k, None)
    env.update({
        "STATE_FILE": str(state), "STATE_FILE_EXPLICIT": "1",
        "GK_STATE_DOMAIN_ROUTE": "0", "GK_ALLOW_STALE_CTX": "1",
        "GK_ALLOW_STALE_BASELINE": "1",
        "SUBAGENT_DS_RETRY": "0", "GK_MIMO_DISABLED": "1",
        "GK_SANDBOX_SUBAGENT": "0", "SUAGENT_PYTHON": str(stub),
        "GK_STAGE_CAPTURE": str(cap),
        "GK_SUBAGENT_REPORT_DIR": str(tmp_path / "subagent-reports"),
        "GK_GX_DIR": str(nogx), "GK_GX_TIMEOUT": "2", "GK_GX_STATUS_TIMEOUT": "2",
        "GK_CLI_WALL_LOG": str(wall_log or (tmp_path / "cli-wall.jsonl")),
        "GK_ILLEGAL_ALARM_LOG": str(tmp_path / "alarm.jsonl"),
    })
    return env


def test_stage_env_passed_to_subagent_and_wall_logged(tmp_path):
    """state.stage 进入 GK_SUBAGENT_STAGE 传给子代理；CLI 分发写 wall JSONL。"""
    state, stub, cap, nogx = _fixture(tmp_path)
    wall = tmp_path / "cli-wall.jsonl"
    env = _env(tmp_path, state, stub, cap, nogx, wall)
    r = subprocess.run(["bash", str(CLI), "monitor", "--subagent", "通用任务", "--role", "reporter"],
                       cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=240)
    assert "STUB_CALLED" in r.stdout, (r.returncode, r.stdout[-800:], r.stderr[-800:])
    assert cap.read_text(encoding="utf-8").strip() == "ECO-VERIFY", cap.read_text(encoding="utf-8")
    assert wall.exists(), "CLI 分发未写 wall 日志"
    rows = [json.loads(ln) for ln in wall.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert rows and any(x.get("cmd") == "monitor" and isinstance(x.get("wall_ms"), int)
                        and x.get("stage") == "ECO-VERIFY" for x in rows), rows


def test_cli_wall_can_be_disabled(tmp_path):
    """GK_CLI_WALL_LOG=0 显式关闭薄埋点（测试/隔离场景）。"""
    state, stub, cap, nogx = _fixture(tmp_path)
    env = _env(tmp_path, state, stub, cap, nogx, tmp_path / "wall2.jsonl")
    env["GK_CLI_WALL_LOG"] = "0"
    r = subprocess.run(["bash", str(CLI), "help"], cwd=str(ROOT), capture_output=True,
                       text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-500:]
    assert not (tmp_path / "wall2.jsonl").exists(), "GK_CLI_WALL_LOG=0 时仍写了墙钟日志"
