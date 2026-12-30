#!/usr/bin/env python3
"""test_gk_plan_refinement_doc.py — 计划质询正本生成器红先臂（2026-11-18）。

守四件事：
  ① 文档事实**派生自活代码**（换 `_F17` / flag / 必需字段，文档跟着变）；
  ② `--check` 能判漂移，缺源文件 fail-loud（不产出空壳假绿）；
  ③ 产物不含仓外 `skills/plan-refinement` 指针（防断链复发）；
  ④ 真实仓库的文档与代码同步。
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import gk_plan_refinement_doc as M  # noqa: E402

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

_CLI = """cmd_plan_refinement() {
  local x
  while [ $# -gt 0 ]; do
    case "$1" in
      # --alpha：自定义臂
      --alpha) x="${2:-}"; shift 2 ;;
      --beta) y=1; shift ;;
      *) break ;;
    esac
  done
  echo '{"ok":false,"error":"--run 与 --alpha 互斥","exit_code":2}'
}
cmd_monitor() { :; }
"""

_INSTR = '''_PLAN_REFINEMENT_INSTRUCTIONS = """你是审查者。
你的任务: 执行 plan-refinement v9.9 流水线。

## 阶段0: 分类
- 类型 A
- 类型 B

## 7维评分 (各1-100)
 alpha (范围控制): 每个任务有证据
 beta (证据链): 有锚

## 输出 JSON（唯一权威模板）
{
  "plan_type":"a|b",
  "score":{"alpha":0,"beta":0},
  "conclusion":"..."
}
"""
_PLAN_REQUIRED_FIELDS = ("constraint_matrix", "verification_checklist")
'''


def _fake(tmp_path, f17='(("F1", "范围"), ("F2", "依赖"))', with_agg=True):
    sd = tmp_path / "skill"
    (sd / "scripts").mkdir(parents=True)
    (sd / "references").mkdir()
    (sd / "gatekeeper-cli.sh").write_text(_CLI, encoding="utf-8")
    (sd / "scripts" / "subagent_runner.py").write_text(_INSTR, encoding="utf-8")
    if with_agg:
        (sd / "scripts" / "gk_moa_aggregate.py").write_text(
            "_F17 = %s\n" % f17, encoding="utf-8")
    shutil.copy(HERE / "gk_mechanism_docs.py", sd / "scripts" / "gk_mechanism_docs.py")
    (sd / "references" / "mechanism-registry.json").write_text(json.dumps({
        "schema": "gk-mechanism-registry/1",
        "mechanisms": [{"id": "plan-refinement", "title": "计划质询",
                        "doc": "references/plan-refinement.md",
                        "entrypoints": ["scripts/subagent_runner.py"],
                        "cli": [], "tests": []}],
    }), encoding="utf-8")
    return sd


def test_derives_every_fact_from_live_sources(tmp_path):
    sd = _fake(tmp_path)
    text = M.render(sd)
    assert "| F1 | 范围 |" in text and "| F2 | 依赖 |" in text
    assert "`--alpha`" in text and "`--beta`" in text
    assert "--run 与 --alpha 互斥" in text
    assert "constraint_matrix" in text and "verification_checklist" in text
    assert "阶段0: 分类" in text
    assert "v9.9" in text
    assert "| `alpha` | 范围控制 — 每个任务有证据 |" in text
    assert "`plan_type`" in text and "`conclusion`" in text


def test_single_occurrence_for_duplicated_flag(tmp_path):
    sd = _fake(tmp_path)
    cli = (sd / "gatekeeper-cli.sh").read_text(encoding="utf-8")
    cli = cli.replace("      --beta) y=1; shift ;;\n",
                      "      --beta) y=1; shift ;;\n      --beta) y=2; shift ;;\n")
    (sd / "gatekeeper-cli.sh").write_text(cli, encoding="utf-8")
    assert M.render(sd).count("`--beta`") == 1


def test_check_detects_drift(tmp_path):
    sd = _fake(tmp_path)
    assert M.main(["--write", "--skill-dir", str(sd)]) == 0
    assert M.check(sd)["ok"] is True
    p = sd / M.DOC
    p.write_text(p.read_text(encoding="utf-8") + "\n手改\n", encoding="utf-8")
    r = M.check(sd)
    assert r["ok"] is False and "漂移" in r["detail"]


def test_missing_source_fails_loud(tmp_path):
    sd = _fake(tmp_path, with_agg=False)
    with pytest.raises(ValueError):
        M.render(sd)
    assert M.main(["--write", "--skill-dir", str(sd)]) == 1


def test_deterministic(tmp_path):
    sd = _fake(tmp_path)
    assert M.render(sd) == M.render(sd)


def test_no_out_of_repo_pointer(tmp_path):
    sd = _fake(tmp_path)
    assert "skills/plan-refinement" not in M.render(sd)


def test_real_repo_doc_in_sync():
    r = M.check(SKILL)
    assert r["ok"] is True, r
