"""gk_sdk — `gk-sdk/1` 最小客户端（read/evaluate 四动词；S2，2026-12-22）。

纪律（计划 §2 S2）：
  · SDK 层**零业务判断**：每个动词只落到既有模块，禁复制判据；
  · 每个响应必过 `gk_sdk_schema.validate`（契约单源），不过即抛（禁静默降级）；
  · `evidence_id` = 确定性纯哈希（零落盘）；不暴露 execute / bypass。
"""
from .client import Client

__all__ = ["Client"]
