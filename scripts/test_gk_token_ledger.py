#!/usr/bin/env python3
"""test_gk_token_ledger.py — token_usage 的 stage 级汇总基线（T1a）回归测试。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gk_token_ledger as TL  # noqa: E402


def _mk_reports(d: Path) -> None:
    """构造夹具报告：含显式 stage / 推断 stage / 无 usage / 坏文件。"""
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.json").write_text(json.dumps({
        "stage": "plan-refinement", "mode": "subagent", "task": "x",
        "token_usage": {"raw": 1000, "hit": 800, "miss": 100, "completion": 50,
                        "reasoning": 10, "rounds": 2, "prefix_changes": 1,
                        "cost": 123, "calls": [{"prompt_tokens": 500}, {"prompt_tokens": 500}]},
    }), encoding="utf-8")
    (d / "b.json").write_text(json.dumps({
        "mode": "subagent", "task": "【preflight 证据摘要】通道=standing（通用质询） — plan-refinement 质询",
        "token_usage": {"raw": 200, "hit": 100, "miss": 50, "completion": 20,
                        "reasoning": 4, "rounds": 1, "prefix_changes": 0,
                        "cost": 40, "calls": [{"prompt_tokens": 150}]},
    }), encoding="utf-8")
    (d / "c.json").write_text(json.dumps({
        "mode": "subagent", "task": "你是 ACM TheWebConf 2027 (WWW) Research Track 的资深审稿人",
        "token_usage": {"raw": 50, "hit": 40, "miss": 10, "completion": 5,
                        "reasoning": 1, "rounds": 1, "prefix_changes": 0,
                        "cost": 11, "calls": [{"prompt_tokens": 50}]},
    }), encoding="utf-8")
    (d / "d.json").write_text(json.dumps({"mode": "subagent", "task": "no usage"}), encoding="utf-8")
    (d / "e.json").write_text(json.dumps({
        "mode": "subagent", "task": "随意任务但带透传 stage",
        "token_usage": {"raw": 10, "hit": 8, "miss": 2, "completion": 1,
                        "reasoning": 0, "rounds": 1, "prefix_changes": 0,
                        "cost": 5, "stage": "ECO-VERIFY",
                        "calls": [{"prompt_tokens": 10}]},
    }), encoding="utf-8")
    (d / "bad.json").write_text("{not json", encoding="utf-8")


def test_classify_stage_rules():
    """stage 推断规则：显式优先；plan-refinement / paper-review / red / audit / other。"""
    assert TL.classify_stage({"stage": "ECO-EDIT"}) == ("ECO-EDIT", "explicit")
    assert TL.classify_stage({"task": "x", "token_usage": {"stage": "ECO-VERIFY"}}) == ("ECO-VERIFY", "explicit")
    assert TL.classify_stage({"task": "plan-refinement: docs/x.md"})[0] == "plan-refinement"
    assert TL.classify_stage({"task": "【preflight 证据摘要】通道=standing"})[0] == "plan-refinement"
    assert TL.classify_stage({"task": "你是 ACM 审稿人"})[0] == "paper-review"
    assert TL.classify_stage({"task": "基于 L10 findings 攻击链分析"})[0] == "red"
    assert TL.classify_stage({"task": "audit --all 五域"})[0] == "audit"
    assert TL.classify_stage({"task": "随便一个任务"})[0] == "other"


def test_aggregate_stage_totals_and_share(tmp_path):
    """按 stage 汇总：报告数/calls/四桶/命中率/prefix/当量成本占比。"""
    _mk_reports(tmp_path)
    doc = TL.build(str(tmp_path), hit_ratio=0.02, output_ratio=1.0)
    assert doc["schema"] == TL.SCHEMA
    assert doc["source"]["json_files"] == 6 and doc["source"]["unreadable"] == 1
    assert doc["summary"]["with_token_usage"] == 4
    pr = doc["stages"]["plan-refinement"]
    assert pr["reports"] == 2 and pr["calls"] == 3 and pr["rounds"] == 3, pr
    assert pr["hit"] == 900 and pr["miss"] == 150 and pr["completion"] == 70, pr
    assert pr["cache_hit_ratio"] == round(900 / 1050, 4), pr
    # 成本当量：miss 150 + hit round(900*0.02)=18 + completion 70 = 238
    assert pr["recomputed_cost_eq"] == 238, pr
    assert pr["cost_share"] == {"miss": round(150 / 238, 4),
                                "hit": round(18 / 238, 4),
                                "completion": round(70 / 238, 4)}, pr["cost_share"]
    assert pr["prefix_change_rate"] == round(1 / 3, 4), pr
    assert "paper-review" in doc["stages"] and doc["stages"]["paper-review"]["reports"] == 1
    assert "ECO-VERIFY" in doc["stages"], "token_usage.stage 透传应作为显式 stage 归因"


def test_hit_ratio_changes_cost_share(tmp_path):
    """定价系数可配：1/10 时 hit 成本占比升，与 0.02 结果不同。"""
    _mk_reports(tmp_path)
    low = TL.build(str(tmp_path), hit_ratio=0.02, output_ratio=1.0)["stages"]["plan-refinement"]
    high = TL.build(str(tmp_path), hit_ratio=0.1, output_ratio=1.0)["stages"]["plan-refinement"]
    assert high["recomputed_cost_eq"] > low["recomputed_cost_eq"]
    assert high["cost_share"]["hit"] > low["cost_share"]["hit"]


def test_check_detects_tampered_baseline(tmp_path):
    """失败臂：改坏基线字段/占比 ⟹ check FAIL 并点名问题。"""
    _mk_reports(tmp_path / "reports")
    out = tmp_path / "baseline.json"
    TL.write(str(out), str(tmp_path / "reports"), hit_ratio=0.02, output_ratio=1.0)
    ok, detail = TL.check(str(out))
    assert ok, detail
    doc = json.loads(out.read_text(encoding="utf-8"))
    doc["stages"]["plan-refinement"]["cost_share"]["hit"] = 0.99
    out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    ok, detail = TL.check(str(out))
    assert not ok and "cost_share.hit" in detail, detail
    doc2 = json.loads((tmp_path / "baseline.json").read_text(encoding="utf-8"))
    del doc2["stages"]
    out.write_text(json.dumps(doc2, ensure_ascii=False), encoding="utf-8")
    ok, detail = TL.check(str(out))
    assert not ok and "stages" in detail, detail


def test_repo_baseline_self_consistent():
    """仓库内基线文件存在且自洽（未生成则跳过，不假绿）。"""
    if not TL.DEFAULT_OUT.is_file():
        return
    ok, detail = TL.check(str(TL.DEFAULT_OUT))
    assert ok, detail


if __name__ == "__main__":
    raise SystemExit("use pytest")
