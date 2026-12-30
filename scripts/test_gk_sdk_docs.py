"""test_gk_sdk_docs.py — gk-sdk 公开使用说明结构断言（S5，2026-12-22；2026-12-29 迁公开正本）

按计划 R3/R10：只做**结构断言**（键存在/枚举/覆盖），禁断言字面输出与全树计数。
正本 = `references/gk-sdk-usage.md`（公开面；旧路径 `docs/sdk/gk-sdk-1.md` 仅为私仓导航 stub）。
锁四条：
  ① 文档覆盖 schema 全部动词、固定错误码与 19 个派生 MCP tool 名；
  ② 必需章节齐全（动词表/响应封套/示例/MCP/宿主接入/非目标）；
  ③ 示例用真实客户端与真实 MCP 桥协议（`tools/call` + `gk_state_get`），禁回退旧 `gk.state.get`；
  ④ 非目标必须写明不暴露 execute 与 evidence 回查（防文档漂移成"可绕门"）。
"""
import os

import gk_sdk_schema as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "references", "gk-sdk-usage.md")
STUB = os.path.join(ROOT, "docs", "sdk", "gk-sdk-1.md")


def _doc():
    with open(DOC, encoding="utf-8") as fh:
        return fh.read()


def test_all_verbs_listed():
    doc = _doc()
    for verb in S.load_schema()["verbs"]:
        assert verb in doc, "文档缺动词: " + verb


def test_all_mcp_tool_names_listed():
    doc = _doc()
    for verb in S.load_schema()["verbs"]:
        tool = "gk_" + verb.replace(".", "_")
        assert tool in doc, "文档缺 MCP tool 名: " + tool


def test_error_codes_listed():
    doc = _doc()
    for code in S.ERROR_CODES:
        assert code in doc, "文档缺错误码: " + code


def test_required_sections():
    doc = _doc()
    for sec in ("动词表", "响应封套", "错误码", "示例", "MCP", "宿主接入", "非目标"):
        assert sec in doc, "文档缺章节: " + sec


def test_examples_use_real_client_and_bridge_protocol():
    doc = _doc()
    assert "from gk_sdk import Client" in doc
    assert '"method": "tools/call"' in doc
    assert '"name": "gk_state_get"' in doc
    assert '"method": "gk.state.get"' not in doc, "残留旧伪协议示例（gk.state.get 未被实现）"


def test_non_goals_state_no_bypass_and_no_evidence():
    """非目标必须写明不暴露 execute；`evidence.get`（S2b 已落地）必须写明不返回 payload。"""
    doc = _doc()
    tail = doc.split("## 8. 非目标", 1)[-1]
    assert "execute" in tail
    assert "evidence.get" in tail
    assert "不返回 payload" in tail


def test_private_stub_points_to_public_doc():
    """docs/ 不随公开包导出 ⟹ 旧路径保留为导航 stub（禁第二份内容）。

    2026-12-29：公开树没有 `docs/`（导出排除面）⟹ 显式 skip，不误报缺失。
    """
    import pytest
    if not os.path.isfile(STUB):
        pytest.skip("docs/ 属导出排除面（公开树无导航 stub）")
    with open(STUB, encoding="utf-8") as fh:
        stub = fh.read()
    assert "references/gk-sdk-usage.md" in stub


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
