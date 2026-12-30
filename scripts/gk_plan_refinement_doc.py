#!/usr/bin/env python3
"""gk_plan_refinement_doc.py — 计划质询（R 侧）机制正本的**生成器**（2026-11-18）。

为什么生成：仓外 `plan-refinement/SKILL.md` 无 VCS、已漂到 v2.3，而实际执行的是
`subagent_runner._PLAN_REFINEMENT_INSTRUCTIONS`（v2.2）+ `gk_moa_aggregate._F17`。
手写第二份必然再次漂移 ⟹ 本文从**活代码**派生，`--check` 只比对不写盘。

派生源（单一事实源，禁在本文里手写同类事实）：
  · `gatekeeper-cli.sh::cmd_plan_refinement` —— 命令面 flags + 相位互斥/前置约束文案
  · `scripts/subagent_runner.py`            —— 审查流水线（阶段）、7 维评分、输出契约、必需字段
  · `scripts/gk_moa_aggregate.py`           —— F1–F7 失败模式表（`_F17`）

用法:
  python3 scripts/gk_plan_refinement_doc.py --write
  python3 scripts/gk_plan_refinement_doc.py --check   # 漂移 → exit 1
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = "references/plan-refinement.md"
CLI = "gatekeeper-cli.sh"
RUNNER = "scripts/subagent_runner.py"
AGG = "scripts/gk_moa_aggregate.py"
REGISTRY = "references/mechanism-registry.json"
MECH_ID = "plan-refinement"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _ast_const(path: Path, name: str):
    """取模块级字面量常量（`NAME = <literal>`）；找不到 ⟹ 抛 ValueError（fail-loud）。"""
    tree = ast.parse(_read(path), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    try:
                        return ast.literal_eval(node.value)
                    except (ValueError, SyntaxError) as e:
                        raise ValueError("%s 不是字面量：%s" % (name, e))
    raise ValueError("%s 未定义（源=%s）" % (name, path))


def _func_body(text: str, func: str) -> str:
    m = re.search(r"(?m)^%s\(\)\s*\{" % re.escape(func), text)
    if not m:
        raise ValueError("函数未找到：%s" % func)
    rest = text[m.end():]
    nxt = re.search(r"(?m)^(?:cmd_[A-Za-z0-9_]+\(\)|# -{5,})", rest)
    return rest[:nxt.start()] if nxt else rest


def _cli_flags(body: str) -> list[tuple[str, str]]:
    """从 `case "$1" in` 的 flags 分支提取 (flag, 说明)；说明取紧邻上方的注释块。"""
    lines = body.splitlines()
    out, seen = [], set()
    flag_rx = re.compile(r"^\s{6}(--[A-Za-z0-9-]+)\)")
    for i, ln in enumerate(lines):
        m = flag_rx.match(ln)
        if not m:
            continue
        flag = m.group(1)
        if flag in seen:
            continue
        seen.add(flag)
        desc = []
        j = i - 1
        while j >= 0 and lines[j].strip().startswith("#"):
            desc.insert(0, lines[j].strip().lstrip("#").strip())
            j -= 1
        text = " ".join(x for x in desc if x)
        # 只采信**点名该 flag** 的注释：否则易把上一条注释误挂到下一个 flag（实装里就有）。
        out.append((flag, text if flag in text else ""))
    if not out:
        raise ValueError("cmd_plan_refinement 未解析到任何 flag")
    return out


def _cli_constraints(body: str) -> list[str]:
    """相位约束：取 CLI 自己会返回的 `error` 文案（含互斥/仅与/需要/须为）。"""
    keys = ("互斥", "仅与", "需要", "须为", "不能")
    out = []
    for m in re.finditer(r"echo '\{\"ok\":false,\"error\":\"([^\"]+)\"", body):
        msg = m.group(1)
        if any(k in msg for k in keys) and msg not in out:
            out.append(msg)
    return out


def _sections(instructions: str) -> list[tuple[str, list[str]]]:
    """按 `## ` 切段 ⟹ [(标题, 正文行)]，保持源顺序。"""
    secs, title, body = [], "", []
    for ln in instructions.splitlines():
        if ln.startswith("## "):
            if title:
                secs.append((title, body))
            title, body = ln[3:].strip(), []
        elif title:
            body.append(ln)
    if title:
        secs.append((title, body))
    return secs


def _dims(body: list[str]) -> list[tuple[str, str]]:
    out = []
    for ln in body:
        m = re.match(r"^\s*([a-z][a-z0-9_]*)\s*\(([^)]*)\)\s*[:：]\s*(.+)$", ln)
        if m:
            out.append((m.group(1), "%s — %s" % (m.group(2), m.group(3).strip())))
    return out


def _json_block(lines: list[str]) -> str:
    """取正文中的 JSON 对象：优先 ```json 围栏，否则按花括号配平提取（实装模板无围栏）。"""
    inside, buf = False, []
    for ln in lines:
        if ln.strip().startswith("```"):
            if inside:
                return "\n".join(buf).rstrip()
            inside = True
            continue
        if inside:
            buf.append(ln)
    start = next((i for i, ln in enumerate(lines) if ln.strip().startswith("{")), None)
    if start is None:
        raise ValueError("输出 JSON 块缺失")
    depth, out = 0, []
    for ln in lines[start:]:
        out.append(ln)
        depth += ln.count("{") - ln.count("}")
        if depth == 0:
            return "\n".join(out).rstrip()
    raise ValueError("输出 JSON 块不闭合")


def _output_keys(block: str) -> list[str]:
    """顶层键（按花括号深度=1 且后随冒号）；支持同一行多个键。"""
    keys, depth = [], 0
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[{}]', block):
        tok = m.group(0)
        if tok == "{":
            depth += 1
        elif tok == "}":
            depth -= 1
        elif depth == 1:
            j = m.end()
            while j < len(block) and block[j] in " \t":
                j += 1
            if j < len(block) and block[j] == ":":
                keys.append(json.loads(tok))
    return keys


def _mech_block(sd: Path) -> str:
    sys.path.insert(0, str(sd / "scripts"))
    import gk_mechanism_docs as M  # noqa: PLC0415
    reg = json.loads(_read(sd / REGISTRY))
    for m in reg.get("mechanisms") or []:
        if m.get("id") == MECH_ID:
            return M.render_block(m, sd)
    raise ValueError("机制登记缺失：%s（先补 %s）" % (MECH_ID, REGISTRY))


def render(skill_dir=None) -> str:
    sd = Path(skill_dir) if skill_dir else ROOT
    for rel in (CLI, RUNNER, AGG):
        if not (sd / rel).is_file():
            raise ValueError("源文件缺失：%s" % rel)
    cli_text = _read(sd / CLI)
    body = _func_body(cli_text, "cmd_plan_refinement")
    flags = _cli_flags(body)
    constraints = _cli_constraints(body)

    runner = sd / RUNNER
    instructions = _ast_const(runner, "_PLAN_REFINEMENT_INSTRUCTIONS")
    required = _ast_const(runner, "_PLAN_REQUIRED_FIELDS")
    if not isinstance(instructions, str) or not isinstance(required, (list, tuple)):
        raise ValueError("subagent_runner 常量类型不符")
    ver_m = re.search(r"plan-refinement v(\d+\.\d+)", instructions)
    version = ver_m.group(1) if ver_m else "unknown"

    secs = _sections(instructions)
    phases = [(t, b) for t, b in secs if t.startswith("阶段")]
    inject = next((b for t, b in secs if t.startswith("自动注入挑战")), [])
    dim_body = next((b for t, b in secs if t.startswith("7维评分")), [])
    out_body = next((b for t, b in secs if t.startswith("输出 JSON")), [])
    dims = _dims(dim_body)
    jblock = _json_block(out_body)
    keys = _output_keys(jblock)
    if not phases or not dims or not keys:
        raise ValueError("流水线解析不完整（阶段=%d 维度=%d 键=%d）"
                         % (len(phases), len(dims), len(keys)))

    f17 = _ast_const(sd / AGG, "_F17")

    out = [
        "# 计划质询（Plan Refinement）—— 机制正本",
        "",
        "> 本文件由 `scripts/gk_plan_refinement_doc.py` 从**活代码**生成，勿手改。",
        "> 派生源：`gatekeeper-cli.sh`（命令面）、`scripts/subagent_runner.py`（协议与输出契约）、",
        "> `scripts/gk_moa_aggregate.py`（失败模式表）。漂移检测：",
        "> `python scripts/gk_plan_refinement_doc.py --check`。",
        "",
        "## 0. 定位",
        "",
        "计划质询是**语义侧（R 侧）**：CLI 入队 `3×K` 条臂 → 子代理按下面的流水线逐条质询 →",
        "`moa-aggregate` 聚合 → `adjudicate` 裁决。**写侧机检**（结构/锚点/判据）在",
        "`scripts/gk_plan_lint.py` 与 `references/plan-sdk.md`，两边不复制判据。",
        "",
        "协议版本：**v%s**（取自 `subagent_runner._PLAN_REFINEMENT_INSTRUCTIONS`）。" % version,
        "",
        "## 1. 命令面（取自 `cmd_plan_refinement`）",
        "",
        "flag 清单（源码顺序）：%s。" % " · ".join("`%s`" % f for f, _ in flags),
    ]
    if constraints:
        out += ["", "相位约束（取自 CLI 自身错误文案，违规即非零退出）：", ""]
        out += ["- %s" % c for c in constraints]
    out += ["", "## 2. 审查流水线（逐字取自实装提示词）", ""]
    for title, plines in phases:
        out.append("### %s" % title)
        out.append("")
        body_txt = "\n".join(plines).strip("\n")
        if body_txt:
            out.append(body_txt)
        out.append("")
    if inject:
        out += ["### 自动注入挑战", "", "\n".join(inject).strip("\n"), ""]
    out += ["## 3. 失败模式 F1–F7（单一事实源：`gk_moa_aggregate._F17`）", "",
            "| 代号 | 名称 |", "|:--|:--|"]
    out += ["| %s | %s |" % (code, name) for code, name in f17]
    out += ["", "> 本表**不得在别处新增维度**；增删改只改 `_F17` 后重跑本生成器。", ""]
    out += ["## 4. 评分维度（7 维，取自实装提示词）", "", "| 维度 | 判据 |", "|:--|:--|"]
    out += ["| `%s` | %s |" % (n, d.replace("|", "\\|")) for n, d in dims]
    out += ["", "## 5. 输出契约", "",
            "必需字段（runner 侧机检；缺失 → 重试 1 次 → 仍缺则 `verification.status=incomplete`）：",
            ""]
    out += ["- `%s`" % f for f in required]
    out += ["", "顶层键（实装模板）：", "", "```json", jblock, "```", "",
            "键清单：%s。" % " · ".join("`%s`" % k for k in keys), "",
            "## 6. 聚合与裁决", "",
            "- 聚合入口：`gatekeeper-cli.sh moa-aggregate --batch <id>`（批内 `3×K` 臂；`batch_id` 由 CLI 计算）。",
            "- 逐断言结构优先于散文：`assertions[]`（`assertion_id/verdict/source/quote/anchor`）。",
            "- 人评：散文结论 → `finding from-prose` → `finding score` → `adjudicate`（页面不渲染 agent 分值）。",
            "- 臂级标量分单源：模型自报 `overall_score`，缺省由 `seven_dim_score` 派生。",
            "",
            "## 7. 机制面（自动生成，勿手改）", "",
            _mech_block(sd), "",
            "## 8. 非目标", "",
            "- 不替代写侧机检（`gk_plan_lint`）：R 侧只做语义质询与评分，不判 D1–D4 结构项。",
            "- 不在文档里复制判据：本文件所有事实均由生成器从代码派生，手改会被 `--check` 判红。",
            "- 不依赖仓外 `plan-refinement/SKILL.md`：该文件无 VCS，仅作历史参考，不构成单一事实源。",
            "",
        ]
    return "\n".join(out)


def check(skill_dir=None) -> dict:
    sd = Path(skill_dir) if skill_dir else ROOT
    p = sd / DOC
    if not p.is_file():
        return {"ok": False, "doc": DOC, "detail": "文档不存在（跑 --write）"}
    want = render(sd)
    got = _read(p)
    if got == want:
        return {"ok": True, "doc": DOC, "detail": "与活代码一致"}
    return {"ok": False, "doc": DOC, "detail": "漂移：文档与活代码不一致（跑 --write）"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="计划质询机制正本生成器")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--skill-dir", default="")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    sd = Path(ns.skill_dir) if ns.skill_dir else ROOT
    try:
        if ns.write:
            text = render(sd)
            (sd / DOC).write_text(text, encoding="utf-8")
            out = {"ok": True, "doc": DOC, "detail": "已写盘"}
        else:
            out = check(sd)
    except (OSError, ValueError) as e:
        out = {"ok": False, "doc": DOC, "detail": "%s: %s" % (type(e).__name__, e)}
    if ns.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(("OK " if out.get("ok") else "FAIL ") + out.get("detail", ""))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
