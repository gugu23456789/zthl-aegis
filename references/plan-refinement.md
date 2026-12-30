# 计划质询（Plan Refinement）—— 机制正本

> 本文件由 `scripts/gk_plan_refinement_doc.py` 从**活代码**生成，勿手改。
> 派生源：`gatekeeper-cli.sh`（命令面）、`scripts/subagent_runner.py`（协议与输出契约）、
> `scripts/gk_moa_aggregate.py`（失败模式表）。漂移检测：
> `python scripts/gk_plan_refinement_doc.py --check`。

## 0. 定位

计划质询是**语义侧（R 侧）**：CLI 入队 `3×K` 条臂 → 子代理按下面的流水线逐条质询 →
`moa-aggregate` 聚合 → `adjudicate` 裁决。**写侧机检**（结构/锚点/判据）在
`scripts/gk_plan_lint.py` 与 `references/plan-sdk.md`，两边不复制判据。

协议版本：**v2.2**（取自 `subagent_runner._PLAN_REFINEMENT_INSTRUCTIONS`）。

## 1. 命令面（取自 `cmd_plan_refinement`）

flag 清单（源码顺序）：`--task` · `--task-from-plan` · `--source-docs` · `--check-only` · `--tier` · `--arms-per-group` · `--arm-delta-base` · `--evidence-sharing` · `--web-evidence` · `--run` · `--no-aggregate` · `--chain` · `--aggregate-out` · `--adjudicate` · `--decision` · `--note` · `--list-pending` · `--acknowledge-injected`。

相位约束（取自 CLI 自身错误文案，违规即非零退出）：

- --no-aggregate/--aggregate-out/--chain 仅与 --run 同用
- --run 与 --adjudicate/--check-only/--list-pending 互斥（不同相位）
- --run 需要 --task 或 --task-from-plan
- --evidence-sharing 须为 L0|L1|L2|L3
- --evidence-sharing L1|L2|L3 需要 --web-evidence <json-file>
- --task-from-plan 需要可定位的 <PLAN>
- --task-from-plan 与 --task 互斥（工具生成 vs 人手拼串，禁双源）

## 2. 审查流水线（逐字取自实装提示词）

### 阶段0: 计划类型分类 (PlanningBench 30+ task types)

先判断计划属于哪种类型，不同类型审查重点不同:
- resource_allocation (资源分配): 约束紧密度最高，资源冲突是核心
- temporal (时序调度): 依赖链分析是关键，检查死锁/循环依赖
- path (路径规划): 最优性验证（是否有确定最优解）
- combinatorial (组合优化): 耦合约束检测
- constraint_sat (约束满足): 一致性检查
- multi_objective (多目标权衡): 优先级检查

输出: plan_type=<类型>

### 阶段1: 确定性检测 (PlanningBench Reward Determinacy)

判断计划的解空间性质:
- determinate (确定型): 有唯一最优解 → 约束检查可自动化
- well_specified (良指定型): 最优解范围可精确定义 → 部分自动化
- open (开放型): 多个可接受解 → 人类为主

依据: [ASSUMPTION] 数量越少、约束越明确 → 越接近 determinate

### 阶段2: F1-F7 约束-难度矩阵 (自适应难度)

难度级别根据以下因子自动调整:
- 约束紧密度: ASSUMPTION数/任务数 >0.5 → +1级
- 资源稀缺度: limited/scarce 标签数 ≥3 → +1级
- 目标冲突数: conflict 目标对数 ≥2 → +1级
- 子任务依赖深度: 依赖图最长路径 ≥5 → +1级

基础难度=basic(0) + 因子修正 → 最终难度。总分≥3 → 自动升级完整质询。

| 约束 | 基础 | 中等 | 困难 |
|:--|:--|:--|:--|
| F1 范围 | 任务属于本版本? | 任务间范围依赖? | 跨R范围蔓延? |
| F2 依赖 | 依赖真实? | 依赖可替代? | 依赖链断裂? |
| F3 验证 | 有命令输出证据? | 证据可复现? | 证据跨环境一致? |
| F4 设施 | 绕过已有组件? | 组件可用性? | 组件版本兼容? |
| F5 假设 | ASSUMPTION标记? | 有验证计划? | 已消解? |
| F6 回退 | 有回退策略? | 回退可执行? | 回退不影响其他? |
| F7 框架 | 框架约束存在? | 约束可变? | 变更影响? |

### 阶段3: 约束耦合检测 (PlanningBench Coupled Constraints)

F1-F7 独立检查漏掉了约束间矛盾。检查以下已知冲突对:
- F1↔F2: 范围暗示依赖但依赖链缺失
- F2↔F3: 依赖外部组件但该组件无验证方法
- F4↔F7: 绕过方案与框架约束自相矛盾
对每个冲突对输出: {"pair":"F1↔F2","status":"OK|COUPLED","analysis":"..."}

### 自动注入挑战

- 连续3个任务无 ASSUMPTION → 质疑
- 3+ 任务引自同一来源 → 质疑
- 所有风险标"低" → 质疑

## 3. 失败模式 F1–F7（单一事实源：`gk_moa_aggregate._F17`）

| 代号 | 名称 |
|:--|:--|
| F1 | 范围蔓延 |
| F2 | 伪依赖 |
| F3 | 假验证 |
| F4 | 绕过现有设施 |
| F5 | 过度假设 |
| F6 | 无回退 |
| F7 | 框架锁定 |

> 本表**不得在别处新增维度**；增删改只改 `_F17` 后重跑本生成器。

## 4. 评分维度（7 维，取自实装提示词）

| 维度 | 判据 |
|:--|:--|
| `scope` | 范围控制 — 每个任务有"属于本版本"的证据 |
| `evidence` | 证据链 — ≥80%任务有代码行号/日志/文档段落 |
| `assumptions` | 假设消解率 — ≥90% ASSUMPTION 已消解 |
| `recovery` | 回退 — 每个阶段有回退策略 |
| `references` | 参考完整性 — 每个参考有"为什么用"和"替代品" |
| `bias` | 偏差检测 — 7种失败模式无 SUSPECTED |
| `cost` | 成本 — 计划是否预估了 token/时间/人日成本 |

## 5. 输出契约

必需字段（runner 侧机检；缺失 → 重试 1 次 → 仍缺则 `verification.status=incomplete`）：

- `constraint_matrix`
- `verification_checklist`

顶层键（实装模板）：

```json
{
  "plan_type":"resource_allocation|temporal|path|combinatorial|constraint_sat|multi_objective",
  "determinacy":"determinate|well_specified|open",
  "adaptive_difficulty":{"base":"basic|medium|hard","factors":["约束紧密度+1",...],"final":"medium"},
  "f1_f7":{"F1":"ok|suspect|...","F2":"...","F3":"...","F4":"...","F5":"...","F6":"...","F7":"..."},
  "constraint_matrix":[
    {"constraint":"F1","level":"basic|medium|hard","check":"任务X属于R5.9++","status":"PASS|WARN|BLOCKED","evidence":"plan §3.2"}
  ],
  "coupled_constraints":[{"pair":"F1↔F2","status":"OK|COUPLED","analysis":"..."}],
  "verification_checklist":[
    {"task":"实现X","items":["guard-edit PASS","CTest通过"],"status":"PASS|WARN|BLOCKED"}
  ],
  "score":{"scope":0,"evidence":0,"assumptions":0,"recovery":0,"references":0,"bias":0,"cost":0},
  "conclusion":"...",
  "evidence":["<锚>",...],
  "challenges":["挑战1","挑战2"],
  "slashed":["可砍掉的任务"],"kept":["必须保留的任务"],
  "assertions":[{"id":1,"verdict":"support|refute|abstain","source":"https://...","quote":"<=200字原文片段","anchor":"URL §section"}]
}
```

键清单：`plan_type` · `determinacy` · `adaptive_difficulty` · `f1_f7` · `constraint_matrix` · `coupled_constraints` · `verification_checklist` · `score` · `conclusion` · `evidence` · `challenges` · `slashed` · `kept` · `assertions`。

## 6. 聚合与裁决

- 聚合入口：`gatekeeper-cli.sh moa-aggregate --batch <id>`（批内 `3×K` 臂；`batch_id` 由 CLI 计算）。
- 逐断言结构优先于散文：`assertions[]`（`assertion_id/verdict/source/quote/anchor`）。
- 人评：散文结论 → `finding from-prose` → `finding score` → `adjudicate`（页面不渲染 agent 分值）。
- 臂级标量分单源：模型自报 `overall_score`，缺省由 `seven_dim_score` 派生。

## 7. 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=plan-refinement（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `subagent_runner.py` · `gk_moa_aggregate.py` | `references/mechanism-registry.json` |
| 公开函数 | 86（subagent_runner 32 / moa_aggregate 54） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `plan-refinement` · `moa-aggregate` · `adjudicate` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_plan_refinement_doc.py` · `scripts/test_gk_moa_aggregate.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id plan-refinement` | 本闸自身 |
<!-- GK-MECH:END id=plan-refinement -->

## 8. 非目标

- 不替代写侧机检（`gk_plan_lint`）：R 侧只做语义质询与评分，不判 D1–D4 结构项。
- 不在文档里复制判据：本文件所有事实均由生成器从代码派生，手改会被 `--check` 判红。
- 不依赖仓外 `plan-refinement/SKILL.md`：该文件无 VCS，仅作历史参考，不构成单一事实源。
