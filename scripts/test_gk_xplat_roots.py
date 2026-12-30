#!/usr/bin/env python3
"""P2 #3/#4/#5 + self-check 检查项（2026-11-18，红先）。

判据：
  · `gk_public_bridge._gw_candidates()` 由 `user_home()` 派生，不再出现 `HP` 字面量；
  · `gk_finding_embed._node_bin()` 在候选缺失时回退 `shutil.which("node")`；
  · `gk_cron_night_batch._temp_roots()` 的 Windows 用户 Temp 由 `user_home()` 的父目录派生；
  · `gk_self_check.check_xplat_roots()` 对运行面硬编码用户路径 FAIL、对当前仓 PASS，并进 run_all。
"""
import importlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gk_public_bridge as PB  # noqa: E402
import gk_finding_embed as FE  # noqa: E402
import gk_cron_night_batch as CN  # noqa: E402
import gk_self_check as SC  # noqa: E402

SKILL = str(Path(__file__).resolve().parent.parent)


def test_gw_candidates_derive_from_user_home(monkeypatch):
    monkeypatch.setenv("GK_USER_HOME", "<home>")
    cands = PB._gw_candidates()
    assert any("Users/Alice/.trae/skills/git-workflow" in c for c in cands), cands
    assert not any("/Users/HP/" in c for c in cands), cands


def test_node_bin_falls_back_to_path_lookup(monkeypatch):
    monkeypatch.delenv("GK_EMBED_NODE", raising=False)
    monkeypatch.setattr(FE, "_NODE_CANDIDATES", ())
    monkeypatch.setattr(FE.shutil, "which", lambda name: "/usr/bin/node")
    assert FE._node_bin() == "/usr/bin/node"


def test_temp_roots_derive_windows_users_dir(tmp_path, monkeypatch):
    users = tmp_path / "Users"
    for u in ("Alice", "Bob"):
        (users / u / "AppData" / "Local" / "Temp").mkdir(parents=True)
    monkeypatch.setenv("GK_USER_HOME", str(users / "Alice"))
    real_listdir = os.listdir
    monkeypatch.setattr(CN.os, "listdir",
                        lambda p: ["Alice", "Bob"] if p.replace("\\", "/") == str(users)
                        else real_listdir(p))
    roots = CN._temp_roots()
    assert str(users / "Alice" / "AppData" / "Local" / "Temp") in roots, roots
    assert str(users / "Bob" / "AppData" / "Local" / "Temp") in roots, roots


def test_xplat_check_flags_hardcoded_user(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "gk_public_bridge.py").write_text(
        'X = "<home>/.trae/skills/git-workflow"\n', encoding="utf-8")
    r = SC.check_xplat_roots(str(tmp_path))
    assert r["status"] == "FAIL", r
    assert "gk_public_bridge.py:1" in r["detail"], r


def test_xplat_check_passes_on_repo():
    r = SC.check_xplat_roots(SKILL)
    assert r["status"] == "PASS", r


def test_xplat_check_registered_in_run_all():
    src = (Path(__file__).parent / "gk_self_check.py").read_text(encoding="utf-8")
    assert "check_xplat_roots(skill_dir)" in src, "自检未接入 run_all"
