#!/usr/bin/env python3
"""test_gk_postmerge_check.py — 合并后一键验收的机检臂（2026-12-24，P2 一键收束）。

覆盖：
  · 全通过 / 单项失败 / 脚本缺席跳过；
  · `doc_align` 项按 `doc-align: issues=N` 头行判（N==0 过、N>0 失败）；
  · CLI `--json` 与退出码；
  · 合并闸接线（`gk_merge_cli.py` 提交后调用 + `out["postmerge"]`）。
"""
import json
import subprocess
import sys
from pathlib import Path

SD = Path(__file__).resolve().parent.parent
SCRIPTS = SD / "scripts"
PMC = SCRIPTS / "gk_postmerge_check.py"
MC = SCRIPTS / "gk_merge_cli.py"
PY = sys.executable

sys.path.insert(0, str(SCRIPTS))
import gk_postmerge_check as P  # noqa: E402

FAKE_SCRIPTS = {
    "gk_mechanism_docs.py": "print('OK')\n",
    "gk_docgen_facts.py": "print('ok')\n",
    "gk_repo_index.py": "print('ok')\n",
    "gk_list_registry.py": "print('ok')\n",
    "gk_doc_align.py": "print('doc-align: issues=0 checks=40 warn=1')\n",
}


def _fake_dir(tmp_path: Path, overrides=None, skip=()):
    sd = tmp_path / "skill"
    (sd / "scripts").mkdir(parents=True)
    for name, body in FAKE_SCRIPTS.items():
        if name in skip:
            continue
        (sd / "scripts" / name).write_text(
            (overrides or {}).get(name, body), encoding="utf-8")
    return sd


def test_all_pass(tmp_path):
    """五项全过 ⟹ ok 真、passed 齐、failed 空。"""
    sd = _fake_dir(tmp_path)
    r = P.check(str(sd))
    assert r["ok"] is True, r
    assert r["failed"] == [] and r["skipped"] == [], r
    assert set(r["passed"]) == {"mech_docs", "facts", "repo_index", "list_registry", "doc_align"}


def test_one_fail_is_reported(tmp_path):
    """单项非零 ⟹ ok 假、failed 点名该项（附输出尾）。"""
    sd = _fake_dir(tmp_path, overrides={"gk_docgen_facts.py":
                                        "import sys\nprint('FACTS DRIFT')\nsys.exit(1)\n"})
    r = P.check(str(sd))
    assert r["ok"] is False, r
    assert r["failed"] == ["facts"], r
    assert "FACTS DRIFT" in r["detail"] or "FAIL" in r["detail"], r


def test_missing_scripts_are_skipped(tmp_path):
    """脚本缺席（导出树/假仓）⟹ skipped 不算失败。"""
    sd = tmp_path / "empty"
    (sd / "scripts").mkdir(parents=True)
    r = P.check(str(sd))
    assert r["ok"] is True and r["failed"] == [], r
    assert set(r["skipped"]) == {"mech_docs", "facts", "repo_index", "list_registry", "doc_align"}


def test_doc_align_parses_issues_head(tmp_path):
    """`doc_align` 项看 `issues=N`：N==0 过、N>0 失败（warn 不判红）。"""
    sd = _fake_dir(tmp_path, overrides={"gk_doc_align.py":
                                        "print('doc-align: issues=2 checks=40 warn=1')\n"})
    r = P.check(str(sd), only=["doc_align"])
    assert r["ok"] is False and r["failed"] == ["doc_align"], r


def test_cli_json_and_exit_codes(tmp_path):
    """CLI：全过 exit 0 / 有失败 exit 1，`--json` 输出单个可解析 JSON。"""
    ok_sd = _fake_dir(tmp_path / "a")
    p = subprocess.run([PY, str(PMC), str(ok_sd), "--json"], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(p.stdout)["ok"] is True
    bad_sd = _fake_dir(tmp_path / "b", overrides={"gk_list_registry.py": "import sys\nsys.exit(1)\n"})
    p2 = subprocess.run([PY, str(PMC), str(bad_sd), "--json"], capture_output=True, text=True)
    assert p2.returncode == 1, p2.stdout + p2.stderr
    assert json.loads(p2.stdout)["failed"] == ["list_registry"]


def test_merge_cli_wires_postmerge_after_commit():
    """静态臂：合并闸提交后调用一键验收并写入 `out["postmerge"]`（不阻断提交）。"""
    s = MC.read_text(encoding="utf-8")
    assert "def _postmerge_check(repo: str) -> dict:" in s, "缺合并后验收接线函数"
    i_call = s.index('out["postmerge"] = pm')
    i_done = s.index('out.update({"ok": True, "decision": "MERGED"')
    assert i_call < i_done, "合并后验收须在合并提交后、返回前执行"


def test_merge_cli_derived_sync_runs_on_early_return():
    """静态臂：早退分支（mech 未漂移）也必须收口派生面（2026-12-24 早退漏重算）。"""
    s = MC.read_text(encoding="utf-8")
    assert "def _sync_derived(repo: str) -> dict:" in s, "缺派生面收口函数"
    early = s[s.index("if chk.returncode == 0:"):s.index("auto = {\"absorbed\": 0")]
    assert "_sync_derived(repo)" in early, "早退分支未收口派生面 ⟹ 只改常量时 list_registry 漂移"
