#!/usr/bin/env python3
"""plan-gate P/L/M 族路由红先臂（2026-12-27）。

病象：`gk_agent_family.resolve` 的命中面只看 id/title/description/source，
      plan-refinement MoA 的 P/L/M finding 载体身份在 `root_key=plm:X:…` / `facets=carrier:X`
      ⟹ 无族命中 ⟹ `apply-worktree --code-fix` 无法派定制 coder（只能绕路用裸 subagent）。
修法：① 命中面补 root_key/facets；② 登记 F-plan-gate-{P,L,M} 三族（match.any=plm:X:）；
      ③ 无族命中错误给可执行 hint（登记族 + 已有族清单）。
"""
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import gk_agent_family as af  # noqa: E402

FAMS = ROOT / "references" / "agent-families"


def _write_family(d, fid, **over):
    fam = {
        "family": fid,
        "match": {"any": ["plm:P:"]},
        "tier": 3,
        "edit_quota": 3,
        "allowed_paths": ["docs/plans/"],
        "forbidden_paths": ["scripts/"],
        "narrow_task_template": "只改 {anchor}，禁止其它改动。判据自检：{verify_cmd}",
        "test_first": "scripts/test_x.py::test_red",
        "verify_cmd": "python3 scripts/gk_test_gate.py run --files scripts/test_x.py --json",
        "affected_tests": ["scripts/test_x.py"],
    }
    fam.update(over)
    d.mkdir(parents=True, exist_ok=True)
    (d / (fid + ".json")).write_text(json.dumps(fam, ensure_ascii=False), encoding="utf-8")
    return str(d)


def _state(tmp_path, rec):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"ecc_findings": [rec]}}),
                  encoding="utf-8", newline="\n")
    return str(st)


def test_finding_text_includes_root_key_and_facets():
    t = af._finding_text({"id": "ECC-X", "title": "t", "root_key": "plm:P:abc",
                          "facets": ["carrier:P", "moa-batch:deadbeef"]})
    assert "plm:P:abc" in t and "carrier:P" in t and "moa-batch:deadbeef" in t


def test_classify_routes_by_root_key(tmp_path):
    d = _write_family(tmp_path / "fams", "F-probe-rootkey", match={"any": ["plm:P:"]})
    fid = af.classify({"id": "ECC-X", "title": "无关键词", "root_key": "plm:P:demo"}, d)
    assert fid == "F-probe-rootkey"


def test_classify_routes_by_facets(tmp_path):
    d = _write_family(tmp_path / "fams", "F-probe-facet", match={"any": ["carrier:L"]})
    fid = af.classify({"id": "ECC-X", "title": "无关键词", "facets": ["carrier:L"]}, d)
    assert fid == "F-probe-facet"


def test_no_family_hit_error_has_actionable_hint(tmp_path, monkeypatch):
    d = _write_family(tmp_path / "fams", "F-probe-other", match={"any": ["NOPE"]})
    st = _state(tmp_path, {"id": "ECC-X", "title": "无匹配", "root_key": "",
                           "facets": [], "closure_oracle": "mechanical"})
    with pytest.raises(af.FamilyError) as e:
        af.resolve("ECC-X", state_file=st, families_dir=d)
    msg = str(e.value)
    assert "references/agent-families" in msg, msg
    assert "F-probe-other" in msg or "<无族>" in msg, msg


def test_three_plan_gate_families_validate_and_route():
    for c in ("P", "L", "M"):
        fid = "F-plan-gate-" + c
        fam = af.load_family(fid, str(FAMS))
        res = af.validate_family(fam)
        assert res["ok"], (fid, res)
        assert fam["match"]["any"] == ["plm:%s:" % c], fam["match"]
        rec = {"id": "ECC-PLM%s" % c, "title": "plan-gate fixture",
               "root_key": "plm:%s:fixture" % c, "facets": ["carrier:%s" % c]}
        assert af.classify(rec, str(FAMS)) == fid, rec


def test_resolve_plm_finding_compiles_narrow_task(tmp_path):
    rec = {"id": "ECC-PLM1", "title": "plan-gate fixture", "root_key": "plm:P:fixture",
           "facets": ["carrier:P"], "closure_oracle": "mechanical"}
    st = _state(tmp_path, rec)
    res = af.resolve("ECC-PLM1", state_file=st, families_dir=str(FAMS))
    assert res["family"] == "F-plan-gate-P"
    assert "ECC-PLM1" in res["narrow_task"]
    assert "docs/plans/" in " ".join(res["allowed_paths"])


def test_L_narrowed_to_plan_lint_face_and_M_guards_sdk():
    """落刀面收口（2026-12-27，owner 评估「避免过度工程」后的裁决）：

    · L **按原文收窄** —— L 类 finding 就是 plan-lint 写侧，落点可枚举（实现 + 正本 + 5 个测试）；
      且必须含 `test_*.py`（`_family_may_edit_tests` 只看 basename 形态；缺了会被判 source-only
      ⟹ coder 改不动自己的红先臂）。
    · M **不按原文收窄** —— M 类实际落点含 `scripts/gk_docgen_facts.py` 与
      `references/oneclick-chains.json`（上一轮三条 M finding 实证），原文三文件会直接卡死 coder；
      改以 `forbidden_paths` 排除并发 SDK 面（`references/sdk-gap-waivers.json`）。
    """
    def base(p):
        return str(p).replace("\\", "/").rsplit("/", 1)[-1]

    L = af.load_family("F-plan-gate-L", str(FAMS))
    allowed = L["allowed_paths"]
    assert "scripts/" not in allowed and "references/" not in allowed, allowed
    assert "scripts/gk_plan_lint.py" in allowed and "references/plan-sdk.md" in allowed, allowed
    assert any(base(p).startswith("test_") and base(p).endswith(".py") for p in allowed), \
        "L 须含 test_*.py（否则 _family_may_edit_tests 判 source-only ⟹ coder 改不动红先臂）"
    assert af._family_may_edit_tests(allowed), allowed

    M = af.load_family("F-plan-gate-M", str(FAMS))
    assert "scripts/" in M["allowed_paths"], (
        "M 不应按原文收窄（会漏 gk_docgen_facts.py / oneclick-chains.json ⟹ coder 被 allowed_paths 拦）")
    assert "references/sdk-gap-waivers.json" in M["forbidden_paths"], M["forbidden_paths"]
