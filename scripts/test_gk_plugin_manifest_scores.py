"""A4 manifest scores 字段（2026-12-22）"""
import gk_plugin_manifest as pm


def _m(**kw):
    base = {"id": "demo", "name": "x", "url": "builtin:x"}
    base.update(kw)
    return base


def test_requires_scores_by_default(monkeypatch):
    """2026-12-22 取消 opt-in：普通 manifest 缺 scores ⟹ 拒绝（不再看 sdk_contract）。"""
    monkeypatch.setitem(pm.MANIFESTS, "demo", _m())
    errs = pm._manifest_errors("demo")
    assert any("scores" in e for e in errs), errs


def test_sdk_contract_flag_is_not_the_trigger(monkeypatch):
    """红队臂：带/不带 sdk_contract 的缺分 manifest 都要拒（开关不得成为豁免口）。"""
    monkeypatch.setitem(pm.MANIFESTS, "demo0", _m(sdk_contract=False))
    assert any("scores" in e for e in pm._manifest_errors("demo0"))


def test_registered_manifests_all_carry_scores():
    """存量登记项已回填：真实注册表逐项过 scores 校验（防回填漏项）。"""
    bad = {pid: pm._score_errors(m) for pid, m in pm.MANIFESTS.items()
           if pm._score_errors(m)}
    assert bad == {}, bad


def test_valid_scores_pass(monkeypatch):
    monkeypatch.setitem(pm.MANIFESTS, "demo2",
                        _m(id="demo2", sdk_contract=True,
                           scores={"quality": 5, "security": 4, "eval": 3}))
    assert pm._manifest_errors("demo2") == []


def test_fake_scores_rejected(monkeypatch):
    monkeypatch.setitem(pm.MANIFESTS, "demo3",
                        _m(id="demo3", scores={"quality": 9, "security": 0, "eval": "A"}))
    errs = pm._manifest_errors("demo3")
    assert any("quality" in e for e in errs) and any("eval" in e for e in errs)


def test_unknown_key_rejected(monkeypatch):
    monkeypatch.setitem(pm.MANIFESTS, "demo4",
                        _m(id="demo4", scores={"quality": 3, "security": 3,
                                               "eval": 3, "hype": 5}))
    assert any("未知键" in e for e in pm._manifest_errors("demo4"))
