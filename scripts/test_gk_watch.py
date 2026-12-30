#!/usr/bin/env python3
"""观景台（`state --watch`）红先臂（2026-11-01）。

要求：
  1. 只读：跑完工作区文件 mtime/字节不变（无写盘）；
  2. 结构：必需段齐全（worktrees/recent/scratch/states/cross_os/buddy）；
  3. 归属面：`states[].owner` 三态（ok/missing/mismatch）+ 路径形态分类（win/wsl/posix）；
  4. 只读性声明：`read_only=true`（供上游审计直接采信）。
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_watch as W  # noqa: E402


def test_buddy_workbuddy_roots_and_private_deny(tmp_path, monkeypatch):
    """对侧 = WorkBuddy（~/.workbuddy）；私有区不进快照；旧路径默认不纳入（2026-12-24 更正）。"""
    home = tmp_path
    wb = home / ".workbuddy"
    (wb / "projects").mkdir(parents=True)
    (wb / "projects" / "p.md").write_text("x", encoding="utf-8")
    (wb / "auth").mkdir()
    (wb / "auth" / "token.json").write_text("{}", encoding="utf-8")
    (wb / "keyblob").write_text("k", encoding="utf-8")
    (wb / "workbuddy.db").write_text("db", encoding="utf-8")
    (home / ".codebuddy").mkdir()
    (home / ".codebuddy" / "old.md").write_text("o", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("GK_WATCH_LEGACY_BUDDY", raising=False)

    out = W._buddy(1, limit=50)
    assert any(".workbuddy" in r for r in out["roots"]), out
    rels = {str(h["path"]).replace("\\", "/") for h in out["recent"]}
    assert any(r.endswith("projects/p.md") for r in rels), rels
    assert not any("auth" in r for r in rels), rels
    assert not any("keyblob" in r for r in rels), rels
    assert not any(r.endswith(".db") for r in rels), rels
    assert not any(".codebuddy" in r for r in out["roots"]), "遗留路径默认不纳入"
    assert out["legacy_gated"] is True

    monkeypatch.setenv("GK_WATCH_LEGACY_BUDDY", "1")
    assert any(".codebuddy" in r for r in W._buddy(1)["roots"]), "显式 env 才纳入遗留路径"


def _run(tmp_path, *extra):
    r = subprocess.run([sys.executable, str(Path(W.__file__)), "--skill-dir", str(tmp_path), *extra],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_schema_and_read_only(tmp_path):
    sf = tmp_path / ".gatekeeper.state"
    sf.write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    (tmp_path / ".mk_domain_state.py").write_text("# scratch\n", encoding="utf-8")
    log = tmp_path / ".gatekeeper.state.watch-log.jsonl"
    out = _run(tmp_path, "--hours", "1")
    assert out["ok"] is True and out["read_only"] is True
    for k in ("worktrees", "recent", "scratch", "states", "cross_os", "buddy"):
        assert k in out, k
    # 观景台唯一的写面 = 访客日志（append-only）；除此之外零改盘
    assert log.is_file(), "必须落访客记录"
    rec = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    for k in ("ts", "event", "side", "user", "host", "pid", "snapshot_sha256", "counts", "scope"):
        assert k in rec, k
    assert rec["event"] == "observe" and rec["scope"] == "own"
    assert rec["snapshot_sha256"] == hashlib.sha256(
        json.dumps({k: v for k, v in out.items() if k != "visit_log"},
                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def test_cross_side_is_gated_by_default(tmp_path):
    """跨边界观测默认关闭：buddy 段只给 gated 说明，不列另一侧目录。"""
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    assert out["buddy"]["roots"] == [] and out["buddy"].get("gated"), out["buddy"]


def test_scratch_and_state_owner(tmp_path):
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    (tmp_path / ".gatekeeper.state.skill.x").write_text(json.dumps({"worktree": "/elsewhere"}), encoding="utf-8")
    (tmp_path / ".gatekeeper.state.skill.y").write_text(json.dumps({}), encoding="utf-8")
    (tmp_path / ".fix_sidecar.py").write_text("x=1\n", encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    owners = {(s["path"]): s["owner"] for s in out["states"]}
    assert owners[".gatekeeper.state"] == "ok"
    assert owners[".gatekeeper.state.skill.x"] == "mismatch"
    assert owners[".gatekeeper.state.skill.y"] == "missing"
    assert any(s["path"] == ".fix_sidecar.py" for s in out["scratch"]), out["scratch"]


def test_cross_os_form_classification():
    assert W._form("<home>/x") == "win"
    assert W._form("<home>/x") == "wsl"
    assert W._form("/home/x") == "posix"
    assert W._form("") == "none"
    # 形态归一：同一棵树两种写法必须相等（跨平台比较的唯一正确口径）
    assert W._canon("<home>\\x\\") == W._canon("<home>/x")


def test_artifacts_are_not_states(tmp_path):
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    (tmp_path / ".gatekeeper.state.finding-journal.jsonl").write_text("{}", encoding="utf-8")
    (tmp_path / ".gatekeeper.scopes.json").write_text("{}", encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    names = [s["path"] for s in out["states"]]
    assert names == [".gatekeeper.state"], names


def test_probes_present(tmp_path):
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    for k in ("path_forms", "worktree_git_view", "line_endings", "identity_literals",
              "runtime_artifacts", "remote_whitelist", "case_sensitivity", "interpreter"):
        assert k in out["probes"], k
    assert "side" in out and "issues" in out


def test_local_form_roundtrip():
    """双向核心：任一侧形态都能转成本侧可解析形态，且 canon 后同一棵树。"""
    assert W._canon(W._local("<home>/x")) == W._canon("<home>/x")
    assert W._canon(W._local("<home>/x")) == "c:/users/hp/x"


def test_os_refs_summary(tmp_path):
    """OS-5/6/7 汇总面：清洁时也给 0 计数（供 zthl-adapter §ZH4 直接采信）。"""
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": "/elsewhere"}), encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    refs = out["os_refs"]
    assert {"OS-5", "OS-6", "OS-7"} <= set(refs)
    assert refs["OS-6"]["state_owner_bad"] == 1, refs["OS-6"]
    assert refs["OS-7"]["remote_unmatched"] == 0


def test_save_then_compare(tmp_path):
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    snap = tmp_path / ".zthl" / "watch" / "snap.json"
    out = _run(tmp_path, "--hours", "1", "--save", str(snap))
    assert out["read_only"] is False and out.get("saved") == str(snap)
    other = json.loads(snap.read_text(encoding="utf-8"))
    other["side"] = "nt" if out["side"] != "nt" else "wsl"
    other["probes"]["line_endings"] = {"crlf_only": 99, "mixed": 0, "sample": [], "scanned": 1}
    op = tmp_path / "other.json"
    op.write_text(json.dumps(other), encoding="utf-8")
    cmp_out = _run(tmp_path, "--hours", "1", "--compare", str(op))
    ids = [d["id"] for d in cmp_out["compare"]["divergences"]]
    assert "side_differs" in ids and "probe_line_endings" in ids, ids


def test_save_outside_allowed_is_refused(tmp_path):
    """写入边界：仓库根/任意目录一律拒（只允许 .zthl/watch 或 ~/.trae/watch）。"""
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(Path(W.__file__)), "--skill-dir", str(tmp_path),
                        "--hours", "1", "--save", str(tmp_path / "snap.json")],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 2, r.stdout + r.stderr
    assert json.loads(r.stdout)["error"] == "SAVE_PATH_NOT_ALLOWED"
    assert not (tmp_path / "snap.json").exists()


def test_identity_masked_by_default():
    assert W._mask_identity("<home>/x/y") == "/mnt/c/Users/<user>/x/y"
    assert W._mask_identity(r"<home>\x") == r"C:\Users\<user>\x"


def test_keys_dir_not_scanned(tmp_path):
    """读取边界：`.keys/` 不参与 recent 列举（连文件名都不进快照）。"""
    (tmp_path / ".gatekeeper.state").write_text(json.dumps({"worktree": str(tmp_path)}), encoding="utf-8")
    k = tmp_path / ".keys"
    k.mkdir()
    (k / "secret_ed25519.pem").write_text("x", encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    assert all(".keys/" not in r["path"] for r in out["recent"]), out["recent"]


def test_default_skill_dir_is_not_cwd(tmp_path, monkeypatch):
    """缺省 `--skill-dir` = 技能目录（`GK_SKILL_DIR` > 本文件父父目录），**不是 cwd**。

    裸跑（不经 CLI）时 cwd 是任意项目根 ⟹ 访客记录会被写到那儿，与 hook 侧分叉。
    """
    monkeypatch.delenv("GK_SKILL_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    d = Path(W._default_skill_dir()).resolve()
    assert d == Path(W.__file__).resolve().parent.parent, d
    assert d != tmp_path.resolve()
    monkeypatch.setenv("GK_SKILL_DIR", str(tmp_path / "skill"))
    assert W._default_skill_dir() == str(tmp_path / "skill")


# ── 实时面（2026-11-02）：默认不绑时间窗，看「此刻 + commit 记录 + gitnexus 基线」──
def _init_repo(tmp_path):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    (tmp_path / "seed.txt").write_text("seed\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "master"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True,
                       env=env, check=True)


def _head(tmp_path):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()


def test_live_snapshot_without_time_window(tmp_path):
    """默认（无 `--hours`）= 实时：此刻的工作区 + 最近 commit 记录；不按 mtime 时间窗列举。"""
    _init_repo(tmp_path)
    (tmp_path / "dirty.txt").write_text("x", encoding="utf-8")
    out = _run(tmp_path)
    assert out["hours"] is None, out["hours"]
    assert out["recent"] == [], out["recent"]           # 时间窗是可选过滤，缺省不启用
    live = out["live"]
    assert live["head"]["sha"] == _head(tmp_path)
    assert live["head"]["short"] == _head(tmp_path)[:8]
    assert [c["subject"] for c in live["commits"]][:1] == ["init"]
    assert any(d["path"] == "dirty.txt" for d in live["dirty"]), live["dirty"]


def test_live_gitnexus_baseline_tristate(tmp_path):
    """gitnexus 基线：无索引 = absent；索引 HEAD 与当前 HEAD 相等 = fresh；否则 = stale。"""
    _init_repo(tmp_path)
    assert _run(tmp_path)["live"]["gitnexus"]["state"] == "absent"
    gx = tmp_path / ".gitnexus"
    gx.mkdir()
    (gx / "gitnexus.json").write_text(json.dumps({"lastCommit": _head(tmp_path),
                                                  "indexedAt": "2026-11-01T00:00:00Z"}),
                                      encoding="utf-8")
    fresh = _run(tmp_path)["live"]["gitnexus"]
    assert fresh["state"] == "fresh" and fresh["last_commit"] == _head(tmp_path), fresh
    (gx / "gitnexus.json").write_text(json.dumps({"lastCommit": "0" * 40}), encoding="utf-8")
    stale = _run(tmp_path)["live"]["gitnexus"]
    assert stale["state"] == "stale", stale


def test_hours_remains_optional_filter(tmp_path):
    """`--hours` 仍可选：给了才列 mtime 窗口（保留旧行为），不给就只看实时面。"""
    _init_repo(tmp_path)
    (tmp_path / "fresh.txt").write_text("y", encoding="utf-8")
    out = _run(tmp_path, "--hours", "1")
    assert out["hours"] == 1.0
    assert any(r["path"] == "fresh.txt" for r in out["recent"]), out["recent"]

