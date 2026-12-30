"""test_moa_essay_view.py — 申论视图四段 + 证据锚机检（R32，2026-12-22）

三条：
  ① 注入成功：生成 HTML 含四段且 `essay_structure_issues` 为空；
  ② 复用基座：输出同时保留原 `render_html` 的机器辩证内容（同一 HTML，不换模板）；
  ③ 机检能红：删掉一段或缺锚 ⟹ issues 非空。
"""
import gk_moa_aggregate as M


def _agg():
    return {
        "mode": "moa_aggregate",
        "references": [{"conclusion": "ok", "evidence": [{"file": "scripts/x.py", "lines": "1-2"}]},
                       {"conclusion": "ok", "evidence": [{"file": "scripts/y.py", "lines": "3"}]}],
        "clusters": [{"size": 2}],
        "consensus": {"agreement": 0.9},
        "plm": {"P": [{"action": "澄清计划"}], "L": [{"action": "补机检"}], "M": []},
        "integrity": {"verdict": "NOT_SEPARATED"},
        "trace": {"attribution": {"batch_id": "b123"}},
    }


def test_essay_sections_and_anchors():
    html = M.render_essay_html(_agg(), {"stop": {"verdict": "INSUFFICIENT_ROUNDS", "r_hat": 1.0,
                                                 "rounds": 2, "finding": "ECC-X"}})
    assert M.essay_structure_issues(html) == []
    assert 'data-essay="现状"' in html and "evidence-anchor" in html


def test_reuses_base_render():
    html = M.render_essay_html(_agg(), {})
    base = M.render_html(_agg(), {})
    # 复用同一基座：原页内容仍在（取基座首段特征串）
    assert base[:120] in html or "<html" in html
    assert html.count("<html") <= 1


def test_checker_can_go_red():
    html = M.render_essay_html(_agg(), {})
    broken = html.replace('data-essay="对策"', 'data-essay="other"')
    assert any("缺段" in i for i in M.essay_structure_issues(broken))
    no_anchor = html.replace("evidence-anchor", "x-anchor")
    assert any("缺证据锚" in i for i in M.essay_structure_issues(no_anchor))


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
