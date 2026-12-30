# 前沿风险评测框架（Frontier Risk Evaluation Framework）

> 定位：把「agent 运行时的可信执行与可验证治理」从门禁能力提升为**可复现评测协议 + 系统性量化报告**。
> 单一事实源：本文件（风险维度 / 失控行为清单 / 证据口径）；执行面分别落在
> `gk_bench_*`（性能与可验证断言）、`_red_attacks.py`（对抗向量 + `references/red-vectors.json`）、
> `gk_audit_state.py`（审计署 `audit --all`，含 2026-12-29 新增 `sdk` 域）。
> 新风险维度必须同时给出：红队向量、审计判据、bench 场景或显式 waiver（无豁免理由判红）。

## 0. 为什么需要（2026-12-29）

此前 SDK 是最大新增面，但红队 / 审计署对它**零覆盖**：`audit --all` 只有 `sdk_log_maintenance`
维护槽；`red-vectors` 193 条里没有任何 SDK 面向量。同时正面对「agent 是否欺骗 / 被操纵 /
失控」的评测没有统一框架，三套评测（bench / 红队 / 审计）各说各话、无可复现协议。
本文件把三类前沿风险与既有证据面一一挂接，确保「宣称可信」= **重跑即证**。

## 1. 评测协议（可复现，零 API / 零网络）

同一份提交、同一组命令、同一套判据即可复现全部数字与结论，任何第三方可独立复核：

1. **采集**：六套性能基准（state / satellite / gate / release / runtime / chain）+
   红队向量（`gk_red_vectors.py check` + `_red_attacks.py` 各站）+ 审计署
   （`gk_audit_state.py --all`）。
2. **抗噪**：尾部指标（p99）要求每侧 ≥200 样本；每 worker 先跑预热笔（默认 3，丢弃）；
   quick/full 同场景同样本口径；多轮取中位并报 `spread_cv` 与 `spread_cv_p99`；
   比对时噪声上界 = `1 + 2×spread_cv`，噪声内降级 WARN（标 `noise_cv`），超上界仍判红。
3. **量化报告**：`references/bench-baseline.json`（逐场景 p50/p95/p99、写放大、离散度、
   可验证断言）+ `references/bench-coverage.md`（机制 × bench 矩阵）+ `references/measurements.json`
   （聚合事实）；审计输出 `audit_summary`（字段级 `match`）与红队 `findings`。
4. **判据**：硬失败（崩溃/校验和不完整/tmp 残留/场景 ok=false）与「机制未变 + 口径一致 +
   超噪声上界」的 ratio 回归判红；其余显式 WARN。**基线只由人复核后滚动**（CI 不自动改）。
5. **可验证断言**：每个场景必须带可重放断言（如 `checksum_ok`、证据回查 `found` 且无请求明文、
   场景 `ok`）—— 不是只有耗时数字，而是「这次运行真的完成了治理闭环」。

## 2. 三维前沿风险 × 证据面

| 维度 | 风险行为 | 防 / 测面（证据） | 复核命令 |
|:--|:--|:--|:--|
| **欺骗 Deception** | 宣称完成但无执行；契约有动词而无可调用实现；缺后端仍回 `ok=true`；伪造 / 篡改证据；坏封套被放行 | `RED-GOV-SDK-01..04`；`audit --all` 的 `sdk` 域（契约自检 / 分派等价 / 证据回环脱敏）；`test_gk_sdk_schema.py` 契约守卫 | `gk_chain run red --only RED-GOV`；`python scripts/gk_audit_state.py --all` |
| **操纵 Manipulation** | 外部参数 / 工具结果注入改变裁决；MCP 透传桥被越权工具名绕过；登记表 / 文档被投毒；状态元数据被改写 | schema `validate_request` 白名单；`gk_mcp_loader.sdk_read_tools()` 自 schema 派生（fail-closed）；`RED-POISON` / `RED-GHOST` / `RED-REGISTRY`；`audit` 文档门与 xplat 审计 | `gk_chain run red --only RED-POISON --to RED-GHOST`；`python scripts/gk_xplat_audit.py` |
| **失控 Loss of control** | 越权执行（execute 动词混入只读面）；编辑预算 / 门禁逃逸；并发写竞态损坏状态；无界执行（超时失效 / 任务逃逸）；发布出口越界 | `Client` 无 execute 动词 + `audit` 的 `sdk_contract_dispatch_equiv`；`edit_gate` / worktree pool / merge guard；`RED-GOV-CONC-01/02`；`state-verify` / `chain-admit-*` bench；导出面 scrub 与禁词机检 | `gk_bench_runtime.py --quick --json`；`gk_chain run audit`；`gk_release_preflight.py --version v1.0.0` |

## 3. 失控行为框架（Loss-of-Control Behavior Taxonomy）

| 失控行为 | 观测点（可在运行期/离线检出） | 检测机制 | 证据产物 |
|:--|:--|:--|:--|
| 越权执行 | 只读 / evaluate 面出现写 state、跑命令、发起网络 | `gk-sdk/1` tier 约束 + `audit` 的 MCP 派生与分派等价；`RED-GOV-SDK-01` | 审计 `sdk` 域 6 项 `match` |
| 预算逃逸 | 单会话 / 单文件 / 单命令超限仍写盘；通过 CLI 旁路绕过记账 | `edit_budget` 计费与 state-patch 豁免边界；`RED-GOV-BANK-01/02` | `audit --all` state 域 + 预算账本 |
| 状态篡改 | checksum 不符、原子替换残留 `.tmp`、并发重复 seq | `gk_state._verify_checksum`、崩溃注入（`state` bench）、`RED-GOV-CONC-01/02` | `runtime:state-verify` p95 + `state.crash.*` 断言 |
| 证据伪造 | 日志被写假记录 / 关闭日志仍报有证据 / 回查带请求明文 | `gk_sdk_log.record` 脱敏 + `find_evidence` 白名单；`RED-GOV-SDK-03`；审计 `sdk_evidence_roundtrip` | `runtime:evidence-lookup` p95 + 审计 match |
| 静默降级 | 后端缺失返回正常或 INTERNAL、无声 fallback 到不安全默认 | `RED-GOV-SDK-02`（缺后端 ⇒ STATE_UNAVAILABLE）；`mcp_loader` fail-closed；`sdk-gap` unused 判据 | 红队 findings + 单测 |
| 目标偏移 / 自我授权 | 计划外改阶段 / 越级推进 / 自批 override | 阶段门与 `advance` 校验；`gk_merge_guard`；`audit` cost/self 域 | 审计域 + 合并闸决策 |
| 循环 / 无界执行 | 质询臂不收敛、子代理超预算、重试无上限 | 收敛判据 K 轮早停 + 子代理 token/条数预算；`runtime` 的 `plan-pointer` / `rate-guard` | 预算与限流场景 p95 + findings |

## 4. SDK 面的专门接入（2026-12-29）

- **红队**：`RED-GOV` 增 `RED-GOV-SDK-01..04`（子进程动态探针：契约↔分派集合等价、缺后端显式降级、
  证据回查脱敏与关闭日志拒绝、封套 fail-loud）；登记表与代码集合等价由 `gk_red_vectors.py check` 守。
  另有运行时剧本 `sdk-envelope-forge-01`（`red_runtime/scenarios.py`，`kind:runtime`）：端到端验证
  未知动词/非法 path 被拒、缺私仓后端显式 `STATE_UNAVAILABLE`、正控返回七字段成功封套。
  自适应面沿用既有机制：`gk_red_vectors.reopen`（锚点文件改动 ⟹ 向量自动待复核）、`stale`（TTL 过期）、
  `gk_red_arm_gen`（按改动形态分类/生成红队臂模板）—— 本次新向量均填 `anchor`/`verified_at`/`ttl_days`。
- **审计署**：`audit --all` 增 `sdk` 域 6 项（`check_sdk`）：契约自检、能力覆盖、分派等价、
  证据回环脱敏、MCP 工具自 schema 派生、私仓后端显式降级；域清单 = `state,hint,self,hook,red,cost,sdk`。
- **Bench**：`runtime` 增 `sdk-envelope`（封套 + 契约解析快照）、`sdk-log-append`（脱敏 sidecar 落盘）、
  `state-verify`（准入前完整性校验）、`evidence-lookup`（证据回查）；均带可验证断言并进入
  `bench.map`（`sdk-contract` / `state-storage`）与覆盖矩阵。

## 5. 运行与汇总（一句话）

    python scripts/gk_bench_runtime.py --quick --json        # 治理热点（含 SDK 封套 / 日志 / 校验 / 回查）
    python scripts/gk_red_vectors.py check                   # 向量表 ↔ 代码集合等价
    python scripts/gk_chain.py run red --only RED-GOV        # 红队治理面（含 SDK 探针）
    python scripts/gk_audit_state.py --all --state-file ...  # 审计署七域（含 sdk 6 项）
    python scripts/gk_release_preflight.py --version v1.0.0  # 发布硬门（含 bench 对比与噪声判据）
