"""gk_model_shelf 上游探测测试（2026-12-14）。

覆盖：魔搭优先的 URL 顺序、repo 覆盖、probe_upstream 的 200/404/网络异常三态、
upstream_rows 的 PASS/WARN/UNKNOWN。全部用 fake opener，不联网。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import gk_model_shelf as M  # noqa: E402


class _Resp:
    """最小假响应：只提供 probe_upstream 读取的 `status` 与上下文管理协议。"""

    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _opener(code=200):
    """构造假 opener：`code` 为 Exception 时抛出，否则返回对应状态码的 _Resp。"""
    def _op(req, timeout=None):
        if isinstance(code, Exception):
            raise code
        return _Resp(code)
    return _op


def test_endpoint_urls_modelscope_first():
    urls = M._endpoint_urls("tokenizer.json")
    assert urls[0].startswith(M.MODELSCOPE_ENDPOINT + "/models/")
    assert urls[0].endswith("/resolve/master/tokenizer.json")
    assert any("/resolve/main/tokenizer.json" in u for u in urls)


def test_endpoint_urls_repo_override():
    urls = M._endpoint_urls("config.json", repo="deepseek-ai/demo-repo")
    assert "/models/deepseek-ai/demo-repo/" in urls[0]


def test_probe_upstream_all_ok():
    probes = M.probe_upstream(["a/b", "c/d"], opener=_opener(200))
    assert [p["ok"] for p in probes] == [True, True]
    assert probes[0]["status"] == 200


def test_probe_upstream_404_then_ok():
    calls = {"n": 0}

    def _op(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise M.urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
        return _Resp(200)

    probes = M.probe_upstream(["gone/repo", "live/repo"], opener=_op)
    assert probes[0]["ok"] is False and probes[0]["status"] == 404
    assert probes[1]["ok"] is True


def test_probe_upstream_network_error():
    probes = M.probe_upstream(["x/y"], opener=_opener(OSError("boom")))
    assert probes[0]["ok"] is False and probes[0]["status"] == 0
    assert "boom" in probes[0]["reason"]


def test_upstream_rows_pass_when_same():
    rows = M.upstream_rows([{"repo": M.HF_REPO, "ok": True, "status": 200}],
                           pinned_repo=M.HF_REPO)
    assert rows[0]["check"] == "upstream_latest" and rows[0]["status"] == "PASS"


def test_upstream_rows_warn_when_newer():
    rows = M.upstream_rows([{"repo": "deepseek-ai/newer", "ok": True, "status": 200}],
                           pinned_repo=M.HF_REPO)
    assert rows[0]["status"] == "WARN" and "newer" in rows[0]["detail"]


def test_upstream_rows_unknown_when_unreachable():
    rows = M.upstream_rows([{"repo": "a/b", "ok": False, "status": 0}])
    assert rows[0]["status"] == "UNKNOWN"
