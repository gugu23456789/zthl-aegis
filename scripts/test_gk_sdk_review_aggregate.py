"""test_gk_sdk_review_aggregate.py — review.aggregate 适配 + parity（R31/S6，2026-12-22）

锁四条：
  ① **委托 parity**：SDK 必须把 refs 原样交给 `gk_moa_aggregate.cluster_references`（monkeypatch 哨兵验证）；
  ② 稳定性：同分同行 ⟹ agreement=1.0、单簇；分歧行 ⟹ 一致度下降；
  ③ 离散度：分组均分不同 ⟹ `arm_dispersion` 有 k/between/within；空行 ⟹ INVALID_REQUEST；
  ④ 信封过 schema（tier=evaluate）。
"""
import pytest

import gk_sdk
import gk_sdk_schema as S


def _rows(conclusions=("ok", "ok"), scores=(4, 4)):
    return [{"judge": "j%d" % i, "group": "G1",
             "scores": {"novelty": s}, "conclusion": c}
            for i, (c, s) in enumerate(zip(conclusions, scores))]


class TestDelegationParity:
    def test_refs_passed_through(self, monkeypatch):
        import gk_moa_aggregate as moa
        seen = {}

        def _fake(refs, *a, **kw):
            seen["refs"] = refs
            return {"clusters": [], "consensus": {"agreement": 1.0}}

        monkeypatch.setattr(moa, "cluster_references", _fake)
        env = gk_sdk.Client(repo=".").review_aggregate(_rows())
        assert env["ok"], env
        assert [r["judge"] for r in seen["refs"]] == ["j0", "j1"]
        assert seen["refs"][0]["score"] == 4.0


class TestStability:
    def test_identical_rows_agree(self):
        env = gk_sdk.Client(repo=".").review_aggregate(_rows())
        assert env["data"]["consensus"].get("agreement") == 1.0
        assert len(env["data"]["clusters"]) == 1

    def test_divergent_rows_lower_agreement(self):
        env = gk_sdk.Client(repo=".").review_aggregate(_rows(conclusions=("ok", "bad")))
        assert env["data"]["consensus"].get("agreement", 1.0) < 1.0 or len(env["data"]["clusters"]) > 1


class TestDispersionAndSchema:
    def test_dispersion_fields(self):
        env = gk_sdk.Client(repo=".").review_aggregate([
            {"judge": "a", "group": "G1", "scores": {"n": 5}, "conclusion": "x"},
            {"judge": "b", "group": "G2", "scores": {"n": 1}, "conclusion": "y"}])
        d = env["data"]["dispersion"]
        assert d.get("k") == 2 and "between_sd" in d and "within_sd" in d

    def test_empty_rows_invalid(self):
        env = gk_sdk.Client(repo=".").review_aggregate([])
        assert env["ok"] is False and env["error"] == "INVALID_REQUEST"

    def test_envelope_validates(self):
        env = gk_sdk.Client(repo=".").review_aggregate(_rows())
        assert S.validate("review.aggregate", env)["ok"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
