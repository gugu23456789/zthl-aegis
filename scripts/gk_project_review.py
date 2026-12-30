#!/usr/bin/env python3
"""gk_project_review.py — 开源项目申报前置评审插件（seed-2026 profile）。

定位：投稿前自检，不是替代评审。按 5 维权重（技术 30 / 可行 25 / 影响 20 / 社区 15 / 生态 10）
扫描仓库静态证据，输出分数带、缺口和补法。数据驱动：新增评审计划 = 新增
`references/project-review-profiles/<program>.json`，不改本文件。
"""
import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

SCHEMA = "gk-project-review/1"
DEFAULT_PROFILE = "seed-2026"
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".ruff_cache",
             "assets"}
SKIP_NAMES = {"echarts.min.js"}


def _read(p: Path, cap: int = 200_000) -> str:
    """有界读取（评审插件不因大文件爆内存）。"""
    try:
        with open(p, "rb") as f:
            return f.read(cap).decode("utf-8", "replace")
    except OSError:
        return ""


def _log(n: float, full: float) -> float:
    """对数归一：n=full 时约 1。"""
    if n <= 0:
        return 0.0
    return min(1.0, math.log10(1.0 + n) / math.log10(1.0 + full))


class Repo:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.files = []
        for p in self.root.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(self.root).as_posix()
            if any(part in SKIP_DIRS for part in Path(rel).parts):
                continue
            if p.name in SKIP_NAMES:
                continue
            self.files.append(rel)
        self.fileset = set(self.files)
        self.lower = [f.lower() for f in self.files]

    def has(self, *names):
        return all(n in self.fileset for n in names)

    def any(self, *names):
        return any(n in self.fileset for n in names)

    def count(self, pattern: str) -> int:
        rx = re.compile(pattern)
        return sum(1 for f in self.lower if rx.search(f))

    def read(self, name: str, cap: int = 200_000) -> str:
        return _read(self.root / name, cap) if name in self.fileset else ""

    def grep(self, pattern: str, cap_files: int = 200) -> int:
        rx = re.compile(pattern, re.I)
        n = 0
        for f in self.files[:cap_files]:
            if not f.lower().endswith((".md", ".json", ".yml", ".yaml", ".txt", ".sh", ".py")):
                continue
            if rx.search(_read(self.root / f, 60_000)):
                n += 1
        return n


def chk_readme(repo: Repo, manifest: dict) -> dict:
    names = [n for n in ("README.md", "README.en.md") if n in repo.fileset]
    if not names:
        return {"score": 0.0, "evidence": [], "gaps": ["缺 README"]}
    txt = repo.read(names[0], 120_000).lower()
    ev, gaps, s = [f"{names[0]}: {len(txt)} chars"], [], 0.20
    checks = [
        ("install", ("install", "quickstart", "quick start", "pip install", "bash install")),
        ("usage", ("usage", "使用", "example", "示例")),
        ("architecture", ("architecture", "架构", "design", "设计")),
        ("license", ("license", "许可证", "mulan", "apache", "mit")),
        ("demo", ("demo", "演示", "screenshot", "视频")),
    ]
    for label, keys in checks:
        if any(k in txt for k in keys):
            s += 0.12
            ev.append(f"{label}: 有")
        else:
            gaps.append(f"README 缺 {label} 段")
    if len(txt) > 5000:
        s += 0.10
        ev.append("README >5k")
    return {"score": min(1.0, s), "evidence": ev, "gaps": gaps}


def chk_arch(repo: Repo, manifest: dict) -> dict:
    keys = ["references/architecture-overview.md", "SKILL.md", "CONVENTIONS.md", "FILES.md"]
    present = [k for k in keys if k in repo.fileset]
    docs = repo.count(r"^(docs|references)/.*\.md$")
    s = 0.15 + 0.15 * len(present) + 0.25 * _log(docs, 80)
    gaps = [f"缺 {k}" for k in keys if k not in repo.fileset]
    return {"score": min(1.0, s), "evidence": [f"关键文档 {len(present)}/4", f"docs/references md={docs}"],
            "gaps": gaps[:4]}


def chk_depth(repo: Repo, manifest: dict) -> dict:
    scripts = repo.count(r"^scripts/.*\.py$")
    schemas = repo.count(r"^monitor-schemas/.*\.json$")
    refs = repo.count(r"^references/.*\.(md|json)$")
    cli = "gatekeeper-cli.sh" in repo.fileset
    s = 0.15 + 0.30 * _log(scripts, 300) + 0.20 * _log(schemas, 30) + 0.15 * _log(refs, 250) + (0.10 if cli else 0)
    ev = [f"scripts={scripts}", f"monitor-schemas={schemas}", f"references={refs}", f"cli={cli}"]
    gaps = [] if scripts >= 20 else ["核心脚本数量偏少"]
    return {"score": min(1.0, s), "evidence": ev, "gaps": gaps}


def chk_tests(repo: Repo, manifest: dict) -> dict:
    tests = repo.count(r"(^|/)test_.*\.py$|_test\.py$")
    workflows = repo.count(r"^\.github/workflows/.*\.ya?ml$")
    pytest_cfg = repo.any("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")
    s = 0.25 + 0.12 * min(4, tests) + 0.12 * min(3, workflows) + (0.10 if pytest_cfg else 0)
    gaps = []
    if tests == 0:
        gaps.append("无测试文件")
    if workflows == 0:
        gaps.append("无 CI workflow")
    return {"score": min(1.0, s), "evidence": [f"tests={tests}", f"workflows={workflows}"], "gaps": gaps}


def chk_bench(repo: Repo, manifest: dict) -> dict:
    n = repo.count(r"bench|performance|baseline|soak")
    s = 0.15 + 0.20 * min(3, n)
    gaps = [] if n else ["缺 benchmark/性能基线"]
    return {"score": min(0.85, s), "evidence": [f"bench 相关文件={n}"], "gaps": gaps}


def chk_security(repo: Repo, manifest: dict) -> dict:
    has_sec = repo.any("SECURITY.md")
    red = repo.count(r"red|redteam|audit|threat")
    s = (0.25 if has_sec else 0) + 0.15 * min(4, red)
    gaps = [] if has_sec else ["缺 SECURITY.md"]
    if red == 0:
        gaps.append("缺安全/红队/审计证据")
    return {"score": min(1.0, s), "evidence": [f"SECURITY={has_sec}", f"安全相关文件={red}"], "gaps": gaps}


def chk_install(repo: Repo, manifest: dict) -> dict:
    install = repo.any("install.sh", "README.md", "README.en.md")
    cli = repo.any("gatekeeper-cli.sh")
    dep = repo.any("pyproject.toml", "requirements.txt", "setup.py", "package.json")
    txt = repo.read("README.md", 80_000).lower()
    platform = ("wsl" in txt) or ("windows" in txt)
    s = 0.25 + (0.20 if install else 0) + (0.15 if cli else 0) + (0.10 if dep else 0) + (0.10 if platform else 0)
    gaps = []
    if not install:
        gaps.append("缺安装入口")
    if not platform:
        gaps.append("README 未说明 WSL/Windows")
    return {"score": min(1.0, s), "evidence": [f"install={install}", f"cli={cli}", f"platform={platform}"],
            "gaps": gaps}


def chk_demo(repo: Repo, manifest: dict) -> dict:
    demo = repo.count(r"demo|example|quickstart|截图|screenshot")
    s = 0.15 + 0.15 * min(4, demo)
    gaps = [] if demo else ["缺 demo/示例"]
    return {"score": min(0.9, s), "evidence": [f"demo/示例文件={demo}"], "gaps": gaps}


def chk_release(repo: Repo, manifest: dict) -> dict:
    notes = repo.count(r"^release-notes/.*\.md$")
    lic = repo.any("LICENSE", "LICENSE.md")
    s = (0.20 if lic else 0) + 0.15 * min(4, notes) + (0.10 if repo.any("CHANGELOG.md") else 0)
    gaps = []
    if not lic:
        gaps.append("缺 LICENSE")
    if notes == 0:
        gaps.append("缺 release notes")
    return {"score": min(1.0, s), "evidence": [f"release-notes={notes}", f"license={lic}"], "gaps": gaps}


def chk_community(repo: Repo, manifest: dict) -> dict:
    keys = ["CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "MAINTENANCE.md",
            ".github/pull_request_template.md"]
    present = [k for k in keys if k in repo.fileset]
    issue = repo.count(r"^\.github/issue_template/.*")
    s = 0.10 * len(present) + 0.10 * min(3, issue)
    gaps = [f"缺 {k}" for k in keys if k not in repo.fileset]
    return {"score": min(1.0, s), "evidence": [f"社区文件={len(present)}/5", f"issue templates={issue}"],
            "gaps": gaps[:4]}


def chk_roadmap(repo: Repo, manifest: dict) -> dict:
    plans = repo.count(r"^(docs/plans|roadmap|docs/roadmap)")
    good = repo.grep(r"good first issue|贡献指南|roadmap|路线图")
    s = 0.20 * _log(plans, 20) + 0.15 * min(2, good)
    gaps = [] if plans or good else ["缺 roadmap/贡献入口"]
    return {"score": min(1.0, s), "evidence": [f"plans={plans}", f"路线图提及={good}"], "gaps": gaps}


def chk_eco(repo: Repo, manifest: dict) -> dict:
    mcp = repo.count(r"mcp|manifest|protocol|sdk|api|integration")
    examples = repo.count(r"^examples?/|demo|quickstart")
    s = 0.20 + 0.20 * min(3, mcp) + 0.15 * min(2, examples)
    gaps = [] if mcp else ["缺 MCP/SDK/API 集成面"]
    return {"score": min(1.0, s), "evidence": [f"集成相关文件={mcp}", f"examples={examples}"], "gaps": gaps}


def chk_standards(repo: Repo, manifest: dict) -> dict:
    n = repo.grep(r"mcp|a2a|json-rpc|openapi|agent skills|gb/z|标准")
    s = 0.20 * min(1, n / 5)
    gaps = [] if n else ["缺标准/协议对齐说明"]
    return {"score": min(1.0, s), "evidence": [f"标准提及文件={n}"], "gaps": gaps}


def chk_metrics(repo: Repo, manifest: dict) -> dict:
    m = (manifest or {}).get("metrics") or {}
    stars, forks = float(m.get("stars") or 0), float(m.get("forks") or 0)
    contrib = float(m.get("contributors") or 0)
    age = float(m.get("age_days") or 0)
    rel = float(m.get("releases") or 0)
    if not m:
        return {"score": 0.10, "evidence": ["无外部指标 manifest"],
                "gaps": ["缺 stars/forks/contributors/age/releases 指标"]}
    s = (0.35 * _log(stars, 10_000) + 0.15 * _log(forks, 3_000)
         + 0.20 * min(1, contrib / 10) + 0.15 * min(1, age / 365) + 0.15 * min(1, rel / 20))
    ev = [f"stars={stars:g}", f"forks={forks:g}", f"contributors={contrib:g}",
          f"age_days={age:g}", f"releases={rel:g}"]
    gaps = []
    if stars < 10:
        gaps.append("stars < 10（开源影响力弱）")
    if age < 30:
        gaps.append("开源 <30 天（社区/生态时间不足）")
    return {"score": min(1.0, s), "evidence": ev, "gaps": gaps}


CHECKERS = {
    "readme_quality": chk_readme, "architecture_docs": chk_arch,
    "technical_depth": chk_depth, "tests_ci": chk_tests,
    "benchmark_evidence": chk_bench, "security_posture": chk_security,
    "platform_install": chk_install, "demo_examples": chk_demo,
    "release_discipline": chk_release, "community_files": chk_community,
    "roadmap_discussions": chk_roadmap, "ecosystem_integrations": chk_eco,
    "standards_alignment": chk_standards, "external_metrics": chk_metrics,
}


def load_profile(path: Path) -> dict:
    p = json.loads(path.read_text(encoding="utf-8"))
    if p.get("schema") != SCHEMA:
        raise ValueError(f"profile schema={p.get('schema')!r}, want {SCHEMA!r}")
    dims = p.get("dimensions") or []
    if not dims:
        raise ValueError("profile.dimensions 为空")
    total_w = 0.0
    for d in dims:
        crit = d.get("criteria") or []
        cw = sum(float(c.get("weight") or 0) for c in crit)
        if abs(cw - 1.0) > 1e-6:
            raise ValueError(f"dimension {d.get('key')} 权重和={cw}")
        for c in crit:
            if c.get("checker") not in CHECKERS:
                raise ValueError(f"unknown checker {c.get('checker')!r}")
        total_w += float(d.get("weight") or 0)
    if abs(total_w - 1.0) > 1e-6:
        raise ValueError(f"dimension 权重和={total_w}")
    return p


def band_of(score: float, bands: list) -> str:
    label = bands[0]["label"] if bands else ""
    for b in bands:
        if score >= float(b.get("min") or 0):
            label = b["label"]
    return label


def _cap_when(cap: dict, manifest: dict) -> bool:
    """维度级保守封顶条件。"""
    when = cap.get("when")
    m = (manifest or {}).get("metrics") or {}
    if when == "stars_lt_10_or_age_lt_30":
        return float(m.get("stars") or 0) < 10 or float(m.get("age_days") or 0) < 30
    return False


def review(repo_path: Path, profile: dict, manifest: dict) -> dict:
    repo = Repo(repo_path)
    cache = {}
    dims_out = []
    gaps = []
    actions = []
    for d in profile["dimensions"]:
        crit_out = []
        dscore = 0.0
        for c in d["criteria"]:
            key = c["checker"]
            if key not in cache:
                cache[key] = CHECKERS[key](repo, manifest)
            r = cache[key]
            w = float(c["weight"])
            dscore += w * float(r["score"])
            crit_out.append({"key": c["key"], "label": c["label"], "weight": w,
                             "score": round(float(r["score"]), 3),
                             "evidence": r.get("evidence") or [], "gaps": r.get("gaps") or []})
            for g in r.get("gaps") or []:
                gaps.append({"dimension": d["label"], "criterion": c["label"], "gap": g,
                             "potential_points": round(d["weight"] * w * (1 - float(r["score"])) * 100, 1)})
        raw = dscore
        cap = d.get("cap") or {}
        cap_applied = bool(cap) and _cap_when(cap, manifest)
        if cap_applied:
            dscore = min(dscore, float(cap.get("max_score") or 1.0))
        points = dscore * float(d["weight"]) * 100
        dims_out.append({"key": d["key"], "label": d["label"], "weight": float(d["weight"]),
                         "score": round(dscore, 3), "raw_score": round(raw, 3),
                         "cap_applied": cap_applied, "points": round(points, 2),
                         "criteria": crit_out})
    total = sum(x["points"] for x in dims_out)
    caps = []
    checks = cache
    readme = checks.get("readme_quality", {}).get("score", 0)
    tests = checks.get("tests_ci", {}).get("score", 0)
    lic = checks.get("release_discipline", {}).get("score", 0)
    if readme <= 0:
        caps.append((50, "无 README"))
    if tests < 0.2:
        caps.append((60, "无测试/CI"))
    if lic < 0.2:
        caps.append((55, "无 LICENSE/发布"))
    for cap, why in caps:
        if total > cap:
            total = cap
    total = round(total, 2)
    capability = round(sum(x["points"] for x in dims_out if x["key"] in ("tech", "feas")), 2)
    time = round(sum(x["points"] for x in dims_out if x["key"] in ("inf", "com", "eco")), 2)
    ref = profile.get("reference") or {}
    actions = sorted(gaps, key=lambda g: -g["potential_points"])[:8]
    return {
        "schema": "gk-project-review-result/1",
        "program": profile.get("program"),
        "project": (manifest or {}).get("name") or repo_path.name,
        "version": (manifest or {}).get("version") or "unknown",
        "total": total,
        "band": band_of(total, profile.get("bands") or []),
        "capability": capability,
        "time": time,
        "dimensions": dims_out,
        "mechanism": profile.get("mechanism") or {},
        "caps": [{"cap": c, "reason": w} for c, w in caps],
        "gaps": gaps,
        "actions": actions,
        "reference": {
            "selected_floor": ref.get("selected_floor"),
            "selected_median": ref.get("selected_median"),
            "selected_max": ref.get("selected_max"),
            "capability_floor_55": ref.get("capability_floor_55"),
            "time_floor_45": ref.get("time_floor_45"),
            "delta_to_floor": round(total - float(ref.get("selected_floor") or 0), 2),
            "positive_samples": ref.get("positive_samples") or [],
            "negative_samples": ref.get("negative_samples") or [],
            "note": ref.get("note"),
        },
    }


def to_markdown(r: dict) -> str:
    mech = r.get("mechanism") or {}
    lines = [f"# {r['project']} 静态证据跑分（{r['program']}）", ""]
    if mech.get("summary"):
        lines += [f"> {mech['summary']}", ">",
                  "> **静态证据分，不是评审预测；不判断技术新颖性，不替代评审。**", ""]
    lines += [f"- 版本：`{r['version']}`",
              f"- **静态证据总分：{r['total']} / 100**（{r['band']}）",
              f"- capability（技术+可行）：**{r['capability']} / 55**",
              f"- time（影响+社区+生态）：**{r['time']} / 45**",
              f"- 入选最低：{r['reference']['selected_floor']}；差额：{r['reference']['delta_to_floor']}",
              "", "## 五维", "", "| 维度 | 权重 | 得分率 | 得分 |", "|:--|--:|--:|--:|"]
    for d in r["dimensions"]:
        lines.append(f"| {d['label']} | {d['weight']:.0%} | {d['score']:.0%} | {d['points']} |")
    capped = [d for d in r["dimensions"] if d.get("cap_applied")]
    if capped:
        lines += ["", "> 维度封顶：" + "；".join(
            f"{d['label']} raw {d['raw_score']:.0%} → {d['score']:.0%}" for d in capped)]
    lines += ["", "## 主要缺口（按可补点数排序）", "", "| 维度 | 缺口 | 可补点数 |", "|:--|:--|--:|"]
    for a in r["actions"]:
        lines.append(f"| {a['dimension']} | {a['criterion']}：{a['gap']} | {a['potential_points']} |")
    if r["caps"]:
        lines += ["", "## 封顶", ""] + [f"- {c['reason']} ⟹ 总分封顶 {c['cap']}" for c in r["caps"]]
    lines += ["", "## 参考样本（只标定分数带，不作训练标签）", "", "### 正样本（入选）", ""]
    for s in r["reference"]["positive_samples"]:
        lines.append(f"- {s['name']}：{s['score']}（{s['band']} / {s.get('status', '入选')}）— {s.get('why', '')}")
    lines += ["", "### 负样本（未入选）", ""]
    for s in r["reference"]["negative_samples"]:
        lines.append(f"- {s['name']}：{s['score']}（{s['band']} / {s.get('status', '未入选')}）— {s.get('why', '')}")
    if mech.get("disclaimer"):
        lines += ["", "---", "", f"> {mech['disclaimer']}"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="开源项目申报前置评审（本地确定性）")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", default=None)
    args = ap.parse_args(argv)
    here = Path(__file__).resolve().parent.parent
    prof_path = Path(args.profile) if args.profile else here / "references/project-review-profiles" / (DEFAULT_PROFILE + ".json")
    profile = load_profile(prof_path)
    manifest = {}
    if args.manifest:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    elif (Path(args.repo) / "review-manifest.json").is_file():
        manifest = json.loads((Path(args.repo) / "review-manifest.json").read_text(encoding="utf-8"))
    result = review(Path(args.repo), profile, manifest)
    md = to_markdown(result)
    if args.markdown:
        Path(args.markdown).write_text(md, encoding="utf-8")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
