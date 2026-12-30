#!/usr/bin/env python3
"""`gk_sdk_gap.py` 机检臂：五条判据各自可红、可绿，且证据指向具体符号。

判据（与脚本 docstring 一致）：
  A 被 ≥3 模块 import 但不在 `__all__`；B CLI 命令无 verb；C 有依赖但无 `__all__`；
  D 跨仓消费者 import 的模块未冻结；E 外部依赖缺直接测试。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_sdk_gap as G  # noqa: E402


def _mk(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def _repo(tmp_path, all_decl=True, test_ref=False, verbs=None, cross=True):
    """构造最小仓：a.py 的 f 被 b/c/d 三个模块 import。"""
    all_line = '__all__ = ["f"]\n' if all_decl else ""
    files = {
        "scripts/a.py": all_line + "def f():\n    return 1\n",
        "scripts/b.py": "from a import f\n",
        "scripts/c.py": "from a import f\n",
        "scripts/d.py": "from a import f\n",
        "scripts/test_b.py": ("from a import f\n" if test_ref else "def test_x():\n    assert 1\n"),
        "gatekeeper-cli.sh": 'declare -A _CMD_REG\n_CMD_REG[demo]="cmd_demo|none|read|"\n',
    }
    if verbs is not None:
        files["schema/gk-sdk-1.json"] = json.dumps({"verbs": verbs})
    if cross:
        files["scripts/gk_paper_bridge.py"] = "import a\n"
    _mk(tmp_path, files)
    return str(tmp_path)


def test_criterion_a_flags_undeclared_public_api(tmp_path):
    res = G.analyze(_repo(tmp_path, all_decl=False), min_importers=3)
    hits = [g for g in res["gaps"] if g["kind"] == "A"]
    assert hits and hits[0]["symbol"] == "f" and hits[0]["priority"] == "high", res
    assert "3 个模块" in hits[0]["evidence"], hits[0]


def test_criterion_a_silent_when_declared(tmp_path):
    res = G.analyze(_repo(tmp_path, all_decl=True), min_importers=3)
    assert not [g for g in res["gaps"] if g["kind"] == "A"], res


def test_criterion_b_flags_cli_only(tmp_path):
    res = G.analyze(_repo(tmp_path, verbs={}), min_importers=99)
    hits = [g for g in res["gaps"] if g["kind"] == "B"]
    assert hits and hits[0]["symbol"] == "demo", res


def test_criterion_b_silent_when_verb_covers(tmp_path):
    res = G.analyze(_repo(tmp_path, verbs={"demo.run": {"x-cli": "demo",
                                                        "x-source": "scripts/a.py::cmd_demo"}}),
                    min_importers=99)
    assert not [g for g in res["gaps"] if g["kind"] == "B"], res


def test_criterion_c_flags_missing_all(tmp_path):
    res = G.analyze(_repo(tmp_path, all_decl=False), min_importers=99)
    assert [g for g in res["gaps"] if g["kind"] == "C"], res


def test_criterion_e_flags_missing_test(tmp_path):
    res = G.analyze(_repo(tmp_path, all_decl=True, test_ref=False), min_importers=99)
    assert [g for g in res["gaps"] if g["kind"] == "E"], res
    ok = G.analyze(_repo(tmp_path / "ok", all_decl=True, test_ref=True), min_importers=99)
    assert not [g for g in ok["gaps"] if g["kind"] == "E"], ok


def test_criterion_d_flags_unfrozen_cross_repo(tmp_path):
    res = G.analyze(_repo(tmp_path, all_decl=False), min_importers=99)
    assert [g for g in res["gaps"] if g["kind"] == "D"], res


def test_live_repo_shape():
    """实盘：结构合法、六键汇总、high 排在前（不强制 gaps 为空——建议清单本就允许非空）。"""
    res = G.analyze()
    assert res["schema"] == "gk-sdk-gap/1"
    assert set(res["summary"]) == set("ABCDEF")
    assert res["verbs"] > 0 and res["commands"] > 0
    pri = [{"high": 0, "medium": 1}.get(g["priority"], 2) for g in res["gaps"]]
    assert pri == sorted(pri), "gap 必须按优先级排序"


def test_cli_json_and_strict(tmp_path, capsys):
    root = _repo(tmp_path, all_decl=False, verbs={})
    rc = G.main(["--root", root, "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["schema"] == "gk-sdk-gap/1"
    rc2 = G.main(["--root", root, "--strict"])
    assert rc2 == 1, "有 high 级 gap 时 --strict 必须非零"


# ── 2026-12-25（ECC-F3624433DE8E）：去重与漏报回归臂 ─────────────────────────
def test_c_not_reported_when_a_already_fires(tmp_path):
    """同一模块既报 A 又报 C 属重复：C 只在「无 A 级个体缺口」时做聚合提醒。"""
    res = G.analyze(_repo(tmp_path, all_decl=False), min_importers=3)
    mods_a = {g["module"] for g in res["gaps"] if g["kind"] == "A"}
    mods_c = {g["module"] for g in res["gaps"] if g["kind"] == "C"}
    assert "a" in mods_a and "a" not in mods_c, res


def test_const_is_public_api_gap(tmp_path):
    """常量/类也是公开面：被 ≥3 模块 import 而未声明 ⟹ A（symbol_type=const）。"""
    root = _repo(tmp_path, all_decl=False)
    (tmp_path / "scripts" / "a.py").write_text(
        "LIMIT = 3\ndef f():\n    return LIMIT\n", encoding="utf-8")
    for m in ("b", "c", "d"):
        (tmp_path / "scripts" / (m + ".py")).write_text("from a import LIMIT\n",
                                                        encoding="utf-8")
    res = G.analyze(str(tmp_path), min_importers=3)
    hits = [g for g in res["gaps"] if g["kind"] == "A" and g["symbol"] == "LIMIT"]
    assert hits and hits[0]["symbol_type"] == "const", res


def test_empty_all_is_treated_as_missing(tmp_path):
    """空 `__all__ = []` 等于没声明（否则是假绿）。"""
    root = _repo(tmp_path, all_decl=False)
    (tmp_path / "scripts" / "a.py").write_text('__all__ = []\ndef f():\n    return 1\n',
                                               encoding="utf-8")
    res = G.analyze(root, min_importers=3)
    assert [g for g in res["gaps"] if g["kind"] == "A" and g["symbol"] == "f"], res


def test_import_star_flags_module(tmp_path):
    """`from m import *` 无法判定实际符号 ⟹ 报 A（symbol='*'）。"""
    root = _repo(tmp_path, all_decl=True)
    (tmp_path / "scripts" / "b.py").write_text("from a import *\n", encoding="utf-8")
    res = G.analyze(root, min_importers=3)
    assert [g for g in res["gaps"] if g["kind"] == "A" and g["symbol"] == "*"
            and g["module"] == "a"], res


# ── 2026-12-27：门禁化 P0（A/C 收窄到契约落点模块 + 显式豁免 + --strict 语义）────
def test_contract_narrowing_suppresses_internal_modules(tmp_path):
    """有 schema verb 时，A/C 只在契约落点模块上判；内部模块只计 suppressed（可见不静默）。"""
    root = _repo(tmp_path, all_decl=False, verbs={"a.run": {"x-cli": None,
                                                           "x-source": "scripts/a.py::f"}})
    res = G.analyze(root, min_importers=3)
    assert [g for g in res["gaps"] if g["kind"] == "A" and g["module"] == "a"], res
    # 把 x-source 指到 b ⟹ a 降为内部模块（A/C 均被收窄抑制）
    root2 = _repo(tmp_path / "b", all_decl=False,
                  verbs={"b.run": {"x-cli": None, "x-source": "scripts/b.py::f"}})
    res2 = G.analyze(root2, min_importers=3)
    assert not [g for g in res2["gaps"] if g["kind"] == "A" and g["module"] == "a"], res2
    assert res2["suppressed"]["A"] >= 1, res2
    assert res2["contract_modules"] == ["b"], res2


def test_waiver_marks_gap_and_clears_high(tmp_path):
    """显式豁免把 high 标记为 waived ⟹ ok 转真（`--strict` 只看未豁免 high）。"""
    root = _repo(tmp_path, all_decl=False, verbs={"a.run": {"x-cli": None,
                                                           "x-source": "scripts/a.py::f"}})
    res = G.analyze(root, min_importers=3)
    keys = [G.gap_key(g) for g in res["gaps"] if g["priority"] == "high"]
    assert keys and not res["ok"], res
    res2 = G.analyze(root, min_importers=3, waivers={k: "单测豁免" for k in keys})
    assert res2["ok"] is True and res2["waived"] == len(keys), res2
    assert all(g.get("waived") for g in res2["gaps"] if g["priority"] == "high")


def test_dangling_waiver_is_red(tmp_path):
    """豁免指向已不存在的 gap ⟹ 悬空豁免判红（禁过期豁免悄悄留着）。"""
    root = _repo(tmp_path, all_decl=True)
    res = G.analyze(root, min_importers=3, waivers={"B:gatekeeper-cli.sh:ghost": "x"})
    assert res["ok"] is False
    assert any("悬空豁免" in i for i in res["waiver_issues"]), res


def test_waiver_file_requires_reason(tmp_path):
    """`references/sdk-gap-waivers.json` 条目缺 reason ⟹ issue + 不计入豁免（该 gap 仍高）。"""
    root = _repo(tmp_path, all_decl=True)
    wf = tmp_path / "references" / "sdk-gap-waivers.json"
    wf.parent.mkdir(parents=True, exist_ok=True)
    wf.write_text(json.dumps({"schema": "gk-sdk-gap-waivers/1",
                              "waivers": {"B:gatekeeper-cli.sh:demo": {"reason": ""}}}),
                  encoding="utf-8")
    res = G.analyze(root, min_importers=99)
    assert res["ok"] is False
    assert any("缺 reason" in i for i in res["waiver_issues"]), res
    assert any(g["kind"] == "B" and not g["waived"] for g in res["gaps"]), res


# ── 2026-12-27（S7）：F 判据 = 运行证据（sdk-log by_verb；unused 只 low 不判红）────────
def test_f_usage_unused_is_low_and_never_red(tmp_path):
    """有日志但动词 0 次调用 ⟹ F/low（unused），绝不把 ok 变红（`--strict` 不拦）。"""
    root = _repo(tmp_path, all_decl=True,
                 verbs={"a.run": {"x-cli": None, "x-source": "scripts/a.py::f"},
                        "b.run": {"x-cli": "demo", "x-source": None}})
    res = G.analyze(root, min_importers=99, usage={"available": True, "entries": 1,
                                                   "by_verb": {"a.run": 1}})
    fg = [g for g in res["gaps"] if g["kind"] == "F"]
    assert [g["symbol"] for g in fg] == ["b.run"], fg
    assert all(g["priority"] == "low" for g in fg)
    assert res["ok"] is True and res["summary"]["F"] == 1
    assert res["usage"]["unused"] == ["b.run"]


def test_f_skipped_when_log_absent(tmp_path):
    """无 sdk-log（available=False）⟹ 不报 F（不拿「没日志」当「没用过」）。"""
    root = _repo(tmp_path, all_decl=True,
                 verbs={"a.run": {"x-cli": None, "x-source": "scripts/a.py::f"},
                        "b.run": {"x-cli": "demo", "x-source": None}})
    res = G.analyze(root, min_importers=99, usage={"available": False, "entries": 0, "by_verb": {}})
    assert not [g for g in res["gaps"] if g["kind"] == "F"]
    assert res["ok"] is True and res["usage"]["unused"] == []
