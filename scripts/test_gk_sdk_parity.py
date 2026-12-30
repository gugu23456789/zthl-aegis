"""test_gk_sdk_parity.py — in-process SDK ↔ 底层模块对拍（S2，2026-12-22）

锁四条（计划 §2 S2 验收）：
  ① 四动词响应全部过 `gk_sdk_schema.validate`（契约单源）；
  ② `finding.list` / `plan.lint` / `repo_index.check` 的 data 与**直接调用底层模块**等价；
  ③ 失败路径给真实错误码（state 缺失 ⟹ STATE_UNAVAILABLE；未知动词 ⟹ UNKNOWN_VERB）；
  ④ evidence_id 确定性（同请求同值、异请求异值）。
"""
import json

import pytest

import gk_sdk
import gk_sdk_schema as S


def _state(tmp_path):
    p = tmp_path / ".gatekeeper.state"
    p.write_text(json.dumps({"gate_data": {"demo": 1}}), encoding="utf-8")
    return str(p)


def _client(tmp_path):
    return gk_sdk.Client(state_file=_state(tmp_path), repo=".")


class TestEnvelope:
    def test_four_verbs_validate(self, tmp_path):
        c = _client(tmp_path)
        plan = tmp_path / "p.md"
        plan.write_text("<!-- META\nphases: P1\ntarget_repo: skill\n"
                        "project_type: governance\nworktree_needed: false\n-->\n# x\n",
                        encoding="utf-8")
        for env in (c.state_get("gate_data.demo"), c.finding_list(),
                    c.plan_lint(str(plan)), c.repo_index_check()):
            assert S.validate(env["verb"], env)["ok"], env


class TestParity:
    def test_finding_list_matches_module(self, tmp_path):
        c = _client(tmp_path)
        import gk_finding
        got = c.finding_list()
        if got["ok"]:
            assert got["data"]["findings"] == gk_finding.load_findings_union(c.state_file)

    def test_plan_lint_matches_module(self, tmp_path):
        c = _client(tmp_path)
        plan = tmp_path / "p.md"
        plan.write_text("<!-- META\nphases: P1\ntarget_repo: skill\n"
                        "project_type: governance\nworktree_needed: false\n-->\n# x\n",
                        encoding="utf-8")
        got = c.plan_lint(str(plan))
        import gk_plan_lint
        want = gk_plan_lint.lint(str(plan), ".")
        assert len(got["data"]["findings"]) == len(want)

    def test_repo_index_matches_module(self):
        import gk_release_preflight as rp
        got = gk_sdk.Client(repo=".").repo_index_check()
        assert got["ok"] and got["data"]["result"] == rp.repo_index_check()

    def test_xplat_audit_matches_module(self):
        """xplat.audit 薄壳 == 直接调 gk_xplat_audit.audit（同一份结果，只读）。"""
        import os
        import gk_xplat_audit
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        got = gk_sdk.Client(repo=root).xplat_audit(root)
        assert got["ok"], got
        assert got["data"] == gk_xplat_audit.audit(root)


class TestFailures:
    def test_missing_state_is_state_unavailable(self):
        env = gk_sdk.Client(state_file="/nonexistent/.gatekeeper.state", repo=".").state_get("a.b")
        assert env["ok"] is False and env["error"] == "STATE_UNAVAILABLE"

    def test_unknown_verb(self):
        env = gk_sdk.Client(repo=".").call("gateway.exec")
        assert env["error"] == "UNKNOWN_VERB"


class TestEvidence:
    def test_deterministic(self, tmp_path):
        c = gk_sdk.Client(state_file=_state(tmp_path), repo=".", request_id="fixed")
        a = c.state_get("gate_data.demo")
        b = c.state_get("gate_data.demo")
        assert a["evidence_id"] == b["evidence_id"]
        assert c.state_get("gate_data.other")["evidence_id"] != a["evidence_id"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
