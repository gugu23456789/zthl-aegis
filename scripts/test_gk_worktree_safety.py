"""安全网红先臂（2026-12-06，slot-4 事故）：

① 缺失已跟踪文件可检测、可 dry-run、可从 HEAD 恢复；
② 仓库/工作树内的递归批量删除被 `_mass_delete_guard` **无条件拦截**（`GK_INERT_CMD=1` 不放行）。
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_worktree_safety as S


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


def test_missing_then_restore(tmp_path):
    """删除 tracked 文件 ⟹ status 可见；dry-run 不写；--apply 从 HEAD 恢复内容。"""
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("x", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    (repo / "a.txt").unlink()

    st = S.missing(str(repo))
    assert st["ok"] and st["count"] == 1 and st["missing"] == ["a.txt"], st

    dry = S.restore(str(repo))
    assert dry["applied"] is False and dry["count"] == 1, dry
    assert not (repo / "a.txt").exists(), "dry-run 不得写工作树"

    got = S.restore(str(repo), apply=True)
    assert got["ok"] and got["count"] == 1, got
    assert (repo / "a.txt").read_text(encoding="utf-8") == "x"


def test_mass_delete_guard_is_unconditional():
    """仓库内递归删除 ⟹ 无条件拦截；临时目录放行；`GK_INERT_CMD=1` 不得豁免。"""
    import pre_tool_hook as H

    assert H._mass_delete_guard("rm -rf scripts") is not None
    assert H._mass_delete_guard("find scripts -name '*.py' -delete") is not None
    assert H._mass_delete_guard("rm -rf /tmp/ok") is None
    assert H._dangerous_command("GK_INERT_CMD=1 rm -rf scripts", inert=True) is not None
