#!/usr/bin/env python3
"""Gate R0.15（主树 git 写硬拦）红先测试。

背景（2026-10-26 实证）：写面门禁只覆盖 EDIT_TOOLS；`wsl git -C <主树> commit|merge` 走
RunCommand ⟹ worktree 归属 / edit_budget / Gate 3 全不执行 ⟹ 整条写面门禁被绕过。
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pre_tool_hook as hook  # noqa: E402

# 合成主树路径（不含 `/worktrees/`），与测试运行位置（可能在 worktree 内）解耦
MAIN = "<home>/.trae/skills/spz-gatekeeper-r-sequence"
WT = "<home>/.trae/worktrees/spz-gatekeeper-r-sequence/feature/x"


@pytest.fixture(autouse=True)
def _fake_main(monkeypatch):
    # 用**字符串**注入：Windows 上 `Path("/mnt/...")` 会被规范化成 `\\mnt\\...`，与 WSL 形态不一致
    monkeypatch.setattr(hook, "SKILL_DIR", MAIN)


def test_block_subdir_of_main_tree():
    assert hook._git_main_tree_write(f"wsl git -C {MAIN}/docs commit -m x")


def test_block_commit_on_main_tree():
    hit = hook._git_main_tree_write(f"wsl git -C {MAIN} commit -m 'x'")
    assert hit and "main-tree git write" in hit[0]
    assert "worktree" in hit[1]


def test_allow_merge_ritual():
    """merge 是既有落地仪式（设计 §11.3-3 单队列 merge）⟹ 不得拦（拦了就断正路）。"""
    assert hook._git_main_tree_write(f"wsl git -C {MAIN} merge --no-ff feature/x") is None


def test_block_cd_form_uses_effective_cwd():
    """`cd <主树> && git commit`（无 -C）：hook 的 cwd 常滞留主目录 ⟹ 必须看命令内 cd。"""
    cmd = f"wslsh -c 'cd {MAIN} && git commit -m x'"
    assert hook._git_main_tree_write(cmd, "c:/Users/HP")


def test_allow_worktree_target():
    wt = MAIN + "/../worktrees/spz-gatekeeper-r-sequence/feature/x"
    assert hook._git_main_tree_write(f"wsl git -C {wt} commit -m x") is None


def test_allow_read_only_subcommands():
    assert hook._git_main_tree_write(f"git -C {MAIN} status") is None
    assert hook._git_main_tree_write(f"git -C {MAIN} log --oneline -3") is None
    assert hook._git_main_tree_write(f"git -C {MAIN} diff") is None


def test_allow_push_and_fetch():
    """push/fetch 不改工作区/branch ⟹ 不在本门范围（发布路径不应被误伤）。"""
    assert hook._git_main_tree_write(f"wsl git -C {MAIN} push origin master") is None
    assert hook._git_main_tree_write(f"wsl git -C {MAIN} fetch origin") is None


def test_escape_hatch():
    assert hook._git_main_tree_write(
        f"GK_ALLOW_MAIN_GIT_WRITE=1 wsl git -C {MAIN} commit -m x") is None


def test_allow_unrelated_repo():
    assert hook._git_main_tree_write("wsl git -C <home>/some-other-repo commit -m x") is None


def test_quoted_literal_not_blocked():
    assert hook._git_main_tree_write(f"echo 'git -C {MAIN} commit'") is None


def test_chained_cd_uses_nearest_preceding():
    """一条命令里先 worktree 提交、再 cd 主树读：前段不得被后段的 cd 误判（2026-10-26 实测踩中）。"""
    cmd = f"wslsh -c 'cd {WT} && git add -A && git commit -m x && cd {MAIN} && git status'"
    assert hook._git_main_tree_write(cmd, "c:/Users/HP") is None


def test_chained_cd_blocks_only_the_main_segment():
    cmd = f"wslsh -c 'cd {WT} && git status && cd {MAIN} && git commit -m x'"
    hit = hook._git_main_tree_write(cmd, "c:/Users/HP")
    assert hit and "main-tree git write" in hit[0]


def test_gate_name_follows_blue_fat_fish_family():
    """命名族一致性（owner 2026-10-26 指令）：R0.15 与 R0.6/R0.7/R0.12/R0.13 同族。"""
    assert hook.BLUE_FAT_FISH_MAIN_GIT_GATE_NAME == "蓝色大肥鱼与主树之间不得不说的故事"
    names = [hook.BLUE_FAT_FISH_GATE_NAME, hook.BLUE_FAT_FISH_WSL_GATE_NAME,
             hook.BLUE_FAT_FISH_ALIAS_GATE_NAME, hook.BLUE_FAT_FISH_POSIX_GATE_NAME,
             hook.BLUE_FAT_FISH_MAIN_GIT_GATE_NAME]
    assert all(n.startswith("蓝色大肥鱼与") and n.endswith("不得不说的故事") for n in names)


# ── 2026-12-23 对账 ECC-85CB0095D25E：`-lc` 组合短选项 + 尾引号归一 ──
def test_block_worktree_prune_in_lc_wrapper():
    """原归一正则只认 `-c` ⟹ `bash -lc '… git worktree prune --dry-run'` 两道门全漏。"""
    hit = hook._wt_route_gate(f"wsl bash -lc 'cd {MAIN} && git worktree prune --dry-run'")
    assert hit and "worktree" in hit[0]


def test_block_branch_delete_short_in_lc_wrapper():
    hit = hook._wt_route_gate(f"wsl bash -lc 'cd {MAIN} && git branch -d feat/x'")
    assert hit and "branch" in hit[0]


def test_allow_worktree_list_in_lc_wrapper():
    assert hook._wt_route_gate(f"wsl bash -lc 'cd {MAIN} && git worktree list'") is None


def test_main_tree_gate_sees_lc_payload():
    hit = hook._git_main_tree_write(f"wsl bash -lc 'cd {MAIN} && git worktree prune --dry-run'")
    assert hit and "main-tree git write" in hit[0]


# ── 2026-12-23：branch/worktree/tag 写形态纳入写面闸（ECC-5C73EE1D1770）──
def test_block_branch_worktree_tag_mutations_on_main_tree():
    """主树上的 branch/worktree/tag 写形态一律拦（此前 `--delete`/`-m`/`tag` 漏网）。"""
    for cmd in (
        f"git -C {MAIN} branch -m old new",
        f"git -C {MAIN} branch -M old new",
        f"git -C {MAIN} branch newbranch",
        f"git -C {MAIN} branch --delete feat/x",
        f"git -C {MAIN} branch -f master HEAD~1",
        f"git -C {MAIN} tag v1",
        f"git -C {MAIN} tag -d v1",
        f"git -C {MAIN} tag --delete v1",
        f"git -C {MAIN} worktree prune",
        f"git -C {MAIN} worktree move a b",
        f"git -C {MAIN} worktree add {WT} feat/x",
    ):
        assert hook._git_main_tree_write(cmd), cmd


def test_allow_branch_worktree_tag_read_only_on_main_tree():
    """只读查询必须放行（误拦只读排查 = 逼人去绕路）。"""
    for cmd in (
        f"git -C {MAIN} branch",
        f"git -C {MAIN} branch --show-current",
        f"git -C {MAIN} branch -a",
        f"git -C {MAIN} branch -vv",
        f"git -C {MAIN} branch --list 'feat/*'",
        f"git -C {MAIN} branch --merged master",
        f"git -C {MAIN} worktree list",
        f"git -C {MAIN} tag",
        f"git -C {MAIN} tag -l 'v*'",
        f"git -C {MAIN} tag --points-at HEAD",
    ):
        assert hook._git_main_tree_write(cmd) is None, cmd


def test_wt_route_catches_long_delete_and_move():
    """R0.17 补长写法 `--delete` 与 `worktree move`；只读形态不误伤。"""
    for cmd in (
        "git branch --delete feat/x",
        "git branch --delete --force feat/x",
        "git worktree remove --force /tmp/wt",
        "git worktree prune",
        "git worktree move /a /b",
        "git branch -d feat/x",
    ):
        assert hook._wt_route_gate(cmd) is not None, cmd
    for cmd in ("git branch --show-current", "git branch --list", "git worktree list"):
        assert hook._wt_route_gate(cmd) is None, cmd


def test_wt_route_ignores_quoted_commit_message():
    """文本混淆（硬币正面）：提交信息里提到命令字面量 ≠ 执行（实测被咬过一次）。"""
    for cmd in (
        "git commit -m 'docs: explain git worktree add flow'",
        'git commit -m "docs: explain git worktree add flow"',
        "git commit -m 'fix: avoid git branch -d on main'",
        'echo "git worktree prune"',
    ):
        assert hook._wt_route_gate(cmd) is None, cmd


def test_wt_route_not_shadowed_by_quoted_literal():
    """数据里的字面量不得遮蔽后面的真命令（多命中逐个判）。"""
    for cmd in (
        "git commit -m 'note git worktree add' && git worktree add /x",
        "echo 'git branch -d x'; git worktree prune",
    ):
        assert hook._wt_route_gate(cmd) is not None, cmd


# ── 2026-12-23：「硬币」两面（间接绕过 / 反向误伤）──
class TestGitWorkflowCleanupEntryGate:
    """`git-workflow.sh branch cleanup|delete` 必须声明仓内委托，否则拦。"""

    def test_undelegated_cleanup_blocked(self):
        hit = hook._gw_cleanup_entry_gate(
            "bash <home>/.trae/skills/git-workflow/scripts/git-workflow.sh branch cleanup")
        assert hit and "未委托" in hit[0]

    def test_undelegated_delete_blocked(self):
        hit = hook._gw_cleanup_entry_gate(
            "/x/git-workflow.sh branch delete feat/x")
        assert hit

    def test_delegated_cleanup_allowed(self):
        assert hook._gw_cleanup_entry_gate(
            "GIT_WORKFLOW_DELEGATE=gatekeeper bash /x/git-workflow.sh branch cleanup") is None

    def test_quoted_literal_not_blocked(self):
        assert hook._gw_cleanup_entry_gate(
            'echo "git-workflow.sh branch cleanup"') is None

    def test_unrelated_git_workflow_command_allowed(self):
        assert hook._gw_cleanup_entry_gate("bash /x/git-workflow.sh push push") is None

    def test_bash_lc_wrapper_normalized(self):
        """并发实测旁路形态：`bash -lc '… branch cleanup'` 也要看见载荷。"""
        hit = hook._gw_cleanup_entry_gate(
            "bash -lc 'bash /x/git-workflow.sh branch cleanup'")
        assert hit

    def test_inline_escape_hatch_is_honored(self):
        """逃生舱扫命令串（hook 进程 env 拿不到内联 env，实测死开关 ⟹ 必须扫文本）。"""
        assert hook._gw_cleanup_entry_gate(
            "GK_GW_CLEANUP_GATE=0 bash /x/git-workflow.sh branch cleanup") is None


class TestTrustedEntryScript:
    """受信入口按「同名 + 受信根」判定；/tmp 冒名不豁免。"""

    def test_git_workflow_entry_trusted(self, monkeypatch):
        monkeypatch.setattr(hook, "SKILL_DIR", MAIN)
        p = f"{MAIN}/../git-workflow/scripts/git-workflow.sh"
        assert hook._is_trusted_entry_script(p)

    def test_gatekeeper_cli_trusted(self, monkeypatch):
        monkeypatch.setattr(hook, "SKILL_DIR", MAIN)
        assert hook._is_trusted_entry_script(f"{MAIN}/gatekeeper-cli.sh")

    def test_tmp_impersonation_not_trusted(self, tmp_path):
        p = tmp_path / "git-workflow.sh"
        p.write_text("#!/bin/bash\n", encoding="utf-8")
        assert not hook._is_trusted_entry_script(str(p))


class TestScanScriptContentCoin:
    """集成面：wrapper 间接调用被拦；受信入口 push 不被误伤。"""

    def test_wrapper_undelegated_cleanup_blocked(self, tmp_path):
        w = tmp_path / "wrap.sh"
        w.write_text("#!/bin/bash\nbash /x/git-workflow.sh branch cleanup\n", encoding="utf-8")
        hit = hook._scan_script_content(f"bash {w}")
        assert hit and "未委托" in hit[0]

    def test_trusted_git_workflow_push_not_false_positive(self, monkeypatch):
        """原误伤：整文件扫到内部 `git worktree add` ⟹ 合法 push 被拦。"""
        monkeypatch.setattr(hook, "SKILL_DIR", MAIN)
        entry = f"{MAIN}/../git-workflow/scripts/git-workflow.sh"
        assert hook._scan_script_content(f"bash {entry} push push") is None

    def test_trusted_git_workflow_undelegated_cleanup_still_blocked(self, monkeypatch):
        """豁免的是实现，不是清理动作：受信入口的裸 cleanup 仍拦。"""
        monkeypatch.setattr(hook, "SKILL_DIR", MAIN)
        entry = f"{MAIN}/../git-workflow/scripts/git-workflow.sh"
        hit = hook._scan_script_content(f"bash {entry} branch cleanup")
        assert hit and "未委托" in hit[0]


