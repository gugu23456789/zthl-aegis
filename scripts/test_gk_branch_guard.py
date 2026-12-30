"""单源分支守卫：保护名单精确匹配 + merged/patch-equiv/checked-out 判定 + CLI（2026-12-23）。"""
import json
import os
import subprocess

import gk_branch_guard as G


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args), check=True,
                          capture_output=True, text=True).stdout.strip()


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "master")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "tester")
    (r / "a.txt").write_text("a", encoding="utf-8")
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "init")
    return r


class TestProtected:
    def test_exact_names(self):
        assert G.protected("master") and G.protected("main")
        assert not G.protected("release")

    def test_release_substring_not_protected(self):
        """对账根因回归：名字含 release 的正常分支不得被当保护分支。"""
        assert not G.protected("docs/release-line-v0111")

    def test_pool_prefix(self):
        assert G.protected("gk-pool/2")
        assert not G.protected("gk-poolish/2")


class TestDefaultBase:
    def test_detects_master(self, tmp_path):
        r = _repo(tmp_path)
        assert G.default_base(str(r)) == "master"


class TestAssess:
    def test_merged_branch_safe(self, tmp_path):
        r = _repo(tmp_path)
        _git(r, "branch", "merged")
        out = G.assess(str(r), "merged")
        assert out["merged"] and out["safe"] and out["base"] == "master"
        assert out["reason"] == ""

    def test_unmerged_guarded(self, tmp_path):
        r = _repo(tmp_path)
        _git(r, "checkout", "-q", "-b", "wip")
        (r / "b.txt").write_text("b", encoding="utf-8")
        _git(r, "add", ".")
        _git(r, "commit", "-qm", "wip work")
        _git(r, "checkout", "-q", "master")
        out = G.assess(str(r), "wip")
        assert not out["merged"] and not out["patch_equiv"]
        assert not out["safe"] and out["reason"] == "NOT_MERGED"

    def test_patch_equivalent_safe(self, tmp_path):
        """rebase/cherry-pick 型：tip 非祖先，但补丁已入主线 ⟹ 安全。"""
        r = _repo(tmp_path)
        _git(r, "checkout", "-q", "-b", "picked")
        (r / "c.txt").write_text("c", encoding="utf-8")
        _git(r, "add", ".")
        _git(r, "commit", "-qm", "pick me")
        sha = _git(r, "rev-parse", "HEAD")
        _git(r, "checkout", "-q", "master")
        # 必须换提交者时间：同 metadata 的 cherry-pick 会产出**同一对象**（同哈希 ⟹ 变祖先），
        # 那样测的是 merge 而不是 patch-equivalence。
        subprocess.run(["git", "-C", str(r), "cherry-pick", sha], check=True,
                       capture_output=True, text=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": "2026-01-01T00:00:00"})
        out = G.assess(str(r), "picked")
        assert out["patch_equiv"] and out["safe"] and not out["merged"]

    def test_checked_out_not_safe(self, tmp_path):
        r = _repo(tmp_path)
        _git(r, "branch", "co")
        _git(r, "worktree", "add", "-q", str(tmp_path / "wt"), "co")
        out = G.assess(str(r), "co")
        assert out["checked_out"] and not out["safe"] and out["reason"] == "CHECKED_OUT"

    def test_missing_branch(self, tmp_path):
        out = G.assess(str(_repo(tmp_path)), "nope")
        assert not out["exists"] and out["reason"] == "BRANCH_NOT_FOUND"


class TestSweepDryRun:
    """F-A 回归：`apply=False` 必须零写（此前 dry-run 会归档并回收他人租约）。"""

    def _lease(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        pd = tmp_path / "_pool" / "repo"
        (pd / "slot-0").mkdir(parents=True)
        lp = pd / "slot-0.lease.json"
        (pd / "slot-0.claim").write_text("other\n", encoding="utf-8")
        lp.write_text(json.dumps({"slot": 0, "path": str(pd / "slot-0"),
                                  "branch": "gk-pool/0", "state": "leased",
                                  "sid": "other", "ts_epoch": 1, "ttl_s": 1}),
                      encoding="utf-8")
        return repo, lp

    def test_dry_run_lists_without_side_effect(self, tmp_path):
        import gk_worktree_pool as P
        repo, lp = self._lease(tmp_path)
        before = lp.read_text(encoding="utf-8")
        out = P.sweep(str(repo), str(tmp_path), apply=False)
        assert out["would_reclaim"] == [0] and out["reclaimed"] == 0
        assert out["applied"] is False
        assert lp.read_text(encoding="utf-8") == before
        assert (tmp_path / "_pool" / "repo" / "slot-0").is_dir()


class TestCli:
    def test_check_cli(self, tmp_path, capsys):
        r = _repo(tmp_path)
        _git(r, "branch", "merged")
        rc = G.main(["check", "--repo", str(r), "--branch", "merged"])
        out = json.loads(capsys.readouterr().out)
        assert rc == 0 and out["schema"] == G.SCHEMA and out["safe"]

    def test_list_safe_only_excludes_master_and_wip(self, tmp_path, capsys):
        r = _repo(tmp_path)
        _git(r, "branch", "merged")
        _git(r, "checkout", "-q", "-b", "wip")
        (r / "d.txt").write_text("d", encoding="utf-8")
        _git(r, "add", ".")
        _git(r, "commit", "-qm", "w")
        _git(r, "checkout", "-q", "master")
        rc = G.main(["list", "--repo", str(r), "--safe-only"])
        out = json.loads(capsys.readouterr().out)
        names = [b["branch"] for b in out["branches"]]
        assert rc == 0 and names == ["merged"]
