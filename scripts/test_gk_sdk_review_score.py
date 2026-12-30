"""test_gk_sdk_review_score.py — project/paper 评审三动词（S6 收尾，2026-12-22）

四条：
  ① `project.review.score` 与直接 `gk_project_review.review` 同值（真跑仓根）；
  ② `project.review.calibrate` 委托 `run`（monkeypatch 哨兵）；
  ③ `paper.review.machine_checks` 委托 `run_machine_checks` 且**只跑机检**（哨兵）；
  ④ 三封套过 schema；缺参 ⟹ INVALID_REQUEST/INTERNAL。
"""
import os

import pytest

# 路径 bootstrap 的单源 = `scripts/conftest.py`（2026-12-23：仓根包 `gk_sdk` 与 `scripts/`
#   都由 conftest 注入；禁本文件再写一份）。
import gk_sdk
import gk_sdk_schema as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = os.path.join(ROOT, "references", "project-review-profiles", "seed-2026.json")


def test_project_score_parity():
    import gk_project_review as pr
    import json
    prof = json.load(open(PROFILE, encoding="utf-8"))
    env = gk_sdk.Client(repo=ROOT).project_review_score(ROOT, PROFILE)
    assert env["ok"], env
    assert env["data"]["result"] == pr.review(__import__("pathlib").Path(ROOT), prof, {})
    assert S.validate("project.review.score", env)["ok"]


def test_calibrate_delegates(monkeypatch):
    import gk_project_review_calibrate as cal
    seen = {}
    monkeypatch.setattr(cal, "run", lambda ds, prof, *a, **kw: seen.update(ds=ds) or {"ok": True})
    env = gk_sdk.Client(repo=ROOT).project_review_calibrate(
        os.path.join(ROOT, "references", "project-review-datasets", "seed-2026-gradient.json"),
        PROFILE)
    assert env["ok"] and seen.get("ds") is not None
    assert S.validate("project.review.calibrate", env)["ok"]


def test_machine_checks_delegates(monkeypatch):
    # 2026-12-23：`gk_paper_review` 属导出面排除的私仓工具 ⟹ 顶层硬导入会让公开包收集即崩
    #   （`oss_scrub` 闭包臂实测）。改 importorskip：私仓真跑，公开包显式 skip 而非崩。
    gr = pytest.importorskip("gk_paper_review")
    seen = {}
    monkeypatch.setattr(gr, "run_machine_checks",
                        lambda pd, cfg: seen.update(pd=str(pd)) or {"stub": {"score": 1.0}})
    env = gk_sdk.Client(repo=ROOT).paper_review_machine_checks(
        "cybersecurity", os.path.join(ROOT, "examples", "fixtures"))
    assert env["ok"] and env["data"]["checks"] == {"stub": {"score": 1.0}}
    assert seen.get("pd")
    assert S.validate("paper.review.machine_checks", env)["ok"]


def test_missing_args_invalid():
    env = gk_sdk.Client(repo=ROOT).project_review_score("", "")
    assert env["ok"] is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
