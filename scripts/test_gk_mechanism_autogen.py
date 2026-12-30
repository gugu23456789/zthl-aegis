#!/usr/bin/env python3
"""机制正本自动吸收/扩展单测（2026-12-23）。

覆盖：吸收既有机制家族 / 扩展最接近类正本 / 无类匹配新建类正本 /
显式注解 / 声明冲突 fail-loud / 幂等二次无改动。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gk_mechanism_autogen as A  # noqa: E402


def _mk(tmp_path):
    sd = tmp_path / "skill"
    (sd / "scripts").mkdir(parents=True)
    (sd / "references").mkdir()
    (sd / "docs").mkdir()
    reg = {
        "schema": "gk-mechanism-registry/1",
        "classes": [
            {"doc": "references/economy.md", "title": "经济与额度", "keywords": ["credit", "budget"]},
            {"doc": "references/review-defense.md", "title": "审查与防线",
             "keywords": ["audit", "red", "moa"]},
            {"doc": "references/runtime-base.md", "title": "运行时底座",
             "keywords": ["state", "worktree"]},
        ],
        "mechanisms": [
            {"id": "credit-economy", "title": "信用分与额度银行",
             "doc": "references/economy.md",
             "entrypoints": ["scripts/gk_credit_ledger.py"],
             "cli": [], "tests": ["scripts/test_gk_credit_ledger.py"]},
            {"id": "audit-depth", "title": "审计深度",
             "doc": "references/review-defense.md",
             "entrypoints": ["scripts/gk_audit_depth.py"], "cli": [], "tests": []},
            {"id": "audit-lifecycle", "title": "审计生命周期",
             "doc": "references/review-defense.md",
             "entrypoints": ["scripts/gk_audit_lifecycle.py"], "cli": [], "tests": []},
            {"id": "state-storage", "title": "state 存储",
             "doc": "references/runtime-base.md",
             "entrypoints": ["scripts/gk_state_forms.py"], "cli": [], "tests": []},
        ],
        "coverage": {"glob": "scripts/gk_*.py", "waivers": []},
    }
    (sd / "references" / "mechanism-registry.json").write_text(
        json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    (sd / "scripts" / "gk_credit_ledger.py").write_text('"""ledger"""\n', encoding="utf-8")
    (sd / "scripts" / "test_gk_credit_ledger.py").write_text("", encoding="utf-8")
    (sd / "scripts" / "gk_audit_depth.py").write_text('"""depth"""\n', encoding="utf-8")
    (sd / "scripts" / "gk_audit_lifecycle.py").write_text('"""life"""\n', encoding="utf-8")
    (sd / "scripts" / "gk_state_forms.py").write_text('"""forms"""\n', encoding="utf-8")
    for name, title in [("economy", "经济与额度"), ("review-defense", "审查与防线"),
                        ("runtime-base", "运行时底座")]:
        (sd / "references" / (name + ".md")).write_text(
            "# %s\n\n## 0. 模块索引\n\n| 章节 | 模块 | 机制 id |\n|:--|:--|:--|\n"
            "| §1 | 已有 | `existing` |\n\n## 1. 已有\n\n已有正文\n" % title,
            encoding="utf-8")
    (sd / "references" / "architecture-overview.md").write_text(
        "```\nspz/\n├── references/\n│   ├── economy.md\n│   └── review-defense.md\n"
        "├── monitor-schemas/\n└── docs/\n```\n", encoding="utf-8")
    return sd


def test_absorb_unique_first_token_family(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_credit_new.py").write_text(
        '"""新增额度工具"""\n\ndef foo():\n    pass\n', encoding="utf-8")
    (sd / "scripts" / "test_gk_credit_new.py").write_text("", encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert out["expanded"] == [] and len(out["absorbed"]) == 1, out
    assert out["absorbed"][0]["id"] == "credit-economy", out
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    m = next(x for x in reg["mechanisms"] if x["id"] == "credit-economy")
    assert "scripts/gk_credit_new.py" in m["entrypoints"]
    assert "scripts/test_gk_credit_new.py" in m["tests"]
    assert "scripts/gk_credit_new.py" not in [x["id"] for x in reg["mechanisms"]]
    # 原类正本不应被改（吸收只动登记表）
    assert "## 2." not in (sd / "references" / "economy.md").read_text(encoding="utf-8")


def test_expand_existing_class_doc_with_new_mechanism(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_audit_weird.py").write_text(
        '"""审计怪异面检查：只做只读核对"""\n\ndef check():\n    pass\n', encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert len(out["expanded"]) == 1 and out["expanded"][0]["new_class"] is False, out
    assert out["expanded"][0]["id"] == "audit-weird"
    assert out["expanded"][0]["doc"] == "references/review-defense.md"
    txt = (sd / "references" / "review-defense.md").read_text(encoding="utf-8")
    assert "## 2. 审计怪异面检查：只做只读核对" in txt, txt
    assert "GK-MECH:START id=audit-weird" in txt and "GK-MECH:END id=audit-weird" in txt
    assert "| §2 | 审计怪异面检查：只做只读核对 | `audit-weird` |" in txt
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    m = next(x for x in reg["mechanisms"] if x["id"] == "audit-weird")
    assert m["origin"] == "auto" and m["doc"] == "references/review-defense.md"
    # 幂等：二次运行不再改动
    out2 = A.autogen(sd)
    assert out2["ok"] and not out2["expanded"] and not out2["changed"], out2


def test_no_class_match_creates_new_class_doc(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_zebra_widget.py").write_text(
        '"""斑马条纹小部件：无现成类关键词"""\n\ndef run():\n    pass\n', encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert out["created_docs"] == ["references/zebra.md"], out
    p = sd / "references" / "zebra.md"
    assert p.is_file()
    txt = p.read_text(encoding="utf-8")
    assert "<!-- DOC-META" in txt and "## 0. 模块索引" in txt
    assert "GK-MECH:START id=zebra-widget" in txt
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    assert any(c["doc"] == "references/zebra.md" for c in reg["classes"])
    arch = (sd / "references" / "architecture-overview.md").read_text(encoding="utf-8")
    assert "zebra.md" in arch, "新类正本未登记进文件地图（audit-docs C3 会红）"


def test_explicit_annotation_routes_to_declared_doc(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_my_thing.py").write_text(
        '"""自定义机制"""\n# GK-MECH: id=my-thing doc=references/economy.md\n',
        encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert out["expanded"] and out["expanded"][0]["id"] == "my-thing"
    assert out["expanded"][0]["doc"] == "references/economy.md"
    assert "GK-MECH:START id=my-thing" in (sd / "references" / "economy.md").read_text(encoding="utf-8")


def test_explicit_conflict_fails_loud_without_writes(tmp_path):
    sd = _mk(tmp_path)
    before = (sd / "references" / "economy.md").read_text(encoding="utf-8")
    (sd / "scripts" / "gk_bad_route.py").write_text(
        '"""冲突声明"""\n# GK-MECH: id=credit-economy doc=references/review-defense.md\n',
        encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"] is False and out["issues"], out
    assert "冲突" in out["issues"][0]
    assert (sd / "references" / "economy.md").read_text(encoding="utf-8") == before
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    assert all(x["id"] != "bad-route" for x in reg["mechanisms"])


def test_git_repo_scope_only_processes_staged_added(tmp_path, monkeypatch):
    """git 仓（合并态）只自动处理暂存区**新增**脚本，存量未登记脚本不被一次性扩写。"""
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_credit_new.py").write_text('"""新增额度"""\n', encoding="utf-8")
    (sd / "scripts" / "gk_zebra_stale.py").write_text('"""存量未登记"""\n', encoding="utf-8")
    monkeypatch.setattr(A, "_in_git", lambda _sd: True)
    monkeypatch.setattr(A, "_git_staged_added", lambda _sd: ["scripts/gk_credit_new.py"])
    out = A.autogen(sd)
    assert out["ok"] and len(out["absorbed"]) == 1 and not out["expanded"], out
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    assert all(x["id"] != "zebra-stale" for x in reg["mechanisms"]), "存量未登记脚本被自动扩写了"
    assert not (sd / "references" / "zebra.md").exists()


def test_explicit_class_routes_to_named_class_doc(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_my_credit.py").write_text(
        '"""自定义信用组件"""\n# GK-MECH: id=my-credit class=economy\n', encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert out["expanded"] and out["expanded"][0]["doc"] == "references/economy.md", out
    assert "GK-MECH:START id=my-credit" in (sd / "references" / "economy.md").read_text(encoding="utf-8")


def test_docstring_example_is_not_annotation(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_credit_docstring_only.py").write_text(
        '"""示例：脚本头 # GK-MECH: id=fake-id doc=references/economy.md\n\n说明文档。"""\n',
        encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    # 应为家族吸收（credit 唯一），而非按 docstring 里的假注解建 fake-id
    assert len(out["absorbed"]) == 1 and not out["expanded"], out
    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    assert all(x["id"] != "fake-id" for x in reg["mechanisms"])


def test_issue_rolls_back_partial_writes(tmp_path):
    sd = _mk(tmp_path)
    before_doc = (sd / "references" / "review-defense.md").read_text(encoding="utf-8")
    before_reg = (sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8")
    (sd / "scripts" / "gk_audit_ok1.py").write_text('"""审计新机制"""\n', encoding="utf-8")
    (sd / "scripts" / "gk_bad_conflict.py").write_text(
        '"""冲突声明"""\n# GK-MECH: id=credit-economy doc=references/review-defense.md\n',
        encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"] is False and out["issues"], out
    assert (sd / "references" / "review-defense.md").read_text(encoding="utf-8") == before_doc, \
        "fail-loud 时残留了前一个新机制的部分写入"
    assert (sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8") == before_reg


def test_new_class_doc_name_collision_is_unique(tmp_path):
    sd = _mk(tmp_path)
    (sd / "references" / "zebra.md").write_text("# 既有文档（非类正本）\n", encoding="utf-8")
    (sd / "scripts" / "gk_zebra_widget.py").write_text('"""斑马小部件"""\n', encoding="utf-8")
    out = A.autogen(sd)
    assert out["ok"], out
    assert out["created_docs"] == ["references/zebra-auto2.md"], out
    assert (sd / "references" / "zebra.md").read_text(encoding="utf-8") == "# 既有文档（非类正本）\n"


def test_dry_run_does_not_write(tmp_path):
    sd = _mk(tmp_path)
    (sd / "scripts" / "gk_audit_dry.py").write_text('"""审计 dry"""\n', encoding="utf-8")
    before_reg = (sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8")
    before_doc = (sd / "references" / "review-defense.md").read_text(encoding="utf-8")
    out = A.autogen(sd, dry_run=True)
    assert out["ok"] and out["expanded"], out
    assert (sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8") == before_reg
    assert (sd / "references" / "review-defense.md").read_text(encoding="utf-8") == before_doc
