"""test_gk_sdk_schema.py — gk-sdk/1 结构校验（S1，2026-12-22）

锁四条：
  ① 合法响应封套四动词全过；请求 required/未声明参数 fail-loud；
  ② 封套字段缺失/改名/冗余 ⟹ INVALID_REQUEST（禁静默多字段）；
  ③ 错误码 ⊆ 固定集；ok/error 必须一致；ok=true 时 data 必含契约键；
  ④ `--check` 自测：结构、符号锚、正例/反例（改坏键名必红）。
"""
import json

import pytest

import gk_sdk_schema as S


def _resp(verb="state.get", **over):
    base = {"ok": True, "verb": verb, "tier": "read",
            "data": {"value": 1}, "error": None,
            "evidence_id": "e" * 16, "request_id": "r" * 8}
    base.update(over)
    return base


class TestValidate:
    def test_four_verbs_pass(self):
        for verb, tier, data in (("state.get", "read", {"value": None}),
                                 ("finding.list", "read", {"findings": []}),
                                 ("plan.lint", "evaluate", {"findings": []}),
                                 ("repo_index.check", "evaluate", {})):
            assert S.validate(verb, _resp(verb, tier=tier, data=data))["ok"], verb

    def test_unknown_verb(self):
        r = S.validate("gateway.exec", _resp())
        assert r["error"] == "UNKNOWN_VERB"

    def test_missing_and_extra_keys(self):
        bad = _resp()
        bad.pop("request_id")
        assert S.validate("state.get", bad)["error"] == "INVALID_REQUEST"
        bad = _resp()
        bad["evid"] = bad.pop("evidence_id")
        assert S.validate("state.get", bad)["error"] == "INVALID_REQUEST"

    def test_verb_and_tier_mismatch(self):
        assert S.validate("state.get", _resp(verb="finding.list"))["error"] == "INVALID_REQUEST"
        assert S.validate("state.get", _resp(tier="evaluate"))["error"] == "INVALID_REQUEST"

    def test_error_code_and_ok_consistency(self):
        assert S.validate("state.get", _resp(ok=False, error="BROKEN"))["error"] == "INVALID_REQUEST"
        assert S.validate("state.get", _resp(ok=False, error=None))["error"] == "INVALID_REQUEST"
        assert S.validate("state.get", _resp(ok=True, error="TIMEOUT"))["error"] == "INVALID_REQUEST"
        assert S.validate("state.get", _resp(ok=False, error="TIMEOUT"))["ok"] is True

    def test_data_required_keys(self):
        assert S.validate("state.get", _resp(data={}))["error"] == "INVALID_REQUEST"
        assert S.validate("finding.list", _resp("finding.list", data={}))["error"] == "INVALID_REQUEST"


class TestRequest:
    def test_required_and_unknown(self):
        assert S.validate_request("state.get", {"path": "a.b"})["ok"] is True
        assert S.validate_request("state.get", {})["error"] == "INVALID_REQUEST"
        assert S.validate_request("state.get", {"path": "a", "evil": 1})["error"] == "INVALID_REQUEST"


class TestCheck:
    def test_repo_schema_passes(self):
        out = S.check()
        assert out["ok"] is True, out
        # 2026-12-23：原写死 `== 14` ⟹ 新增动词（test.gate.*）即误红，且掩盖真实对齐结果。
        #   改为「与 manifest 实际动词数一致」（与 test_gk_sdk_gate_align 同口径）。
        assert out["verbs"] == len(S.load_schema()["verbs"]) >= 14

    def test_broken_schema_is_red(self):
        s = S.load_schema()
        s["verbs"]["state.get"]["response"]["data_required"] = ["vallue"]
        out = S.check(s)
        assert out["ok"] is False
        assert any(("自测" in i) or ("样例" in i) for i in out["issues"])

    def test_bad_error_codes_red(self):
        s = S.load_schema()
        s["error_codes"] = ["OOPS"]
        assert S.check(s)["ok"] is False

    def test_bad_anchor_red(self):
        s = S.load_schema()
        s["verbs"]["state.get"]["x-source"] = "scripts/nope.py::main"
        out = S.check(s)
        assert out["ok"] is False
        assert any("锚" in i for i in out["issues"])

    def test_cli_check_rc(self, capsys):
        assert S.main(["--check"]) == 0
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert out["ok"] is True


# ── 2026-12-29（本版新增面评估）：SDK 契约面漂移守卫 ───────────────────────────
def test_client_surface_matches_schema():
    """契约单源守卫：schema verbs == client TIERS（含 tier）== _VERB_METHODS == call 分派。

    本版 SDK 是最大新增面：CLI/文档/MCP 均自 schema 派生，而 `TIERS` / `_VERB_METHODS` /
    `Client.call` 是三处**手工维护**的映射 ⟹ 任何一处漏改都会造成「文档有、调用无」的
    静默缺口（或幽灵动词）。本臂把它左移到单测。
    """
    import inspect
    import gk_sdk
    from gk_sdk import client as C
    verbs = set(S.load_schema()["verbs"])
    assert set(C.TIERS) == verbs, "TIERS 与 schema verbs 不一致: %s" % sorted(set(C.TIERS) ^ verbs)
    for v, spec in S.load_schema()["verbs"].items():
        assert C.TIERS[v] == spec["tier"], (v, C.TIERS[v], spec["tier"])
    methods = list(C._VERB_METHODS)
    assert len(methods) == len(set(methods)) == len(verbs), (len(methods), len(verbs))
    for name in methods:
        assert callable(getattr(gk_sdk.Client, name, None)), "缺方法: " + name
    body = inspect.getsource(C.Client.call)
    missing = [v for v in sorted(verbs) if ('"%s"' % v) not in body]
    assert not missing, "Client.call 未分派 verbs: %s" % missing


def test_private_backend_verbs_state_unavailable_without_backend(monkeypatch):
    """公开包语义：私仓后端（gk_paper_spec / gk_paper_review）缺席 ⟹ 固定 STATE_UNAVAILABLE。

    不走 INTERNAL（那是真故障）、不新增错误码；三动词 `paper.venue.signals` /
    `portfolio.hedge` / `paper.review.machine_checks` 对齐同一约定。
    """
    import sys
    import gk_sdk
    for mod in ("gk_paper_spec", "gk_paper_review"):
        monkeypatch.setitem(sys.modules, mod, None)
    c = gk_sdk.Client(repo=S.ROOT)
    envs = [c.venue_signals(),
            c.portfolio_hedge({"directions": [{"direction_id": "d1"}]}),
            c.paper_review_machine_checks("v", "/tmp")]
    for env in envs:
        assert env["ok"] is False and env["error"] == "STATE_UNAVAILABLE", env


# ── 2026-12-29（SDK bench 化）：契约解析缓存守卫 ─────────────────────────────
class TestSchemaCache:
    """契约解析缓存：命中不读盘、改写即失效、每次返回独立对象。

    为什么守：缓存是性能修复（每次成功调用 9.5ms → 0.09ms，WSL /mnt/c 实测，场景见
    `runtime:sdk-envelope`），但它把「契约文件是唯一事实源」变成「进程内副本」⟹ 两类脱节
    必须被单测锁死：
      ① 契约被改写（导出裁剪 / 版本注入 / 临时 schema）仍读旧副本 —— 陈旧契约；
      ② 缓存对象被调用方改坏（`--check` 自测与反例臂都会改键名）—— 污染后续校验。
    """

    def test_second_load_does_not_touch_disk(self, monkeypatch):
        S.load_schema()
        seen = []
        real_open = open

        def counting_open(path, *a, **kw):
            seen.append(str(path))
            return real_open(path, *a, **kw)

        monkeypatch.setattr(S, "open", counting_open, raising=False)
        S.load_schema()
        assert seen == [], "缓存命中仍然读盘: %s" % seen

    def test_cache_is_explicitly_invalidated(self, tmp_path):
        """同路径改写契约 ⟹ 必须先 `clear_schema_cache`（本设计的**延迟可见**契约）。

        不用 (mtime, size) 当键的理由见 `load_schema` 文档：跨盘 stat 实测 8.1ms，与读盘同级。
        本臂同时锁两侧：未失效时仍是旧副本（缓存语义，不假装新鲜），失效后立刻看到新内容。
        """
        p = tmp_path / "s.json"
        p.write_text(json.dumps({"verbs": {"a": {}}}), encoding="utf-8")
        assert "a" in S.load_schema(str(p))["verbs"]
        p.write_text(json.dumps({"verbs": {"a": {}, "b": {}}}), encoding="utf-8")
        assert "b" not in S.load_schema(str(p))["verbs"], "未失效前应保持旧副本（缓存语义）"
        S.clear_schema_cache(str(p))
        assert "b" in S.load_schema(str(p))["verbs"], "显式失效后仍返回旧副本"

    def test_returned_object_is_independent(self, tmp_path):
        p = tmp_path / "s.json"
        p.write_text(json.dumps({"verbs": {"a": {"k": 1}}}), encoding="utf-8")
        first = S.load_schema(str(p))
        first["verbs"]["a"]["k"] = 999
        assert S.load_schema(str(p))["verbs"]["a"]["k"] == 1, "调用方改坏缓存对象后污染下次读取"


def test_successful_call_loads_contract_once(monkeypatch, tmp_path):
    """成功动词调用路径：`load_schema` **恰好 1 次**（封套校验单点）。

    这是「设计与实现脱节」的高危位：封套是 SDK 唯一每次都走的路径，若有人在动词里再校验
    一次 / 或在 `_finish` 里读第二份契约（如 capabilities 面），调用成本会成倍上涨而单测全绿。
    """
    import gk_sdk
    st = tmp_path / "state.json"
    st.write_text(json.dumps({"stage": "R0.24"}), encoding="utf-8")
    monkeypatch.setenv("GK_SDK_LOG", "0")
    real = S.load_schema
    calls = {"n": 0}

    def counting(path=None):
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(S, "load_schema", counting)
    c = gk_sdk.Client(state_file=str(st))
    env = c.call("state.get", path="stage")
    assert env["ok"] is True, env
    assert calls["n"] == 1, "成功调用应恰好校验一次契约，实际 %d 次" % calls["n"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
