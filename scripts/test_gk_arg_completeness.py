#!/usr/bin/env python3
"""参数完整性 fail-loud 红先臂（2026-12-27）。

病象（读码 + 实测）：
  · `plan-refinement` 参数解析末支是 `*) target="$1"`（**无** `-*)` 前置）⟹ 未知/拼错 flag
    （`--chian`）被吞成计划路径，**不报错**；第二个位置参数静默覆盖 target ⟹「可随意传错参」。
  · `audit --coverage` / `--crossfull` 的 `-*) shift` 静默丢弃未知 flag ⟹ 拼错 `--bse` 后
    仍按默认基准出绿（假证据，且无告警）。
修法：未知 flag 一律 fail-loud（rc=2 + usage 列全相位），第二个位置参数判错；`audit` 两处
只放行自名重入（`--coverage` / `--crossfull`）。

臂：
  ① `plan-refinement --chian` ⟹ `unknown flag` + rc=2（且不得进入 preflight/enqueue）；
  ② `plan-refinement <plan> <extra>` ⟹ 多余的位置参数 + rc=2；
  ③ `audit --coverage --bse` ⟹ `unknown flag` + rc=2；
  ④ `audit --crossfull --isolate=true` ⟹ `unknown flag` + rc=2；
  ⑤ `audit --pdg --symbl` / `audit --pr --limt` ⟹ `unknown flag` + rc=2；
  ⑥ `audit --pdg <位置参数>` ⟹ 未知位置参数 + rc=2（该模式无位置参数语义）；
  ⑦ 静态：各解析器都是 fail-loud 形态（防行为臂偶然通过）；登记表全链声明 required_flags
     且 `/gk-refine` 声明 forbidden_flags（声明式校验的另一半，见 test_gk_docgen_facts.py）。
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
        "- **质询目标（逐字一致）**：参数完整性 fail-loud 臂\n",
        encoding="utf-8", newline="\n")
    (sb / "other.md").write_text("# 另一个计划\n", encoding="utf-8", newline="\n")
    return sb


def _run(sb: Path, args: str):
    w = _posix(sb)
    env = {**os.environ, "STATE_FILE": f"{w}/.gatekeeper.state", "GK_PREFLIGHT_BALANCE": "0"}
    cmd = 'cd "%s" && bash gatekeeper-cli.sh %s' % (_posix(SKILL_DIR), args)
    return subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=300, env=env)


def _out(r) -> str:
    return (r.stdout or "") + (r.stderr or "")


# ── 臂① 未知 flag（拼错）必须 fail-loud，不得吞成计划路径 ──────────────────────
def test_plan_refine_unknown_flag_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, 'plan-refinement "%s/plan.md" --chian' % _posix(sb))
    out = _out(r)
    assert r.returncode == 2, "未知 flag 未 fail-loud（rc=%s）：%s" % (r.returncode, out[-800:])
    assert "unknown flag: --chian" in out, out[-800:]
    assert '"preflight"' not in out, "未知 flag 竟进入 preflight（应在解析期直接拒绝）：%s" % out[-800:]


# ── 臂② 第二个位置参数必须判错（原实现静默覆盖 target）────────────────────────
def test_plan_refine_second_positional_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, 'plan-refinement "%s/plan.md" "%s/other.md"'
             % (_posix(sb), _posix(sb)))
    out = _out(r)
    assert r.returncode == 2, "第二个位置参数未 fail-loud（rc=%s）：%s" % (r.returncode, out[-800:])
    assert "多余的位置参数" in out, out[-800:]


# ── 臂③ audit --coverage 的未知 flag（原 `-*) shift` 静默丢弃）────────────────
def test_audit_coverage_unknown_flag_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, "audit --coverage --bse HEAD~1")
    out = _out(r)
    assert r.returncode == 2, "audit --coverage 未知 flag 未 fail-loud（rc=%s）：%s" % (
        r.returncode, out[-800:])
    assert "unknown flag: --bse" in out, out[-800:]


# ── 臂④ audit --crossfull 的未知 flag（原 `-*) shift` 静默丢弃）──────────────
def test_audit_crossfull_unknown_flag_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, "audit --crossfull --isolate=true")
    out = _out(r)
    assert r.returncode == 2, "audit --crossfull 未知 flag 未 fail-loud（rc=%s）：%s" % (
        r.returncode, out[-800:])
    assert "unknown flag: --isolate=true" in out, out[-800:]


# ── 臂⑤ audit --pdg / --pr 的未知 flag（原 `*) shift` 静默丢弃）──────────────
def test_audit_pdg_unknown_flag_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, "audit --pdg --symbl foo")
    out = _out(r)
    assert r.returncode == 2, "audit --pdg 未知 flag 未 fail-loud（rc=%s）：%s" % (
        r.returncode, out[-800:])
    assert "unknown flag: --symbl" in out, out[-800:]


def test_audit_pr_unknown_flag_fail_loud(tmp_path):
    sb = _sandbox(tmp_path)
    r = _run(sb, "audit --pr --base HEAD~1 --limt 3")
    out = _out(r)
    assert r.returncode == 2, "audit --pr 未知 flag 未 fail-loud（rc=%s）：%s" % (
        r.returncode, out[-800:])
    assert "unknown flag: --limt" in out, out[-800:]


def test_audit_pdg_unknown_positional_fail_loud(tmp_path):
    """`--pdg`/`--pr` 无位置参数语义：多余位置参数同样判错（原 `*) shift` 静默丢）。"""
    sb = _sandbox(tmp_path)
    r = _run(sb, "audit --pdg stray_positional")
    out = _out(r)
    assert r.returncode == 2, "audit --pdg 未知位置参数未 fail-loud（rc=%s）：%s" % (
        r.returncode, out[-800:])
    assert "未知位置参数" in out, out[-800:]


# ── 臂⑦ 静态：解析器均为 fail-loud 形态（防行为臂偶然通过）───────────────
def test_parsers_are_fail_loud_static():
    src = (SKILL_DIR / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    # monitor（既有）+ plan-refinement + coverage + crossfull + pdg + pr = 至少 6 处未知 flag 播报
    assert src.count("unknown flag: $1") >= 6, "未知 flag fail-loud 播报点少于 6 处"
    assert "多余的位置参数" in src, "plan-refinement 缺第二个位置参数判错"
    assert src.count("未知位置参数") >= 2, "--pdg / --pr 缺位置参数判错"
    # 历史静默形态必须消失（`-*) shift` 曾同时吞掉 coverage/crossfull 的拼错 flag）
    assert src.count("-*) shift ;;") < 2, "仍有解析器静默吞未知 flag（`-*) shift`）"
