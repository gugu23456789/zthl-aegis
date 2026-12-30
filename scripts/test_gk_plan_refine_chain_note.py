#!/usr/bin/env python3
"""MOA-CHAIN 前置可见性红先臂（2026-12-27）。

病象：`plan-refinement --run` 不带 `--chain` 时只做聚合（mode=moa_aggregate），
      链尾 finding/P·L·M/收敛/HTML 全未跑，直到封套 `CHAIN_INCOMPLETE` 才暴露（rc=1，批次已销毁）。
修法（不改默认——宿主 2026-10-16 裁定「--chain 默认关」）：preflight 播报
      `[gate] MOA-CHAIN — SKIPPED (--chain 未给；仅聚合、链尾须随后 moa-aggregate --chain)`，
      且 enqueue 的 next hint 明确「--run --chain 才是整链」。

红先口径：静态臂钉住「播报块存在且以 run_mode/chain_flag 守卫」；行为臂真跑 `--run --task-from-plan`
（沙箱 state + 最小计划）：无 `--chain` 时 stderr 必见 MOA-CHAIN/SKIPPED；带 `--chain` 时不得出现 SKIPPED。
"""
import json
import os
import subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent


def _posix(p) -> str:
    s = str(p).replace("\\", "/")
    if len(s) > 1 and s[1] == ":":
        s = "/mnt/" + s[0].lower() + s[2:]
    return s


def _sandbox(root: Path) -> Path:
    sb = root.resolve()
    sb.mkdir(parents=True, exist_ok=True)
    (sb / ".gatekeeper.state").write_text(
        json.dumps({"stage": "ECO-EDIT", "r_phase": "R1", "gate_data": {}},
                   ensure_ascii=False), encoding="utf-8", newline="\n")
    (sb / "plan.md").write_text(
        "# 测试计划\n\n<!-- META\ntarget_repo: skill\nworktree_needed: false\n"
        "project_type: standing\nphases: ECO-EDIT\n-->\n\n"
        "- **质询目标（逐字一致）**：MOA-CHAIN 前置播报臂\n",
        encoding="utf-8", newline="\n")
    return sb


def _run(sb: Path, extra: str):
    w = _posix(sb)
    env = {**os.environ, "STATE_FILE": f"{w}/.gatekeeper.state", "GK_PREFLIGHT_BALANCE": "0"}
    cmd = ('cd "%s" && bash gatekeeper-cli.sh plan-refinement %s/plan.md '
           '--task-from-plan --run %s' % (_posix(SKILL_DIR), w, extra))
    return subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=300, env=env)


def test_moa_chain_note_static_guard_exists():
    src = (SKILL_DIR / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    assert '_gk_gate_note "MOA-CHAIN" "SKIPPED"' in src
    assert 'run_mode && [ "$chain_flag" != "true" ]' in src
    assert '--run --chain' in src


def test_moa_chain_note_behavior_without_chain(tmp_path):
    r = _run(_sandbox(tmp_path), "")
    err = (r.stderr or "") + (r.stdout or "")
    assert "[gate] MOA-CHAIN" in err, err[-1200:]
    assert "SKIPPED" in err, err[-1200:]


def test_moa_chain_note_behavior_with_chain_not_skipped(tmp_path):
    r = _run(_sandbox(tmp_path), "--chain")
    err = (r.stderr or "") + (r.stdout or "")
    assert "[gate] MOA-CHAIN" not in err, err[-1200:]


# ── t4 收口（2026-12-27）：相位级 `--adjudicate` 的成功回执须自带 `hint` ──────────
def test_adjudicate_receipt_carries_skip_tail_hint():
    """回执不能只靠 stderr 说明「链尾未跑」（管道/只看 stdout 的消费方会漏）。

    病史：成功回执原只有 `ok`/`dispatched`/`mode`（`7040f176` 只补可观测性）；
    「跳过链尾」只写在 stderr 的 safe_termination 提示里（`52468361`）⟹ 只读回执的调用方
    仍不知道 P/L/M/收敛/HTML 未跑。本臂钉住：回执含 `hint` + 可执行补跑路径 + 与
    `--run --chain` 的关系（禁单独代替）。
    """
    src = (SKILL_DIR / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    lines = [l for l in src.splitlines() if '\\"mode\\":\\"batch\\"' in l]
    assert len(lines) == 1, "成功回执发射点不唯一（%d 处）⟹ 本臂需同步" % len(lines)
    rec = lines[0]
    assert '\\"hint\\":' in rec, "回执缺 hint（链尾跳过对 stdout 消费方不可见）"
    assert "勿单独用它代替 --run --chain" in rec, "hint 未点明「不得单独代替 --run --chain」"
    assert "moa-aggregate" in rec and "--chain" in rec, "hint 未给可执行的补跑路径"


def test_safe_termination_fix_same_scope_as_hint():
    """stderr 的 `fix` 与回执 `hint` **同一口径**（都指向 `--chain` 补跑 / `--run --chain`）。"""
    src = (SKILL_DIR / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    lines = [l for l in src.splitlines() if '"reason":"phase-level --adjudicate approve' in l]
    assert lines, "未找到 safe_termination 的 phase-level 提示行"
    assert "--run --chain" in lines[0], "fix 文案仍只提 --run（与 hint 口径分叉）"
    assert "moa-aggregate" in lines[0] and "--chain" in lines[0], "fix 未给补跑路径（--chain）"
