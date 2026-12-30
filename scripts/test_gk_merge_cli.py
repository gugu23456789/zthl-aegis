"""R0.24 唯一合并入口（gk_merge_cli）：闸①→merge→闸②→提交/回滚 闭环（2026-11-13）。

为什么必须端到端测：闸①/闸② 各自单测绿 ≠ 编排正确（回滚、票据、脏 index 都在编排层）。
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_merge_cli as C          # noqa: E402
import gk_merge_hook_install as I  # noqa: E402


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _ok(repo, *args):
    r = _git(repo, *args)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r


def _repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _ok(repo, "init", "-b", "master")
    _ok(repo, "config", "user.email", "t@example.com")
    _ok(repo, "config", "user.name", "t")
    return repo


def _commit(repo, name, text):
    (Path(repo) / name).write_text(text, encoding="utf-8")
    _ok(repo, "add", name)
    _ok(repo, "commit", "-m", "c " + name)
    return (_ok(repo, "rev-parse", "HEAD").stdout or "").strip()


# ── P1（ECC-6DE099B5F384，2026-12-25）：被 SIGKILL 打断后的自愈 `--abort` ──────
def _conflicted_repo(repo):
    """造一个真停在 merge 态（冲突未解）的仓：MERGE_HEAD 存在。"""
    _commit(repo, "a.txt", "base\n")
    _ok(repo, "checkout", "-q", "-b", "feat")
    (Path(repo) / "a.txt").write_text("feat\n", encoding="utf-8")
    _ok(repo, "commit", "-qam", "feat change")
    _ok(repo, "checkout", "-q", "master")
    (Path(repo) / "a.txt").write_text("master\n", encoding="utf-8")
    _ok(repo, "commit", "-qam", "master change")
    r = _git(repo, "merge", "--no-ff", "feat")       # 冲突 ⟹ 停在 merge 态
    assert r.returncode != 0


def test_abort_cleans_interrupted_merge(tmp_path):
    """merge 态 + 残留票据 ⟹ --abort 回滚工作区并删票（这正是 SIGKILL 后的现场）。"""
    repo = _repo(tmp_path)
    _conflicted_repo(repo)
    assert _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode == 0
    cd = C.H.common_dir(str(repo))
    C.H.write_ticket(cd, "refs/heads/master", "0" * 40, "deadbeef")
    rc, out = C.abort(str(repo))
    assert rc == 0 and out["decision"] == "ABORTED", out
    assert _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode != 0
    assert not os.path.exists(C.H.ticket_path(cd)), "残留票据必须被删"
    assert (Path(repo) / "a.txt").read_text(encoding="utf-8") == "master\n"


def test_abort_is_idempotent_when_clean(tmp_path):
    """干净仓 / 无残留 ⟹ NOTHING_TO_ABORT（幂等：脚本可无脑先 abort 再 merge）。"""
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    rc, out = C.abort(str(repo))
    assert rc == 0 and out["decision"] == "NOTHING_TO_ABORT", out


def test_abort_refuses_while_merge_lock_held(tmp_path):
    """有活着的合并进程（flock 被占）⟹ MERGE_BUSY，且**不得**动别人的票据。"""
    import fcntl as _f
    repo = _repo(tmp_path)
    _conflicted_repo(repo)
    cd = C.H.common_dir(str(repo))
    C.H.write_ticket(cd, "refs/heads/master", "0" * 40, "deadbeef")
    holder = open(os.path.join(cd, "gatekeeper-merge.lock"), "a+")
    _f.flock(holder, _f.LOCK_EX | _f.LOCK_NB)
    try:
        rc, out = C.abort(str(repo))
        assert rc == 3 and out.get("code") == "MERGE_BUSY", out
        assert os.path.exists(C.H.ticket_path(cd)), "忙时不得删票"
    finally:
        holder.close()


def test_abort_cli_flag_wired(tmp_path):
    """`main(["--abort", ...])` 走通（--source 不再是必填）。"""
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    rc = C.main(["--abort", "--repo", str(repo), "--quiet"])
    assert rc == 0


def test_clean_merge_lands(tmp_path):
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0 and out["decision"] == "MERGED", out
    assert (repo / "f.txt").exists()
    parents = _ok(repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3, "必须是 --no-ff 合并提交（双父）"


def test_progress_heartbeat_emitted(tmp_path):
    """编排必须逐步吐心跳（调用方空闲超时看"有没有输出"，不是"跑了多久"）。"""
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    steps = []
    rc, out = C.run("feat", "master", str(repo), progress=steps.append)
    assert rc == 0, out
    joined = "\n".join(steps)
    for token in ("start", "单队列锁", "暂存面干净", "闸①", "闸②", "提交", "done"):
        assert token in joined, "缺少心跳节点 %s\n%s" % (token, joined)


def test_dirty_index_blocked(tmp_path):
    """暂存面非空 ⟹ 不得开合并（否则 merge 提交会把它一起带走 —— 792 条删除事故形态）。"""
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    (repo / "a.txt").write_text("dirty\n", encoding="utf-8")
    _ok(repo, "add", "a.txt")
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 3 and out["code"] == "DIRTY_INDEX", out


def test_conflict_rolls_back(tmp_path):
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "base\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "a.txt", "feat\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "a.txt", "master\n")
    before = (_ok(repo, "rev-parse", "HEAD").stdout or "").strip()
    rc, out = C.run("feat", "master", str(repo))
    # 冲突在**闸①**（三方模拟）就被拦，不必等 git merge；两者都算合法拒绝
    assert rc == 3 and (out.get("code") in ("MERGE_FAILED", "MERGE_CONFLICT")
                        or (out.get("reasons") or [{}])[0].get("code") == "MERGE_CONFLICT"), out
    assert _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode != 0, \
        "失败后必须回滚 merge 态（MERGE_HEAD 不得残留）"
    assert (_ok(repo, "rev-parse", "HEAD").stdout or "").strip() == before


def test_facts_rebuild_is_staged_into_merge_commit(tmp_path, monkeypatch):
    """事实块重算结果必须进**合并提交**，不得残留工作区。

    实测（2026-11-13）：重算只写工作区、未 `git add` ⟹ `git commit` 只提交 index ⟹
    合并后 `git status` 恒脏，下一次合并被 "local changes would be overwritten" 挡死。
    """
    repo = _repo(tmp_path)
    (repo / "scripts").mkdir()
    _commit(repo, "scripts/pre_tool_hook.py", "# base\n")
    _commit(repo, "SKILL.md", "old facts\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "scripts/pre_tool_hook.py", "# feat\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    fake = tmp_path / "fake_facts.py"
    fake.write_text(
        "import sys\n"
        "p = sys.argv[sys.argv.index('--skill-dir') + 1]\n"
        "open(p + '/SKILL.md', 'w').write('new facts\\n')\n",
        encoding="utf-8")
    monkeypatch.setattr(C, "_FACTS", fake)
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    blob = _ok(repo, "show", "HEAD:SKILL.md").stdout
    assert "new facts" in blob, "事实块重算未进合并提交（生成物残留 = 假绿）"
    assert _git(repo, "status", "--porcelain", "SKILL.md").stdout.strip() == "", \
        "合并后 SKILL.md 仍脏 ⟹ 下次合并不可能过"


def test_facts_write_skipped_when_check_passes(tmp_path, monkeypatch):
    """事实块未漂移 ⟹ 不得调 `--write`（写侧会 import 子代理 SDK，慢 FS 上会卡死合并）。"""
    repo = _repo(tmp_path)
    (repo / "scripts").mkdir()
    _commit(repo, "scripts/pre_tool_hook.py", "# base\n")
    _commit(repo, "SKILL.md", "old facts\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "scripts/pre_tool_hook.py", "# feat\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    marker = tmp_path / "wrote.txt"
    fake = tmp_path / "fake_facts.py"
    fake.write_text(
        "import sys\n"
        "if 'check' in sys.argv:\n"
        "    sys.exit(0)\n"
        "open(%r, 'w').write('called')\n" % str(marker),
        encoding="utf-8")
    monkeypatch.setattr(C, "_FACTS", fake)
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    assert not marker.exists(), "未漂移仍执行了 --write"
    assert "old facts" in _ok(repo, "show", "HEAD:SKILL.md").stdout


def test_installed_hook_blocks_raw_merge(tmp_path):
    """装钩子后，手搓 `git merge`（无票据）必须在 ref 更新处被拒。

    2026-11-13 R0.24-b：安装点挪到**主树提交之后** —— 判据已扩为「主 ref 任何前进都要票据」，
    装早了连测试夹具自己的 `git commit` 都会被拒（夹具不该依赖被闸放行）。
    """
    repo = _repo(tmp_path)
    _commit(repo, "a.txt", "a\n")
    _ok(repo, "checkout", "-b", "feat2")
    _commit(repo, "x.txt", "x\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    before = (_ok(repo, "rev-parse", "HEAD").stdout or "").strip()
    inst = I.install(str(repo))
    assert inst["ok"], inst
    r = _git(repo, "merge", "--no-ff", "-m", "raw merge", "feat2")
    assert r.returncode != 0, (r.stdout, r.stderr)
    assert "BLOCK[merge-hook]" in (r.stderr or ""), r.stderr
    assert (_ok(repo, "rev-parse", "HEAD").stdout or "").strip() == before


def _mech_repo(tmp_path, initial="old mech\n"):
    """带机制登记表 + 正本文档的临时仓（合并闸机制正本同步测试夹具）。"""
    repo = _repo(tmp_path)
    (repo / "references").mkdir()
    _commit(repo, "references/mechanism-registry.json",
            '{"mechanisms": [{"id": "demo", "doc": "references/mech.md"}]}\n')
    _commit(repo, "references/mech.md", initial)
    return repo


def _fake_mech(tmp_path, write_text="new mech\n"):
    """假机制正本生成器：check 看 mech.md 是否 == 'new mech'；write 写 write_text。"""
    fake = tmp_path / "fake_mech.py"
    fake.write_text(
        "import json, sys\n"
        "argv = sys.argv\n"
        "root = argv[argv.index('--skill-dir') + 1]\n"
        "path = root + '/references/mech.md'\n"
        "if '--write' in argv:\n"
        "    open(path, 'w', encoding='utf-8').write(%r)\n"
        "    print(json.dumps({'ok': True, 'changed': ['references/mech.md']}))\n"
        "    sys.exit(0)\n"
        "ok = open(path, encoding='utf-8').read().strip() == 'new mech'\n"
        "print(json.dumps({'ok': ok, 'issues': [] if ok else ['drift']}))\n"
        "sys.exit(0 if ok else 1)\n" % (write_text,),
        encoding="utf-8")
    return fake


def test_mech_docs_drift_rebuilt_and_staged_into_merge_commit(tmp_path, monkeypatch):
    """机制正本漂移 ⟹ 合并闸自动 --write 并**随合并提交入库**（2026-12-22）。

    此前 GK-MECH 块只有人工 `--write`（合并闸只管 GK-FACTS），机制一改就静默滞后。
    """
    repo = _mech_repo(tmp_path)
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    monkeypatch.setattr(C, "_MECH", _fake_mech(tmp_path, write_text="new mech\n"))
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    assert out["mech_docs"]["drift"] is True, out
    assert "new mech" in _ok(repo, "show", "HEAD:references/mech.md").stdout, \
        "机制正本重算未进合并提交（生成物残留 = 假绿）"
    assert _git(repo, "status", "--porcelain", "references/mech.md").stdout.strip() == "", \
        "合并后机制正本仍脏 ⟹ 下次合并不可能过"


def test_mech_docs_write_skipped_when_check_passes(tmp_path, monkeypatch):
    """机制正本未漂移 ⟹ 不得调 `--write`（check 先行，幂等）。"""
    repo = _mech_repo(tmp_path, initial="new mech\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    monkeypatch.setattr(C, "_MECH", _fake_mech(tmp_path, write_text="BROKEN\n"))
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    assert out["mech_docs"]["drift"] is False, out
    assert "new mech" in _ok(repo, "show", "HEAD:references/mech.md").stdout, \
        "未漂移仍执行了 --write"


def test_mech_docs_sync_failure_aborts_merge(tmp_path, monkeypatch):
    """写入后复检仍 FAIL ⟹ abort 合并 + BLOCK，工作区恢复合并结果（不留脏文件）。"""
    repo = _mech_repo(tmp_path)
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    before = (_ok(repo, "rev-parse", "HEAD").stdout or "").strip()
    monkeypatch.setattr(C, "_MECH", _fake_mech(tmp_path, write_text="broken\n"))
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 3 and out.get("code") == "MECH_DOCS_SYNC_FAILED", out
    assert _git(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD").returncode != 0, \
        "失败后必须回滚 merge 态"
    assert (_ok(repo, "rev-parse", "HEAD").stdout or "").strip() == before
    assert (repo / "references/mech.md").read_text(encoding="utf-8") == "old mech\n", \
        "失败后写入的机制正本残留工作区（脏文件）"
    assert _git(repo, "status", "--porcelain", "references/mech.md").stdout.strip() == ""


def test_mech_docs_merge_check_enforces_staged_coverage(tmp_path, monkeypatch):
    """合并闸的机制正本 `--check` 必须带 `--staged`（新脚本未登记在合并时即拦，不等发版）。"""
    repo = _mech_repo(tmp_path, initial="new mech\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "f.txt", "f\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    seen = tmp_path / "seen.txt"
    fake = tmp_path / "fake_staged.py"
    fake.write_text(
        "import json, sys\n"
        "argv = sys.argv\n"
        "open(%r, 'a', encoding='utf-8').write(' '.join(argv) + '\\n')\n"
        "if '--write' in argv:\n"
        "    print(json.dumps({'ok': True, 'changed': []}))\n"
        "    sys.exit(0)\n"
        "if '--staged' not in argv:\n"
        "    print(json.dumps({'ok': True}))\n"
        "    sys.exit(0)\n"
        "print(json.dumps({'ok': False, 'issues': ['staged new script unregistered']}))\n"
        "sys.exit(1)\n" % str(seen),
        encoding="utf-8")
    monkeypatch.setattr(C, "_MECH", fake)
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 3 and out.get("code") == "MECH_DOCS_SYNC_FAILED", out
    txt = seen.read_text(encoding="utf-8")
    assert "--staged" in txt, "合并闸未向机制正本闸传 --staged：" + txt


def test_merge_autogen_absorbs_new_script_into_existing_mechanism(tmp_path, monkeypatch):
    """未登记新脚本在合并时自动吸收进既有机制（3 会话无需手工改 registry）。"""
    import json
    repo = _mech_repo(tmp_path)
    reg = {"schema": "gk-mechanism-registry/1",
           "classes": [{"doc": "references/mech.md", "title": "演示类", "keywords": ["credit"]}],
           "mechanisms": [{"id": "demo", "title": "演示机制", "doc": "references/mech.md",
                           "entrypoints": ["scripts/gk_credit_old.py"],
                           "cli": [], "tests": []}],
           "coverage": {"glob": "scripts/gk_*.py", "waivers": []}}
    _commit(repo, "references/mechanism-registry.json",
            json.dumps(reg, ensure_ascii=False, indent=2) + "\n")
    (repo / "scripts").mkdir()
    _commit(repo, "scripts/gk_credit_old.py", '"""old"""\n')
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "scripts/gk_credit_new.py", '"""新额度工具"""\n')
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    monkeypatch.setattr(C, "_MECH", _fake_mech(tmp_path, write_text="new mech\n"))
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    assert "自动吸收 1" in (out.get("mech_docs") or {}).get("detail", ""), out.get("mech_docs")
    merged = json.loads(_ok(repo, "show", "HEAD:references/mechanism-registry.json").stdout)
    m = next(x for x in merged["mechanisms"] if x["id"] == "demo")
    assert "scripts/gk_credit_new.py" in m["entrypoints"], m
    assert _git(repo, "status", "--porcelain", "references/mechanism-registry.json").stdout.strip() == ""


# ── 顺序：机制正本必须先于 GK-FACTS（2026-12-24，ECC-02950E71A537）──────────────

def _fake_mech_adding_doc(tmp_path):
    """假机制正本生成器：`--write` 时**新增**一份 references/*.md 并自报 changed。

    幂等语义与真生成器一致：写入后复检必须转好（`newdoc.md` 存在 ⟹ check 通过），
    否则 `_sync_mech_docs` 会按 fail-closed 报 MECH_DOCS_SYNC_FAILED。
    """
    fake = tmp_path / "fake_mech_add.py"
    fake.write_text(
        "import json, os, sys\n"
        "argv = sys.argv\n"
        "root = argv[argv.index('--skill-dir') + 1]\n"
        "path = root + '/references/newdoc.md'\n"
        "if '--write' in argv:\n"
        "    open(path, 'w', encoding='utf-8').write('new mech doc\\n')\n"
        "    print(json.dumps({'ok': True, 'changed': ['references/newdoc.md']}))\n"
        "    sys.exit(0)\n"
        "ok = os.path.exists(path)\n"
        "print(json.dumps({'ok': ok, 'issues': [] if ok else ['drift']}))\n"
        "sys.exit(0 if ok else 1)\n",
        encoding="utf-8")
    return fake


def _fake_facts_counting_refs(tmp_path):
    """假事实块生成器：把 references/*.md 的实际集合写进 SKILL.md（用于判读顺序）。"""
    fake = tmp_path / "fake_facts_count.py"
    fake.write_text(
        "import os, sys\n"
        "argv = sys.argv\n"
        "if 'check' in argv:\n"
        "    sys.exit(1)\n"
        "root = argv[argv.index('--skill-dir') + 1]\n"
        "names = sorted(n for n in os.listdir(os.path.join(root, 'references'))\n"
        "               if n.endswith('.md'))\n"
        "with open(os.path.join(root, 'SKILL.md'), 'w', encoding='utf-8') as fh:\n"
        "    fh.write('facts: ' + ','.join(names) + '\\n')\n",
        encoding="utf-8")
    return fake


def test_facts_rebuilt_after_mech_docs_so_new_reference_is_counted(tmp_path, monkeypatch):
    """机制正本会新增 `references/*.md`，事实块按该集合计数 ⟹ 顺序必须「先正本、后事实块」。

    实测（2026-12-24）：原顺序把 refs=25 提交进 master，合并后 `docgen --check` FAIL，
    须额外补一条分支（0bd8af96）才恢复 PASS。本臂以「新增文档是否被计入」锁死顺序。
    """
    repo = _mech_repo(tmp_path)
    (repo / "scripts").mkdir()
    _commit(repo, "scripts/pre_tool_hook.py", "# base\n")
    _commit(repo, "SKILL.md", "facts: none\n")
    _commit(repo, "references/architecture-overview.md", "x\n")
    _ok(repo, "checkout", "-b", "feat")
    _commit(repo, "scripts/pre_tool_hook.py", "# feat\n")
    _ok(repo, "checkout", "master")
    _commit(repo, "m.txt", "m\n")
    monkeypatch.setattr(C, "_MECH", _fake_mech_adding_doc(tmp_path))
    monkeypatch.setattr(C, "_FACTS", _fake_facts_counting_refs(tmp_path))
    rc, out = C.run("feat", "master", str(repo))
    assert rc == 0, out
    blob = _ok(repo, "show", "HEAD:SKILL.md").stdout
    assert "newdoc.md" in blob, ("事实块在机制正本之前重算 ⟹ 新增 references/*.md 未被计数：" + blob)
    assert _ok(repo, "show", "HEAD:references/newdoc.md").stdout.strip() == "new mech doc"
