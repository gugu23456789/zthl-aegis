#!/usr/bin/env python3
"""gk_project_review_calibrate.py — 静态审查的梯度校准集 runner。

fixtures：L0 空仓 → L5 成熟项目，验证“证据越多 ⟹ 分数越高 + 分数带单调”；
anchors：真实评审样本，只做标定，不参与训练/拟合。
"""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_project_review as R  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE = HERE / "references/project-review-profiles/seed-2026.json"
DEFAULT_DATASET = HERE / "references/project-review-datasets/seed-2026-gradient.json"


def _w(root: Path, rel: str, text: str = "x\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_fixture(level: int, root: Path):
    """按等级生成最小但可区分的证据面。"""
    root.mkdir(parents=True, exist_ok=True)
    if level <= 0:
        return
    readme = ("# Fixture\n\n## Install\n\npip install .\n\n## Quickstart\n\n```bash\nfixture\n```\n\n"
              "## Usage\n\n示例。\n\n## Architecture\n\n治理面/状态面/执行面。\n")
    if level >= 2:
        readme += "\n## License\n\nMulanPSL-2.0\n\n## Demo\n\n![demo](demo.png)\n"
    _w(root, "README.md", readme + ("说明 " * 1200))
    if level >= 2:
        for name in ("LICENSE", "install.sh", "gatekeeper-cli.sh"):
            _w(root, name)
        _w(root, "tests/test_demo.py", "def test(): pass\n")
        _w(root, ".github/workflows/ci.yml", "name: ci\n")
    if level >= 3:
        for name in ("references/architecture-overview.md", "SKILL.md", "CONVENTIONS.md",
                     "FILES.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md",
                     "MAINTENANCE.md", "mcp_manifest.example.json", "CHANGELOG.md"):
            _w(root, name)
        _w(root, "docs/plans/p.md", "# plan\n")
        _w(root, ".github/pull_request_template.md")
        _w(root, ".github/ISSUE_TEMPLATE/bug.yml")
        _w(root, "release-notes/RELEASE-NOTES-v1.md", "# v1\n")
        _w(root, "examples/demo.py", "print(1)\n")
        _w(root, "references/standards.md", "MCP A2A JSON-RPC OpenAPI AgentSkills 标准\n")
        _w(root, "references/red-team.md", "red team audit threat\n")
    if level >= 4:
        for i in range(20):
            _w(root, "scripts/m%02d.py" % i, "print(1)\n")
        for i in range(10):
            _w(root, "monitor-schemas/S%02d.json" % i, "{}\n")
        for i in range(20):
            _w(root, "references/r%02d.md" % i, "# r\n")
        for i in range(10):
            _w(root, "docs/plans/p%02d.md" % i, "# p\n")
        for i in range(5):
            _w(root, "tests/test_%02d.py" % i, "def test(): pass\n")
            _w(root, "release-notes/RELEASE-NOTES-v%02d.md" % i, "# v\n")
        for i in range(2):
            _w(root, ".github/workflows/ci%02d.yml" % i, "name: ci\n")
        _w(root, "bench/benchmark.json", "{}\n")
        _w(root, "references/sdk.md", "MCP A2A SDK API integration\n")


def manifest_for(level: int) -> dict:
    if level <= 3:
        return {}
    if level == 4:
        return {"metrics": {"stars": 10, "forks": 1, "contributors": 2,
                            "age_days": 90, "releases": 5}}
    return {"metrics": {"stars": 1000, "forks": 100, "contributors": 20,
                        "age_days": 730, "releases": 50}}


def _spearman(xs, ys):
    n = len(xs)
    if n < 2:
        return 1.0
    rx = {v: i for i, v in enumerate(sorted(xs))}
    ry = {v: i for i, v in enumerate(sorted(ys))}
    d2 = sum((rx[x] - ry[y]) ** 2 for x, y in zip(xs, ys))
    return 1 - (6 * d2) / (n * (n * n - 1))


def run(dataset: dict, profile: dict, write_dir: Path | None = None) -> dict:
    fixtures = []
    tmp_holder = None
    base = Path(write_dir) if write_dir else None
    if base:
        base.mkdir(parents=True, exist_ok=True)
    else:
        tmp_holder = tempfile.TemporaryDirectory(prefix="gk-review-fixtures-")
        base = Path(tmp_holder.name)
    try:
        for item in dataset.get("fixtures") or []:
            level = int(item["level"])
            root = base / item["id"]
            if not root.exists():
                make_fixture(level, root)
            r = R.review(root, profile, manifest_for(level))
            fixtures.append({
                "id": item["id"], "level": level,
                "expected_band": item["expected_band"],
                "expected_range": item.get("expected_range"),
                "actual_band": r["band"], "total": r["total"],
                "capability": r["capability"], "time": r["time"],
                "band_ok": r["band"] == item["expected_band"],
                "range_ok": (not item.get("expected_range")
                             or item["expected_range"][0] <= r["total"] <= item["expected_range"][1]),
            })
    finally:
        if tmp_holder:
            tmp_holder.cleanup()
    totals = [f["total"] for f in fixtures]
    monotonic = all(totals[i] < totals[i + 1] for i in range(len(totals) - 1))
    bands = ["未达线", "接近未达", "基础线", "重点线", "头部"]
    band_order = [bands.index(f["actual_band"]) if f["actual_band"] in bands else -1 for f in fixtures]
    band_monotonic = all(band_order[i] <= band_order[i + 1] for i in range(len(band_order) - 1))
    anchors = [a for a in dataset.get("anchors") or [] if a.get("kind") == "reference"]
    ok = monotonic and band_monotonic and all(f["band_ok"] and f["range_ok"] for f in fixtures)
    return {
        "schema": "gk-project-review-calibration/1",
        "dataset": dataset.get("name"),
        "fixtures": fixtures,
        "monotonic": monotonic,
        "band_monotonic": band_monotonic,
        "spearman_level_total": round(_spearman([f["level"] for f in fixtures], totals), 4),
        "band_accuracy": round(sum(1 for f in fixtures if f["band_ok"]) / max(1, len(fixtures)), 3),
        "anchors": anchors,
        "ok": ok,
    }


def to_markdown(r: dict) -> str:
    lines = [f"# 静态审查梯度校准（{r['dataset']}）", "",
             f"- 单调性：**{'PASS' if r['monotonic'] else 'FAIL'}**",
             f"- 分数带单调：**{'PASS' if r['band_monotonic'] else 'FAIL'}**",
             f"- 分数带命中率：**{r['band_accuracy']:.0%}**",
             f"- Spearman(level,total)：**{r['spearman_level_total']}**",
             "", "| ID | level | 期望带 | 实际带 | 总分 | cap | time | 判定 |",
             "|:--|--:|:--|:--|--:|--:|--:|:--|"]
    for f in r["fixtures"]:
        lines.append("| {id} | {level} | {eb} | {ab} | {t} | {c} | {tm} | {p} |".format(
            id=f["id"], level=f["level"], eb=f["expected_band"], ab=f["actual_band"],
            t=f["total"], c=f["capability"], tm=f["time"],
            p="PASS" if f["band_ok"] and f["range_ok"] else "FAIL"))
    lines += ["", "## 真实锚点（只标定，不参与训练）", ""]
    for a in r["anchors"]:
        lines.append(f"- {a['id']}：human={a.get('human_score')} selected={a.get('selected')}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="静态审查梯度校准")
    ap.add_argument("--dataset", default=str(DEFAULT_DATASET))
    ap.add_argument("--profile", default=str(DEFAULT_PROFILE))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", default=None)
    ap.add_argument("--write-fixtures", default=None)
    args = ap.parse_args(argv)
    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    profile = R.load_profile(Path(args.profile))
    result = run(dataset, profile, Path(args.write_fixtures) if args.write_fixtures else None)
    md = to_markdown(result)
    if args.markdown:
        Path(args.markdown).write_text(md, encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1) if args.json else md)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
