"""梯度校准集的回归臂：schema / 单调性 / 分数带 / 锚点。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_project_review as R  # noqa: E402
import gk_project_review_calibrate as C  # noqa: E402


def _load():
    here = Path(__file__).resolve().parent.parent
    ds = json.loads((here / "references/project-review-datasets/seed-2026-gradient.json")
                    .read_text(encoding="utf-8"))
    prof = R.load_profile(here / "references/project-review-profiles/seed-2026.json")
    return ds, prof


def test_dataset_schema_and_anchor_count():
    ds, _ = _load()
    fixtures = ds["fixtures"]
    assert [f["level"] for f in fixtures] == list(range(6))
    assert len(ds["anchors"]) >= 10
    for f in fixtures:
        assert f["expected_band"] in ("未达线", "接近未达", "基础线", "重点线", "头部")
        assert f["expected_range"][0] <= f["expected_range"][1]


def test_fixtures_are_monotonic_and_band_accurate(tmp_path):
    ds, prof = _load()
    out = C.run(ds, prof, write_dir=tmp_path)
    assert out["ok"] is True, out
    assert out["monotonic"] is True
    assert out["band_monotonic"] is True
    assert out["band_accuracy"] == 1.0
    assert out["spearman_level_total"] == 1.0
    assert [f["total"] for f in out["fixtures"]] == sorted(f["total"] for f in out["fixtures"])


def test_fixture_levels_have_expected_evidence(tmp_path):
    C.make_fixture(0, tmp_path / "L0")
    assert list((tmp_path / "L0").iterdir()) == []
    C.make_fixture(4, tmp_path / "L4")
    assert (tmp_path / "L4" / "LICENSE").is_file()
    assert (tmp_path / "L4" / "scripts" / "m00.py").is_file()
    assert (tmp_path / "L4" / "bench" / "benchmark.json").is_file()


def test_anchors_are_not_scored():
    ds, prof = _load()
    out = C.run(ds, prof)
    assert all(a["kind"] == "reference" for a in out["anchors"])
    assert len(out["fixtures"]) == len(ds["fixtures"])
