"""gk_project_review 的回归臂：profile 校验 / 证据扫描 / 封顶 / 指标缺失。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_project_review as R  # noqa: E402


def _profile():
    here = Path(__file__).resolve().parent.parent
    return R.load_profile(here / "references/project-review-profiles" / "seed-2026.json")


def _mk_repo(root: Path):
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "ISSUE_TEMPLATE").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "scripts").mkdir()
    (root / "monitor-schemas").mkdir()
    (root / "references").mkdir()
    (root / "docs" / "plans").mkdir(parents=True)
    (root / "release-notes").mkdir()
    (root / "examples").mkdir()
    (root / "README.md").write_text(
        "# Demo\n\n## Install\n\npip install .\n\n## Quickstart\n\n```bash\ndemo\n```\n\n"
        "## Architecture\n\n治理面/状态面/执行面。\n\n## License\n\nMulanPSL-2.0\n\n"
        "## Demo\n\n![demo](demo.png)\n\n" + ("说明 " * 1500), encoding="utf-8")
    for name in ("LICENSE", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md",
                 "MAINTENANCE.md", "gatekeeper-cli.sh", "install.sh",
                 "mcp_manifest.example.json", "SKILL.md"):
        (root / name).write_text("x\n", encoding="utf-8")
    (root / ".github" / "pull_request_template.md").write_text("x\n", encoding="utf-8")
    (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").write_text("x\n", encoding="utf-8")
    (root / ".github" / "workflows" / "ci.yml").write_text("name: ci\n", encoding="utf-8")
    (root / "tests" / "test_demo.py").write_text("def test(): pass\n", encoding="utf-8")
    (root / "scripts" / "a.py").write_text("print(1)\n", encoding="utf-8")
    (root / "monitor-schemas" / "STAGE.json").write_text("{}\n", encoding="utf-8")
    (root / "references" / "architecture-overview.md").write_text("# arch\n", encoding="utf-8")
    (root / "docs" / "plans" / "p.md").write_text("# plan\n", encoding="utf-8")
    (root / "release-notes" / "RELEASE-NOTES-v1.md").write_text("# v1\n", encoding="utf-8")
    (root / "examples" / "demo.py").write_text("print(1)\n", encoding="utf-8")
    # 让夹具代表一个“有真实体量”的项目（否则 log 归一化会把分数压到 50 以下）
    for i in range(20):
        (root / "scripts" / ("m%02d.py" % i)).write_text("print(1)\n", encoding="utf-8")
    for i in range(10):
        (root / "monitor-schemas" / ("S%02d.json" % i)).write_text("{}\n", encoding="utf-8")
    for i in range(20):
        (root / "references" / ("r%02d.md" % i)).write_text("# r\n", encoding="utf-8")
    for i in range(10):
        (root / "docs" / "plans" / ("p%02d.md" % i)).write_text("# p\n", encoding="utf-8")
    for i in range(5):
        (root / "release-notes" / ("RELEASE-NOTES-v%02d.md" % i)).write_text("# v\n", encoding="utf-8")
        (root / "tests" / ("test_%02d.py" % i)).write_text("def test(): pass\n", encoding="utf-8")
    for i in range(2):
        (root / ".github" / "workflows" / ("ci%02d.yml" % i)).write_text("name: ci\n", encoding="utf-8")


def test_profile_weights_and_checkers():
    p = _profile()
    assert sum(d["weight"] for d in p["dimensions"]) == 1.0
    for d in p["dimensions"]:
        assert abs(sum(c["weight"] for c in d["criteria"]) - 1.0) < 1e-6
        for c in d["criteria"]:
            assert c["checker"] in R.CHECKERS


def test_unknown_checker_rejected(tmp_path):
    p = json.loads(json.dumps(_profile()))
    p["dimensions"][0]["criteria"][0]["checker"] = "nope"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(p), encoding="utf-8")
    try:
        R.load_profile(path)
    except ValueError as e:
        assert "unknown checker" in str(e)
    else:
        raise AssertionError("unknown checker 未被拒")


def test_fixture_repo_scores_and_components(tmp_path):
    _mk_repo(tmp_path)
    manifest = {"name": "fixture", "version": "v1", "metrics": {
        "stars": 100, "forks": 10, "contributors": 5, "age_days": 365, "releases": 10}}
    r = R.review(tmp_path, _profile(), manifest)
    assert 50 < r["total"] <= 100
    assert abs((r["capability"] + r["time"]) - r["total"]) < 1e-6
    assert r["band"] != "未达线"
    assert any(d["key"] == "tech" for d in r["dimensions"])


def test_empty_repo_caps_and_band(tmp_path):
    r = R.review(tmp_path, _profile(), {})
    assert r["total"] <= 50
    assert r["band"] == "未达线"
    assert any(c["reason"] == "无 README" for c in r["caps"])


def test_no_external_metrics_is_conservative(tmp_path):
    _mk_repo(tmp_path)
    r = R.review(tmp_path, _profile(), {})
    inf = next(d for d in r["dimensions"] if d["key"] == "inf")
    metrics = next(c for c in inf["criteria"] if c["key"] == "metrics")
    assert metrics["score"] == 0.1
    assert metrics["gaps"]


def test_band_thresholds():
    bands = [{"min": 0, "label": "未达线"}, {"min": 66.5, "label": "基础线"}]
    assert R.band_of(39, bands) == "未达线"
    assert R.band_of(66.5, bands) == "基础线"
    assert R.band_of(70, bands) == "基础线"


def test_reference_samples_cover_bands_and_mechanism():
    p = _profile()
    ref = p["reference"]
    pos, neg = ref["positive_samples"], ref["negative_samples"]
    assert len(pos) >= 6 and len(neg) >= 6
    assert max(s["score"] for s in pos) >= 90          # 头部正样本
    assert min(s["score"] for s in pos) <= 67.5        # 入选最低附近
    assert any(s["score"] >= 73 for s in neg)          # 高分未入选
    assert any(66 <= s["score"] <= 68 for s in neg)    # 接近 cutoff 未入选
    assert any(s["score"] < 50 for s in neg)           # 低分未入选
    for s in pos + neg:
        assert s.get("status") and s.get("why"), s
    mech = p["mechanism"]
    assert mech["mode"] == "local_static"
    assert mech["not_a_review_prediction"] is True
    assert "external_metrics" in mech["checkers"]
