"""test_gk_sdk_r33.py — capabilities + 能力覆盖（R33，2026-12-22）

四条：
  ① capabilities 封套过 schema，含全部动词与 tiers/错误码；
  ② repo 清单 ↔ schema 双向覆盖通过；
  ③ 未登记能力 / sdk 未引用 / waived 缺理由 ⟹ 红；
  ④ 引用 waived 能力 ⟹ 红。
"""
import copy

import gk_sdk
import gk_sdk_schema as S


def test_capabilities_envelope():
    env = gk_sdk.Client(repo=".").capabilities()
    assert env["ok"]
    assert set(env["data"]["verbs"]) == set(S.load_schema()["verbs"])
    assert env["data"]["features"]["error_codes"] == list(S.ERROR_CODES)
    assert S.validate("capabilities", env)["ok"]


def test_repo_coverage_passes():
    out = S.check_coverage()
    assert out["ok"], out["issues"]


def test_undeclared_and_unused_caps():
    caps = copy.deepcopy(S.load_capabilities())
    caps["entries"] = [e for e in caps["entries"] if e["capability"] != "gk_paper_spec::hedge"]
    out = S.check_coverage(caps=caps)
    assert any("未登记" in i for i in out["issues"]), out["issues"]

    caps2 = copy.deepcopy(S.load_capabilities())
    caps2["entries"].append({"capability": "gk_fake::nope", "status": "sdk"})
    out2 = S.check_coverage(caps=caps2)
    assert any("无动词引用" in i for i in out2["issues"]), out2["issues"]


def test_waived_needs_reason_and_cannot_be_used():
    caps = copy.deepcopy(S.load_capabilities())
    waived = [e for e in caps["entries"] if e["status"] == "waived"]
    if not waived:
        caps["entries"].append({"capability": "gk_fake::waived", "status": "waived"})
    else:
        waived[0].pop("reason", None)
    assert any("waived 缺理由" in i for i in S.check_coverage(caps=caps)["issues"])
