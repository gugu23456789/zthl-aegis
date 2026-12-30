"""test_gk_plan_lint_perf.py — plan-lint 的两处「不做无用功」（2026-12-27，ECC-192DABBBB9BC）

背景（WSL `/mnt/c` 9p 实测，单份计划）：`check_switch` → `_outside_text` 全仓读 **19.9s**
（2283 文件）+ `lint()` 无条件 `_build_def_index` **7.7s** ⟹ 单次 lint ≈ 38.9s。

钉住的判据（钉**读没读 / 建没建**，不钉墙钟 —— 墙钟依赖 drvfs，不可复现）：
  ① 文档无 `GK_*` 开关名 ⟹ `_outside_text` **零调用**、`_iter_files` **零遍历**；
  ② 文档无符号锚 ⟹ `_build_def_index` **零调用**（`lint()` 全链亦如此）；
  ③ 有开关名 / 有符号锚时**仍照判**（预判不得把判据吃掉）：
     · 白名单内已声明 ⟹ 不报；全仓也没有 ⟹ high（detail 带开关名）；
     · 只在**白名单外**（`docs/analysis/**`）出现 ⟹ 仍判「仓内有」⟹ 不报（全仓复核兜底，
       否则「收窄语料」会变成「收紧判据」）；
     · §6 开关表登记 ⟹ 不报（与仓内命中同权）；
     · 有符号锚 ⟹ 索引照建，且内容与 `_build_def_index` **逐字一致**。
"""
import pytest

import gk_plan_lint as L


@pytest.fixture(autouse=True)
def _fresh_corpus():
    """一次 lint 一份语料（`lint()` 内同款）；测试间清空防串味。"""
    L._OUTSIDE_TEXT_CACHE.clear()
    yield
    L._OUTSIDE_TEXT_CACHE.clear()


def _repo(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(tmp_path)


def _plan(tmp_path, body="## §2\n\n本文档不点名任何环境开关。\n"):
    p = tmp_path / "2026-01-01-demo-plan.md"
    p.write_text("<!-- META\nphases: P1\n-->\n\n" + body, encoding="utf-8")
    return str(p)


class TestSwitchPrecheck:
    """① 无开关名 ⟹ 不读语料。"""

    def test_no_switch_name_reads_and_walks_nothing(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "import os\n"})
        reads, walks = [], []
        monkeypatch.setattr(L, "_outside_text",
                            lambda *a, **k: (reads.append((a, k)), "")[1])
        monkeypatch.setattr(L, "_iter_files",
                            lambda *a, **k: (walks.append(a), iter(()))[1])
        f = []
        L.check_switch("# 计划\n\n本文档不点名任何环境开关。\n",
                       _plan(tmp_path), repo, f)
        assert f == []
        assert reads == [], "无开关名却读了语料（廉价预判失效）"
        assert walks == [], "无开关名却遍历了仓库"

    def test_lint_end_to_end_no_switch_no_read(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "import os\n"})
        reads = []
        monkeypatch.setattr(L, "_outside_text",
                            lambda *a, **k: (reads.append((a, k)), "")[1])
        L.lint(_plan(tmp_path), repo)
        assert reads == [], "lint() 全链在「无开关名」的计划上仍读了语料"


class TestSwitchStillJudges:
    """③ 预判不得把判据吃掉。"""

    def test_declared_in_whitelist_is_clean(self, tmp_path):
        repo = _repo(tmp_path, {"scripts/gk_demo.py":
                                "ON = os.environ.get('GK_DEMO_ON', '0')\n"})
        f = []
        L.check_switch("开关 `GK_DEMO_ON`：省略时保持原行为（默认 0）。\n",
                       _plan(tmp_path), repo, f)
        assert f == [], f

    def test_absent_everywhere_is_high(self, tmp_path):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "pass\n"})
        f = []
        L.check_switch("开关 `GK_GHOST_ON`：省略时保持原行为。\n",
                       _plan(tmp_path), repo, f)
        assert [(c, lv) for c, lv, _d in f] == [(L.CHECK_SWITCH, "high")], f
        assert "GK_GHOST_ON" in f[0][2]

    def test_only_outside_whitelist_still_counts(self, tmp_path):
        """白名单外的出现仍是「仓内有」—— 收窄语料不得变成收紧判据（全仓复核兜底）。"""
        repo = _repo(tmp_path, {
            "scripts/gk_demo.py": "pass\n",
            "docs/analysis/note.md": "本轮登记 `GK_ANALYSIS_ON` 的默认值为 0。\n"})
        f = []
        L.check_switch("开关 `GK_ANALYSIS_ON`：省略时保持原行为。\n",
                       _plan(tmp_path), repo, f)
        assert f == [], f

    def test_switch_table_registration_exempts(self, tmp_path):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "pass\n"})
        doc = ("| 开关 | 默认 |\n|:--|:--|\n| `GK_TABLE_ON` | 0 |\n\n"
               "开关 `GK_TABLE_ON`：省略时保持原行为。\n")
        f = []
        L.check_switch(doc, _plan(tmp_path), repo, f)
        assert f == [], f


class TestDefIndexLazy:
    """② 无符号锚 ⟹ 不建索引；③ 有符号锚 ⟹ 索引逐字同源。"""

    def test_no_symbol_anchor_skips_index(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "def alpha():\n    pass\n"})
        built = []
        monkeypatch.setattr(L, "_build_def_index",
                            lambda r: (built.append(r), {"by_name": {}, "by_file": {}})[1])
        f = []
        L.check_anchor("## §2\n\n锚 `scripts/gk_demo.py:1` 无符号绑定。\n",
                       repo, L._lazy_index(repo), f)
        assert built == [], "无符号锚却建了全仓 def 索引"

    def test_symbol_anchor_builds_index(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "def alpha():\n    return 1\n"})
        built = []
        monkeypatch.setattr(L, "_build_def_index",
                            lambda r: (built.append(r) or
                                       {"by_name": {"alpha": [("x", 1)]}, "by_file": {}}))
        f = []
        L.check_anchor("## §2\n\n裸符号锚 `alpha:2`（须落在本体）。\n",
                       repo, L._lazy_index(repo), f)
        assert len(built) == 1, "有符号锚却没建 def 索引（判据被吃掉）"

    def test_lint_end_to_end_skips_def_index(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, {"scripts/gk_demo.py": "def alpha():\n    return 1\n"})
        built = []
        monkeypatch.setattr(L, "_build_def_index",
                            lambda r: (built.append(r), {"by_name": {}, "by_file": {}})[1])
        L.lint(_plan(tmp_path, "## §2\n\n锚 `scripts/gk_demo.py:1` 无符号绑定。\n"), repo)
        assert built == [], "lint() 全链在「无符号锚」的计划上仍建了 def 索引"

    def test_index_content_identical_to_full_build(self, tmp_path):
        repo = _repo(tmp_path, {
            "scripts/a.py": "def alpha():\n    pass\n\ndef beta():\n    pass\n",
            "scripts/b.sh": "gamma() {\n  echo 1\n}\n"})
        assert L._def_index_for("裸符号锚 `alpha:1`\n", repo) == L._build_def_index(repo)
        assert L._def_index_for("无符号锚\n", repo) == {}
        pre = {"by_name": {"k": [("p", 1)]}, "by_file": {"p": [1]}}
        assert L._def_index_for("裸符号锚 `alpha:1`\n", repo, pre) is pre, (
            "显式传入的 dict 须原样沿用（既有调用点契约）")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
