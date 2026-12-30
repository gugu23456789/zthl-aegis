#!/usr/bin/env python3
"""gk_contracts.py — 票据状态机契约（可导出单一事实源，2026-12-26）

为什么独立成模块：票据状态机原先只存在于 `gk_paper_lottery.py`（私仓工具，不随公开包导出）。
`gk_protocol_model.py`（公开面：协议不变量模型检查器）需要同一张状态机，若直接从私仓模块
import，公开包在导出后 import 即断 —— 2026-12-26 导出面 import 闭包实测命中该断裂。
把契约面抽出来，私仓工具与公开模型同时 import 本模块：单源保住，导出不断。

契约面（公开、可冻结）:
  · TICKET_STATUSES          —— 票据全状态（8 态）
  · ACTIVE_STATUSES          —— 计入「在审」的状态（防一稿多投的判据面）
  · CONCENTRATION_MAX_SHARE  —— 单一 venue/平台集中度上限（准入面判据）

纪律：本模块是这三个常量的**唯一字面量来源**。私仓消费方（gk_paper_lottery /
gk_paper_board）与公开消费方（gk_protocol_model）一律 import 本模块，禁各自重写。
改状态机 = 只改这里，两边同时生效；由
`test_gk_protocol_model.py::test_contracts_is_single_literal_source` 守这条。
"""

TICKET_STATUSES = ("planned", "submitted", "under_review", "under_investigation",
                   "accepted", "rejected", "withdrawn", "retracted")
ACTIVE_STATUSES = ("submitted", "under_review", "under_investigation")
CONCENTRATION_MAX_SHARE = 0.5

__all__ = ["ACTIVE_STATUSES", "CONCENTRATION_MAX_SHARE", "TICKET_STATUSES"]
