# 机制 × bench 覆盖矩阵（机器生成，勿手改）

> 生成：`python scripts/gk_mechanism_docs.py --write`；事实源 = `references/mechanism-registry.json` + `references/bench-baseline.json`。
> 判据：悬空 / 未声明 / 孤儿 = 红；机制入口自基线以来有改动 = WARN（bench 需复核）；`bench.reviews` 登记复核锚点后不再 WARN，锚点之后再有改动 WARN 复现。

| 机制 | bench 场景 | 状态 |
|:--|:--|:--|
| `sdk-contract` | `runtime:sdk-envelope`、`runtime:sdk-log-append`、`runtime:evidence-lookup` | 实覆盖 |
| `merge-gate` | `runtime:merge-guard`、`chain:chain-merge` | 实覆盖 |
| `worktree-pool` | `runtime:route-resolve`、`runtime:rate-guard` | 实覆盖 |
| `audit-lifecycle` | `chain:chain-admit-on`、`chain:chain-admit-off` | 实覆盖 |
| `release-pipeline` | `release:*`（2 场景） | 实覆盖 |
| `release-cadence` | — | waiver：节奏/日历判定，无性能面 |
| `hook-contract` | `runtime:plan-pointer` | 实覆盖 |
| `state-storage` | `state:*`（12 场景）、`satellite:*`（6 场景）、`runtime:state-verify` | 实覆盖 |
| `convergence-evaluator` | — | waiver：收敛判定为纯逻辑；CPU 对照由 chain:chain-review 间接代表，独立场景待补 |
| `credit-economy` | — | waiver：额度记账落在 state 写路径，成本由 state/gate 套件代表 |
| `red-guard` | — | waiver：红队守卫判定，无热路径 |
| `xspi-defense` | — | waiver：跨会话注入防御匹配为纯内存；匹配耗时场景待补 |
| `plan-writing-safety-net` | — | waiver：计划写入安全网（判定），无热路径 |
| `sdk-loop-layering` | — | waiver：SDK 分层契约，无热路径 |
| `plan-refinement` | — | waiver：计划质询流程（多臂 LLM 协作面），无稳定性能基线 |
| `project-review` | — | waiver：项目评审编排，无热路径 |
| `test-gate` | — | waiver：测试门耗时记在 test-gate-log → measurements.json，不进 bench 套件 |
| `state-write-path` | `gate:*`（10 场景） | 实覆盖 |
| `edit-gate` | — | waiver：编辑预算准入为纯内存判定；edit_budget 记账延迟场景待补 |
| `session-bus` | — | waiver：mail 落盘走同一 state 写路径（由 state 套件代表）；会话编排放场景待补 |
| `audit-depth` | — | waiver：审计深度扫描由审计序列/chain-review 覆盖，无独立性能面 |
| `red-vectors` | — | waiver：红队向量执行属测试门，非运行期热路径 |
| `moa-judgment` | — | waiver：MoA 聚合判定为离线批处理，无稳定基线 |
| `self-check` | — | waiver：环境自检按需触发，无热路径 |
| `doc-consistency` | — | waiver：文档一致性检查由 CI/审计跑，非运行期 |
| `measure-collect` | — | waiver：测量汇总器（消费 bench 基线与 test-gate 日志），本身不是被测量机制 |
| `sdk-gap` | — | waiver：SDK 差距清单生成，离线 |
| `xplat-audit` | — | waiver：静态一致性审计（AST 只读）：不测自己；验收面 = 自身单测 + `--sync` 的 check:xplat 复检 |
| `bench-chain` | — | waiver：bench 基础设施自身（采集/对比工具），不测自己 |
| `supply-verify` | — | waiver：三方物离线取证/静态体检工具（L0 哈希比对、L1 静态体检、L2 外部查询骨架）：按需触发，无运行期热路径与性能面（2026-12-31） |
| `crypto-agility` | — | waiver：加密敏捷层（签名算法提供者注册表 + 生命周期数据表）：纯内存查表，无运行期热路径与性能面（2026-12-31） |

## 基线场景认领（41 / 42）

- `state`：12 场景
- `satellite`：6 场景
- `gate`：10 场景
- `release`：2 场景
- `runtime`：8 场景
- `chain`：4 场景

## 未认领

（无）

## 待复核（机制入口自基线以来有改动）

（无）

## 已复核（`bench.reviews` 锚点，0）

（无）
