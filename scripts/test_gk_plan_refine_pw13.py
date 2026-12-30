#!/usr/bin/env python3
"""ECC-15C401423873 红先臂：`plan-refinement` preflight 的 PW-13 下发门预演**必须真的跑**。

病史（已核实，非推断）：
  `gatekeeper-cli.sh` 的 preflight 只调 `plan-lint <plan> --json-compact`，**未传** `--task-file`
  ⟹ `gk_plan_lint.check_dispatch_readiness` 在 task 为空时直接 `return` ⟹ PW-13 **恒零 finding**、
  `--check-only` 全绿；直到 `--run` 才被 `gk_task_gate`（novel_phrase / 状态域）拒。
  §「代码存在性 ≠ 生效性」：`--task-file` 支持早已存在，缺的是**调用点接线**。

三臂（行为臂，真跑 CLI；禁 mock 预演逻辑本身）：
  ① task 可确定（`--task-from-plan` 提取成功）⟹ `gk_plan_lint.py` 的 argv **实带** `--task-file`，
     且该临时文件内容 == 计划「质询目标」行的提取值（不是空壳 flag）；
  ② task 不可确定 ⟹ 不传 `--task-file`（opt-in 零回归），但 stderr 必须播报
     `[gate] PW-13 … SKIPPED（无 task）`（跳过不得静默 = 同一个「假绿灯」病）；
  ③ 计划声明 `state_domain` 而域 state 文件缺失 ⟹ preflight `missing` 含 `state_domain_state`、
     `hint` 含 `discover --plan … --build-state`（可见提示，不静默），且**不阻断**（fail-soft）。
  ④（静态）plan-lint 调用点的 argv 数组**就地**带 `--task-file`（形态钉死，防行为臂偶然通过）；
  ⑤ `--task-from-plan` 的 task 在 check-only 即被判 high（leading_question）并阻断；
  ⑥ 含 novel_phrase 的 task 在 check-only 即被判 high（novel_phrase_ungrounded）并阻断。
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent

_TASK_LINE = "PW13 预演接线须把窄任务写进 task 文件"

_META_HEAD = """# 测试计划

<!-- META
target_repo: skill
worktree_needed: false
project_type: standing
phases: ECO-EDIT
{extra}-->

正文（PW-13 预演臂）。
"""

# 提取器判据（`cmd_plan_refinement` 的 `--task-from-plan` 段）：同一行含
# 「质询目标」+「逐字一致」+「）**：」，取该分隔符之后全文。


def _posix(p) -> str:
    """Windows 路径 → WSL 路径（`C:\\a\\b` → `/mnt/c/a/b`）；POSIX 路径原样返回。"""
    s = str(p).replace("\\", "/")
    if len(s) > 1 and s[1] == ":":
        s = "/mnt/" + s[0].lower() + s[2:]
    return s


def _sandbox(root: Path, *, with_task_line: bool, state_domain: str = "",
             task_text: str = _TASK_LINE) -> Path:
    """最小沙箱：一个 `STATE_FILE` + 一份含 META 的计划文档。"""
    sb = root.resolve()
    sb.mkdir(parents=True, exist_ok=True)
    (sb / ".gatekeeper.state").write_text(
        json.dumps({"stage": "ECO-EDIT", "r_phase": "R1", "gate_data": {}},
                   ensure_ascii=False), encoding="utf-8", newline="\n")
    extra = f"state_domain: {state_domain}\n" if state_domain else ""
    body = _META_HEAD.format(extra=extra) + (
        "\n- **质询目标（逐字一致）**：" + task_text + "\n" if with_task_line else "")
    (sb / "plan.md").write_text(body, encoding="utf-8", newline="\n")
    return sb


def _cli(sb: Path, args: str, extra_env: dict | None = None):
    """真跑 `plan-refinement <plan> …`（cwd = 技能根，与生产调用同形）。"""
    w = _posix(sb)
    env = {**os.environ, "STATE_FILE": f"{w}/.gatekeeper.state", "GK_PREFLIGHT_BALANCE": "0"}
    if extra_env:
        env.update(extra_env)
    cmd = 'cd "%s" && bash gatekeeper-cli.sh plan-refinement %s' % (_posix(SKILL_DIR), args)
    return subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True,
                          timeout=300, env=env)


def _payload(out: str) -> dict:
    """取输出里的 JSON 回包（gate 提示行可能排在其后 ⟹ 不能只取末行）。"""
    best: dict = {}
    for ln in out.strip().splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict):
            best = d
    return best


def _preflight(out: str) -> dict:
    return _payload(out).get("preflight") or {}


def _gate_note_lines(out: str, gate: str) -> list:
    """`_gk_gate_note` 的既有形态：`[gate] PW-XX<n空格> — <STATUS> (<detail>)`。"""
    return [ln for ln in out.splitlines() if ln.startswith(f"[gate] {gate}")]


def _real_python3() -> str:
    """CLI 侧 `python3` 的**真实**落点（在未注入 shim 的登录 shell 里解析，防自递归）。"""
    r = subprocess.run(["bash", "-lc", "command -v python3"], capture_output=True, text=True)
    return r.stdout.strip()


# gk_plan_lint 的 **argv 记录器**（不是 mock 任何判定逻辑）：只抄 argv 与 `--task-file`
#   指向的文件内容，然后 `exec` 真解释器 ⟹ plan-lint 的判定逐字不变，可核「确实传了」。
_PY_SHIM = """#!/bin/sh
printf '%s\\n' "$*" >> "$GK_PW13_ARGV_LOG"
_prev=""
for _a in "$@"; do
  if [ "$_prev" = "--task-file" ]; then cp "$_a" "$GK_PW13_TASKCOPY" 2>/dev/null || true; fi
  _prev="$_a"
done
exec "$GK_PW13_REAL_PY" "$@"
"""


def test_pw13_task_from_plan_passes_task_file(tmp_path):
    """臂①（红先）：`--task-from-plan` ⟹ plan-lint 的 argv 实带 `--task-file` + 内容正确。

    ⚠ 拦截器必须同时钉 `GK_PYTHON`（解释器解析单一事实源）：CLI 启动块会把
    `scripts/py_resolve.sh` 解析到的解释器**目录前置到 PATH**（gatekeeper-cli.sh L335-350）
    ⟹ 仅改 `PATH` 的拦截器会被它顶到后面、**永不执行**（首版实测：argv 日志为空 ⟹ 假绿）。
    `GK_PYTHON` = 拦截器自身 ⟹ `_gk_py_dir` 即拦截器目录（已在 PATH 首）⟹ 不发生前置搬移。
    """
    sb = _sandbox(tmp_path / "sb", with_task_line=True)
    real_py = _real_python3()
    assert real_py, "环境缺 python3：无法构建 argv 记录器（不得 skip，须先修环境）"
    bindir = tmp_path / "pw13bin"
    bindir.mkdir()
    shim = bindir / "python3"
    shim.write_text(_PY_SHIM, encoding="utf-8", newline="\n")
    shim.chmod(0o755)
    argv_log = tmp_path / "argv.log"
    task_copy = tmp_path / "task-copy.txt"
    r = _cli(sb, '"%s/plan.md" --task-from-plan --check-only' % _posix(sb), extra_env={
        "PATH": f"{_posix(bindir)}:{os.environ.get('PATH', '')}",
        "GK_PYTHON": _posix(shim),
        "GK_PW13_ARGV_LOG": _posix(argv_log),
        "GK_PW13_TASKCOPY": _posix(task_copy),
        "GK_PW13_REAL_PY": real_py,
    })
    out = r.stdout + r.stderr
    assert argv_log.exists(), f"plan-lint 未被调用（shim 无留痕）：{out[:600]}"
    lint_lines = [ln for ln in argv_log.read_text(encoding="utf-8").splitlines()
                  if "gk_plan_lint.py" in ln]
    assert lint_lines, f"preflight 未调用 gk_plan_lint.py：{argv_log.read_text()[:600]}"
    assert any("--task-file" in ln for ln in lint_lines), (
        "**PW-13 空转**：plan-lint 调用未传 --task-file（task 已可确定）⟹ "
        f"check_dispatch_readiness 恒零 finding。argv={lint_lines}")
    assert task_copy.exists(), "`--task-file` 指向的文件不可读（flag 是空壳）"
    assert task_copy.read_text(encoding="utf-8") == _TASK_LINE, (
        "`--task-file` 内容 ≠ 计划「质询目标」行提取值：%r" % task_copy.read_text(encoding="utf-8"))
    notes = _gate_note_lines(out, "PW-13")
    assert notes and not any("SKIPPED" in n for n in notes), (
        f"PW-13 预演未执行（task 已确定却播报跳过）：{notes or out[:400]}")


def test_pw13_without_task_says_skipped(tmp_path):
    """臂②：无 task ⟹ 不传 `--task-file`（零回归），但必须播报 `PW-13 … SKIPPED（无 task）`。"""
    sb = _sandbox(tmp_path / "sb", with_task_line=False)
    r = _cli(sb, '"%s/plan.md" --check-only' % _posix(sb))
    out = r.stdout + r.stderr
    notes = _gate_note_lines(out, "PW-13")
    assert notes, f"无 task 时 PW-13 全程静默（= 同一个假绿灯病）：{out[:600]}"
    assert any("SKIPPED" in n and "无 task" in n for n in notes), (
        f"跳过播报缺「无 task」语义（不得静默）：{notes}")
    assert "preflight" in _payload(out), f"--check-only 未产出 preflight：{out[:600]}"


def test_pw13_domain_state_missing_is_visible(tmp_path):
    """臂③：声明 `state_domain` 而域 state 缺失 ⟹ `missing`/`hint` 可见（不静默、不阻断）。"""
    dom = "skill.pw13" + uuid.uuid4().hex[:10]
    sb = _sandbox(tmp_path / "sb", with_task_line=False, state_domain=dom)
    assert not (sb / (".gatekeeper.state." + dom)).exists(), "测试前置：域 state 不应存在"
    r = _cli(sb, '"%s/plan.md" --check-only' % _posix(sb))
    out = r.stdout + r.stderr
    pf = _preflight(out)
    assert pf, f"未取到 preflight：{out[:600]}"
    assert r.returncode == 0, f"域 state 缺失不应阻断（fail-soft）：{out[:600]}"
    assert "state_domain_state" in (pf.get("missing") or []), (
        f"域 state 缺失未进 missing（静默）：missing={pf.get('missing')}")
    hint = pf.get("hint") or ""
    assert "build-state" in hint, f"缺可操作提示（discover --plan … --build-state）：{hint[:400]}"
    assert dom in hint, f"提示未点出缺失的域 token（不可审计）：{hint[:400]}"


# ── 臂④（静态）：调用点本身必须带 `--task-file`（argv 数组就地断言，防「行为臂偶然通过」）──
def test_pw13_call_site_passes_task_file():
    """臂④（静态·红先）：preflight 的 plan-lint 调用点**就地**拼 `--task-file`。

    行为臂①已证明「实传」，本条钉**形态**：旗标必须落在**同一 argv 数组**里
    （`_pl_args+=(--task-file …)`），不得是别处的死代码 / 空壳说明。
    """
    src = (SKILL_DIR / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    start = src.find('local -a _pl_args=("$plan_path" --json-compact)')
    assert start >= 0, "未见 preflight 的 plan-lint argv 数组（调用点形态变更，本臂需同步）"
    seg = src[start:start + 2500]
    end = seg.find('2>>"$GK_DBG_LOG")')             # 收口到 plan-lint 调用语句
    assert end > 0, "未定位 plan-lint 调用语句收口"
    seg = seg[:end]
    assert "_pl_args+=(--task-file" in seg, (
        "**PW-13 空转**：plan-lint 调用点未把 `--task-file` 拼进同一 argv 数组")
    assert 'python3 "$SKILL_DIR/scripts/gk_plan_lint.py" "${_pl_args[@]}"' in seg, (
        "plan-lint 未消费该 argv 数组（旗标拼了但没传）")


def _dispatch_findings(out: str) -> list:
    """preflight.plan_lint 里的 PW-DISPATCH 条目（`[{check, level, detail}]`）。"""
    return [it for it in (_preflight(out).get("plan_lint") or [])
            if isinstance(it, dict) and it.get("check") == "PW-DISPATCH"]


# ── 臂⑤（行为·红先）：`--task-from-plan` 的 task 在 **check-only** 即被下发门预演判死 ──
def test_pw13_task_from_plan_dispatch_blocked_at_check_only(tmp_path):
    """臂⑤（红先）：计划「质询目标」行含引导式断言（`必须`）⟹ `--task-from-plan --check-only`
    阶段即由 PW-13 报 **high**（leading_question）并阻断。

    修前：task 根本没进 plan-lint ⟹ 该条目**不存在**（`--check-only` 全绿到 `--run` 才炸）。
    """
    sb = _sandbox(tmp_path / "sb", with_task_line=True,
                  task_text="必须把窄任务写进 task 文件")
    r = _cli(sb, '"%s/plan.md" --task-from-plan --check-only' % _posix(sb))
    out = r.stdout + r.stderr
    allf = _dispatch_findings(out)
    highs = [f for f in allf if f.get("level") == "high"]
    assert highs, f"check-only 未按 PW-13 预演阻断（PW-DISPATCH={allf}）：{out[:600]}"
    assert "leading_question" in json.dumps(highs, ensure_ascii=False), (
        f"预演未给出 leading_question 真因：{highs}")
    assert r.returncode != 0, f"PW-13 high 竟放行：{out[:400]}"
    notes = _gate_note_lines(out, "PW-13")
    assert any("BLOCKED" in n for n in notes), f"PW-13 未播报阻断：{notes or out[:400]}"


# ── 臂⑥（行为·红先）：含 novel_phrase 的 task 在 check-only 即被阻断（PW-13 high）──
def test_pw13_novel_phrase_task_blocks_check_only(tmp_path):
    """臂⑥（红先）：显式 `--task` 含**语料不可证**的 CJK 长串（novel_phrase_ungrounded）
    ⟹ `--check-only` 即由 PW-13 报 high 并阻断（不必等到 `--run` 的 `gk_task_gate`）。"""
    sb = _sandbox(tmp_path / "sb", with_task_line=False)
    novel = "打通量子隧穿共振腔的联调"
    r = _cli(sb, '"%s/plan.md" --task "%s" --check-only' % (_posix(sb), novel))
    out = r.stdout + r.stderr
    allf = _dispatch_findings(out)
    highs = [f for f in allf if f.get("level") == "high"]
    assert highs, f"novel_phrase 未在 check-only 阻断（PW-DISPATCH={allf}）：{out[:600]}"
    blob = json.dumps(highs, ensure_ascii=False)
    assert "novel_phrase_ungrounded" in blob, f"预演未给出真因 novel_phrase_ungrounded：{highs}"
    assert novel in blob, f"预演未点名不可证长串（不可修）：{highs}"
    assert r.returncode != 0, f"PW-13 high 竟放行：{out[:400]}"
