#!/usr/bin/env python3
"""`gk_release_preflight.py` 的机检臂（2026-11-04）。

守什么：
  ① workflow ↔ `pack_release.py` 的**参数契约**（历史事故：workflow 传 --source-*，
     脚本不认 ⟹ v0.9.6.8–v0.9.6.10 连续三版发版 CI 在 pack 步退出 2）；
  ② 发布资产必须是 7 个（5 核心 + 2 基准）；
  ③ 夹具打包必须产出 zip / SHA256SUMS / manifest / PROVENANCE 四件套。
"""
import json
import os
import platform
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_release_preflight as PF  # noqa: E402


def test_pack_contract_detects_flag_not_in_parser():
    wf = "run: |\n  python scripts/pack_release.py --tree . --bogus-flag x\n"
    r = PF.pack_contract(wf)
    assert r["status"] == "FAIL", r
    assert "--bogus-flag" in r["detail"], r


def test_pack_contract_accepts_real_workflow():
    wf = PF.WORKFLOW.read_text(encoding="utf-8")
    r = PF.pack_contract(wf)
    assert r["status"] == "PASS", r


def test_release_assets_requires_seven():
    base = "\n".join([
        'run: |',
        '  gh release create "$VERSION" --verify-tag \\',
        '    "dist/zthl-aegis-$VERSION.zip" \\',
        '    "dist/SHA256SUMS" \\',
        '    "dist/PROVENANCE.json" \\',
        '    "dist/SBOM.cdx.json" \\',
        '    "dist/release-manifest.json"',
    ])
    r = PF.release_assets(base)
    assert r["status"] == "FAIL", r
    assert "dist/bench/release.json" in r["detail"], r

    full = base + "\n" + "\n".join([
        '  for f in dist/bench/release.json dist/bench/release-compare.json; do',
        '    [ -f "$f" ] && ASSETS+=("$f")',
        '  done',
    ])
    assert PF.release_assets(full)["status"] == "PASS"


def test_release_assets_real_workflow_is_pass():
    wf = PF.WORKFLOW.read_text(encoding="utf-8")
    r = PF.release_assets(wf)
    assert r["status"] == "PASS", r


def test_pack_fixture_produces_four_pieces():
    r = PF.pack_fixture()
    assert r["status"] == "PASS", r


# ── workflow_paths：导出面一致性（2026-11-05）────────────────────────────────
def _wf_tree(tmp_path, monkeypatch, run_body: str, allow: list = None):
    wfdir = tmp_path / ".github" / "workflows"
    wfdir.mkdir(parents=True)
    (wfdir / "ci.yml").write_text("jobs:\n  a:\n    steps:\n      - name: x\n"
                                  "        run: |\n" + run_body, encoding="utf-8")
    ci = tmp_path / "references" / "ci-external-paths.json"
    ci.parent.mkdir(parents=True, exist_ok=True)
    ci.write_text(json.dumps({"schema": "gk-ci-external-paths/1",
                              "paths": allow or []}), encoding="utf-8")
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    monkeypatch.setattr(PF, "_WORKFLOW_DIR", wfdir)
    monkeypatch.setattr(PF, "_CI_EXTERNAL", ci)


def test_workflow_paths_flags_missing_unregistered(tmp_path, monkeypatch):
    _wf_tree(tmp_path, monkeypatch, "          python scripts/nope.py\n")
    r = PF.workflow_paths()
    assert r["status"] == "FAIL" and "scripts/nope.py" in r["detail"], r


def test_workflow_paths_accepts_existing_and_registered(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "ok.py").write_text("print(1)\n", encoding="utf-8")
    _wf_tree(tmp_path, monkeypatch,
             "          python scripts/ok.py\n          python docs/x/gone.json\n",
             allow=[{"glob": "docs/x/*.json", "reason": "导出排除面"}])
    r = PF.workflow_paths()
    assert r["status"] == "PASS", r


def test_workflow_paths_flags_stale_allowlist(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "ok.py").write_text("print(1)\n", encoding="utf-8")
    _wf_tree(tmp_path, monkeypatch, "          python scripts/ok.py\n",
             allow=[{"glob": "docs/x/*.json", "reason": "已无引用"}])
    r = PF.workflow_paths()
    assert r["status"] == "FAIL" and "过期" in r["detail"], r


def test_workflow_paths_requires_reason(tmp_path, monkeypatch):
    _wf_tree(tmp_path, monkeypatch, "          python docs/x/gone.json\n",
             allow=[{"glob": "docs/x/*.json"}])
    r = PF.workflow_paths()
    assert r["status"] == "FAIL" and "reason" in r["detail"], r


def test_run_blocks_skips_comments():
    text = ("# 说明里提到 references/ghost.md 但不在 run 块\n"
            "jobs:\n  a:\n    steps:\n      - run: echo hi >/dev/null\n")
    blocks = PF._run_blocks(text)
    assert blocks and all("references/ghost.md" not in b for b in blocks)


def test_repo_index_real_tree_is_fresh():
    """仓库里的 FILES.md / llms.txt 必须与公开面一致（移动端入口不漂移）。"""
    r = PF.repo_index_check()
    assert r["status"] == "PASS", r


# ── 随包 wheel 三件套（2026-11-05）───────────────────────────────────────────

def test_vendor_artifact_real_tree_ok():
    r = PF.vendor_artifact()
    assert r["status"] == "PASS", r


def test_vendor_artifact_missing_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(PF, "_VENDOR", tmp_path / "nope")
    assert PF.vendor_artifact()["status"] == "FAIL"


def test_vendor_artifact_hash_mismatch(tmp_path, monkeypatch):
    d = tmp_path / "v"
    d.mkdir()
    w = d / "zthl_bashpy_migrate-9.9.9-py3-none-any.whl"
    w.write_bytes(b"x")
    (d / "SHA256SUMS").write_text("%s  %s\n" % ("0" * 64, w.name), encoding="utf-8")
    (d / "PROVENANCE.json").write_text(
        json.dumps({"version": "9.9.9", "artifact": w.name, "sha256": "0" * 64}),
        encoding="utf-8")
    monkeypatch.setattr(PF, "_VENDOR", d)
    r = PF.vendor_artifact()
    assert r["status"] == "FAIL" and "SHA256" in r["detail"]


# ── 2026-11-08：发布前性能门（第 9 项）────────────────────────────────────────
def test_bench_gate_skips_without_git(tmp_path, monkeypatch):
    """导出树（无 .git）⟹ SKIP（基线不可定位），不误判红。"""
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    r = PF.bench_regression()
    assert r["status"] == "SKIP" and ".git" in r["detail"], r


def test_bench_gate_skips_on_opt_out(monkeypatch):
    monkeypatch.setenv("GK_PREFLIGHT_BENCH", "0")
    assert PF.bench_regression()["status"] == "SKIP"


def test_bench_gate_fails_on_true_regression(tmp_path, monkeypatch):
    """真回归（机制未变 + 口径一致 + 超阈）⟹ FAIL（唯一判红分支）。"""
    (tmp_path / ".git").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "references").mkdir()
    (tmp_path / "references" / "bench-baseline.json").write_text(json.dumps({
        "schema": "gk-bench-baseline/v1", "git_head": "deadbeef",
        "environment": {"os": platform.platform()},
        "benchmarks": {
            "state": {
                "scenarios": [{"scenario": "s", "write_amp": 1.0, "p99_ms": 10.0,
                               "success_ops": 10, "total_ops": 10}],
                "crash": [{"trial": 1, "checksum_ok": True, "tmp_left": 0}], "ok": True},
            "gate": {"scenarios": [{"scenario": "g", "write_amp": 1.0, "ok": True}],
                     "ok": True},
            "satellite": {"scenarios": [{"scenario": "sat", "write_amp": 1.0, "ok": True}],
                          "ok": True}}}),
        encoding="utf-8")
    (tmp_path / "scripts" / "gk_bench_state.py").write_text(
        "import json;print(json.dumps({'ok': True, 'scenarios': ["
        "{'scenario': 's', 'write_amp': 9.0, 'p99_ms': 90.0, 'success_ops': 10,"
        " 'total_ops': 10}], 'crash': [{'trial': 1, 'checksum_ok': True, 'tmp_left': 0}]}))\n",
        encoding="utf-8")
    (tmp_path / "scripts" / "gk_bench_gate.py").write_text(
        "import json;print(json.dumps({'ok': True, 'scenarios': ["
        "{'scenario': 'g', 'write_amp': 1.0, 'ok': True}]}))\n", encoding="utf-8")
    (tmp_path / "scripts" / "gk_bench_satellite.py").write_text(
        "import json;print(json.dumps({'ok': True, 'scenarios': ["
        "{'scenario': 'sat', 'write_amp': 1.0, 'ok': True}]}))\n", encoding="utf-8")
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    import gk_bench_compare as BC
    orig = BC._changed_since
    try:
        BC._changed_since = lambda h, repo=".": []
        r = PF.bench_regression()
    finally:
        BC._changed_since = orig
    assert r["status"] == "FAIL" and "真回归" in r["detail"], r


# ── 2026-11-14：新增六项门 ───────────────────────────────────────────────────
def test_doc_align_fail_level_only(monkeypatch):
    """doc_align 只把 FAIL（rc≠0）判红；WARN 不影响 rc。"""
    class P:
        returncode = 1
        stdout = "doc-align: issues=2 checks=32\n"
        stderr = ""
    monkeypatch.setattr(PF, "_run_text", lambda args, timeout=300: P())
    assert PF.doc_align_check()["status"] == "FAIL"

    class Q:
        returncode = 0
        stdout = "doc-align: issues=0 checks=32 warn=3\n"
        stderr = ""
    monkeypatch.setattr(PF, "_run_text", lambda args, timeout=300: Q())
    assert PF.doc_align_check()["status"] == "PASS"


def test_doc_align_release_mode_judged_by_docs_presence(tmp_path, monkeypatch):
    """导出树判据 = **`docs/` 是否随包**，不是有没有 `.git`。

    公开工作副本是 git 仓（有 `.git`、无 `docs/`）：按 `.git` 判会退回全量模式
    ⟹ 恒红 4 项（2026-11-16 CI 实测）。本臂锁死新判据。
    """
    seen = {}

    class P:
        returncode = 0
        stdout = "doc-align: issues=0 checks=38\n"
        stderr = ""

    def _run(args, timeout=300):
        seen["args"] = list(args)
        return P()

    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    monkeypatch.setattr(PF, "_run_text", _run)
    assert PF.doc_align_check()["status"] == "PASS"
    assert "--release" in seen["args"], "公开树（有 .git 无 docs）必须走 release 模式"

    (tmp_path / "docs").mkdir()
    PF.doc_align_check()
    assert "--release" not in seen["args"], "私仓（docs 随包）不得降级"


def test_ci_security_lint_dependency_missing_is_warn(monkeypatch):
    """依赖缺失（issues 只有 error、无 workflow 键）⟹ WARN；真实违规仍 FAIL。"""
    monkeypatch.setattr(PF, "_run_json", lambda args: {
        "ok": False, "checks": 0,
        "issues": [{"error": "PyYAML 不可用（CI 请 pip install pyyaml==6.0.2）"}]})
    assert PF.ci_security_lint_check()["status"] == "WARN"

    monkeypatch.setattr(PF, "_run_json", lambda args: {
        "ok": False, "checks": 3,
        "issues": [{"workflow": "ci.yml", "error": "缺 permissions"}]})
    assert PF.ci_security_lint_check()["status"] == "FAIL"


def test_run_all_warn_does_not_fail(monkeypatch):
    """WARN 不得让整条预检判红（否则依赖缺失会把 CI 钉死在红）。

    2026-11-16 实测：公开树全项 PASS、仅 `ci_security_lint` 因无 PyYAML 记 WARN，
    预检仍 rc=1 ⟹ CI preflight 恒红。
    """
    names = ("pack_contract", "pack_fixture", "docgen_check", "doc_features_check",
             "doc_align_check", "list_registry_check", "package_integrity_check",
             "ci_security_lint_check", "release_assets", "workflow_paths", "repo_index_check",
             "vendor_artifact", "release_notes_check", "bench_baseline_check",
             "bench_regression", "mechanism_docs_check",
             "comment_integrity_check", "commit_message_check", "paper_facts_check")
    for n in names:
        monkeypatch.setattr(PF, n, lambda *a, **k: {"id": "x", "status": "PASS"})
    monkeypatch.setattr(PF, "ci_security_lint_check", lambda: {"id": "ci", "status": "WARN"})
    assert PF.run_all("")["ok"] is True
    monkeypatch.setattr(PF, "ci_security_lint_check", lambda: {"id": "ci", "status": "FAIL"})
    assert PF.run_all("")["ok"] is False


def test_commit_subject_rules():
    """commit 注释判据：合规通过；缺类型/占位符/过长 必拒（2026-12-29 新增预检项）。"""
    assert PF.commit_subject_issues("feat(sdk): add evidence lookup") == []
    assert PF.commit_subject_issues("docs(selfdoc)+fix(export): 自述刷新") == []
    assert PF.commit_subject_issues("merge: feat/x → master（合并前置闸 R0.24）") == []
    for bad in ("改了点东西", "fix: WIP something", "fixup! fix: x", "feat: " + "x" * 150):
        assert PF.commit_subject_issues(bad), bad


def test_release_notes_skip_without_version():
    assert PF.release_notes_check("")["status"] == "SKIP"


def test_release_notes_requires_file(tmp_path, monkeypatch):
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    r = PF.release_notes_check("v9.9.9")
    assert r["status"] == "FAIL" and "RELEASE-NOTES" in r["detail"], r


def test_release_notes_runs_c1_c2(tmp_path, monkeypatch):
    d = tmp_path / "RELEASE-NOTES"
    d.mkdir()
    (d / "RELEASE-NOTES-v9.9.9.md").write_text("# x\n", encoding="utf-8")
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    monkeypatch.setattr(PF, "_prev_tag", lambda v="": "v9.9.8")

    class P:
        returncode = 0
        stdout = "OK\n"
        stderr = ""
    monkeypatch.setattr(PF, "_run_text", lambda args, timeout=300: P())
    r = PF.release_notes_check("9.9.9")
    assert r["status"] == "PASS" and "v9.9.8" in r["detail"], r


def test_bench_baseline_stale_and_schema(tmp_path, monkeypatch):
    ref = tmp_path / "references"
    ref.mkdir()
    p = ref / "bench-baseline.json"
    p.write_text(json.dumps({
        "git_head": "deadbeef", "stale_after_commits": 5,
        "benchmarks": {"state": {"scenarios": [{"scenario": "s", "amp_per_state": 0.03}]}}}),
        encoding="utf-8")
    monkeypatch.setattr(PF, "ROOT", tmp_path)
    monkeypatch.setattr(PF, "_commits_since", lambda h: 42)
    r = PF.bench_baseline_check()
    assert r["status"] == "FAIL" and "落后" in r["detail"], r
    monkeypatch.setattr(PF, "_commits_since", lambda h: 1)
    assert PF.bench_baseline_check()["status"] == "PASS"
    p.write_text(json.dumps({
        "git_head": "deadbeef", "stale_after_commits": 5,
        "benchmarks": {"state": {"scenarios": [{"scenario": "s", "write_amp": 1.0}]}}}),
        encoding="utf-8")
    r = PF.bench_baseline_check()
    assert r["status"] == "FAIL" and "amp_per_state" in r["detail"], r


def test_real_tree_new_gates_pass():
    assert PF.list_registry_check()["status"] == "PASS"
    assert PF.package_integrity_check()["status"] == "PASS"
    assert PF.ci_security_lint_check()["status"] == "PASS"


import pytest


@pytest.fixture(autouse=True)
def _no_public_copy(monkeypatch):
    """默认把「公开工作副本」显式关掉：本机存在 zthl-aegis-public 时，历史里可能有
    待重写的旧提交 ⟹ public_history 会红，与本文件要验的 19 项无关。专门测公开面的臂
    自己 setenv 覆盖。"""
    monkeypatch.setenv("GK_PUBLIC_DIR", "-")


class TestPublicSurfaceGates:
    """public_history / public_head_match 的 SKIP 与 FAIL 分支（2026-12-30 事故复盘）。"""

    def test_history_skips_without_public_copy(self, monkeypatch):
        import gk_release_preflight as P
        monkeypatch.setenv("GK_PUBLIC_DIR", "-")
        r = P.public_history_check()
        assert r["status"] == "SKIP" and "无公开工作副本" in r["detail"]

    def test_head_match_skips_in_private_tree(self):
        import gk_release_preflight as P
        r = P.public_head_match_check()
        assert r["status"] == "SKIP"
        assert "私仓" in r["detail"] or "无公开工作副本" in r["detail"]

    def test_head_match_fails_on_drift(self, monkeypatch, tmp_path):
        import gk_release_preflight as P
        pub = tmp_path / "pub"
        (pub / ".git").mkdir(parents=True)
        (pub / "a.txt").write_text("1", encoding="utf-8")
        tree = tmp_path / "exp"
        tree.mkdir()
        (tree / "a.txt").write_text("2", encoding="utf-8")
        monkeypatch.setattr(P, "ROOT", tree)
        monkeypatch.setenv("GK_PUBLIC_DIR", str(pub))
        r = P.public_head_match_check()
        assert r["status"] == "FAIL" and "内容不同 1" in r["detail"]


class TestCommentBaselineRatchet:
    """注释完整性**棘轮**（2026-12-30）：冻结存量、只对新增缺口判红；基线缺失 = 零豁免。

    动机：公开仓是孤儿快照/整体导入形态 ⟹ 「最近 20 提交」把 v0.10–v1.0 全部既有文件判成新增
    （200+ 条误报）。棘轮只冻结**存量**；占位符/冲突标记/路径引用不参与冻结，任何时候都判红。
    """

    @staticmethod
    def _point_root(monkeypatch, tmp_path, body=None):
        """把 PF.ROOT 指向临时树（基线文件按需落盘）。"""
        (tmp_path / "references").mkdir(parents=True, exist_ok=True)
        if body is not None:
            (tmp_path / "references" / "comment-integrity-baseline.json").write_text(
                body, encoding="utf-8")
        monkeypatch.setattr(PF, "ROOT", tmp_path)
        return tmp_path

    def test_absent_baseline_means_zero_exemption(self, tmp_path, monkeypatch):
        """基线缺失 ⟹ 空集：不能因为「没有基线文件」就整批豁免。"""
        self._point_root(monkeypatch, tmp_path)
        assert PF._comment_baseline() == set()

    def test_malformed_baseline_is_empty(self, tmp_path, monkeypatch):
        """坏 JSON ⟹ 空集（fail-closed，不静默放过）。"""
        self._point_root(monkeypatch, tmp_path, "{not-json")
        assert PF._comment_baseline() == set()

    def test_frozen_keys_are_trimmed_and_empty_dropped(self, tmp_path, monkeypatch):
        self._point_root(monkeypatch, tmp_path, json.dumps(
            {"schema": "gk-comment-integrity-baseline/1",
             "frozen": ["scripts/a.py:main", "  scripts/b.py:Thing  ", ""]}))
        assert PF._comment_baseline() == {"scripts/a.py:main", "scripts/b.py:Thing"}


class TestReleaseTriangulation:
    """release_triangulation 三臂（F4，ECC-0B2BF0AC8468）：一致 PASS / 篡改公开 tag FAIL / 缺面 SKIP。"""

    @staticmethod
    def _root(monkeypatch, tmp_path, archive=None, zip_bytes=None):
        (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
        (tmp_path / "references").mkdir(parents=True, exist_ok=True)
        if archive is not None:
            (tmp_path / "references" / "archive.json").write_text(
                json.dumps(archive, ensure_ascii=False), encoding="utf-8")
        if zip_bytes is not None:
            (tmp_path / "dist").mkdir(parents=True, exist_ok=True)
            (tmp_path / "dist" / "zthl-aegis-v9.9.9.zip").write_bytes(zip_bytes)
        monkeypatch.setattr(PF, "ROOT", tmp_path)
        return tmp_path

    @staticmethod
    def _wire(monkeypatch, tmp_path, priv="a" * 40, src=None, want="b" * 64, got=None):
        pub = tmp_path / "pub"
        (pub / ".git").mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("GK_PUBLIC_DIR", str(pub))
        monkeypatch.setattr(PF, "_priv_tag_commit", lambda _t: priv)
        man = {"schema": "gk-oss-export-manifest/1",
               "source_commit": src if src is not None else priv,
               "tree_sha256": want}

        def _pg(_pub, *args, **_kw):
            if args and args[0] == "show":
                return 0, json.dumps(man)
            return 0, "c" * 40

        monkeypatch.setattr(PF, "_pub_git", _pg)
        monkeypatch.setattr(PF, "_public_tree_digest",
                            lambda _p, _r: (want if got is None else got, ""))

    def test_skip_without_version(self):
        r = PF.release_triangulation_check("")
        assert r["status"] == "SKIP" and "version" in r["detail"], r

    def test_skip_in_public_export_tree(self, tmp_path, monkeypatch):
        monkeypatch.setattr(PF, "ROOT", tmp_path)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "SKIP" and "导出树" in r["detail"], r

    def test_pass_when_three_faces_agree(self, tmp_path, monkeypatch):
        import hashlib
        zb = b"fake zip bytes"
        sha = hashlib.sha256(zb).hexdigest()
        self._root(monkeypatch, tmp_path, zip_bytes=zb,
                   archive={"zenodo_record": "123456",
                            "zenodo_zip_sha256": sha})
        self._wire(monkeypatch, tmp_path)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "PASS", r
        assert "三面一致" in r["detail"] and "123456" in r["detail"], r

    def test_fail_when_public_tag_tampered(self, tmp_path, monkeypatch):
        """篡改公开 tag：树指纹与导出清单不符 ⟹ FAIL。"""
        import hashlib
        zb = b"fake zip bytes"
        self._root(monkeypatch, tmp_path, zip_bytes=zb,
                   archive={"zenodo_record": "123456",
                            "zenodo_zip_sha256": hashlib.sha256(zb).hexdigest()})
        self._wire(monkeypatch, tmp_path, got="f" * 64)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "FAIL" and "树指纹" in r["detail"], r

    def test_fail_when_source_commit_mismatch(self, tmp_path, monkeypatch):
        """私仓 tag 前进后未重新导出 ⟹ 清单 source_commit 与 tag 不符 ⟹ FAIL。"""
        self._root(monkeypatch, tmp_path)
        self._wire(monkeypatch, tmp_path, src="d" * 40)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "FAIL" and "source_commit" in r["detail"], r

    def test_fail_when_dist_zip_sha_mismatch(self, tmp_path, monkeypatch):
        """dist zip 与 archive.json 记录的 sha256 不一致 ⟹ FAIL。"""
        self._root(monkeypatch, tmp_path, zip_bytes=b"other bytes",
                   archive={"zenodo_record": "123456",
                            "zenodo_zip_sha256": "0" * 64})
        self._wire(monkeypatch, tmp_path)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "FAIL" and "dist zip sha256" in r["detail"], r

    def test_skip_names_missing_face(self, tmp_path, monkeypatch):
        """缺 Zenodo 面（archive.json 未记 zip sha256）⟹ SKIP 且 detail 写明缺哪面。"""
        self._root(monkeypatch, tmp_path, archive={"zenodo_record": "123456"})
        self._wire(monkeypatch, tmp_path)
        r = PF.release_triangulation_check("v9.9.9")
        assert r["status"] == "SKIP", r
        assert "zenodo_zip_sha256" in r["detail"], r


class TestBenchWorkflowArtifacts:
    """bench_workflow_artifacts：产物名不一致必判红（2026-12-31 nightly 事故机检）。"""

    def test_detects_name_mismatch(self, tmp_path, monkeypatch):
        wf = tmp_path / "bench-nightly.yml"
        wf.write_text(
            "steps:\n"
            "  - run: python scripts/gk_bench_release.py --json --out-dir dist/bench || true\n"
            "  - run: python scripts/gk_bench_compare.py --release dist/bench/gk_bench_release.json\n",
            encoding="utf-8")
        monkeypatch.setattr(PF, "_WORKFLOW_DIR", tmp_path)
        r = PF.bench_workflow_artifacts_check()
        assert r["status"] == "FAIL" and "gk_bench_release.json" in r["detail"], r

    def test_passes_when_names_match(self, tmp_path, monkeypatch):
        wf = tmp_path / "bench-nightly.yml"
        wf.write_text(
            "steps:\n"
            "  - run: python scripts/gk_bench_release.py --full --json --out-dir dist/bench || true\n"
            "  - run: python scripts/gk_bench_compare.py --release dist/bench/gk_bench_release-full.json\n",
            encoding="utf-8")
        monkeypatch.setattr(PF, "_WORKFLOW_DIR", tmp_path)
        r = PF.bench_workflow_artifacts_check()
        assert r["status"] == "PASS", r

    def test_skips_without_compare(self, tmp_path, monkeypatch):
        (tmp_path / "x.yml").write_text("name: x\n", encoding="utf-8")
        monkeypatch.setattr(PF, "_WORKFLOW_DIR", tmp_path)
        assert PF.bench_workflow_artifacts_check()["status"] == "SKIP"


class TestInstallSurface:
    """install_surface：安装面清单陈旧必判红（2026-12-31 回环核对）。"""

    def test_detects_stale_manifest(self, tmp_path, monkeypatch):
        (tmp_path / "references").mkdir(parents=True)
        (tmp_path / "references" / "install-surface.json").write_text(json.dumps(
            {"schema": "gk-install-surface/1", "files": ["scripts/a.py"]}), encoding="utf-8")
        (tmp_path / "b.txt").write_text("x", encoding="utf-8")
        monkeypatch.setattr(PF, "ROOT", tmp_path)
        r = PF.install_surface_check()
        assert r["status"] == "FAIL" and "不一致" in r["detail"], r


class TestClaimFacts:
    """claim_facts：对外声明数字清单与活文件不一致必判红（V2-T3）。"""

    def test_detects_stale_value(self, tmp_path, monkeypatch):
        """清单有值但源文件缺失/不可复算 ⟹ FAIL 并点名键。"""
        (tmp_path / "references").mkdir(parents=True)
        (tmp_path / "references" / "claim-facts.json").write_text(json.dumps(
            {"schema": "gk-claim-facts/1", "facts": {"cli_commands": 999}}), encoding="utf-8")
        monkeypatch.setattr(PF, "ROOT", tmp_path)
        r = PF.claim_facts_check()
        assert r["status"] == "FAIL" and "cli_commands" in r["detail"], r
