#!/usr/bin/env python3
"""test_gk_claim_facts.py — 对外声明数字单源（V2-T3）正反臂测试。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gk_claim_facts as CF  # noqa: E402


def _mk(root: Path) -> None:
    """搭最小可复算树（每个事实源各放一份可计数夹具）。"""
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "references").mkdir(parents=True, exist_ok=True)
    (root / "schema").mkdir(parents=True, exist_ok=True)
    (root / "gatekeeper-cli.sh").write_text("_CMD_REG[a]=cmd\n_CMD_REG[b]=cmd\n", encoding="utf-8")
    (root / "scripts" / "gk_self_check.py").write_text("def check_a():\n    pass\n", encoding="utf-8")
    (root / "scripts" / "gk_bench_compare.py").write_text(
        '_INV = {\n    "a": 1.0,\n    "b": 2.0,\n}\n', encoding="utf-8")
    (root / "references" / "red-vectors.json").write_text('{"vectors": [1, 2, 3]}', encoding="utf-8")
    (root / "references" / "red-intel-sources.json").write_text('{"sources": [1, 2]}', encoding="utf-8")
    (root / "schema" / "gk-sdk-1.json").write_text('{"verbs": {"a": 1}}', encoding="utf-8")
    (root / "references" / "bench-baseline.json").write_text(
        '{"benchmarks": {"state": {"scenarios": [{"scenario": "x"}, {"scenario": "y"}]}}}',
        encoding="utf-8")
    (root / "references" / "oss-export-whitelist.json").write_text(
        '{"exclude_prefixes": ["a"], "exclude_suffixes": ["b"], "exclude_names": []}',
        encoding="utf-8")


def test_real_tree_manifest_is_fresh():
    """正向：仓库当前 claim-facts 清单与活文件一致且对外文档无未登记 N 项。"""
    ok, detail = CF.check(ROOT)
    assert ok, detail


def test_changed_value_fails_and_names_key(tmp_path):
    """失败臂：手改 claim-facts 一个值 ⟹ 校验 FAIL 并点名该键。"""
    _mk(tmp_path)
    assert CF.write(tmp_path) == 10, CF.compute(tmp_path)
    p = tmp_path / CF.MANIFEST_REL
    d = json.loads(p.read_text(encoding="utf-8"))
    d["facts"]["cli_commands"] += 1
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    ok, detail = CF.check(tmp_path)
    assert not ok and "cli_commands" in detail, detail


def test_missing_key_fails(tmp_path):
    """清单缺键 / 多出不可复算键都要报错（不静默放行）。"""
    _mk(tmp_path)
    CF.write(tmp_path)
    p = tmp_path / CF.MANIFEST_REL
    d = json.loads(p.read_text(encoding="utf-8"))
    d["facts"].pop("red_vectors")
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    ok, detail = CF.check(tmp_path)
    assert not ok and "red_vectors" in detail, detail


def test_unregistered_n_xiang_in_readme_fails(tmp_path):
    """失败臂：README 出现「N 项」但 N 未登记 ⟹ FAIL；已登记/代码块数字放行。"""
    _mk(tmp_path)
    CF.write(tmp_path)
    (tmp_path / "README.md").write_text("本仓共 123 项检查\n", encoding="utf-8")
    ok, detail = CF.check(tmp_path)
    assert not ok and "123" in detail, detail
    (tmp_path / "README.md").write_text("核心命令 2 项（cli_commands）\n", encoding="utf-8")
    ok, detail = CF.check(tmp_path)
    assert ok, detail
    (tmp_path / "README.md").write_text("```\n示例 999 项\n```\n", encoding="utf-8")
    ok, detail = CF.check(tmp_path)
    assert ok, detail


def test_retired_old_claims_recorded():
    """Q1 四个旧数字必须标 retired，不得留在 facts 现行表里。"""
    claims = {r["claim"] for r in CF.RETIRED}
    assert {"9.1 万行", "Hook/Gate 113", "防伪造硬证据 23 项", "ECC 188"} <= claims, claims
    ok, detail = CF.check(ROOT)
    assert ok, detail
    data = json.loads((ROOT / CF.MANIFEST_REL).read_text(encoding="utf-8"))
    assert data.get("retired") == list(CF.RETIRED)


if __name__ == "__main__":
    raise SystemExit("use pytest")
