"""test_gk_mechanism_docs.py — 机制正本闸的红先臂（2026-11-16）。

病象：v0.10.0 之前的 260 个提交里，工作目录池 / 合并闸 / 发布管线 / 审计生命周期
四个机制都没有对外正本文档；文档面全靠人记，机制一改就静默滞后。

本闸的两条判据（全部确定性、零网络）：
  A. **登记即闭环**：每个登记机制的正本文档必须带 GK-MECH 事实块，块内容 = 从活代码
     重新派生的结果（入口脚本 / 公开函数数 / CLI 入口 / 测试 / 校验命令）；漂移即红。
  B. **新增即登记**：`prev..HEAD` 新增的 `scripts/gk_*.py` 必须落在某个机制的入口清单里，
     否则要么补正本、要么在登记表里写明豁免理由（禁静默漏登记）。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_mechanism_docs as M  # noqa: E402

SD = Path(__file__).resolve().parent.parent

_DOC = """# 演示机制（机制正本）

{start}
{body}
{end}
"""


def _tree(tmp_path, registry=None, doc_body=None):
    """最小夹具树：两个入口脚本 + 一份带标记的正本文档 + CLI 注册面。"""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "references").mkdir()
    (tmp_path / "scripts" / "gk_demo_a.py").write_text(
        "def alpha():\n    pass\n\ndef beta():\n    pass\n\ndef _hidden():\n    pass\n",
        encoding="utf-8")
    (tmp_path / "scripts" / "gk_demo_b.py").write_text(
        "def gamma():\n    pass\n", encoding="utf-8")
    (tmp_path / "scripts" / "test_gk_demo_a.py").write_text("def test_x():\n    pass\n",
                                                            encoding="utf-8")
    (tmp_path / "gatekeeper-cli.sh").write_text(
        '_CMD_REG[demo]="cmd_demo|none|any|"\n', encoding="utf-8")
    reg = registry or {
        "schema": "gk-mechanism-registry/1",
        "coverage": {"glob": "scripts/gk_*.py", "waivers": []},
        "mechanisms": [{
            "id": "demo",
            "title": "演示机制",
            "doc": "references/demo.md",
            "entrypoints": ["scripts/gk_demo_a.py", "scripts/gk_demo_b.py"],
            "cli": ["demo"],
            "tests": ["scripts/test_gk_demo_a.py"],
        }],
        "security_invariants": [],
    }
    (tmp_path / "references" / "mechanism-registry.json").write_text(
        json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    mech = (reg.get("mechanisms") or [{}])[0]
    start = M.block_start(mech.get("id", "demo"))
    end = M.block_end(mech.get("id", "demo"))
    (tmp_path / "references" / "demo.md").write_text(
        _DOC.format(start=start, body=doc_body if doc_body is not None else
                    "（待生成）", end=end), encoding="utf-8")
    return tmp_path


def test_render_block_derives_from_live_code(tmp_path):
    sd = _tree(tmp_path)
    block = M.render_block(M.load_registry(sd)["mechanisms"][0], sd)
    assert "`gk_demo_a.py`" in block and "`gk_demo_b.py`" in block, block
    assert "| 公开函数 | 3（demo_a 2 / demo_b 1）" in block, block
    assert "`demo`" in block and "`scripts/test_gk_demo_a.py`" in block, block
    assert block.startswith(M.block_start("demo")) and block.endswith(M.block_end("demo"))


def test_write_makes_tree_clean_then_idempotent(tmp_path):
    sd = _tree(tmp_path)
    first = M.write(sd)
    assert first["ok"] and "references/demo.md" in first["changed"], first
    assert M.check(sd)["ok"], M.check(sd)
    assert M.write(sd)["changed"] == [], "二次写必须幂等"


def test_check_detects_block_drift(tmp_path):
    sd = _tree(tmp_path)
    M.write(sd)
    doc = sd / "references" / "demo.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace("| 公开函数 | 3", "| 公开函数 | 99"),
                   encoding="utf-8")
    r = M.check(sd)
    assert not r["ok"] and any("--write" in i for i in r["issues"]), r


def test_check_detects_missing_doc(tmp_path):
    sd = _tree(tmp_path)
    (sd / "references" / "demo.md").unlink()
    r = M.check(sd)
    assert not r["ok"] and any("正本文档缺失" in i for i in r["issues"]), r


def test_check_detects_missing_entrypoint(tmp_path):
    sd = _tree(tmp_path)
    M.write(sd)                      # 先让块与代码一致，再删入口
    (sd / "scripts" / "gk_demo_b.py").unlink()
    r = M.check(sd)
    assert not r["ok"] and any("入口脚本缺失" in i for i in r["issues"]), r


def test_check_detects_missing_markers(tmp_path):
    sd = _tree(tmp_path)
    (sd / "references" / "demo.md").write_text("# 演示机制\n\n没有事实块。\n", encoding="utf-8")
    r = M.check(sd)
    assert not r["ok"] and any("GK-MECH" in i for i in r["issues"]), r


def test_unregistered_new_script_is_red_and_waiver_clears(tmp_path):
    """新增机制脚本必须登记；豁免必须带 reason（禁静默放过）。"""
    sd = _tree(tmp_path)
    M.write(sd)
    r = M.check(sd, added=["scripts/gk_new_mech.py"])
    assert not r["ok"] and any("未登记" in i for i in r["issues"]), r

    reg = json.loads((sd / "references" / "mechanism-registry.json").read_text(encoding="utf-8"))
    reg["coverage"]["waivers"] = [{"pattern": "scripts/gk_new_mech.py",
                                   "reason": "内部工具，无对外机制面"}]
    (sd / "references" / "mechanism-registry.json").write_text(
        json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    assert M.check(sd, added=["scripts/gk_new_mech.py"])["ok"]


def test_waiver_requires_reason(tmp_path):
    reg_path = None
    sd = _tree(tmp_path)
    reg_path = sd / "references" / "mechanism-registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg["coverage"]["waivers"] = [{"pattern": "scripts/gk_new_mech.py"}]
    reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    r = M.check(sd, added=["scripts/gk_new_mech.py"])
    assert not r["ok"] and any("reason" in i for i in r["issues"]), r


def test_cli_key_missing_is_red(tmp_path):
    sd = _tree(tmp_path)
    M.write(sd)
    (sd / "gatekeeper-cli.sh").write_text("# no commands\n", encoding="utf-8")
    r = M.check(sd)
    assert not r["ok"] and any("CLI 入口" in i for i in r["issues"]), r


def _git_repo(tmp_path):
    """最小 git 仓库夹具：返回 (repo, v1)。用于复核证据（prev/scope）判定的三臂测试。"""
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def run(*args):
        return subprocess.run(["git", "-C", str(tmp_path)] + list(args), check=True,
                              capture_output=True, text=True, env=env).stdout

    run("init", "-q")
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts" / "gk_x.py").write_text(
        '"""模块 docstring。"""\n\n\ndef f():\n    return 1\n', encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "v1")
    return tmp_path, run("rev-parse", "HEAD").strip()


def test_review_evidence_requires_verifiable_scope(tmp_path):
    """F2（ECC-0B2BF0AC8468）：复核口径必须可机器验证，不能只写一句 reason。

    臂① 仅 docstring 改动 + scope=comments-only ⟹ 收口成功；
    臂② 逻辑改动 + 仍称 comments-only ⟹ 必须红（这是原先的假绿口子）；
    臂③ 缺 prev ⟹ 必须红，且提示补 prev 或重采。
    """
    (tmp_path / "r").mkdir(parents=True, exist_ok=True)
    repo, v1 = _git_repo(tmp_path / "r")
    paths = ["scripts/gk_x.py"]

    # 臂①：只改 docstring
    (repo / "scripts" / "gk_x.py").write_text(
        '"""模块 docstring（改写）。"""\n\n\ndef f():\n    """函数 docstring。"""\n    return 1\n',
        encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "docs"], check=True,
                   capture_output=True, text=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
    v2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                        capture_output=True, text=True).stdout.strip()
    err = M._review_evidence_error(
        repo, "m", {"head": v2, "prev": v1, "scope": "comments-only", "reason": "仅补 docstring"}, paths)
    assert err == "", err

    # 臂②：改逻辑，但仍声称 comments-only
    (repo / "scripts" / "gk_x.py").write_text(
        '"""模块 docstring。"""\n\n\ndef f():\n    return 2\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "feat"], check=True,
                   capture_output=True, text=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
    v3 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                        capture_output=True, text=True).stdout.strip()
    err2 = M._review_evidence_error(
        repo, "m", {"head": v3, "prev": v1, "scope": "comments-only", "reason": "仅补 docstring"}, paths)
    assert err2 and "结构改动" in err2, err2

    # 臂③：缺 prev
    err3 = M._review_evidence_error(
        repo, "m", {"head": v3, "scope": "comments-only", "reason": "仅补 docstring"}, paths)
    assert err3 and "缺 prev" in err3, err3


def test_top_key_whitelist(tmp_path):
    """F1（ECC-0B2BF0AC8468）：登记表顶层键必须落在白名单内，否则红且点名该键。

    臂① 合法顶层 ⟹ 不因该判据判红；臂② 注入顶层 reviews ⟹ 必须红并指出 reviews。
    来历：v1.0.0 发布事故中修复者用 setdefault 凭空建顶层键，--check 仍 OK。
    """
    ta = tmp_path / "a"
    ta.mkdir()
    t = _tree(ta)
    M.write(str(t))
    out = M.check(str(t))
    assert not [i for i in (out.get("issues") or []) if "顶层" in i], out.get("issues")

    reg_path = t / "references" / "mechanism-registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg["reviews"] = {"demo": {"head": "deadbeef", "reason": "误建到顶层"}}
    reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    out2 = M.check(str(t))
    assert out2.get("ok") is False, out2
    hit = [i for i in (out2.get("issues") or []) if "顶层" in i and "reviews" in i]
    assert hit, out2.get("issues")


def test_real_tree_mechanisms_are_clean():
    """仓内四个机制正本必须与活代码一致（本文件即闸的常驻臂）。"""
    r = M.check(SD)
    assert r["ok"], r["issues"]


def test_real_tree_registry_covers_known_mechanisms():
    ids = {m["id"] for m in M.load_registry(SD)["mechanisms"]}
    assert {"merge-gate", "worktree-pool", "audit-lifecycle", "release-pipeline"} <= ids


def test_staged_added_is_enforced_and_waiver_clears(tmp_path, monkeypatch):
    """合并进行中：新脚本只在暂存区（未进 HEAD）也须登记 —— 防拖到发版预检才暴露。"""
    sd = _tree(tmp_path)
    M.write(sd)
    monkeypatch.setattr(M, "_git_staged_added",
                        lambda _sd, _pat: ["scripts/gk_new_mech.py"])
    r = M.check(sd, staged=True)
    assert not r["ok"] and any("未登记" in i for i in r["issues"]), r
    # 不经 staged 的常驻检查不受影响（暂存区只在合并面查）
    assert M.check(sd)["ok"]
    reg_path = sd / "references" / "mechanism-registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg["coverage"]["waivers"] = [{"pattern": "scripts/gk_new_mech.py", "reason": "测试豁免"}]
    reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    assert M.check(sd, staged=True)["ok"]


# ── 2026-12-25：bench 维（悬空 / 未声明 / 孤儿 / 漂移 / 覆盖矩阵）─────────────
def _bench_sd(tmp_path, bench=None, scen=("w1",)):
    """在最小夹具上挂 bench 基线 + 登记块的树；`M.write` 顺带生成覆盖矩阵。"""
    sd = _tree(tmp_path)
    reg_p = sd / "references" / "mechanism-registry.json"
    reg = json.loads(reg_p.read_text(encoding="utf-8"))
    reg["bench"] = bench if bench is not None else {
        "map": {"demo": ["state:%s" % scen[0]]}, "waivers": {}, "orphans": {}}
    reg_p.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    base = {"schema": "gk-bench-baseline/v1", "created_at": "2026-12-25T00:00:00Z",
            "git_head": "abc1234def",
            "benchmarks": {"state": {"scenarios": [{"scenario": s} for s in scen]}}}
    (sd / "references" / "bench-baseline.json").write_text(
        json.dumps(base, ensure_ascii=False), encoding="utf-8")
    M.write(sd)
    return sd


def test_bench_declaration_missing_is_red(tmp_path):
    """机制既没 bench 场景也没豁免 ⟹ 红（机制 → benchmark 必须表态）。"""
    sd = _bench_sd(tmp_path, bench={"map": {}, "waivers": {},
                                    "orphans": {"state:w1": "演示：本夹具无运行期机制"}})
    r = M.check(sd)
    assert not r["ok"] and any("未声明 bench" in i for i in r["issues"]), r


def test_bench_dangling_ref_is_red(tmp_path):
    """引用了基线里不存在的场景 ⟹ 红（套件改名/删场景后未同步）。"""
    sd = _bench_sd(tmp_path, bench={"map": {"demo": ["state:nope"]}, "waivers": {},
                                    "orphans": {"state:w1": "演示"}})
    r = M.check(sd)
    assert not r["ok"] and any("悬空" in i for i in r["issues"]), r


def test_bench_orphan_scenario_is_red(tmp_path):
    """基线场景没有任何机制认领 ⟹ 红（孤儿 = 测了但没人负责）。"""
    sd = _bench_sd(tmp_path, bench={"map": {}, "waivers": {"demo": "无性能面"},
                                    "orphans": {}})
    r = M.check(sd)
    assert not r["ok"] and any("孤儿" in i for i in r["issues"]), r


def test_bench_waiver_requires_reason(tmp_path):
    """豁免必须写 reason（空字符串同罪）。"""
    sd = _bench_sd(tmp_path, bench={"map": {}, "waivers": {"demo": ""},
                                    "orphans": {"state:w1": "演示"}})
    r = M.check(sd)
    assert not r["ok"] and any("缺 reason" in i for i in r["issues"]), r


def test_bench_drift_is_warning_not_red(tmp_path, monkeypatch):
    """机制入口自基线以来有改动 ⟹ 只 WARN「需复核」，不阻断（bench 是阶段性的）。"""
    sd = _bench_sd(tmp_path)
    monkeypatch.setattr(M, "_git_changed_paths",
                        lambda *_a, **_k: ["scripts/gk_demo_a.py"])
    M.write(sd)                     # 覆盖矩阵含「待复核」段 ⟹ 与派生结果保持一致
    r = M.check(sd)
    assert r["ok"], r["issues"]
    assert any("需复核" in w for w in r["warnings"]), r
    assert "待复核" in (sd / "references" / "bench-coverage.md").read_text(encoding="utf-8")


def test_strict_promotes_warning_to_failure(tmp_path, monkeypatch, capsys):
    """F3（ECC-0B2BF0AC8468）：--strict 下 bench 复核 WARN 必须升级为失败。

    臂① 非 strict：WARN 不阻断（ok=True，返回码 0）；
    臂② strict：同夹具返回码 1、ok=False、issues 含「--strict 升级 WARN」。
    """
    sd = _bench_sd(tmp_path)
    monkeypatch.setattr(M, "_git_changed_paths",
                        lambda *_a, **_k: ["scripts/gk_demo_a.py"])
    M.write(sd)
    rc0 = M.main(["--check", "--skill-dir", str(sd), "--json"])
    out0 = json.loads(capsys.readouterr().out)
    assert rc0 == 0 and out0["ok"], out0
    assert any("需复核" in w for w in out0.get("warnings") or []), out0

    rc1 = M.main(["--check", "--skill-dir", str(sd), "--json", "--strict"])
    out1 = json.loads(capsys.readouterr().out)
    assert rc1 == 1 and out1["ok"] is False, out1
    assert any("--strict 升级 WARN" in i for i in out1["issues"]), out1


def test_bench_review_anchor_suppresses_warning(tmp_path, monkeypatch):
    """复核锚点：入口改动全落在锚点之前 ⟹ 不再 WARN，矩阵记入「已复核」（2026-12-27）。"""
    anchor = "a" * 40
    sd = _bench_sd(tmp_path, bench={
        "map": {"demo": ["state:w1"]}, "waivers": {}, "orphans": {},
        "reviews": {"demo": {"head": anchor, "prev": anchor, "scope": "comments-only",
                                 "reason": "非热路径常量（区间为空，入口无改动）"}}})
    monkeypatch.setattr(M, "_git_changed_paths",
                        lambda _sd, h, _p: [] if h == anchor else ["scripts/gk_demo_a.py"])
    monkeypatch.setattr(M, "_is_ancestor", lambda _sd, _r: True)
    monkeypatch.setattr(M, "_git_file", lambda _sd, _r, _p: "x = 1\n")
    M.write(sd)
    r = M.check(sd)
    assert r["ok"], r["issues"]
    assert not any("需复核" in w for w in r["warnings"]), r["warnings"]
    cov = (sd / "references" / "bench-coverage.md").read_text(encoding="utf-8")
    assert "已复核" in cov and "非热路径常量" in cov, cov


def test_bench_review_requires_reason(tmp_path):
    """复核记录缺 reason ⟹ 红（复核不是静默开关）。"""
    sd = _bench_sd(tmp_path, bench={
        "map": {"demo": ["state:w1"]}, "waivers": {}, "orphans": {},
        "reviews": {"demo": {"head": "b" * 40, "reason": ""}}})
    r = M.check(sd)
    assert not r["ok"] and any("复核记录缺 reason" in i for i in r["issues"]), r


def test_bench_review_anchor_must_be_ancestor(tmp_path, monkeypatch):
    """锚点不在 HEAD 祖先链上 ⟹ 红（锚无效，禁拿未知提交静音）。"""
    sd = _bench_sd(tmp_path, bench={
        "map": {"demo": ["state:w1"]}, "waivers": {}, "orphans": {},
        "reviews": {"demo": {"head": "c" * 40, "reason": "演示"}}})
    monkeypatch.setattr(M, "_is_ancestor", lambda _sd, _r: False)
    r = M.check(sd)
    assert not r["ok"] and any("祖先链" in i for i in r["issues"]), r


def test_bench_review_anchor_stale_rereports_warning(tmp_path, monkeypatch):
    """锚点之后入口又有改动 ⟹ WARN 复现（复核绑定提交，不是永久豁免）。"""
    anchor = "d" * 40
    sd = _bench_sd(tmp_path, bench={
        "map": {"demo": ["state:w1"]}, "waivers": {}, "orphans": {},
        "reviews": {"demo": {"head": anchor, "prev": anchor, "scope": "comments-only",
                                 "reason": "演示（区间为空，入口无改动）"}}})
    monkeypatch.setattr(M, "_git_changed_paths",
                        lambda *_a, **_k: ["scripts/gk_demo_a.py"])
    monkeypatch.setattr(M, "_is_ancestor", lambda _sd, _r: True)
    M.write(sd)
    r = M.check(sd)
    assert r["ok"], r["issues"]
    assert any("复核锚点" in w for w in r["warnings"]), r


def test_bench_review_on_waived_mechanism_is_red(tmp_path):
    """豁免机制不需要复核记录（免测走 waivers，两条登记互相矛盾即红）。"""
    sd = _bench_sd(tmp_path, bench={
        "map": {}, "waivers": {"demo": "无性能面"},
        "orphans": {"state:w1": "演示"},
        "reviews": {"demo": {"head": "e" * 40, "reason": "演示"}}})
    r = M.check(sd)
    assert not r["ok"] and any("豁免机制不需要复核" in i for i in r["issues"]), r


def test_bench_coverage_matrix_generated_and_checked(tmp_path):
    """覆盖矩阵是生成物：缺了/过期都红，`--write` 后恢复且幂等。"""
    sd = _bench_sd(tmp_path)
    cov = sd / "references" / "bench-coverage.md"
    assert cov.is_file(), "write 必须生成覆盖矩阵"
    assert M.check(sd)["ok"], M.check(sd)
    cov.unlink()
    r = M.check(sd)
    assert not r["ok"] and any("覆盖矩阵" in i for i in r["issues"]), r
    M.write(sd)
    assert M.check(sd)["ok"]
    assert M.write(sd)["changed"] == [], "二次写必须幂等"


def test_bench_drift_detects_uncommitted_entrypoint_change(tmp_path):
    """**未提交**改机制入口也必须算漂移（2026-12-25：f2a291df 合并后 mech_docs 红）。

    覆盖矩阵在提交前生成：若漂移只看 `head..HEAD`，同批改入口的合并会写出「待复核：（无）」，
    提交后立刻 `--check` FAIL。判据必须与工作区对齐。
    """
    import subprocess as sp
    sd = _bench_sd(tmp_path)
    for args in (["init", "-q", "-b", "master"], ["config", "user.email", "t@e.com"],
                 ["config", "user.name", "t"], ["add", "-A"], ["commit", "-qm", "base"]):
        assert sp.run(["git", "-C", str(sd)] + args, capture_output=True).returncode == 0
    head = sp.run(["git", "-C", str(sd), "rev-parse", "HEAD"],
                  capture_output=True, text=True).stdout.strip()
    base_p = sd / "references" / "bench-baseline.json"
    base = json.loads(base_p.read_text(encoding="utf-8"))
    base["git_head"] = head
    base_p.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    (sd / "scripts" / "gk_demo_a.py").write_text("# 改了但没提交\n", encoding="utf-8")
    M.write(sd)                                  # 生成含「待复核」的矩阵
    r = M.check(sd)
    assert r["ok"], r["issues"]
    assert any("需复核" in w for w in r["warnings"]), r
