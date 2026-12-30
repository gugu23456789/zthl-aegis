"""test_gk_keys_link.py — `.keys` 跨宿主单源链接红先臂（P2，2026-11-18）。

锁四件事：
  ① check 区分 OK / MISSING / REAL_DIR（复制体）/ RELINK_REQUIRED；
  ② ensure 只在缺失时创建（POSIX 分支），且幂等；
  ③ 已存在但指向不同的链接：无 `--force` 只报 3（绝不替换）；真实目录一律拒删；
  ④ Windows 侧不可读（POSIX 软链）必须判 RELINK_REQUIRED —— 这是原生 `WinError 1920` 的根因。
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_keys_link as K
import gk_self_check as SC


def _dirs(tmp_path):
    """建「主树 .keys」目标目录 + 返回 (链接路径, 目标路径)。"""
    target = tmp_path / "main-keys"
    target.mkdir()
    (target / "k.pem").write_text("key", encoding="utf-8")
    return str(tmp_path / "wt-keys"), str(target)


def test_check_missing_is_ok(tmp_path):
    """未继承（无链接）不算失败：WARN 面由调用方决定。"""
    link, target = _dirs(tmp_path)
    assert K.check(link, target)["state"] == "MISSING"


def test_check_real_dir_is_not_single_source(tmp_path):
    """真实目录 = 密钥复制体 ⟹ 破坏单源，必须报 REAL_DIR。"""
    link, target = _dirs(tmp_path)
    os.makedirs(link)
    res = K.check(link, target)
    assert not res["ok"] and res["state"] == "REAL_DIR"


def test_check_symlink_to_target_is_ok(tmp_path, monkeypatch):
    """POSIX 软链指向目标且 Windows 可读 ⟹ OK。"""
    link, target = _dirs(tmp_path)
    os.symlink(target, link, target_is_directory=True)
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    res = K.check(link, target)
    assert res["ok"] and res["state"] == "OK"


def test_check_flags_windows_unreadable(tmp_path, monkeypatch):
    """Windows 侧读不了（WSL POSIX 软链）⟹ RELINK_REQUIRED（原生 WinError 1920 根因）。"""
    link, target = _dirs(tmp_path)
    os.symlink(target, link, target_is_directory=True)
    monkeypatch.setattr(K, "_win_readable", lambda _p: False)
    res = K.check(link, target)
    assert not res["ok"] and res["state"] == "RELINK_REQUIRED"


def test_check_flags_wrong_target(tmp_path, monkeypatch):
    """指向别的目录（stat 不同）⟹ RELINK_REQUIRED。"""
    link, target = _dirs(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    os.symlink(str(other), link, target_is_directory=True)
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    assert K.check(link, target)["state"] == "RELINK_REQUIRED"


def test_ensure_creates_symlink_and_is_idempotent(tmp_path, monkeypatch):
    """缺失时创建 POSIX 软链；再跑一次仍是 OK（幂等）。"""
    link, target = _dirs(tmp_path)
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    res, rc = K.ensure(link, target, mode="posix")
    assert rc == 0 and res["ok"] and os.path.islink(link)
    assert res.get("via") == "symlink", res
    res2, rc2 = K.ensure(link, target, mode="posix")
    assert rc2 == 0 and res2["state"] == "OK"


def test_ensure_without_force_keeps_wrong_link(tmp_path, monkeypatch):
    """无 --force 只返回 3；链接原样保留（不擅自替换）。"""
    link, target = _dirs(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    os.symlink(str(other), link, target_is_directory=True)
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    res, rc = K.ensure(link, target, mode="posix")
    assert rc == 3 and res["state"] == "RELINK_REQUIRED"
    assert os.path.realpath(link) == os.path.realpath(str(other))


def test_ensure_force_replaces_wrong_link(tmp_path, monkeypatch):
    """--force 只替换链接本体，重建后指向目标。"""
    link, target = _dirs(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    os.symlink(str(other), link, target_is_directory=True)
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    res, rc = K.ensure(link, target, force=True, mode="posix")
    assert rc == 0 and res["ok"]
    assert os.path.realpath(link) == os.path.realpath(target)
    assert (tmp_path / "main-keys" / "k.pem").exists(), "密钥本体不得被动"


def test_ensure_refuses_real_dir(tmp_path, monkeypatch):
    """链接位置是真实目录（复制体）⟹ 一律拒删（rc=2，内容原样）。"""
    link, target = _dirs(tmp_path)
    os.makedirs(link)
    (tmp_path / "wt-keys" / "copied.pem").write_text("copy", encoding="utf-8")
    monkeypatch.setattr(K, "_win_readable", lambda _p: True)
    res, rc = K.ensure(link, target, force=True, mode="posix")
    assert rc == 2 and res["state"] == "REAL_DIR"
    assert (tmp_path / "wt-keys" / "copied.pem").read_text(encoding="utf-8") == "copy"


def test_junction_without_powershell_fails_loud(tmp_path, monkeypatch):
    """junction 分支缺 PowerShell ⟹ 失败（rc=4），绝不静默退化成复制。"""
    link, target = _dirs(tmp_path)
    monkeypatch.setattr(K, "_powershell", lambda: "")
    res, rc = K.ensure(link, target, mode="junction")
    assert rc == 4 and res["state"] == "CREATE_FAILED"
    assert not os.path.exists(link)


@pytest.mark.skipif(os.name == "nt", reason="路径形态仅 WSL 侧可判")
def test_win_path_conversion():
    """`/mnt/<d>/...` ⟹ `D:\\...`；非 /mnt 路径不可转换。"""
    assert K._win("<home>") == "<home>"
    assert K._win("/tmp/x") == ""


def _fake_worktree(tmp_path, keys_kind):
    """造 worktree 形态（`.git` 是文件）并按需放 `.keys`。"""
    root = tmp_path / "wt"
    root.mkdir()
    (root / ".git").write_text("gitdir: /nowhere\n", encoding="utf-8")
    if keys_kind == "real":
        (root / ".keys").mkdir()
    elif keys_kind == "link":
        t = tmp_path / "main-keys"
        t.mkdir()
        os.symlink(str(t), str(root / ".keys"), target_is_directory=True)
    return str(root)


def test_selfcheck_passes_on_main_tree(tmp_path):
    """主树（`.git` 是目录）不参与检查 ⟹ PASS。"""
    root = tmp_path / "main"
    root.mkdir()
    (root / ".git").mkdir()
    (root / ".keys").mkdir()
    assert SC.check_keys_link(str(root))["status"] == "PASS"


def test_selfcheck_fails_on_key_copy(tmp_path):
    """worktree 里 `.keys` 是真实目录 ⟹ FAIL（密钥复制体）。"""
    root = _fake_worktree(tmp_path, "real")
    assert SC.check_keys_link(root)["status"] == "FAIL"


def test_selfcheck_warns_on_windows_unreadable(tmp_path, monkeypatch):
    """worktree 里链接 Windows 读不了 ⟹ WARN + 给修复命令。"""
    root = _fake_worktree(tmp_path, "link")
    monkeypatch.setattr(K, "_win_readable", lambda _p: False)
    r = SC.check_keys_link(root)
    assert r["status"] == "WARN" and "gk_keys_link.py ensure" in r["detail"]
