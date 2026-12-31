# References Index

Public documentation surface. The index below is **auto-generated** from the exported file set
(the exclusion face is `oss-export-whitelist.json`); do not hand-edit the block between the markers.

Citation discipline:

- Cross-document references use **symbol anchors** (file, command or section name), never line numbers.
- Historical line numbers are not kept in the public tree.

<!-- GK-REFS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
> 公开面共 **31** 份文档（本索引自动生成；出包范围 = `oss-export-whitelist.json`）。

### 1. Architecture and routing

| Document | Purpose |
|:--|:--|
| [architecture-overview.md](architecture-overview.md) | ZTHL Aegis（SPZ Gatekeeper）— 架构自述 |
| [extension-registry.md](extension-registry.md) | Extension Registry — 扩展注册表 |
| [meta-routing-protocol.md](meta-routing-protocol.md) | META 路由协议 — 工作发现 + 仓库路由 + 阶段推进 |
| [runtime-base.md](runtime-base.md) | 运行时底座（state · 工作区 · 钩子 · 写入链） |
| [superagent-comparison.md](superagent-comparison.md) | 与 DeepSeek Harness Super-agent 的架构对照（2026-11-05 重写） |

### 2. Execution and CLI

| Document | Purpose |
|:--|:--|
| [cli-protocol.md](cli-protocol.md) | CLI Protocol — Gatekeeper Command Reference & PRM Monitor |
| [delivery-pipeline.md](delivery-pipeline.md) | 交付流水线（合并 · 测试 · 发布 · 节奏） |
| [economy.md](economy.md) | 经济与额度（信用分 · 额度银行） |
| [gk-sdk-usage.md](gk-sdk-usage.md) | gk-sdk/1 使用说明（契约 · 调用 · 审计 · MCP · 宿主接入） |
| [plan-sdk.md](plan-sdk.md) | 计划与 SDK 契约（计划安全网 · 质询 · SDK · 评审） |
| [review-defense.md](review-defense.md) | 审查与防线（审计 · 红队 · MoA · 注入 · 收敛） |
| [stages.md](stages.md) | Stage Guide (0–5) |

### 3. Safety and security

| Document | Purpose |
|:--|:--|
| [frontier-risk-framework.md](frontier-risk-framework.md) | 前沿风险评测框架（Frontier Risk Evaluation Framework） |
| [maintenance-selfcheck.md](maintenance-selfcheck.md) | 维护与自检（自检 · 文档一致性 · 视图 · 基准） |
| [plugin-loading-test-framework.md](plugin-loading-test-framework.md) | 插件加载安全网协议 + 插件导入测试安全网框架 |
| [security-incident-response.md](security-incident-response.md) | 密钥泄露应急处置流程（BP.08.05 对照） |

### 4. Findings and history

| Document | Purpose |
|:--|:--|
| [ecc-write-spec.md](ecc-write-spec.md) | ECC 写入规范（正本） |

### 5. Templates

| Document | Purpose |
|:--|:--|
| [ci-pipeline-template.md](ci-pipeline-template.md) | CI 标准管线模板（通用） |
| [sequence-node-safety-net-template.md](sequence-node-safety-net-template.md) | 序列节点安全网模板（Sequence-Node Safety Net Template） |
| [standard-maintenance-module.md](standard-maintenance-module.md) | 标准维护模块（自愈层） |
| [wasm-engineering-template.md](wasm-engineering-template.md) | WASM 工程标准模板（通用） |

### 9. Other

| Document | Purpose |
|:--|:--|
| [bench-coverage.md](bench-coverage.md) | 机制 × bench 覆盖矩阵（机器生成，勿手改） |
| [comment-template.md](comment-template.md) | 注释模板与写作规格（COMMENT-TEMPLATE） |
| [crypto-agility.md](crypto-agility.md) | 加密敏捷层（Crypto Agility）—— 算法提供者注册表与生命周期 |
| [measure.md](measure.md) | 实测事实聚合器（2026-12-24，证据轴素材链）。 |
| [oss-moa-phase-provenance.md](oss-moa-phase-provenance.md) | MoA 相位/污染 provenance（公开口径） |
| [plan-refinement.md](plan-refinement.md) | 计划质询（Plan Refinement）—— 机制正本 |
| [research-408.md](research-408.md) | Research 408 — 计算机 408 四轴优化分析 |
| [supply.md](supply.md) | 三方物取证与机检（Supply Verify · 分层） |
| [violation-charter.md](violation-charter.md) | 违约定义与处置条例（v1，2026-11-11 定稿） |
| [xplat-audit.md](xplat-audit.md) | 跨平台一致性审计（2026-12-27，裸解释器 / cwd / 路径字面量 / 双源）【机制正本】 |

<!-- GK-REFS:END -->

## Reading order

1. `architecture-overview.md` — what the system is.
2. `meta-routing-protocol.md` — how work is routed.
3. `stages.md` — how a change moves through gates.
4. `cli-protocol.md` — commands used at each step.
5. Remaining documents are topic references: review, safety nets, security, findings, CI and WASM.
6. `gk-sdk-usage.md` — SDK contract usage: verb table, envelope/error codes, audit log, MCP bridge and host wiring.

## Historical Memory (DEPRECATED)

> Stage documents used to repeat a "historical memory" preamble. It is deprecated: the CLI now
> handles stage execution deterministically. Use `cli-protocol.md` for current commands and
> `architecture-overview.md` for the component map. Design provenance remains in the private
> repository.
