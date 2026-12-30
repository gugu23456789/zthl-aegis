"""test_gk_plan_lint_venue.py — venue_alignment 机检（2026-12-22）

机制：顶会指挥棒·组合层第 4 步。锁 opt-in 语义与 fail-loud 边界：
  ① 无 venue_alignment ⟹ 零 finding（存量计划零回归）；
  ② 未知会议 ⟹ high；形态非法 ⟹ high；
  ③ 有 venue_alignment 但缺 direction_id ⟹ medium；
  ④ 无信号 / 信号全过期 ⟹ info（时间相关项不阻断）。
"""
import json

import pytest

import gk_plan_lint as L


def _meta(**kv):
    lines = ["<!-- META", "phases: P1"]
    base = {"target_repo": "skill", "project_type": "governance",
            "worktree_needed": "false"}
    base.update(kv)
    for k, v in base.items():
        lines.append(f"{k}: {v}")
    lines.append("-->")
    return "\n".join(lines) + "\n# demo\n"


def _profile(signals=None, **kw):
    p = {"schema": "gk-paper-venue/1", "venue": "demo", "name": "Demo",
         "page_limit": 8, "tracks": {},
         "criteria": [{"key": "novelty", "label": "N", "w": 1.0, "checker": "novelty"}],
         "role_plan": {"demo": [{"role": "t", "label": "T", "criteria": ["novelty"]}]}}
    if signals is not None:
        p["preference_signals"] = signals
    p.update(kw)
    return p


def _repo(tmp_path, **kw):
    d = tmp_path / "references" / "paper-venues"
    d.mkdir(parents=True)
    (d / "demo.json").write_text(json.dumps(_profile(**kw)), encoding="utf-8")
    return str(tmp_path)


def _sig(observed="2026-12-01", ttl=90, sources=None):
    return {"id": "s1", "claim": "c", "axis": "method",
            "sources": sources or ["a", "b"],
            "observed_at": observed, "ttl_days": ttl}


class TestOptIn:
    def test_absent_is_silent(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(), _repo(tmp_path), f)
        assert f == []


class TestVenueTypeHint:
    """2026-12-24（ECC-3F672B8D4392）：期刊口径 info（无 deadline / revise 循环 / 页数上限）。

    只报 info：口径提示，不阻断计划；会议画像不产生该提示（零噪声）。
    """

    def test_journal_emits_info(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id="d1"),
                                _repo(tmp_path, venue_type="journal"), f)
        infos = [m for _c, sev, m in f if sev == "info"]
        assert any("revise" in m and "页" in m for m in infos), f

    def test_conference_has_no_journal_hint(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id="d1"),
                                _repo(tmp_path, venue_type="conference"), f)
        assert not any("期刊口径" in m for _c, _s, m in f), f


class TestUnknown:
    def test_unknown_venue_high(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="ghost", direction_id="d1"),
                                _repo(tmp_path), f)
        assert any(x[1] == "high" for x in f)
        assert any("ghost" in x[2] and "demo" in x[2] for x in f), "须列出可用会议"

    def test_bad_type_high(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="{x}"), _repo(tmp_path), f)
        assert any(x[1] == "high" for x in f)


class TestDirection:
    def test_missing_direction_medium(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo"), _repo(tmp_path), f)
        assert any(x[1] == "medium" and "direction_id" in x[2] for x in f)


class TestPaperSelfBaton:
    def test_paper_self_plan_requires_venue_alignment(self, tmp_path):
        f = []
        doc = _meta(project_type="paper-maintenance", target_repo="skill")
        L.check_venue_alignment(doc, _repo(tmp_path), f)
        assert any(x[1] == "high" and "venue_alignment" in x[2] for x in f), f

    def test_foreign_paper_plan_exempt(self, tmp_path):
        f = []
        doc = _meta(project_type="paper-maintenance", target_repo="chinaxiv-x")
        L.check_venue_alignment(doc, _repo(tmp_path), f)
        assert f == []


class TestSignals:
    def test_no_signals_info(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id="d1"),
                                _repo(tmp_path), f)
        assert any(x[1] == "info" and "preference_signals" in x[2] for x in f)

    def test_all_expired_info(self, tmp_path):
        # 「信号全过期 ⟹ info」由 gk_paper_spec.signal_status 单源实现；公开导出树不含该模块
        #   （私仓专属面）⟹ 该臂在其上不可执行：显式 skip，不伪装成「无 finding 通过」。
        pytest.importorskip("gk_paper_spec")
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id="d1"),
                                _repo(tmp_path, signals=[_sig(observed="2024-01-01")]), f)
        assert any(x[1] == "info" and "expired" in x[2] for x in f)

    def test_live_signal_is_clean(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id="d1"),
                                _repo(tmp_path, signals=[_sig()]), f)
        assert f == []

    def test_list_form_supported(self, tmp_path):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="[demo, demo]", direction_id="d1"),
                                _repo(tmp_path, signals=[_sig()]), f)
        assert f == []


class TestDirectionRegistered:
    """2026-12-27（ECC-04057F2FD9D5）：`direction_id` **非空 ≠ 已登记** —— 组合层必须核一遍。

    判据源 = 组合（state `gate_data.paper_portfolio`），单一实现 = `gk_paper_spec.plan_links`
    的 `DIRECTION_NOT_IN_PORTFOLIO`。**opt-in by presence**：组合缺失/为空 ⟹ 零 finding（零回归）。
    """

    @staticmethod
    def _patch_state(monkeypatch, tmp_path, portfolio=None, path=None):
        """把 `_resolve_state_file` 钉到 tmp state（单源解析仍走被测函数，不绕开）。"""
        # 公开导出树不含 gk_paper_spec（私仓专属面）⟹ 该组合层在其上无从核对：显式 skip，
        # 不伪装成「零 finding 通过」（私仓有该模块则照常全跑）。
        pytest.importorskip("gk_paper_spec")
        if path is None:
            path = tmp_path / ".gatekeeper.state"
            gd = {} if portfolio is None else {"paper_portfolio": portfolio}
            path.write_text(json.dumps({"gate_data": gd}, ensure_ascii=False),
                            encoding="utf-8")
        monkeypatch.setattr(L, "_resolve_state_file", lambda repo: str(path))
        return str(path)

    @staticmethod
    def _portfolio(*directions):
        return {"schema": "gk-direction-portfolio/1",
                "directions": [{"direction_id": d, "status": s, "venue_fit": ["demo"]}
                               for d, s in directions]}

    def _run(self, tmp_path, portfolio=None, direction_id="d1"):
        f = []
        L.check_venue_alignment(_meta(venue_alignment="demo", direction_id=direction_id),
                                _repo(tmp_path, signals=[_sig()]), f)
        return f

    def test_unregistered_direction_medium(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path,
                          self._portfolio(("sdk-contract-governance", "active")))
        f = self._run(tmp_path)
        assert any(x[0] == "L-VENUE" and x[1] == "medium"
                   and "DIRECTION_NOT_IN_PORTFOLIO" in x[2] for x in f), f
        assert any("sdk-contract-governance" in x[2] for x in f), "须列出可用方向"

    def test_registered_direction_clean(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path,
                          self._portfolio(("d1", "active")))
        assert self._run(tmp_path) == []

    def test_inactive_direction_counts_as_unregistered(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path, self._portfolio(("d1", "retired")))
        f = self._run(tmp_path)
        assert any(x[1] == "medium" and "DIRECTION_NOT_IN_PORTFOLIO" in x[2] for x in f), f

    def test_absent_portfolio_key_is_silent(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path, None)
        assert self._run(tmp_path) == []

    def test_empty_portfolio_is_silent(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path, {"directions": []})
        assert self._run(tmp_path) == []

    def test_missing_state_file_is_silent(self, tmp_path, monkeypatch):
        self._patch_state(monkeypatch, tmp_path, path=tmp_path / "no-such.state")
        assert self._run(tmp_path) == []

    def test_unreadable_state_is_silent(self, tmp_path, monkeypatch):
        bad = tmp_path / "broken.state"
        bad.write_text("{not-json", encoding="utf-8")
        self._patch_state(monkeypatch, tmp_path, path=bad)
        assert self._run(tmp_path) == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
