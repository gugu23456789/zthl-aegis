"""test_gk_public_bridge.py — 单向发布桥红先臂集（2026-11-08，owner 裁定「私仓唯一权威」）。

锁四件事：
  ① **方向**：只私仓 → 公开仓；公开仓内容永不回灌（静态：无 fetch/pull/checkout 公开面）。
  ② **镜像语义**：整树同步（新增/更新/删除），`.git` 永不触碰。
  ③ **安全闸**：版本已存在 / 公开脏 / 公开非 main / 私仓脏 ⟹ 拒（零写）；**无 force push 路径**。
  ④ **双 tag + 账本**：同名 annotated tag 落两仓；`docs/oss/release-line.json` 记录映射。
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_public_bridge as pb


def _resolve_git():
    """git 真身（P2 测试层，2026-11-18）。

    Windows PATH 上的 `git` 指向 `cmd\\git.exe`（wrapper，每次再 spawn 真身）：
    实测 wrapper 219ms vs `mingw64\\bin\\git.exe` 120ms。本文件单跑 spawn 上百次
    ⟹ 默认直连真身；`GK_GIT_BIN` 可覆盖（非标准安装位置 / 其他平台）。
    """
    env = os.environ.get("GK_GIT_BIN", "").strip()
    if env:
        return env
    if os.name == "nt":
        cand = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                            "Git", "mingw64", "bin", "git.exe")
        if os.path.isfile(cand):
            return cand
    return shutil.which("git") or "git"


_GIT = _resolve_git()


def _git(repo, *a):
    # Windows 原生：git 输出为 UTF-8，默认 locale 解码会抛 UnicodeDecodeError（reader 线程告警）。
    return subprocess.run([_GIT, "-C", repo, *a], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _init(repo, branch):
    repo.mkdir(parents=True, exist_ok=True)
    _git(str(repo), "init", "-q", "-b", branch)
    (repo / "seed.txt").write_text("seed", encoding="utf-8")
    _git(str(repo), "add", "seed.txt")
    _git(str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "seed")
    return str(repo)


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory):
    """模板双仓：整场只建一次（7 次 git spawn），用例 copytree 复制（0 次 spawn）。

    per-test 建仓在 Windows 原生单价 ~120ms/git，9 个用例光建仓就 63 次 spawn；
    pytest 对昂贵资源的官方建议同样是 session 级复用。
    """
    root = tmp_path_factory.mktemp("bridge-repos")
    pri = _init(root / "private", "master")
    pub = _init(root / "public", "main")
    _git(pub, "remote", "add", "origin", "https://github.com/gugu23456789/zthl-aegis.git")
    return pri, pub


@pytest.fixture()
def two_repos(tmp_path, repo_template):
    """每用例一份独立可写副本（模板只读，绝不共享工作区）。"""
    tpri, tpub = repo_template
    return (shutil.copytree(tpri, str(tmp_path / "private")),
            shutil.copytree(tpub, str(tmp_path / "public")))


@pytest.fixture(scope="session", autouse=True)
def _git_bin_on_path():
    """让被测模块（pb 的 `_run`）的子进程也命中同一个 git 真身；退出时还原。"""
    d = os.path.dirname(_GIT)
    old = os.environ.get("PATH", "")
    if d:
        os.environ["PATH"] = d + os.pathsep + old
    yield
    os.environ["PATH"] = old


def _stub_preflight(cmd, cwd=None):
    return 0, "PASS preflight", ""


def _make_exporter(files):
    """伪造导出器：把给定 {rel: content} 写到命令里的 --out 目录。"""
    def _exp(cmd, cwd=None):
        out = cmd[cmd.index("--out") + 1]
        for rel, content in files.items():
            p = os.path.join(out, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(content)
        return 0, "export: %d files copied" % len(files), ""
    return _exp


def _write_notes(pri, version, title="ZTHL Aegis 发布"):
    d = os.path.join(pri, "RELEASE-NOTES")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "RELEASE-NOTES-%s.md" % version)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("# %s\n\n正文。\n" % title)
    _git(pri, "add", os.path.relpath(p, pri))
    _git(pri, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "notes " + version)
    return p


def test_sync_tree_dry_run_zero_write(tmp_path):
    exp = tmp_path / "exp"
    pub = tmp_path / "pub"
    exp.mkdir()
    pub.mkdir()
    (exp / "a.txt").write_text("new", encoding="utf-8")
    (pub / "a.txt").write_text("old", encoding="utf-8")
    (pub / "extra.txt").write_text("x", encoding="utf-8")
    r = pb.sync_tree(str(exp), str(pub), apply=False)
    assert r["updated"] == ["a.txt"] and r["deleted"] == ["extra.txt"], r
    assert (pub / "a.txt").read_text(encoding="utf-8") == "old", "dry-run 竟写了文件"
    assert (pub / "extra.txt").exists(), "dry-run 竟删了文件"


def test_sync_tree_apply_mirrors_and_keeps_git(tmp_path):
    exp = tmp_path / "exp"
    pub = tmp_path / "pub"
    exp.mkdir()
    pub.mkdir()
    (exp / "a.txt").write_text("new", encoding="utf-8")
    (exp / "sub").mkdir()
    (exp / "sub" / "b.txt").write_text("b", encoding="utf-8")
    (pub / "a.txt").write_text("old", encoding="utf-8")
    (pub / "extra").mkdir()
    (pub / "extra" / "c.txt").write_text("c", encoding="utf-8")
    (pub / ".git").mkdir()
    (pub / ".git" / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
    r = pb.sync_tree(str(exp), str(pub), apply=True)
    assert r["added"] == ["sub/b.txt"] and r["updated"] == ["a.txt"], r
    assert r["deleted"] == ["extra/c.txt"], r
    assert (pub / "a.txt").read_text(encoding="utf-8") == "new"
    assert not (pub / "extra" / "c.txt").exists()
    assert (pub / ".git" / "HEAD").exists(), ".git 被误删！"


def test_release_dry_run_zero_write(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    head = _git(pub, "rev-parse", "HEAD").stdout.strip()
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=False,
                     preflight=_stub_preflight, exporter=_make_exporter({"a.txt": "x"}))
    assert rep["ok"] and rep["dry_run"], rep
    assert _git(pub, "rev-parse", "HEAD").stdout.strip() == head, "dry-run 竟提交了公开仓"
    assert not _git(pub, "tag", "-l", "v0.9.8.2").stdout.strip(), "dry-run 竟打了 tag"


def test_release_wires_forbidden_terms_when_present(two_repos):
    """反查词表门必须真接上：私仓有 docs/oss/forbidden-terms.txt 就必须传参。"""
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    d = os.path.join(pri, "docs", "oss")
    os.makedirs(d, exist_ok=True)
    terms = os.path.join(d, "forbidden-terms.txt")
    with open(terms, "w", encoding="utf-8") as fh:
        fh.write("示例词\n")
    _git(pri, "add", os.path.join("docs", "oss", "forbidden-terms.txt"))
    _git(pri, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "terms")
    seen = []

    def _exp(cmd, cwd=None):
        seen.append(list(cmd))
        return _make_exporter({"a.txt": "x"})(cmd, cwd)

    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=False,
                     preflight=_stub_preflight, exporter=_exp)
    assert rep["ok"], rep
    assert seen, "导出器未被调用"
    assert "--forbidden-terms" in seen[0], seen[0]
    assert seen[0][seen[0].index("--forbidden-terms") + 1] == terms


def test_release_omits_forbidden_terms_when_absent(two_repos):
    """没有词表文件时不得凭空造参（避免因缺文件把发版卡死）。"""
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    seen = []

    def _exp(cmd, cwd=None):
        seen.append(list(cmd))
        return _make_exporter({"a.txt": "x"})(cmd, cwd)

    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=False,
                     preflight=_stub_preflight, exporter=_exp)
    assert rep["ok"], rep
    assert "--forbidden-terms" not in seen[0], seen[0]


def test_release_apply_commits_tags_and_ledger(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2", "v0.9.8.2：发布桥落地")
    Path(pub, "stale.txt").write_text("stale", encoding="utf-8")
    _git(pub, "add", "stale.txt")
    _git(pub, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "stale")
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=True, push=False,
                     preflight=_stub_preflight,
                     exporter=_make_exporter({"a.txt": "x", "scripts/b.py": "print(1)"}))
    assert rep["ok"], rep
    # 公开仓：内容 = 导出树（多余文件删除）、commit、annotated tag
    assert Path(pub, "a.txt").read_text(encoding="utf-8") == "x"
    assert not Path(pub, "stale.txt").exists(), "公开仓多余文件未删除"
    assert _git(pub, "cat-file", "-t", "v0.9.8.2").stdout.strip() == "tag", "公开 tag 非 annotated"
    # 私仓：同名 tag 指向发布源 commit
    assert _git(pri, "cat-file", "-t", "v0.9.8.2").stdout.strip() == "tag", "私仓缺同名 tag"
    assert _git(pri, "rev-parse", "v0.9.8.2^{}").stdout.strip() == rep["private_commit"]
    # 账本：仅私仓，且已提交
    lp = os.path.join(pri, "docs", "oss", "release-line.json")
    assert os.path.exists(lp), "release-line 未写"
    data = json.load(open(lp, encoding="utf-8"))
    assert data["releases"][-1]["version"] == "v0.9.8.2"
    assert data["releases"][-1]["public_commit"] == rep["public_commit"]
    assert "release-line" in _git(pri, "log", "-1", "--format=%s").stdout


def test_release_refuses_existing_tag(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    # annotated tag 需 committer 身份；显式 `-c` ⟹ 不依赖宿主全局 git config（Windows 原生实测）。
    r = _git(pub, "-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v0.9.8.2", "-m", "dup")
    assert r.returncode == 0, r.stderr
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=True, push=False,
                     preflight=_stub_preflight, exporter=_make_exporter({"a.txt": "x"}))
    assert not rep["ok"] and rep["error"] == "TAG_EXISTS", rep


def test_release_refuses_dirty_public(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    Path(pub, "dirty.txt").write_text("d", encoding="utf-8")
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=True, push=False,
                     preflight=_stub_preflight, exporter=_make_exporter({"a.txt": "x"}))
    assert not rep["ok"] and rep["error"] == "PUBLIC_DIRTY", rep


def test_release_refuses_dirty_private(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    Path(pri, "dirty.txt").write_text("d", encoding="utf-8")
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=True, push=False,
                     preflight=_stub_preflight, exporter=_make_exporter({"a.txt": "x"}))
    assert not rep["ok"] and rep["error"] == "PRIVATE_DIRTY", rep


def test_release_refuses_preflight_failure(two_repos):
    pri, pub = two_repos
    _write_notes(pri, "v0.9.8.2")
    rep = pb.release("v0.9.8.2", public_dir=pub, private_repo=pri, apply=True, push=False,
                     preflight=lambda c, cwd=None: (1, "FAIL docgen", ""),
                     exporter=_make_exporter({"a.txt": "x"}))
    assert not rep["ok"] and rep["error"] == "PREFLIGHT_FAILED", rep


def test_audit_reports_drift(two_repos):
    pri, pub = two_repos
    _git(pri, "tag", "v1")
    _git(pub, "tag", "v2")
    _git(pri, "tag", "v0.9.8.2")
    _git(pub, "tag", "v0.9.8.2")
    r = pb.audit(private_repo=pri, public_dir=pub)
    assert r["verdict"] == "DRIFT"
    assert r["common"] == ["v0.9.8.2"]
    assert r["only_private"] == ["v1"] and r["only_public"] == ["v2"]


def test_no_force_push_path_and_one_way_source():
    """方向/安全静态臂：源码无 `--force`，且不从公开仓 fetch/pull/checkout。"""
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gk_public_bridge.py"),
               encoding="utf-8").read()
    assert "--force" not in src and " -f " not in src, "出现 force push 路径"
    for bad in ('"fetch"', '"pull"', '"checkout"'):
        assert bad not in src, "出现反向取数动作（破坏单向权威）：" + bad


# ── 2026-11-09：git-workflow 接入发布管线（检测 + 推送 + 回退）──────────────
_GOOD_GW = '''#!/bin/bash
# native implementation marker
if timeout "$timeout" git push "$push_url" "$branch" 2>&1; then :; fi
'''
_BAD_GW = '''#!/bin/bash
# old broken delegation
python "$SKILL_DIR/../github-push/github_push.py" git-push "$@"
'''


def _fake_gw(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    p.chmod(0o755)
    return str(p)


def test_detect_git_workflow_accepts_native(tmp_path):
    good = _fake_gw(tmp_path, "gw-good.sh", _GOOD_GW)
    assert pb.detect_git_workflow([good]) == good


def test_detect_git_workflow_rejects_old_delegate(tmp_path):
    bad = _fake_gw(tmp_path, "gw-bad.sh", _BAD_GW)
    assert pb.detect_git_workflow([bad]) == ""


def test_detect_git_workflow_env_override(tmp_path, monkeypatch):
    good = _fake_gw(tmp_path, "gw-env.sh", _GOOD_GW)
    monkeypatch.setenv("GK_GIT_WORKFLOW", good)
    assert pb.detect_git_workflow([], use_env=True) == good


def test_push_branch_uses_git_workflow_first(tmp_path):
    good = _fake_gw(tmp_path, "gw.sh", _GOOD_GW)
    calls = []

    def runner(cmd, cwd=None):
        calls.append((cmd, cwd))
        return 0, "ok", ""

    rc, _out, _err, used = pb.push_branch("/tmp/repo", "HEAD:main", gw=good, runner=runner)
    assert rc == 0 and used == "git-workflow"
    assert calls[0][0][:3] == ["bash", good, "push"]
    assert len(calls) == 1


def test_push_branch_falls_back_on_gw_failure(tmp_path):
    good = _fake_gw(tmp_path, "gw.sh", _GOOD_GW)
    calls = []

    def runner(cmd, cwd=None):
        calls.append(cmd)
        if "git-workflow.sh" in " ".join(cmd) or cmd[1:2] == [good]:
            return 1, "", "boom"
        return 0, "ok", ""

    rc, _out, _err, used = pb.push_branch("/tmp/repo", "HEAD:main", gw=good, runner=runner)
    assert rc == 0 and used == "git"
    assert calls[-1][:4] == ["git", "-C", "/tmp/repo", "push"]


def test_clean_env_strips_ide_askpass(monkeypatch):
    """子进程 env 必须剔除 IDE 的 askpass —— 否则 git 缺凭据时会弹 Trae 密码框并挂住。

    2026-11-16 实测：`GIT_ASKPASS` 指向 Trae 的 `askpass.sh`，发布桥 push 反复弹
    「Git: https://github.com 请输入 Password」。净化后缺凭据应立即失败。
    """
    for k in ("GIT_ASKPASS", "SSH_ASKPASS", "VSCODE_GIT_ASKPASS_NODE",
              "VSCODE_GIT_ASKPASS_MAIN", "VSCODE_GIT_ASKPASS_SCRIPT", "VSCODE_GIT_IPC_HANDLE"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("STATE_FILE", "/tmp/s.json")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")
    e = pb._clean_env()
    for k in ("GIT_ASKPASS", "SSH_ASKPASS", "VSCODE_GIT_ASKPASS_NODE",
              "VSCODE_GIT_ASKPASS_MAIN", "VSCODE_GIT_ASKPASS_SCRIPT", "VSCODE_GIT_IPC_HANDLE",
              "STATE_FILE"):
        assert k not in e, k
    assert e["GIT_TERMINAL_PROMPT"] == "0"
    assert pb._clean_env({"X": "1"})["X"] == "1"
