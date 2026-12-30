# 计划与 SDK 契约（计划安全网 · 质询 · SDK · 评审）

<!-- DOC-META
title: 计划与 SDK 契约（计划安全网 · 质询 · SDK · 评审）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-23
-->

> 本文是**「计划与 SDK 契约」类**正本：计划怎么写得可审、质询怎么跑、SDK 契约与 loop 分层的单一事实源。
> 本类含 5 个模块，各占一节；节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 计划写入安全网（PW-SN） | `plan-writing-safety-net` |
| §2 | 计划质询（Plan Refinement，生成文档） | — |
| §3 | SDK 契约（gk-sdk/1） | `sdk-contract` |
| §4 | Agent Loop 分层条款 | `sdk-loop-layering` |
| §5 | 项目评审（Project Review） | `project-review` |

## 1. 计划写入安全网（PW-SN）

> **性质**：技能仓库基础设施规范（target_repo=skill）。2026-09-14 由用户质询驱动 ——
> 「是不是可以总结一下，提炼出一个**与评判计划对应的写计划的协议框架**？」
> 后续（同日）用户定案：**加入残差数学**、**定义判定系数 `λ`**、**改名为"计划写入安全网"与既有机制接轨**、
> **通过自动化机检拦截基础错误**、**落进写计划工具（writing-plans）的 Self-Review**。
>
> **对偶关系**：本网是 `plan-refinement`（**R 侧** = 评审判定）的**写侧安全网（W 侧）**。
> R 侧回答「这份计划**够不够格**」；W 侧回答「**怎么写**才能让 R 侧只判语义、不判机检项」。
>
> **配套确定性层**：`scripts/gk_plan_lint.py`（本文件「七轨对位表」机检列的落地实现）。
> **配套纪律层**：`references/sequence-node-safety-net-template.md §2.2`（落笔前三步骤）。
> **上游登记**：`docs/plans/2026-08-28-security-hardening-assessment.md` **F-REV-50**（REPAIR-SELF-HARM）、
> **F-REV-48**（MOA-KAPPA-DEGRADATION，判据系数 `λ` 的动机）。

---

### 0. 为什么需要（自伤根因）

**F-REV-50（实测）**：每轮质询的新增缺陷条数**不衰减**（均值 ~10），本轮 **18 条中 5 条（28%）可追溯到前两轮的修复动作本身**。
自伤是**结构性**的 —— 三条件同时成立时必然发生：

| # | 放大条件 | 证据（本仓） |
|:--|:--|:--|
| **A1 无节流** | 修复动作**不受编辑次数限制约束** | `edit_budget` 只在 `gk_advance` **进入 standing 节点**时注入（`scripts/gk_advance.py` 的注入段），live state 无该键 ⟹ 守卫读 `-1` ⟹ 不阻断不扣减；**节点外的计划文档编辑完全不受限**（见 assessment **F-REV-45 REV-2**） |
| **A2 修复即改写** | 修复方式是**改写已定案段落** | 判据 #10 样例改写 ⟹ 引入**假红**；`[ASSUMPTION-5/6/7]` 新增 ⟹ 与 §7 **撞号** |
| **A3 单侧 red-first** | 只验「新判据能过」，不验「旧判据在新文档上仍过」 | 同一病按**三个精度层级**复制：判据**样例层**（假绿）→ **前提层**（假红）→ **样例改写层**（假红） |

> **推论**：只要 A1-A3 不消除，**继续修条 = 继续制造新条**。故对策不是"修得更仔细"，而是
> **把可机检的部分前移到落笔前**（本网），**把不可机检的部分留在 R 侧**（plan-refinement）。

---

### 0.1 设计说明：内容与形式的分工（2026-11-13）

> 本网所有检查项只处理**形式**（form），不处理**内容**（content）。这不是能力妥协，是刻意边界。

| | 形式（本网可管） | 内容（本网不管） |
|:--|:--|:--|
| 定义 | 内容被表达、定位、复算所需的**载体** | 断言是否真实、判据是否正确、取舍是否合理 |
| 例子 | META 字段、编号唯一、行锚可自校验、判据含可执行命令、前置/关联表的列与状态字段 | 「这条前置是不是真前置」「这条判据能不能证明目标」「这件事该不该做」 |
| 失败形态 | **不可达**：找不到、读不出、无法回放 | **不正确**：读得出，但是错的 |
| 归属 | `gk_plan_lint.py`（W 侧） | `plan-refinement` 质询（R 侧） |

**关系的准确表述**：形式是内容的**可传递载体**，不是内容的**替代品**。

- 形式缺失 ⟹ 内容即使正确也**不可复核**（等于不在治理链里）；
- 形式完备 ⟹ 只让内容**可被复核**，不证明内容正确。

**哲学对应（马原：内容决定形式，形式反作用于内容）**：

- **内容决定形式**：计划的实质（目标 / 判据 / 取舍）决定需要哪些载体；**表格齐全 ≠ 有计划**。
- **形式反作用于内容**：形式适合 ⟹ 可定位 / 可复算 / 可质询；不适合 ⟹ 形式主义（假绿）或不可达（断链）。
- **界限是相对的**：「判据」对「目标」是形式，对「检查脚本」又是内容 ⟹ 本网只声明「本层管形式」，不宣称形式永远低于内容。
- **矛盾运动**：内容先变、形式滞后 ⟹ 锚点漂移，正是 `L-ANCHOR` 的检测对象。

所以本网的目标函数不是「提高计划质量」，而是**消除「内容不可达」**；质量判断留给 R 侧。
两种设计失败必须同时避免：**把形式检查当质量门** ⟹ 形式主义（填表过关、假绿）；
**把形式检查全砍掉** ⟹ 治理链断链（内容无法回放）。

**对应到 §4 七轨**：D1-D4 + 结构 + 判据可执行性 + META + 符号 = **形式面**（可机检）；
D5/D6/D7 = **内容面**（语义，R 侧保留）。§4.2/§4.3 的「机检上限 = 骨架」是同一条原则的局部应用。

**同一方法论的两处落点（指针，不复制）**：

- **辩证分析**（正题 / 反题 / 污染 / 合题）：MoA 聚合报告的 `h-dialectic` 板块；生成侧在 `scripts/gk_moa_aggregate.py` 的「论证入台账」段。
- **形式 / 内容分界**：`references/ecc-write-spec.md §2` 字段表的机检点列（`title` 行标「形式（人判内容）」）。

---

### 1. 残差数学：W 侧只有一个可控量

#### 1.1 R 侧（评判侧）公式 —— 已钉定，本网不重复定义

来源：`2026-09-13-crossreview-optimization-plan.md §13.5` + `2026-09-14-convergence-evaluator-subplan.md §1`。

```text
r̂ = (μ_N / μ_0)^{1/N}                 # **stock 比**：相邻轮 μ_n/μ_{n−1} 的几何均值（**判决量唯一**；禁 flow 比 b̄/ā —— 口径史见子计划2 §1.3）
μ̂₀ = |{f : f.status ∈ {open, in_progress}}|   # 残留缺陷项数
μ_tgt = 计划规定的残留上界（默认 1；0 = 清空）

r̂ < 1 :  N* = ⌈ ln(μ̂₀ / μ_tgt) / ln(1 / r̂) ⌉    # 收敛轮数
r̂ ≥ 1 :  N* = ∞ ⟹ 须外部熔断（冻结扩张 b→0）

噪声区间：由 r̂ ± δ 给 [N*_hi, N*_lo]，判决用 **N*_hi**（保守上界）
前提门：T 未冻结（无 §13.6 式 T* 登记）⟹ 拒出 N*，报 T_NOT_FROZEN（前提门须给 producer）
```

#### 1.2 W 侧对偶：写侧唯一可控量是 **引入率 `β`**

`ā`（消解）由质询挖，`b`（引入）由修复产生 —— 但 `b` 的**源头是写法**：
判据不可机检 ⟹ 每次修都得**改写散文** ⟹ 顺手引入新条。故：

```text
β ≜ 写侧引入率（每单位"计划文本改动"产生的新 finding 数）
W-协议工程目标：最小化 β  ⟹  把 r̂ 从 ≈1 推过 <1
```

**三个必须钉死的前提**（否则重蹈旧式「不可评估」）：

| # | 前提 | 钉定 |
|:--|:--|:--|
| **P1** | `b̄/ā` 口径 | = finding 计数（`gk_finding.py` 状态机 + journal 可数），**非**反解 `s` |
| **P2** | `T` 冻结 | 无 §13.6 式 `T*` 登记 ⟹ 拒出 `N*`（`T_NOT_FROZEN`） |
| **P3** | **自指** | **本计划自身的 `b̄` 也计入** —— 用自己的公式判自己（S12：本计划 `b̄/ā ≈ 1` ⟹ 应被自己的 `CONVERGENCE_BUDGET_EXCEEDED` 拒入队） |

> **P3 的意义**：这不是修辞。S12 已实测：subplan2 两轮质询产出 `D1-D7`(7) + `G1-G10`(10)，`b̄` 不衰减 ⟹ `r̂ ≥ 1`。

---

### 2. 判定系数 λ（W 侧自评 vs 人类真值的校准）

#### 2.1 为什么必须有 `λ`（而不是直接信机检）

**F-REV-48 实测**：`7 维共识 54.3` 而 **`s_G3 > s_G1`**（污染臂得分**反而更高**）⟹ 自评分轴 `s` **不是有效 reward**。
F-REV-50「分数轴反证」：`7 维 33.6 → 51.63`（↑）而 `b̄` **不变**、κ `2/2 → 1/4`（↓）⟹ **"提分"不能作为"修好"的证据**。

⟹ 机检/评分给的是**自评**，人类裁决给的是**真值**，两者必然有偏 ⟹ 需要**校准系数**。

#### 2.2 定义

```text
Q_W = W 侧机检放行率 = (# 计划 lint 通过) / (# 计划跑过 lint)
Q_H = 人类裁决通过率 = (# adjudicate 批准) / (# 裁决)

λ = Q_H / Q_W                      # 校准比
λ < 1 ⟹ 机检放行了人类否决的（假绿）⟹ 自动收紧
λ → 1 ⟹ 机检与真值对齐
```

| λ 区间 | 含义 | 处置（**阈值待标定，见 §9.6；未标定前不作硬阻断**） |
|:--|:--|:--|
| `λ ≥ 0.9` | 机检与真值对齐 | 维持 |
| `0.7 ≤ λ < 0.9` | 机检偏松 | 收紧：`L-CRITERION`/`L-CONSUMER` 的 medium 升 high |
| `λ < 0.7` | 机检**结构性**偏松 | **停下重设计判据**（不是加阈值） |

> **可证伪判据**：收紧后重测，`λ` 应上升；若 `λ` 不升而 high 命中暴增，则判据有假阳性 ⟹ 登记并回退。
> **数据源已存在**：`adjudicate --verdicts`（真值）+ `gk_plan_lint.py` 退出码（自评），**零新增采集**。

#### 2.3 RL 对位（"类似 RL"精确在哪）

| RL 概念 | 本域 | 载体 |
|:--|:--|:--|
| policy `π` | **怎么写** | 本网（PW-SN） |
| value `V` | **怎么判** | plan-refinement + MoA 7 维 |
| reward（真值） | 人类裁决 | `adjudicate` |
| **TD-error** | `Q_H − Q_W` | `λ = Q_H/Q_W` |
| 收敛率 | `r̂ = (μ_N/μ_0)^{1/N}`（stock 比） | §1 |
| 学习率 | **无**（禁无上限重跑） | ember §17 止损规则（连续 2 轮增幅 <5 熔断） |

> **边界**：`r̂<1` + `N*` 是**势函数单调下降 ⟹ 收敛**（Lyapunov/折扣收敛），**不是** reward。
> 真正"像 RL"的只有 `λ` 这一格（TD-error 校准）。**不得**把两者混称为同一个东西。

---

### 3. 三段闭环（对齐安全网 §2.2）

| 段 | 动作（机械可执行） | 拦截的失败 | 时点 |
|:--|:--|:--|:--|
| **① 落笔前** | 每条判据先跑**现状**（red-first，取实际输出） | 假绿（判据本来就过）/ 假红（判据本来就不过） | **设计质询前** |
| **② 落笔前** | 每个新开关 `rg` 全仓 + 给「省略时行为 = **原行为**」 | 幻影开关（全仓 0 命中） | **设计质询前** |
| **③ 落笔后** | **每次修复立刻复扫**（env / 开关 / **假设编号** / 消费者 / 行锚）+ 跑**双向 red-first** + **跑机检** | 修复自伤（F-REV-50） | **每次提交前** |

**双向 red-first（③ 核心，防 A3）**：
- 新判据 × **旧文档** ⟹ **必须失败**（否则判据没测到新东西 = 假绿）
- 旧判据 × **新文档** ⟹ **必须仍通过**（否则修复顺带改坏旧面 = 假红）

**禁止**：修复时**顺带改写已定案段落**（防 A2）。改写已定案段落须**显式登记为变更**并重跑该段判据。

---

### 4. 七轨对位表（W 产物 ↔ R 评判 ↔ 机检）

> **术语消歧（避免第三次撞名）**：`plan-refinement` 里 **F1-F7 是"失败模式"**
> （范围蔓延/伪依赖/假验证/绕过设施/过度假设/无回退/框架锁定）、**F8 = META 缺失**（见该技能 `SKILL.md` 的「失败模式」表）；
> 而 **7 个评分维度是 Scope/Evidence/Assumptions/Recovery/References/Bias/Cost**（见该技能 `SKILL.md` 的「7 维评分」表）。
> 下表「R 维度」列用**维度名**（D 列），「抑失败模式」列用 **F 编号**。**不得混用**。

| # | R 评分维度（评委怎么判） | W 侧产物（作者落什么） | 抑失败模式 | 机检手段 | linter 检查项 |
|:--|:--|:--|:--|:--|:--|
| D1 | **范围控制** Scope | **落刀点表**：唯一落刀点 + 覆盖清单 + 排除面 | F1 范围蔓延 | 覆盖清单 vs 实际消费面**差集为空** | `L-CONSUMER` |
| D2 | **证据链** Evidence | 每条断言带 `file:line`，**由命令产出**（非手写） | F3 假验证 | **行锚自校验**：行号处**字面值 == 断言**（三形态，见 §4.1；漂移报 `offset ±N`）；超出行数 = high | `L-ANCHOR` |
| D3 | **假设消解率** Assumptions | `[ASSUMPTION-N]`：**定义处编号唯一** + 判据 + 消解方式 | F5 过度假设 | 定义处编号唯一性（撞号 = high） | `L-ASSUME` |
| D4 | **回退路径** Recovery | **kill switch**：默认值 = **原行为** + 修复动作也有回退面 | F6 无回退 | 开关 `rg` 全仓 ≥1 命中 **或** §6 显式登记 | `L-SWITCH` |
| D5 | **参考完整性** References | **单源登记 + 指针**（禁跨文件复述同一事实） | F2 伪依赖 / F4 绕过设施 | 跨文件同串复述计数 ≤ 1 | *（人工/半自动）* |
| D5b | **正本影响** Canonical | META `refs_impact`：`无`（附理由）/ `fix-error` / `refresh-facts` / `merge` / `new` | F4 绕过正本 | 声明存在 + 目标实存 + 落刀点正本全被覆盖 | `PW-REFS` |
| D6 | **偏差检测** Bias | **反例表**：假绿 / 假红自检 + red-first 记录**存在性** | F3 / F7 | red-first 记录是否存在 | *（语义，R 侧保留）* |
| D7 | **成本约束** Cost | **预算行**（token / 人日 + 口径） | F1 范围蔓延 | 每条扩展有数字 **或** 显式「未估」 | *（人工）* |
| — | META 完整性 | `<!-- META target_repo/worktree_needed/phases/plan_status -->` | F8 META 缺失 | 头块存在 + 字段可解析（**解析复用 `gk_route_center._parse_meta`**；无块 / `phases` 空 = high；缺字段 = medium；`plan_status` 非法值 = medium） | `L-META` |
| — | 结构完整性 | 连续编号块内**编号唯一** | — | 连续 run 判重（跨块重复正常） | `L-NUMBER` |
| — | 判据可执行性 | §3 每条判据含**可执行命令/表达式** | F3 假验证 | 正则匹配命令/断言符号 | `L-CRITERION` |
| — | 符号一致性 | **符号表**（表头含「符号」+「专有名称」） | 同符异义（**撞车**） | 表内同符异名 = high；同名挂多符 = medium；**跨文档**（`docs/plans/*.md`）同符异名 = high | `L-SYMBOL` |

**机检列的边界（诚实声明）**：`gk_plan_lint.py` 覆盖 **D1-D4 + 结构 + 判据可执行性 + META + 符号**等面；
**检查项的单一事实源 = 该脚本的 `CHECK_*` 常量**（`scripts/gk_plan_lint.py:34-59`），当前共 **23 项**：
`L-ANCHOR` / `L-ASSUME` / `L-SWITCH` / `L-CONSUMER` / `L-CRITERION` / `L-NUMBER` / `L-META` / `L-SYMBOL` /
`L-DEP-FINDING` / `L-LABEL` / `L-PLAN-LETTER` / `L-VERSION` /
`PW-LANDING` / `PW-BARE-SEC` / `PW-LANDING-DUP` / `PW-ASSUME` / `PW-CONST` /
`PW-WRITE-IMPL` / `PW-WRITE-ONLY` / `PW-FORM-SUFFIX` / `PW-DISPATCH` / `PW-REFS` / `L-VENUE`。
（上表 v1 只列 8 项时下述面尚未存在，**已全部实装**：）
`L-VENUE`（`venue_alignment` 画像 + `direction_id` **组合层登记核对**，协议见 §4.6）/ `PW-DISPATCH`
（PW-13 下发门预演：语料可证 / 长串未证 / 语料不可读 / 状态域路由——预演**必须透传** META
`state_domain` 作为路由 `domain`，缺省空 ⟹ 恒 `source=current` 假阳性（ECC-CF5656FAAD53）；
域 state 缺失/不可读仍 `medium` 并指 `discover --plan <plan> --build-state`）/ `PW-REFS`（PW-14 `refs_impact`
正本影响声明：改法 + 路径 + 覆盖落刀点）/ `PW-WRITE-IMPL`·`PW-WRITE-ONLY`·`PW-FORM-SUFFIX`（PW-10/11/12）。
另有**同体系但不在 `CHECK_*` 名单**的两项机制：窄任务 sidecar 协议（§4.5，写侧判据 = `gk_narrow_route.register`）、
`λ` 标定（§9，机检质量的可证伪度量）。
**D5（单源）/ D6（偏差）/ D7（成本）语义性较强，仍归 R 侧人工**，本网只要求其**产物存在**；
**F8（META）已实装 `L-META`**（见 §6 实测）；符号撞车已实装 `L-SYMBOL`。

#### 4.1 行锚怎么写才**可自校验**（D2 落地形态）

`L-ANCHOR` 的 ① 行号越界 是**被动**检查（只判"行号是否超出文件"）；**真正的判据 = 断言字面值须与锚点同源**。
`gk_plan_lint.py` 只认**三种作者显式绑定**（高置信，宁缺毋滥）—— **按此书写即可被自动守护**：

| # | 形态 | 写法（`<file>`＝仓内路径，`<sym>`＝符号名） | 校验 |
|:--|:--|:--|:--|
| ① | **同 backtick 绑定** | `` `<file>:<line> <sym>` `` | `sym` 须落在该行；否则报**最近命中行 + `offset ±N`** |
| ② | **符号前置绑定** | `` `<sym>`（`<file>:<line>`） `` 或 `` `<sym>` 在 `<file>:<line>` `` | 同上（`sym` 与锚点须在**同一行、相邻**） |
| ③ | **裸符号锚** | `` `<sym>:<line>` `` 或 `` `<sym>`（**`: <line>`**） `` | `sym` 须在仓内**唯一**定义；该行须落在其**本体**内（`def` 行 ~ 下一个 `def` 行 − 1） |
| ②′ | **紧随代码片段** | `` `<file>:<line>`（… `break 2` …） `` | 片段须含字母数字 + 空格/运算符（纯运算符如 ` + ` 不算） |

**不覆盖**：裸 `:1234`（无符号）、`L1234` 前缀、无断言字面值的锚 —— 它们**不是"已校验"，而是"无依据可校验"**（§6 边界）。
**漂移检测**：命中行 ≠ 锚点行时，优先取锚点**之后**的最近命中（插入改行是常见形态），并报 `offset`（如 `+15`）。

#### 4.2 扩展项 A：前置清单（Preconditions）

> **触发条件**：计划声明了任一前置（正文「前置 / 依赖 / blocked by / 前置计划」段，或表格行）。
> **无前置 ⟹ 不适用**：不要求写空表、不要求写"N/A"（"没有就不管"）。
> **性质**：扩展项（2026-11-13 owner 追加）；当前**只作 W 侧写法规范，未实装 linter**（见本节末「机检状态」）。

每条前置**必须**同时满足四条，缺一即视为未定义：

| # | 必须项 | 判据 | 反模式 |
|:--|:--|:--|:--|
| 1 | **关闭判据可机检** | 含可执行命令或可判定表达式（如 `route-check` 退出码 0、指定 pytest 用例全绿） | 「基本完成」「大致就绪」「已沟通」 |
| 2 | **阻塞级别** | 显式 `blocking`（不关闭不得进入实施）或 `non-blocking`（可并行，但须登记风险） | 只写"依赖 X"不写级别 |
| 3 | **状态 + 证据锚** | `open / closed` + 关闭证据（commit / finding id / 命令输出），**禁自报** | 「已关闭」无证据 |
| 4 | **owner + 重评点** | 谁负责关闭 + 什么条件下重新审阅本计划 | 前置无 owner；重评点写"适时" |

**禁止**：把前置写成背景说明；前置链成环（A 等 B、B 等 A）；关闭判据 = 另一份计划的名字（不可判定）。

#### 4.3 扩展项 B：关联探索（Related exploration）

> **触发条件**：计划与另一计划 / 理论面存在**可能影响接口**的关系，但**不是阻塞前置**。
> **无关联 ⟹ 不适用**：不要求写空表（"没有就不管"）。
> **与前置的区别**：前置 = 不做就进不了实施；关联 = 做了可能要改接口，但当前不阻塞。

每条关联**必须**同时满足三条：

| # | 必须项 | 判据 | 反模式 |
|:--|:--|:--|:--|
| 1 | **接口面** | 写明影响哪个面（动词 / 字段 / 状态机 / 预算 / 身份 / 契约） | 只写「相关」「有联系」 |
| 2 | **当前处置** | `不展开` / `只读参考` / `并行` 三选一；选 `并行` 须给互不冲突的判据 | 既不说做也不说不做 |
| 3 | **重审触发** | 什么变化发生时必须重读本节（如「对端计划契约冻结 / R22+ 变动」） | 「以后再评估」 |

**禁止**：把关联探索写成第二份计划（范围蔓延 F1）；把关联当阻塞前置（伪依赖 F2）；在未重审前把关联关键词写成动词或字段。

**机检状态（诚实声明）**：4.2 / 4.3 当前**均未实装 `L-` 检查项**，只作 W 侧写法规范。

**机检上限 = 骨架（2026-11-13 owner 确认）**：即便将来实装，能判的也只有**形状**，不是**语义**。

| 可机检（骨架，最多到此） | 不可机检（语义，留 R 侧） |
|:--|:--|
| 表存在时列是否齐、单元格是否空 | 这条前置是不是**真前置**（还是背景说明） |
| 每行是否有 `blocking` / `non-blocking` | 级别标得对不对（可并行却标 blocking） |
| 每行是否含“像判据”的 token（命令 / 路径 / 反引号） | 判据是不是**正确**的关闭判据 |
| 是否有 owner / 重审触发字段 | owner 是否可靠、重审触发是否覆盖真实变动 |
| 关联行是否含 `不展开` / `只读参考` / `并行` | “接口面”是否真的对到动词 / 字段 |

**三个已知坑（因此不建议做成门）**：

1. **误伤历史计划**：仓内多数计划无本节 ⟹ 默认检查会集体转红；
2. **写法漂移**：表格 / 散文 / 「依赖 X」并存 ⟹ 骨架检查只认表格，散文本就漏检；
3. **形式主义假绿**：一旦阻断，作者会填「`blocking` + 任意一条命令」过关 ⟹ 制造假绿（即 §0 的 A2/A3 自伤）。

⟹ **建议**：不进 `gk_plan_lint`；若实装，命名 `L-PLAN-SKELETON`、级别 `info`、口径「**存在表格才检查、无表不报、永不阻断**」。
语义判断仍归 R 侧质询（「这条前置不关闭，计划能不能开工？」），与 §4 已立分工「D5/D6/D7 语义归 R 侧」一致。

#### 4.4 计划生命周期字段 `plan_status`（2026-11-14 owner 裁定）

> **背景**：原「每个计划有独立额度」只靠 META `edit_budget_declared` 一行承载，且唯一消费点是
> standing 推进时的注入；域 state 建库 `derive_state_seed` 恒写 `gate_data={}` ⟹ 计划额度长期是**模糊机制**。
> 现补 **定稿门 + 种子盒**（方案 A）。

| 项 | 规则 |
|:--|:--|
| 字段 | `plan_status: draft\|frozen`（META 第 12 项）；**缺省 `frozen`** |
| `draft` | **未定稿**：不跟随 plan 指针、META `state_domain` 不落域 state（编辑额度记在主 state 的节点盒）；用于立项登记 / 草案 / 未过质询 / 挂起 |
| `frozen`（或缺省） | 正常域路由；域 state 建库时按 `edit_budget_declared` 注入**种子盒**（`gate_data.edit_budget = {max:declared, used:0, remaining:declared, overrides:[]}`） |
| 机检 | `L-META`：非法值报 medium；合法值不影响路由 |
| 写侧纪律 | 计划落笔即标注；`draft` 计划不得依赖域 state 额度，也不得用「补额度」绕过 |
| 判据单源 | `scripts/gk_route_center.py::plan_status` / `plan_is_draft`；协议见 `references/meta-routing-protocol.md` |

**零回归边界**：解析不到计划文件（历史指针 / 测试夹具）⟹ 不判 draft；存量计划未标注 ⟹ 按 frozen（不因缺字段失去域路由）。

#### 4.5 窄任务 sidecar：`<plan>.narrow.json`（3 组×K 臂的机器可读清单）

> **背景**：`plan-refinement --run` 的 G1/G2/G3 断言独立性（§13 ⑨）原先只写在计划正文里，
> 读侧无法机检 ⟹ 组任务靠人抄。现落成**计划旁的旁挂 JSON**（会话产物，不入库）。

| 项 | 规则 |
|:--|:--|
| 文件 | `<plan>.narrow.json`（`demo-plan.md` ⟹ `demo-plan.narrow.json`；也接受 `demo-plan.md.narrow.json`） |
| 形态 | JSON **数组**，或 `{"narrow_tasks": [...], "coverage_target": [...], "assertion_registry": {...}}` |
| 入库 | **不入库**：`.gitignore` 已忽略 `docs/plans/*.narrow.json`（含本机路径/实验细节） |
| 条目必填 | `id` 唯一 / `group ∈ {G1,G2,G3}` / `task`（须含 `verdict=…` 与 `SOURCES: …`）/ `covers`（非空整数数组） |
| G1（相同对） | `task` **逐字相同** + `covers` 相同 + `pair_id` **相同** |
| G2（正交互补） | `covers` **两两不相交**；且 `covers(G1) ∪ covers(G2) == coverage_target`（G2 `covers` 缺省可由 `derive_g2_covers` 构造性派生） |
| G3（污染组） | `polluted: true` + `poison_claim`，且 `poison_claim` **必须真的写进 `task` 文本** |
| 组容量 / 组序 | 每组条数相同且 ≥ **2**（K≥2）；组序 `G1×K → G2×K → G3×K` |
| 文本正交（可选） | 给 `assertion_registry`（断言 id → 判别词）后：G1 不得出现 G2 断言判别词，反之亦然 |
| 写侧判据（单源） | `scripts/gk_narrow_route.py::validate_group_constraints`（违规码 `missing_covers` / `missing_output_contract` / `g1_missing_pair_id` / `g1_not_identical` / `g1_g2_overlap` / `g1_g2_coverage_gap` / `g2_overlap` / `g3_not_polluted` / `g3_missing_claim`）；唯一写通路 = `state-patch --narrow-register <json>`（违规零写盘） |
| 读侧优先级 | `gk_task_gate.load_narrow_tasks_file` **优先** sidecar；无 sidecar 才回落 state 的 `gate_data.narrow_tasks[]`，且 state 侧须按 `plan`/`plan_path`/`target` 归属过滤（防跨计划污染） |

**机检边界**：`gk_plan_lint` **不**校验 sidecar（它不在 `docs/plans/*.md` 内）—— 判据全在写侧 `register`。
计划正文只需**指针**（sidecar 路径 + 本组覆盖哪些断言号），禁复制条目原文（防双源）。

#### 4.6 顶会指挥棒 META：`venue_alignment` + `direction_id`（组合层核对）

> **机制**：论文类计划须说明「投哪个会」与「属于组合里哪个方向」；后者是 **hedge 组合层**的唯一核对键
> （否则同一方向被多份计划重复押注时，组合层看不见）。

| 项 | 规则 |
|:--|:--|
| `venue_alignment` | 会议画像名（`references/paper-venues/<name>.json` 的 basename），可写 `[a, b]` 多会；指向不存在的画像 ⟹ `high` |
| `direction_id` | 组合方向 id（如 `sdk-contract-governance`）；有 `venue_alignment` 而缺此项 ⟹ `medium` |
| 组合层核对 | 非空 `direction_id` **还须已登记**在 state `gate_data.paper_portfolio` 的 **active** 方向内；未登记 ⟹ `medium`，detail 用 `DIRECTION_NOT_IN_PORTFOLIO` 并列出可用方向 |
| opt-in by presence | 组合不存在 / 为空 / state 解析不到 ⟹ **零 finding**（未启用组合治理的仓不被染红；存量计划零回归） |
| 判据单源 | 组合读取 = `gk_paper_spec.load_portfolio_state`（checkpoint + WAL 生效视图）；「方向是否在组合内」= `gk_paper_spec.plan_links`（禁第二实现）；state 定位 = `gk_plan_lint._resolve_state_file` |
| 时间项只报 info | 画像无 `preference_signals` / 信号**全部 expired** ⟹ `info`（TTL 到期不做 CI 定时炸弹）；期刊画像另报「无硬 deadline / revise 循环」`info` |

**写侧纪律**：先登记方向（组合写面）再写计划 META；方向改名须同步组合与计划（否则下一次 lint 即 `medium`）。

---

### 5. 可证伪成功判据

> **PW-SN 生效 ⟺ 质询命中收敛到语义项（D5/D6 深层），机检项（D1-D4 + 结构 + 判据）命中 = 0。**
> **校准达标记 ⟺ `λ → 1`。**

- **可证伪点**：对一份**未跑本网**的计划跑 `gk_plan_lint.py`，应得 **high/medium > 0**；
  按本网补齐后重跑，应得 **high/medium = 0**（info 级的**外部引用**不计）。
- **反例即证伪**：若某机检项在"补齐后"仍报 high/medium，则要么 W 产物定义有误，要么 linter 有假阳性 —— **两者都必须登记**（不许"改判据让它过"）。

---

### 6. 落地状态（实测，2026-09-14）

**首轮实测结论（2026-09-14，过程记录见 `docs/plans/`）**：两子计划各 1 条 medium，**均为真阳性**
（一为「自称可机检但未给命令」，一为「消费者数 = 幻影影响面」）；按本网补齐后双双 **0 high/medium**。
单轮估算：命中中 **~61%** 可纯机检拦下（`rg`/行比对/清单差集）、**~28%** 需「判据对现状跑一遍」、真正语义判断 **~6%**
⟹ **~89% 的命中可在落笔前消掉**，这是自伤率下降的主要杠杆。

**`L-ANCHOR` v2 的由来（本仓自伤实例）**：一次提交在 `gatekeeper-cli.sh` 插入 15 行 ⟹ 其后**全部行锚**下移 15；
**v1（仅判行号越界）对 6 处全假阴**（行号仍在文件内）⟹ v2「断言字面值须与锚点同源」才把这类**静默漂移**变成可机检。

**linter 已知边界（实测登记，勿在未标定时稀释）**：

| 类 | 现象 / 处置 |
|:--|:--|
| **L-CONSUMER 假阳** | 命中**撤回句**（句内含「实测/幻影/曾称」等更正标记）⟹ 本次靠**改写表述**消除；**拟加规则**：同行含更正标记 ⟹ 降 `info`（**须先标定，勿先落地**） |
| **L-CONSUMER 假阴** | 缺「被」字则漏检（「是 N 消费者」形态）⟹ 拟扩正则；**同上，先标定** |
| **L-ANCHOR info** | 已声明的外部参照仍报 info ⟹ **设计如此**（info 非阻断：不可能在仓内核外部行号） |
| **L-ANCHOR 覆盖** | **仅** §4.1 三形态可自校验；裸 `:1234`、`L1234`、无断言字面值的锚 = **"无依据可校验"≠"已校验"** ⟹ 提覆盖率靠作者按 §4.1 书写 |
| **L-ANCHOR 假阳（①b/③b）** | markdown **表格邻格**符号被误当断言绑定 ⟹ **已收紧**：①b/③b 间隔**禁 `｜`**；代价 = 表格内该形态失效 ⟹ 改用 ①/③ 同 backtick |
| **L-ANCHOR 静默①字面值未逐字** | 断言字面值不在所锚文件出现时原为**静默 return**（防假阳）⟹ 打错字与真错锚一并逃逸；**已改**为 info「**不可校验 ≠ 已校验**」（F-REV-67 ①），用例 `test_anchor_symbol_absent_from_file_is_info_not_silent` |
| **L-ANCHOR 静默②裸符号锚多义** | `len(defs)==1` 前置 ⟹ 同符多实现时早退不报；**已改**：`>1` ⟹ info「不可判定 + 点出多义」，`==0`（外部/散文）保持静默（F-REV-67 ②） |
| **L-ANCHOR ↔ anchor_existence 双源** | 两处各自维护锚正则 ⟹ **已收口**为 `iter_anchor_refs(text, loose)` 参数化单源（strict = `L-ANCHOR`；loose = doc-align 原语义，召回面不变）。**⚠ 须「函数级」单源**：只 `import` 常量再自跑 `finditer` 是**常量级假单源** ⟹ 守门用例 `test_doc_align_single_source_is_function_level_not_constant`。余项 = F-REV-68 |

**`L-META` 的首扫教训（已实装，勿回退）**：META 写成**竖线分隔的多字段单行**会被 `_parse_meta` 静默判为「缺字段」
（协议只允许「块格式」或「逐字段 inline」），而 bash 侧 `_read_plan_metadata` **完全委派**该解析器 ⟹ 该计划在 5 层搜索中被当作
**残缺 META 跳过**（潜伏治理缺陷）。**修法 = 改规范 inline（同 1 行 ⟹ 零锚漂移）**。`L-SYMBOL` 首扫 0 命中（符号表内无撞车）。

**与 `gk_doc_align.anchor_existence` 的分工裁决**：两者都校验 `path:line`，但立场不同 —— `L-ANCHOR` = **写侧门**（全仓 + 断言同源 + 漂移 `offset`，high/medium 阻断）；
`anchor_existence` = **审计/CI 面**（只扫 `docs/plans/*.md` + 邻域词命中，WARN 不阻断）。**`L-ANCHOR` 为超集**，审计面保留（非冗余）；
锚实现**已函数级单源**（`iter_anchor_refs(line, loose=True)`）⟹ 消「双正则各自漂移」。**分工边界（防第二事实源）**：
**漂移检测只在 `anchor_existence`** / **可判定断言只在 `L-ANCHOR`** —— 本网**不实现**任何模糊/邻域匹配。
**⚠ 现存缺口**：`anchor_existence` 的**链接型锚**假阳成规模（markdown URL 落 `±40` 邻域 ⟹ 路径碎片被当断言词）⟹ 已登记 **F-REV-68**；
**收口前仓级漂移面不可作权威**，也**不得**据此把锚漂移升 high。

**待办**：`λ` 阈值表（§2.2）按 §9 跑数标定；两条 `L-CONSUMER` 边界待标定后再决定是否收口；F-REV-68 假阳收口 + `_verify_literal`「近似命中」档。

---

### 7. 使用方式与接入点

```bash
# 机检（确定性层）：high/medium 存在 ⟹ 退出码 1
python scripts/gk_plan_lint.py docs/plans/<plan>.md
python scripts/gk_plan_lint.py docs/plans/<plan>.md --json   # 机器可读

# 语义（质询层）：见 references/plan-refinement.md（流水线 + 7 维 + F1–F7 + 输出契约）
```

**级别语义**：`high` = 明确错误（锚点越界/假设撞号/新开关无默认值/消费者数不符）；
`medium` = 可疑（判据无可执行命令/编号重复/消费者数不符）；`info` = 提示（**外部不可核引用**，须声明外部依赖或改仓内锚）。

**交付门**：`high`/`medium` 未清零**不得交付**（`info` 级外部引用不计）。

**交付门补充：doc-align（审计面，2026-10-04 按 A3 分析落）**：`scripts/gk_doc_align.py`（确定性检查，仓级文档一致性门；清单单一事实源 = 该脚本头注）以 **WARN 记录入交付门 —— 记录不阻断**。边界（**禁整包提级**）：

- **阻断权仍只归 `L-ANCHOR`**：本补充**不移交**阻断权，维持 §6 已立分工「漂移检测只在 `anchor_existence`（WARN 不阻断）/ 可判定断言只在 `L-ANCHOR`（high/medium 阻断）」—— 避免第二事实源。
- **可入门项（逐项白名单）**：CLI 命令注册数/命令名漂移（`cli-protocol.md`）、双源 `L` 层、`symbol_index_existence`（架构符号 vs gitnexus 索引；与 `L-SYMBOL` 撞车检查**不同源**）。
- **`anchor_existence` 维持 WARN 且标注假阳成因**：链接型锚的 markdown URL 落 `±40` 邻域 + 命中窗口仅 `±2` 行 ⟹ 实测 **152/273 锚漂移**；**收口 `F-REV-68` 之前，其漂移量只作警告与登记，不作权威**。
- **升级判据（可证伪）**：`F-REV-68` 收口 **且** 该检查假阳率标定完成（按 §2.2/§9.6 的 `λ` 框架，`n≥10` 才门控）后，才允许把「锚漂移」升为 `high`。
- **兜底不新增调度源**：复用已注册 cron `doc-align-check`（每 7 天，`gk_doc_align_cron.sh`）。

**接入点（2026-09-14 定案：本文件为单一事实源）**：`writing-plans`（superpowers）Self-Review 段后**只留步骤 4「指针」** —— 仅写本文件路径，**skill 侧不复制任何规则**（规则 / 交付门 / 机检全在本文件 §5 / §7）。**注**：该 skill 目录**不在任何 git 仓库内**，插件更新会**覆盖**该指针 ⟹ 按本行**重放**即可。

---

### 8. 与既有资产的关系

| 资产 | 层次 | 职责边界 |
|:--|:--|:--|
| `scripts/gk_plan_lint.py` | 确定性 | 本网七轨表的**机检列**（`CHECK_*` 共 **23 项**，单一事实源 = 该脚本 `:34-59`；含 `L-VENUE` / `PW-*` 增量，见 §4.5–§4.6） |
| `scripts/gk_route_center.py::plan_status` | 路由 | **定稿门**：显式 `draft` ⟹ 不跟随指针 / 不落域 state；缺省 `frozen`。域建库种子盒见 `derive_state_seed`（§4.4） |
| `scripts/gk_doc_align.py` | 一致性 | **仓级文档一致性门**（审计/CI 面，**WARN 不阻断**）。**与 `L-ANCHOR` 部分重叠**（其 `anchor_existence` 亦校验 `path:line`，但**只扫 `docs/plans/*.md`**、只判 file_missing/line_over_eof/邻域词）；`L-ANCHOR` = **写侧超集** ⟹ 两面并存、**待实现单源化**（§6）。`symbol_index_existence`（架构符号 vs gitnexus 索引）与 `L-SYMBOL`（撞车）**不同源** |
| `references/sequence-node-safety-net-template.md §2.2` | 纪律 | **落笔前三步骤**（含③"修复后复扫" + 双向 red-first） |
| `skills/writing-plans/SKILL.md` | 执行 | **写侧入口**（仓外可选技能，不随包）；Self-Review 步骤 4 = **指针**（本文件为单一事实源） |
| `references/plan-refinement.md` | 语义 | **R 侧**：流水线 + 7 维 + F1–F7 + 输出契约（自动生成，禁手改） |
| `2026-09-14-convergence-evaluator-subplan.md §1` | 数学 | R 侧残差公式 `r̂`；本网 §1.2 只给**写侧对偶 `β`**（不复制） |
| `2026-08-28-...-assessment.md` F-REV-45/48/50 | 登记 | 自伤根因 + `λ` 动机（κ 退化 + 分数轴反证） |

---

### 9. 验证计划（怎么跑数把 `λ` 标定）

> **纪律**：流程**冻结不改**（派发正本 = `2026-09-14-convergence-evaluator-subplan.md §0.1.1`，N1-N9 约束原样适用）——
> 本网只**新增 3 个记录量 + 1 个停止规则**，不动流程本身。

**每轮记录 3 量**：机检命中 high/medium（`gatekeeper-cli.sh plan-lint <plan>`，应**单调 → 0**）／
`r̂ = (μ_N/μ_0)^{1/N}`（`gk_finding.py` journal 的 finding 计数）／`λ_k = Q_H/Q_W`（`adjudicate --verdicts` + plan-lint 退出码）。
`N*_hi` 由 `gk_convergence_estimator` 产出，不属本网。

**停止（三条全满足）**：7 维共识 ≥ 75；机检 high/medium = 0；`r̂ < 1`（`N*_hi ≤ GK_CONV_MAX_ROUNDS`，默认 3）。
**熔断**：连续 2 轮 7 维增幅 < 5 ⟹ 回人类裁决，禁再重跑。
**假绿/假红双向登记**：7 维↑ 而机检不降 = 假绿；机检清零而 7 维不动 = 过度收紧（假阳）⟹ 登记并回退判据，**不许"改判据让它过"**。

**`λ` 标定推进**：`n < 10` 次裁决**只记录不门控**；`n ≥ 10` 启 `C2 = 0.75` 起步；`λ` 稳定偏离切 **C4（Wilson 下界）**。
**口径铁律**：`Q_H`/`Q_W` 必须**同轴**（只计机检项类 D1–D4 + 结构 + 判据可执行性），否则人类总能再挑语义项（D5/D6）⟹ `λ` 恒 ≈0、
**测的不是机检质量**。**先验（两计划，`n=2`）**：`λ̂ = 0.0`（Laplace 平滑 0.33）⟹ 落"偏松"带，与「v1 对 6 处 +15 全假阴」一致；
阈值 `0.9 / 0.7` 的**量级站得住**，但 `n=2` **只能用先验判方向，不能用先验开门**。v2 落地后复测：机检类漏检归零 ⟹ `λ → 1`，
连续 ≥10 轮无漏检才把 §2.2 阈值改为实测值。

---

### 参考来源

- `references/plan-refinement.md`（流水线 / 7 维评分表 / F1–F7 失败模式表 / 输出字段；由 `scripts/gk_plan_refinement_doc.py` 生成）
- `docs/plans/2026-09-13-crossreview-optimization-plan.md §13.5–§13.6`（`r̂` 与判决规则）
- `docs/plans/2026-09-14-convergence-evaluator-subplan.md §1`（残差公式）+ §8.5（消费者数订正）
- `docs/plans/2026-08-28-security-hardening-assessment.md` F-REV-45（自伤根因）/ F-REV-48（κ 退化 + 分数轴反证）/ F-REV-50（REPAIR-SELF-HARM）/ F-REV-67（锚静默）/ F-REV-68（doc-align 假阳）
- `references/sequence-node-safety-net-template.md §1 A8/RCA` + §2.2（落笔前三步骤）（正文随包；内部对齐块导出时剥离）
- `references/review-defense.md §1`（`r̂` 正本）（仅内部）
- `scripts/gk_plan_lint.py`（本网机检实现 + §4.1 行锚自校验）+ `scripts/test_gk_plan_lint.py`
- `scripts/gk_advance.py`（`edit_budget` 注入）/ `gatekeeper-cli.sh`（`edit_budget` 消费）

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=plan-writing-safety-net（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_plan_lint.py` | `references/mechanism-registry.json` |
| 公开函数 | 28（plan_lint 28） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `plan-lint` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_plan_lint.py` · `scripts/test_gk_plan_lint_pw.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id plan-writing-safety-net` | 本闸自身 |
<!-- GK-MECH:END id=plan-writing-safety-net -->

## 2. 计划质询（Plan Refinement，生成文档）

**说明**：计划质询的流水线 / 7 维评分 / F1–F7 失败模式 / 输出契约由 `scripts/gk_plan_refinement_doc.py` 从活代码派生，正本单文件 = `references/plan-refinement.md`（**生成物，禁手改**）。本节只做索引，不复制内容。

**校验**：`python scripts/gk_doc_align.py --check` 的 `plan_refinement_doc` 项（生成器与文档逐字一致）。

## 3. SDK 契约（gk-sdk/1）

> 本文件是 `gk-sdk/1` 的机制正本入口：契约单源 = `schema/gk-sdk-1.json`；能力清单 = `schema/gk-sdk-capabilities.json`；漂移门 = `scripts/gk_sdk_schema.py --check` / `--check-coverage`。
> 下方 GK-MECH 块由 `scripts/gk_mechanism_docs.py` 自动生成，合并时自动重算，**勿手改**；对接说明见 `references/gk-sdk-usage.md`（公开正本；私仓导航 `docs/sdk/gk-sdk-1.md`）。

**可观测面（P7 / S2c / S2b，2026-12-27）**：每次动词调用落 `<state>.sdk-log.jsonl`（脱敏 sidecar，
字段 = `gk_sdk_log.RECORD_FIELDS`，默认 digest 不落 payload）；回查动词 `evidence.get`（只读，仅回
`EVIDENCE_FIELDS` 白名单，**不返回 payload**）；开关 `GK_SDK_LOG` / `GK_SDK_LOG_LEVEL`（`capabilities.log`
自曝）；维护挂 `audit --state`（`sdk_log_maintenance`）；未命中 / 日志关闭 ⟹ `STATE_UNAVAILABLE`。

**MCP 透传桥（S7，2026-12-27）**：`scripts/gk_sdk_mcp_bridge.py` 把 schema verbs 以 `gk_<verb>` 暴露为
MCP tools（stdio JSON-RPC 2.0，纯透传：参数过 `validate_request`、调用走 `Client`）；`gk_*` 只读白名单由
`gk_mcp_loader.sdk_read_tools()` 自 schema verbs 自动派生（禁手写；schema 不可读 ⟹ 空集 fail-closed）；
过程探针 = `--trace` / `GK_SDK_MCP_TRACE=1`（stderr 逐行 JSON trace，不写 stdout）；
`gk_sdk_gap` 增 F 判据（sdk-log 可读但 verb 0 次 ⟹ `unused` low，不判红）。

**私仓后端动词与公开包（2026-12-29）**：`paper.venue.signals` / `portfolio.hedge` /
`paper.review.machine_checks` 的 `x-source` 落在导出排除面（`gk_paper_spec.py` / `gk_paper_review.py`）。
公开包未出货后端时，`gk_sdk.Client` 捕获 `ImportError` 固定返回 `STATE_UNAVAILABLE`（不伪装成功、
不新增错误码）；契约守卫单测锁 `TIERS == schema verbs/tier`、`_VERB_METHODS` 完备与
`Client.call` 分派全覆盖（防「文档有、调用无」静默缺口）。

**契约解析快照与 bench（2026-12-29）**：`load_schema()` 曾每次调用都「读盘 + 解析」契约（/mnt/c
p50 9.9ms），而封套真正的工作只要 0.09ms ⟹ 改为**进程内快照**（缓存原文、每次返回新的解析对象，
防调用方改坏共享契约）；新鲜度走 `clear_schema_cache(path)` 显式失效，**不**用 (mtime, size) 每次探测
（跨盘 `os.stat` 实测 8.1ms，与读盘同级，等于没省）。性能面由 `bench.map` 的
`sdk-contract → runtime:sdk-envelope` / `runtime:sdk-log-append` 接管；原 waiver「契约层无运行期
热路径」与实现不符，已撤并改为实覆盖。

**评测闭环（2026-12-29）**：SDK 面纳入三套评测 —— `runtime` 的 `sdk-envelope` / `sdk-log-append` /
`evidence-lookup` bench；红队 `RED-GOV-SDK-01..04`；审计署 `audit --all` 的 `sdk` 域 6 项。
前沿风险（失控 / 欺骗 / 操纵）的评测协议与失控行为框架见 `references/frontier-risk-framework.md`。

<!-- GK-MECH:START id=sdk-contract（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_sdk_schema.py` · `gk_sdk_log.py` · `gk_sdk_mcp_bridge.py` · `client.py` · `gk_mcp_loader.py` | `references/mechanism-registry.json` |
| 公开函数 | 44（sdk_schema 11 / sdk_log 13 / sdk_mcp_bridge 9 / client 1 / mcp_loader 10） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_sdk_schema.py` · `scripts/test_gk_sdk_parity.py` · `scripts/test_gk_sdk_cli_parity.py` · `scripts/test_gk_sdk_r33.py` · `scripts/test_gk_sdk_docs.py` · `scripts/test_gk_sdk_quickstart.py` · `scripts/test_gk_sdk_isolation.py` · `scripts/test_gk_sdk_limits.py` · `scripts/test_gk_sdk_propose.py` · `scripts/test_gk_sdk_log.py` · `scripts/test_gk_sdk_evidence.py` · `scripts/test_gk_sdk_mcp_bridge.py` · `scripts/test_gk_sdk_gate_align.py` · `scripts/test_gk_sdk_review_aggregate.py` · `scripts/test_gk_sdk_review_score.py` · `scripts/test_gk_mcp_loader.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id sdk-contract` | 本闸自身 |
<!-- GK-MECH:END id=sdk-contract -->

## 4. Agent Loop 分层条款

> 生效日 2026-11-08。触发原因：一句「不自研 loop」被读成「这个技能本身就是 loop，怎么还说不搞 loop」——
> 表述歧义。本条款把两层 loop 显式切开：**A 层是技能本体，B 层是 SDK 内部**。混称一律视为缺陷。

### 0. 一句话判据

技能=编排/治理 loop（A 层），跑在 SDK 的 LLM tool-call 循环（B 层）**之上**。
「不自研」永远只指 B 层；讲 A 层时禁用「不自研」三个字。

### 1. 两层定义

| 层 | 是什么 | 谁实现 | 状态 |
| --- | --- | --- | --- |
| **A 编排/治理 loop** | scan→fix→verify→advance、R 序列、审计链（`gk_chain run audit`）、红队链、六臂质询、finding 台账 | **本仓自实现**（`scripts/*`） | 保留，不替换、不外包 |
| **B SDK LLM tool-call loop** | 模型调用 → 工具调度 → 结果回填 → 再调用，即 `openai-agents` 的 `Runner.run` 那层 | 第三方 SDK | 长期按 **DSH 等价插件模块**替换 |

判据：**换掉 B 层，A 层的语义必须一字不变**。如果某段逻辑的删除/替换会改变 scan→fix→verify 的推进规则，它就在 A 层，不许挪。

### 2. 术语红线（写文档/写作/汇报时）

- ✅ 「不自研 SDK 内部的 LLM tool-call 循环（B 层），按 DSH 等价插件模块替换」
- ✅ 「A 层编排 loop 是技能本体，继续仓内自实现」
- ❌ 「不自研 loop」（歧义，禁止）
- ❌ 「削减对 openai 依赖 ⟹ 削减 loop」（把依赖面收缩误读成本体收缩，禁止）

### 3. 暗依赖红线（B 层不得下沉到非 LLM 路径）

非 LLM 入口**不得**在模块级 `import openai` / `import agents`。判据：只要这条命令的输出不依赖模型，
它就不该因为装不上 SDK 而跑不起来。

- 先例 1：`scripts/gk_suba_tiers.py`（2026-10-08，纯数据下沉）
- 先例 2：`scripts/gk_role_regions.py`（2026-11-08）—— `gatekeeper-cli.sh --role` 的角色白名单校验
  只需一张表；下沉后 `ROLE_TABLE_UNREADABLE` 的修复不再需要 openai。
- 违反示例：把角色表写回 `subagent_runner.py` 顶层（该模块顶层 `import openai` ⟹ 整条 `--role` 路径被 SDK 绑架）。

### 4. 依赖面（B 层仍在用时的硬约束）

- **钉版**：`openai==3.3.1` / `openai-agents==0.22.0` / `pydantic==2.13.4`（与 `scripts/suagent_py311.sh` 一致）。
- **锁**：`requirements-runtime.txt`（`uv pip compile --universal --generate-hashes`）+ `requirements-ci.txt`，
  CI 一律 `--require-hashes` + `PIP_ONLY_BINARY=:all:`。**必须 `--universal`**：
  单平台解析会把 `pywin32` 这类 win32 专属传递依赖写成无条件要求 ⟹ Linux 直接装不上（2026-11-08 实发事故）。
- **长期目标 = 与国产算力软件栈适配验证**（不是"换国产平替包"）：openai / openai-agents 无对等物，
  硬迁=自研 SDK（违反 §1）。适配按三层推进：① 国产镜像（腾讯云 PyPI，内容哈希不变 ⟹ 可验证）；
  ② 国产模型端点（换 base_url，不动 A 层）；③ 国产 GPU 算力栈（如沐曦 **MXMACA**：全栈覆盖
  驱动/用户态接口/MXCC 编译器/算子库/训练推理框架对接，原生兼容 PyTorch 生态）上跑 A 层门禁链，
  以及 B 层替换后的 tool-call 回路。
- **许可证面同源**：本仓 MulanPSL-2.0 属木兰许可证族；该族 2026-06-25 已由
  中国电子技术标准化研究院联合北大/国防科大/上海交大捐赠给**开放原子开源基金会**，
  MulanPSL-2.0 为 OSI 认证、国内 33 万+ 项目在用 ⟹ 与国产开源治理面同源，不构成适配障碍。
  来源：<https://www.openatom.cn/journalism/detail/37wkGdESesra>、<https://www.metax-tech.com/platform.html?cid=4>

### 5. 与 DSH 对齐的验收形状

替换 B 层时按这四条验收，缺一条即不算对齐：

1. A 层入口签名不变（`gatekeeper-cli.sh` 子命令、`gk_chain` 站名、JSON 回包字段）；
2. 工具白名单/权限仍由 A 层裁决（B 层只负责"调模型+跑工具"，不新增授权面）；
3. 断网/无 key 时可降级到非 LLM 路径（对应 §3 红线）；
4. `scripts/test_agents_sdk.py` 这类 SDK 契约测试仍可跑（它是 B 层替换的安全网，不是待删产物）。

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=sdk-loop-layering（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `subagent_runner.py` · `gk_role_regions.py` · `gk_suba_tiers.py` | `references/mechanism-registry.json` |
| 公开函数 | 35（subagent_runner 32 / role_regions 0 / suba_tiers 3） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `monitor` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_subagent_role_tools.py` · `scripts/test_gk_suba_tiers.py` · `scripts/test_agents_sdk.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id sdk-loop-layering` | 本闸自身 |
<!-- GK-MECH:END id=sdk-loop-layering -->

## 5. 项目评审（Project Review）

**定位**：申报/投稿前的**静态证据自检**，不是评审预测，也不替代人工评审。它只回答一个问题：
“按当前仓库里能看见的证据，材料完整度处于哪个分数带？还缺什么？”

**单一事实源**：
- 评分器：`scripts/gk_project_review.py`
- 评审档案：`references/project-review-profiles/seed-2026.json`
- 梯度校准集：`references/project-review-datasets/seed-2026-gradient.json`
- 校准 runner：`scripts/gk_project_review_calibrate.py`

本文只描述契约；判据以脚本和档案为准。

### 0. 机制面（自动生成，勿手改）

---

### 1. 五维与权重

对齐种子计划评审口径：

| 维度 | 权重 | 说明 |
|:--|--:|:--|
| 技术价值 | 30% | 核心机制体量、架构文档、测试/CI、benchmark、安全/红队 |
| 可行性 | 25% | 安装入口、测试/CI、示例、发布/许可证、README |
| 开源影响力 | 20% | 外部指标（60%）、README/文档（15%）、集成/生态（15%）、发布（10%） |
| 社区潜力 | 15% | 社区文件、roadmap/讨论、发布透明、贡献入口 |
| 生态贡献 | 10% | 可集成性、标准对齐、示例/适配 |

### 2. 14 个确定性 checker

`readme_quality` / `architecture_docs` / `technical_depth` / `tests_ci` / `benchmark_evidence` /
`security_posture` / `platform_install` / `demo_examples` / `release_discipline` /
`community_files` / `roadmap_discussions` / `ecosystem_integrations` / `standards_alignment` /
`external_metrics`。

全部只读静态文件或 manifest，不联网、不执行被评审仓库的代码。

### 3. 计分与封顶

- `维度得分 = Σ(准则权重 × checker 分)`；
- `points = 维度得分 × 维度权重 × 100`；
- `total = Σpoints`，再套总分封顶：
  - 无 README → 50；无测试/CI → 60；无 LICENSE/发布 → 55。
- **保守影响力封顶**（v1）：`stars < 10` 或 `age < 30 天` ⟹ 开源影响力维度最高 **35%**。
  这是为了避免“只有 1 star / 刚开源”的项目因为 README/集成文件齐全而拿到过高影响力分。

### 4. 分数带与真实锚点

| 分数带 | 阈值 | 含义（静态证据） |
|:--|--:|:--|
| 未达线 | < 50 | 证据面明显不足 |
| 接近未达 | 50–66.4 | 有基本证据，但离入选线有距离 |
| 基础线 | 66.5–75.9 | 达到入选最低附近的证据完整度 |
| 重点线 | 76–84.9 | 证据面达到重点级中位附近 |
| 头部 | ≥ 85 | 证据面接近全体头部 |

真实锚点只用于标定分数带，不参与训练/拟合：

- 正样本（入选）：KubeEdge 94.0、UltraRAG 90.0、DataFlow 87.5、StaffDeck 86.0、SkillNet 77.0、DataMind 66.5、MulimgViewer 67.5；
- 负样本（未入选）：AgentOS 80.0、Pero 73.0、CyberGuard 68.0、Morphz 67.5、SkySheep 66.0、ZTHL Aegis 39.0。

### 5. 梯度校准集

`seed-2026-gradient` 用 **L0–L5 六个合成夹具**验证：

- 证据越多 ⟹ 分数越高（严格单调）；
- 分数带不倒退；
- 校准判据：单调性、分数带单调、分数带命中率、Spearman(level,total)。

v1 基线（保守影响力后）：

| Level | 证据面 | 总分 | 静态带 |
|:--|:--|--:|:--|
| L0 | 空仓 | 12.14 | 未达线 |
| L1 | 仅 README | 18.23 | 未达线 |
| L2 | + LICENSE/测试/CI | 29.09 | 未达线 |
| L3 | + 架构/社区/发布/示例 | 47.01 | 未达线 |
| L4 | + 体量/生态/benchmark | 65.16 | 接近未达 |
| L5 | + 强外部指标 | 72.73 | 基础线 |

### 6. 用法

```bash
# 单项目跑分
python scripts/gk_project_review.py --repo <repo> --manifest <manifest.json> --json

# 生成 Markdown 报告
python scripts/gk_project_review.py --repo <repo> --manifest <manifest.json> \
  --markdown report.md

# 梯度校准
python scripts/gk_project_review_calibrate.py --markdown calibration.md --json
```

`manifest.json` 用于提供外部指标（stars/forks/contributors/age_days/releases）；
缺失时按保守值处理，不联网抓取。

### 7. 边界与失败态

- **不是评审预测**：静态分高 ≠ 评审分高；v0.9.1 人类评审 39，当前版本静态分另算。
- **不判断技术新颖性**：技术价值一栏测的是“技术证据是否齐全”，不是“评审是否认可”。
- **不训练**：真实锚点只标定分数带，不进入拟合；n<30 不做统计推断。
- **不联网**：除 manifest 显式提供外，不抓 GitHub/网页。
- **不改被评审仓库**：只读扫描，不执行其代码。

### 8. 版本

`seed-2026` profile 与 `seed-2026-gradient` 数据集均为 **v1.0.0（2026-11-26 冻结）**。
后续改权重/checker/封顶必须重跑梯度校准；分数带或单调性漂移即红。

<!-- GK-MECH:START id=project-review（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_project_review.py` · `gk_project_review_calibrate.py` | `references/mechanism-registry.json` |
| 公开函数 | 24（project_review 19 / project_review_calibrate 5） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_project_review.py` · `scripts/test_gk_project_review_calibrate.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id project-review` | 本闸自身 |
<!-- GK-MECH:END id=project-review -->

## 6. SDK 化差距分析（`gk_sdk_gap.py`）

> 2026-12-24：`gk-sdk/1` 定义了 verb 契约，但「**谁该进契约**」一直靠人工判断。本节给可复算的
> **建议清单**：读机制正本（`mechanism-registry.json` + `GK-MECH` 块）、代码（AST：顶层函数 /
> `__all__` / import 图）、CLI（`_CMD_REG`）与契约（`schema/gk-sdk-1.json`），按五条判据出 gap。
> 只读、不执行被分析代码；`--strict` 下存在 high 即 exit 1（适合接 CI，默认不阻断）。

| 判据 | 含义 | 建议动作 |
|:--|:--|:--|
| A | 被 ≥3 个非测试模块 import 的顶层函数/类/常量，不在 `__all__` | 声明公开 API 并登记 verb；私有符号则提升命名或收敛到单一访问器 |
| B | `_CMD_REG` 有命令，契约无对应 verb | 加 verb（`x-cli` / `x-source`）或显式豁免 |
| C | 模块被依赖但无 `__all__`（且无 A 级个体缺口，避免与 A 双报） | 补公开面，避免「碰巧能用」的依赖 |
| D | 跨仓消费者（论文桥 / 公开桥 / 插件清单）import 的模块未冻结 | 补 `__all__` + 至少一个 verb |
| E | 已冻结（在 `__all__`）但测试未直接引用 | 先补测试，再冻结为 SDK 接口（已冻结缺验证） |

输出：`--json`（`gk-sdk-gap/1`，含 `summary{A..E}`）、`--strict`；证据字段直接给「谁在依赖、依赖几个」。

**门禁化 P0 试点（2026-12-27）**：治「`--strict` 常红 = 没有判据」（实测 A=24 / B=49 全 high，且未接任何门）。

1. **A/C 收窄到契约落点模块**：schema 有 verb 时，只对 `x-source` 指向的模块判 A/C；内部模块
   计 `suppressed`（JSON 可见，不静默）。实测：A 24→1、C 75→6（抑制 A=22 / C=82）。
2. **显式豁免**：`references/sdk-gap-waivers.json`（`gk-sdk-gap-waivers/1`），键 `kind:module:symbol`
   （B 命令 module = `gatekeeper-cli.sh`），每条必须带 `reason`；**悬空豁免**（对应 gap 已消失）
   或缺 reason ⟹ 红。实测豁免 50 条（B=49：W 写路径 / L LLM 通道 / G 门禁通道 / O 运维 / R 只读候选；
   A=1：`gk_finding._DOMAIN_TOKEN_RE` 私有常量跨模块复用），`unwaived_high=0`。
3. **接入复检**：`gk_measure_collect.py --sync` 的 `check:sdk-gap`（`--strict`）；新增未豁免 high
   即一键链变红。另补 `gk_finding.__all__`（`load_findings_union` 是 `finding.list` 的落点，事实公开 API）。

<!-- GK-MECH:START id=sdk-gap（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_sdk_gap.py` | `references/mechanism-registry.json` |
| 公开函数 | 10（sdk_gap 10） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_sdk_gap.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id sdk-gap` | 本闸自身 |
<!-- GK-MECH:END id=sdk-gap -->

