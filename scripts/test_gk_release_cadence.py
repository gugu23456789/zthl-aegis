#!/usr/bin/env python3
"""test_gk_release_cadence.py — 发版节奏判据红先臂（2026-11-17）。

守四件事：
  ① 基准 = 账本最后一条 `private_commit`（不是手写数字）；
  ② 领先计数 = `base..HEAD` 实算；
  ③ 等级 DUE/OVERDUE 按阈值（默认 100/150），`--check` 退出码 1/2；
  ④ 主题词确定性来自 commit type + 触碰面目录，不调模型。
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_release_cadence as C  # noqa: E402


def _git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)


def _commit(repo, rel, body, msg):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    seed = _commit(repo, "seed.txt", "seed", "chore: seed")
    return repo, seed


def _ledger(repo, version, commit):
    p = repo / "docs" / "oss" / "release-line.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": "gk-release-line/1", "releases": [
        {"version": version, "private_commit": commit,
         "public_commit": "0" * 40, "exported_files": 1,
         "released_at": "2026-11-17T00:00:00Z", "remote": "https://example.invalid/x.git"}
    ]}, ensure_ascii=False), encoding="utf-8")


def test_counts_commits_since_ledger_base(tmp_path):
    repo, seed = _repo(tmp_path)
    _ledger(repo, "v0.1.0", seed)
    _commit(repo, "scripts/gk_x.py", "X = 1\n", "feat(x): 新增 X 机制")
    _commit(repo, "references/x.md", "# x\n", "feat(x): 补正本")
    _commit(repo, "docs/plan.md", "# p\n", "fix(x): 修文档")
    rep = C.evaluate(repo, warn=100, overdue=150)
    assert rep["base_version"] == "v0.1.0"
    assert rep["ahead"] == 3, rep
    assert rep["level"] == "QUIET"


def test_thresholds_and_levels(tmp_path):
    repo, seed = _repo(tmp_path)
    _ledger(repo, "v0.1.0", seed)
    for i in range(3):
        _commit(repo, "scripts/gk_x.py", "X = %d\n" % i, "feat: 第%d次\n" % i)
    assert C.evaluate(repo, warn=3, overdue=10)["level"] == "DUE"
    assert C.evaluate(repo, warn=10, overdue=3)["level"] == "OVERDUE"
    assert C.evaluate(repo, warn=10, overdue=10)["level"] == "QUIET"


def test_theme_uses_type_and_touched_area(tmp_path):
    repo, seed = _repo(tmp_path)
    _ledger(repo, "v0.1.0", seed)
    _commit(repo, "scripts/gk_x.py", "X = 1\n", "feat(x): 机制一")
    _commit(repo, "scripts/gk_y.py", "Y = 1\n", "feat(x): 机制二")
    _commit(repo, "references/a.md", "# a\n", "docs: 正本")
    rep = C.evaluate(repo, warn=99, overdue=99)
    assert "新能力为主（2/3）" in rep["theme"], rep["theme"]
    assert "机制" in rep["theme"] and "正本" in rep["theme"], rep["theme"]


def test_falls_back_to_latest_tag_without_ledger(tmp_path):
    repo, seed = _repo(tmp_path)
    _git(repo, "tag", "-a", "v1.2.3", "-m", "v1.2.3")
    _commit(repo, "a.txt", "a\n", "fix: 一")
    rep = C.evaluate(repo, warn=1, overdue=5)
    assert rep["base_version"] == "v1.2.3", rep
    assert rep["ahead"] == 1, rep
    assert rep["suggest_next_minor"] == "v1.3.0"
    assert rep["level"] == "DUE"


def test_no_base_is_unknown_not_error(tmp_path):
    repo, _ = _repo(tmp_path)
    rep = C.evaluate(repo)
    assert rep["level"] == "UNKNOWN" and rep["ahead"] == 0


def test_check_flag_exit_codes(tmp_path, capsys):
    repo, seed = _repo(tmp_path)
    _ledger(repo, "v0.1.0", seed)
    for i in range(2):
        _commit(repo, "a.txt", "a%d\n" % i, "fix: %d" % i)
    assert C.main(["--repo", str(repo), "--warn", "2", "--overdue", "9", "--check"]) == 1
    capsys.readouterr()
    assert C.main(["--repo", str(repo), "--warn", "9", "--overdue", "2", "--check"]) == 2
    capsys.readouterr()
    assert C.main(["--repo", str(repo), "--warn", "9", "--overdue", "9", "--check"]) == 0


def test_self_check_wraps_cadence_as_warn(monkeypatch):
    """自检只做包装：等级到 DUE ⟹ WARN（提醒），不重算阈值。"""
    import gk_self_check as SC
    fake = {"level": "DUE", "base_version": "v1.0.0", "ahead": 103,
            "threshold_warn": 100, "threshold_overdue": 150, "theme": "修复为主（57/103）"}
    monkeypatch.setattr(C, "evaluate", lambda repo, **kw: fake)
    r = SC.check_release_cadence(".")
    assert r["status"] == "WARN", r
    assert "DUE" in r["detail"] and "103" in r["detail"], r


def test_self_check_quiet_maps_to_pass(tmp_path):
    import gk_self_check as SC
    repo, seed = _repo(tmp_path)
    _ledger(repo, "v0.1.0", seed)
    _commit(repo, "a.txt", "a\n", "fix: 一")
    r = SC.check_release_cadence(str(repo))
    assert r["status"] == "PASS" and "QUIET" in r["detail"], r
