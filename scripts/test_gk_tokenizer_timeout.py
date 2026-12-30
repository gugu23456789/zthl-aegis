"""红先臂：tiktoken 无本地缓存会联网阻塞 ⟹ `token_length` 必须有界等待且可降级（2026-12-03）。

病象：原生 Windows 上 `test_gk_web_tools` 挂在 `tiktoken.get_encoding` 的 `requests.get`
（BPE 文件下载，无超时）⟹ 整轮 100s+ 无进展。
"""
import os
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_turn_cache as T


def test_token_length_bounded_when_encoder_hangs(monkeypatch):
    """编码器装载阻塞 ⟹ 超时返回 None；后续调用立即返回（禁整轮挂死）。"""
    monkeypatch.setenv("GK_TOKENIZER_TIMEOUT_S", "0.2")
    monkeypatch.setattr(T, "tokenizer_status",
                        lambda: {"available": True, "backend": "tiktoken", "path": ""})
    fake = types.ModuleType("tiktoken")          # 两宿主都不依赖真包（WSL venv 无 tiktoken）
    fake.get_encoding = lambda *a, **k: time.sleep(30)
    monkeypatch.setitem(sys.modules, "tiktoken", fake)
    T._TOK["tiktoken_blocked"] = False
    t0 = time.monotonic()
    assert T.token_length("hello") is None
    assert time.monotonic() - t0 < 2.0, "首次装载必须有界等待（默认 5s，臂内设 0.2s）"
    t0 = time.monotonic()
    assert T.token_length("hello") is None
    assert time.monotonic() - t0 < 0.1, "打标后不得再等"
