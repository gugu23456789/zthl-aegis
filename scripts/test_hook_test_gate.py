#!/usr/bin/env python3
"""test_hook_test_gate.py — Gate R0.16b（pytest 必须走统一测试中台）的形态臂（2026-12-23）。

红先对照：`_pytest_not_via_gate` 落地前本模块 `getattr` 即失败（9 臂全红）。
本文件只做**形态识别**（不执行命令），故用 `GK_ALLOW_ANY_PYTEST` 同族 env 隔离——
注意：被测函数自身读该 env 作为逃生舱 ⟹ 每个"应拦"臂前须显式清掉。
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pre_tool_hook as H  # noqa: E402

GATE = getattr(H, "_pytest_not_via_gate", None)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("GK_ALLOW_ANY_PYTEST", raising=False)
    monkeypatch.delenv("GK_TEST_VIA_GATE", raising=False)


def _blocked(cmd: str) -> bool:
    assert GATE is not None, "Gate R0.16b 未实装（_pytest_not_via_gate 缺失）"
    return GATE(cmd) is not None


class TestBlocksBypass:
    def test_bare_pytest(self):
        assert _blocked("pytest scripts/test_a.py")

    def test_python_m_pytest(self):
        assert _blocked("cd /repo && python3 -m pytest scripts/test_a.py -q")

    def test_wrapped_payload_normalized(self):
        """`bash -lc '… pytest …'` 必须先被 `_normalize_wrapped` 归一，否则载荷是字面量。"""
        assert _blocked('bash -lc "cd /repo && pytest -q"')

    def test_loop_over_pytest(self):
        """人肉串行循环（本轮 244 min 事故形态）同样算绕过。"""
        assert _blocked("for f in scripts/test_*.py; do pytest -q $f; done")


class TestAllows:
    def test_declared_via_gate(self):
        assert not _blocked("GK_TEST_VIA_GATE=1 pytest -q scripts/test_a.py")

    def test_accept_entry(self):
        assert not _blocked("bash scripts/_accept_cli.sh scripts/test_a.py")

    def test_gate_entry(self):
        assert not _blocked("python3 scripts/gk_test_gate.py run --full")

    def test_collect_only(self):
        assert not _blocked("pytest --collect-only scripts/test_a.py -q")

    def test_quoted_literal(self):
        assert not _blocked('echo "pytest -q scripts/test_a.py"')

    def test_env_escape_hatch(self, monkeypatch):
        monkeypatch.setenv("GK_ALLOW_ANY_PYTEST", "1")
        assert not _blocked("pytest scripts/test_a.py")

    def test_heredoc_body_not_scanned(self):
        assert not _blocked("cat > /tmp/x.md <<'EOF'\npytest -q x\nEOF")
