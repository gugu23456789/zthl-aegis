# ZTHL Aegis（SPZ Gatekeeper）— 架构自述

<!-- DOC-META
title: ZTHL Aegis（SPZ Gatekeeper）— 架构自述
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-11-02
-->

> **这是什么**：Agent 运行时的**可信执行与可验证治理层** = 确定性门禁（hook + CLI）+ 阶段推进 + 可验证证据链 + 红队 / 审计署 + 可复现评测与前沿风险评测（失控 · 欺骗 · 操纵）。
> **架构原则**：文档是 CLI 的输出，不是输入。数据流 = CLI → state/gate_data → 回写 → 规则文档。
> **面向谁**：人类开发者；Agent 入口是 `SKILL.md`（路由层）。

### 事实基线（自动生成，勿手改）

<!-- GK-FACTS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| CLI 行数 | 13553 | `wc -l gatekeeper-cli.sh` |
| CLI 命令数 | 53 | `^_CMD_REG[` 计数 |
| 红队站点 | 16 | `gk_chain.py` 的 `Step("RED-*")` |
| 自检检查函数 | 46 | `gk_self_check.py` 的 `def check_*` |
| references 公开 md | 31 | `git ls-files references/*.md`（顶层，扣除导出排除面） |
| 子代理角色 | 9 | `subagent_runner.ROLE_TOOLS` |
| hook R0 门禁 | Gate R0.1–R0.25（25 个） | `pre_tool_hook.py` 的 `Gate R0.N` |
| 红队向量 | 198 | `references/red-vectors.json` |
| 情报源 | 25 | `references/red-intel-sources.json` |
| 测试门 full 墙钟（中位） | 1522.85 s | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 测试门 full 预算 | 3000 s | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 测试门 full 结果（最近） | 8102 passed / 3 failed / 7 errors | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 测试门 subset 墙钟（中位） | 42.46 s | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准 state 场景数 | 12 个 | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准吞吐（最大场景） | 298.87 ops/s | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准 p99 尾延迟（最大场景） | 519.645 ms | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准写放大（最大场景） | 6.62 x | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准基线时间 | 2026-12-29 | `references/measurements.json`（`gk_measure_collect.py`：test-gate 日志 + bench 基线） |
| 基准套件场景分布 | state 12 / satellite 6 / gate 10 / release 2 / runtime 8 / chain 4 | `references/bench-baseline.json`（六套逐套场景数） |
| 基准场景总数 | 42 | `references/bench-baseline.json`（六套合计） |
| 机制数 | 31 | `references/mechanism-registry.json` |
| bench 认领 / 豁免 / 孤儿声明 | 8 / 23 / 1 | registry 的 `bench.map` / `bench.waivers` / `bench.orphans` |
| bench 绝对不变量 | 5 | `gk_bench_compare._INV`（形状判据，不吃基线） |
| 导出排除面 | 89 | `references/oss-export-whitelist.json`（四类合计） |
| SDK verbs | 19 | `schema/gk-sdk-1.json` |
| 解释器解析 | `scripts/py_resolve.sh`（发现式，无绝对路径） | `scripts/py_resolve.sh` |
<!-- GK-FACTS:END -->

> 漂移由 `doc-align` 的 `gk_facts` 项守护；更新跑 `python scripts/gk_docgen_facts.py --write`。
> `references/` 文件地图在 §1（`git ls-files` 机检，C3）；本机另有 gitignore 的 `ecc-audit-*.md` 运行档案，不计入。
>
> **非交互凭据闸（Gate R0.20）**：`git push` 指向 https remote、命令内未声明
> `GIT_TERMINAL_PROMPT=0`、且仓库无 `credential.helper` ⟹ **BLOCK**（防宿主接管弹登录框）；
> SSH remote / 已配 helper / 显式非交互一律放行。判据只信**命令内**声明，不信进程 env
> （宿主可能已设 `GIT_TERMINAL_PROMPT=0`）。

---

## 1. 文件地图

```
spz-gatekeeper-r-sequence/
├── SKILL.md                          # Agent 入口：路由 / 契约 / 强制 invoke 表
├── gatekeeper-cli.sh                 # 确定性执行层（12,083 行；命令注册表单源 = _CMD_REG）
├── install.sh / uninstall.sh         # .trae 安装 / manifest 精确卸载
│
├── scripts/                          # Python 执行层（按职责分组，完整清单以目录为准）
│   ├── 门禁与状态   pre_tool_hook.py / gk_state*.py / gk_state_route.py / gk_gate_*.py / gk_json_utils.py
│   ├── 审计与红队   gk_audit_*.py / _red_attacks.py / gk_red_vectors.py / gk_red_intel.py / gk_ecc_sink.py
│   ├── 自检与文档   gk_self_check.py / gk_doc_align.py / gk_plan_lint.py
│   ├── 子代理       subagent_runner.py / gk_agent_edit.py / gk_agent_family.py / gk_satellite.py
│   ├── 联网         gk_web_tools.py / gk_evidence.py（受治车道 + egress 链式台账）
│   ├── 沙箱与执行   gk_kvm_launcher.py / gk_worker.py / gk_worker_client.py
│   └── 调度与工具   cron_*.py / gk_io.py / gk_path.py / gk_views.py / gk_finding.py
│
├── references/
│   ├── architecture-overview.md
│   ├── README.md
│   ├── cli-protocol.md
│   ├── stages.md
│   ├── runtime-base.md
│   ├── meta-routing-protocol.md
│   ├── plan-sdk.md
│   ├── gk-sdk-usage.md               # gk-sdk/1 使用说明（契约 / 调用 / 审计 / MCP / 宿主接入）
│   ├── plan-refinement.md            # 计划质询：流水线 / 7 维 / F1–F7 / 输出契约（机制正本）
│   ├── comment-template.md
│   ├── extension-registry.md
│   ├── security-measures.md
│   ├── violation-charter.md          # 违约定义与处置条例（v1 活文档；security-measures 转历史归档）
│   ├── security-incident-response.md
│   ├── prm-monitor-methodology.md
│   ├── plugin-loading-test-framework.md
│   ├── delivery-pipeline.md                  # 测试统一中台（唯一测试入口）
│   ├── sequence-node-safety-net-template.md
│   ├── stage-0-start.md
│   ├── stage-1-code.md
│   ├── stage-2-ci.md
│   ├── stage-3-review.md
│   ├── stage-4-merge.md
│   ├── stage-5-retire.md
│   ├── stage-5b-retrospective.md
│   ├── stage-6-r6-flow.md
│   ├── red-arm-templates.json
│   ├── red-vectors.json
│   ├── red-intel-sources.json
│   ├── review-defense.md
│   ├── frontier-risk-framework.md    # 前沿风险评测框架（失控/欺骗/操纵 + 可复现评测协议）
│   ├── red-scope.example.json
│   ├── oss-export-whitelist.json
│   ├── doc-align-contracts.json
│   ├── predicates.json
│   ├── agent-families/
│   ├── bashpy-problem-taxonomy.md
│   ├── bashpy-ab-loop-safety-net.md
│   ├── standard-maintenance-module.md
│   ├── wasm-engineering-template.md
│   ├── ci-pipeline-template.md
│   ├── research-dissemination.md   # 科研分发治理：投什么 / 事实可复算 / 转刊差异（机制正本）
│   ├── paper-writing-reference.md    # 论文写作参考模板（自动生成，勿手改）
│   ├── game-path-audit.md            # 私仓留存（不导出）
│   ├── trae-cross-user-leakage-report.md
│   ├── predicate-applicability.md
│   ├── e1e4-evaluator-matrix.md
│   ├── flywheel-implementation-plan.md
│   ├── superagent-comparison.md
│   ├── economy.md
│   ├── oss-moa-phase-provenance.md
│   ├── research-408.md
│   ├── ecc-write-spec.md
│   ├── ecc-analysis-findings.md
│   ├── ecc-finding-20260612-flywheel.md
│   ├── ecc-finding-20260802-feature-prefix-wsl-hardcode.md
│   ├── ecc-finding-20260917-toolface-consolidation-and-pr-mechanism.md
│   ├── ecc-finding-20261003-moa-face-consolidation.md
│   ├── ecc-impact-20260609-gitnexus.md
│   ├── ecc-impact-2026-08-13-key-question.md
│   ├── ecc-impact-20260826-plugin-dual-loop.md
│   ├── ecc-impact-flywheel.md
│   └── ecc-impact-v7.md              # 私仓留存（不导出）
│   ├── maintenance-selfcheck.md      # 维护与自检：自检 / 文档一致性 / 视图 / 基准（机制正本）
│   ├── bench-coverage.md             # 机制 × bench 覆盖矩阵（自动生成，勿手改）
│
│   ├── measure.md      # 自动建立的类正本（机制正本）
│   ├── crypto-agility.md  # 加密敏捷层：算法提供者注册表与生命周期（机制正本）
│   ├── supply.md          # 三方物取证与机检：Supply Verify 分层（机制正本）
│   └── xplat-audit.md  # 跨平台一致性审计（裸解释器 / cwd / 路径字面量 / 双源）
├── monitor-schemas/                  # STAGE_0..5 门禁 schema（JSON）
└── docs/                             # 内部计划/分析/备份（不随公开包导出）
```

> 文件地图由 `gk_audit_docs.py` C3 机检（`references/` 下 md 集合须与本段**完全相等**）；
> 导出面（哪些不进公开包）以 `oss-export-whitelist.json` 为唯一事实源。

---

## 2. 数据流（三条主线）

```
Agent 工具调用 ──► pre_tool_hook.py ──► 门禁链（Gate 0-9 + R0.x 家族）
                                         ├─ 允许 → 工具执行
                                         └─ 拒绝 → exit 2 + 可读理由（fail-closed）

Agent 阶段推进 ──► gatekeeper-cli.sh advance ──► 硬证据（CLI 采集，Agent 不可见）
                                              + monitor（local 零成本 / api 语义）
                                              + 结构门禁 → 双通过才落 state

红队/审计     ──► _red_attacks.py（16 站）──► ECC finding 台账
                 └─ 向量登记 = references/red-vectors.json（代码只做执行器）
```

**经济回路（额度银行 ↔ 审计署 ↔ finding）**：有向图，且**含一个设计内的环**——审计署把
`success/fail/overspend` 回填进信用账本，额度银行再按 score 做额度动作；finding → 账本那条
反向边被**刻意切断**（点线 = 禁写 `outcome.ref`，防一债一票被双边计价）。

```mermaid
flowchart LR
  B["额度银行<br/>budget / credit 账本"] -- "提额 / 预算留痕" --> A["审计署<br/>outcome / 对账"]
  A -- "success +5 · fail −15 · overspend −10" --> B
  A -- "缺陷登记" --> F["ECC finding 台账"]
  F -. "禁写 outcome.ref（一债一票）" .-> B
```

完整三环（三角内循环、提额全生命周期、finding 多来源闭环）见 `references/economy.md` §8；
`score` 默认**只读观测**（N 门默认 advisory，`GK_CREDIT_FLOOR_ENFORCE=1` 才阻断）。

**状态单源**：`.gatekeeper.state`（2.6 MB 墙 + 50/80/90/95% 水位，95% 拒写）。
形态与分工（base / domain / legacy_plan / worktree_local / artifact）、卫星片容量（10 轮 × 6 臂）、
TTL/GC、回收判据全在 `references/runtime-base.md`，本文不复制。

**写入语义边界**：`_checksum` 与 `state_lock` 只覆盖**主 state 写路径**；派生/归档写面
（`gk_state_ops.py` / `gk_views.py` / `gk_discover_archive.py`）是裸 `json.dump` ⟹ 对外安全声明
**不得**概括为「所有 state 写入都原子/带校验」。

---

## 3. 门禁分层（hook 侧）

| 层 | 作用 | 失败语义 |
|:--|:--|:--|
| Gate 0 | 禁止裸 `Task` 派发（治理域必须走 CLI 受约束通道） | BLOCK |
| Gate 1-3 | 阶段/工作树/写入路径（改文件必须在活动 worktree 内） | BLOCK |
| Gate 4-7 | CLI 预检 + 读/检索/LS 范围（防越界读） | BLOCK |
| Gate 8-9 | 归属与交互闸（无人时段/纯确认型提问） | BLOCK |
| Gate R0.x | 危险命令、跨 OS 写、MCP 出网（R0.14）、观测准入（R0.15）、解释器（R0.16） | BLOCK |

治理范围 = 技能目录 + `.gatekeeper.scopes.json` 登记项目；范围外放行（不误伤无关仓库）。

---

## 4. 红队与审计

- **序列**：16 站（`scripts/gk_chain.py`）＝ SCOPE / SURFACE / CONSTRAINTS / EXPLOIT / POSTEX / REPORT /
  HINT / HOOK / PY / POISON / REGISTRY / GHOST / COVERAGE / DIFF / INTEGRITY / AIG。
- **schema 覆盖（2026-11-02 硬门）**：每个核心序列站（standing/standard/audit/red）必须有
  `monitor-schemas/<NODE>.json`；`scripts/gk_package_integrity.py` 把缺件判 **error**（CI 的
  `package-integrity` job 与 release 预检自动跑）⟹ 防 `advance` 时 `no schema` 被银行 monitor
  判 0.5 静默拦停。新增站点必须同批补 schema。
- **向量登记（2026-11-01 数据化）**：`references/red-vectors.json`（156 条静态向量 + 3 个动态模板 +
  22 组），锚点 = `<文件>::<符号>`，复核 TTL 180 天。机检：`scripts/gk_red_vectors.py check`
  （代码 ↔ 登记表**双向集合等价**）、`stale`、`reopen`（锚点文件在复核后被改动 ⟹ 待复核）。
- **情报准入（2026-11-01 第二期）**：`references/red-intel-sources.json` + `scripts/gk_red_intel.py`。
  红队 subagent 用 `red_search` / `red_fetch`：**只读文本、禁下载**（二进制/压缩/可执行/PDF/Office/脚本后缀）、
  宿主白名单单源；`risk_tier=high`（漏洞库）⟹ 必须 `GK_RED_INTEL_SANDBOX=1` + KVM probe 通过，
  否则 fail-closed。出网仍走受治车道（`gk_web_tools` → `gk_evidence.record_egress`），**不新建出网口**。
- **finding → 向量晋升**：`gk_red_vectors.py promote` 只出提案，要求 `confirmed` + `repro_cmd` +
  `pre_fix_commit`；红队自产 finding 还须 `independent_verification`（**防飞轮自证**）。

---

## 5. “记忆”的真实形态：FIFO 窗口 + 溢出归档（**不是分层记忆**）

本技能**没有**分层记忆系统：没有独立记忆库、没有层级迁移、没有分层淘汰策略。实际只有**同一个
`.gatekeeper.state` 里的两个 FIFO 窗口 + 全量文件**：

| 结构 | 窗口 | 溢出行为 |
|:--|:--|:--|
| `gate_data.subagent_history` | **20 条** 且 ≤ 800 KB | 出窗条目 → `<state>.history-archive.jsonl`（append-only）+ `history` 卫星片；读侧经 `gk_moa_aggregate.history_union` 合并 live 与片 |
| `gate_data.rejected_edits` | **20 条** | 出窗条目 → `<state>.rejected-edits-journal.jsonl`（append-only、永不回收，硬顶 8MB 轮转 `-1`）；live 只留窗口内条目，审计读 journal |
| `.gatekeeper.state` | 墙 2.6 MB | 95% 拒写；经 `state --map` 归档 |

对外只能说**功能近似**（保留近期审计证据）；旧文档的「L1/L2/L3 记忆分层」与「5 条」窗口均为过时说法，**已删除**。

---

## 6. 已删除 / 纠正的过时说法（2026-11-01 重写）

| 旧说法 | 实际（以顶部 GK-FACTS 为准，不在此重复数字） |
|:--|:--|
| CLI「~11578 行」 | 事实块「CLI 行数」（`wc -l` 可复算） |
| 「31 条 / 35 条命令」 | 事实块「CLI 命令数」（`_CMD_REG` 计数） |
| 红队「8 阶段」 | 事实块「红队站点」（`gk_chain.py`） |
| `gk_self_check.py`「11 项」 | 事实块「自检检查函数」（quick/full 两档选取不同子集） |
| 「references 公开文档 10 份」 | 事实块「references 入库 md」（gitignore 的 `ecc-audit-*.md` 是运行档案，不是仓库内容） |
| Bridge 对比表（12 项数字对照） | **整段删除**：对照对象已不维护，数字全部过期，留之只会误导 |
| 「外部依赖 202 份 plan 文档」 | 删除：不可核且与架构无关（计划在 `docs/plans/`，不入库） |
| `scripts/` 逐文件长注释 | 改为职责分组；逐文件细节以目录与 `cli-protocol.md` 为准 |

> 维护纪律：本文件任何数字都必须可机检复算；改代码导致数字变化时**同批**更新，否则按过时文档处理。

## 常驻子系统索引（自动覆盖检查用）

- **状态 WAL**：`gk_satellite` 追加写先落片、再登记 per-arm 索引叶（热内联 + 冷侧车），恢复按片并集重建。
- **基准**：`gk_bench_*`（状态基准、发布耗时基准）与夜间回归基线。
- **MCP 工具面**：`pre_tool_hook.py` 的 `MCP_WRITE_VERBS` / `_mcp_inner_tool` / `GK_MCP_WRITE_GATE` 负责写类归一与回退面；加载器 `scripts/gk_mcp_loader.py`（`verify`/`connect`/`health-only`/`sdk-info`）负责 manifest 声明与接线校验，按**符号面探测**适配不同 MCP SDK 版本（不按版本号猜）。

## 分支删除判定单源与主树写面闸（2026-12-23，对账 ECC-85CB0095D25E）

- **判定单源**：`scripts/gk_branch_guard.py`（`gk-branch-guard/1`）**复用** `gk_worktree_reclaim`
  的保护名单（精确 `master/main/trunk/develop` + `gk-pool/` 前缀）、`merge-base --is-ancestor`、
  `git cherry` 补丁等价，输出 `merged / patch_equiv / checked_out / safe / reason`。
  `apply-worktree --reclaim`、git-workflow `branch cleanup|status` 均委托该单源
  （`GIT_WORKFLOW_DELEGATE=gatekeeper`；未声明委托的裸 cleanup 由 hook 直接 BLOCK）。
- **dry-run 零写**：`gk_worktree_pool.sweep(apply=False)` 只列 `would_reclaim`，`reclaim` 透传
  `apply` ⟹ `--dry-run` 不再归档他人槽或回收租约（finding `ECC-E66942882BF3`）。
- **主树写面闸**：`_normalize_wrapped` 统一 `bash -c/-lc '…'` 载荷并剥未配对尾引号；
  `git branch/worktree/tag` 写形态与 `worktree prune/remove` 一律 BLOCK（`ECC-EF08E58BD3A3`）。
- **已知未修**：`.gatekeeper.state` 的 `worktree`/`branch` 逐键 last-writer-wins（跨会话混合归属，
  `ECC-CB6714E69884`）；git-workflow「备份分支引用」实现无效（`ECC-7B57A52D6B16`）。
