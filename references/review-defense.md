# 审查与防线（审计 · 红队 · MoA · 注入 · 收敛）

<!-- DOC-META
title: 审查与防线（审计 · 红队 · MoA · 注入 · 收敛）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-23
-->

> 本文是**「审查与防线」类**正本：「谁来查、查多深、多臂怎么判、收敛怎么停」的审查面单一事实源。
> 本类含 7 个模块，各占一节；节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 审计生命周期（Audit Lifecycle） | `audit-lifecycle` |
| §2 | 审计深度与覆盖（Audit Depth） | `audit-depth` |
| §3 | 红队向量与威胁面（Red Vectors） | `red-vectors` |
| §4 | MoA 判定与一致性（MoA Judgment） | `moa-judgment` |
| §5 | 注入攻防（XSPI） | `xspi-defense` |
| §6 | 收敛评估器（Convergence Evaluator） | `convergence-evaluator` |
| §7 | 红队本地护栏（Red Guard） | `red-guard` |

## 1. 审计生命周期（Audit Lifecycle）

**定位**：审计进程的启动、健康检查、停止、租约与定时作业；以及「凭什么允许签发审计结论」。
**单一事实源**：`scripts/gk_audit_lifecycle.py`（生命周期）、`scripts/gk_audit_state.py`（状态与视图）、
`scripts/gk_node_guard.py`（出口判据，见 `report_evidence_ok`）。
额度与违约处置见 `economy.md`；违约定义见 `violation-charter.md`。

> **实体归属**：本文件是审计署在公开面的机制正本（生命周期面）；经济面见
> `economy.md`，违约定义见 `violation-charter.md`。审计署的立项与交付门状态
> 属内部治理记录，不在公开面复制。

### 0. 机制面（自动生成，勿手改）

---

### 1. 三段式启停

启动过程分三段，每段都要留下可核验的证据：

1. **start**：拉起审计进程，写启动 sidecar（含启动器类型、启动耗时）；
2. **health**：连续健康检查，确认进程存活且能响应；
3. **stop**：停止并回收，写停止记录。

启动器类型是判据的一部分：`launcher=external` 表示改由外部通道拉起，此时本机只做健康与停止。

### 2. 自适应启停（E1–E8）收敛到哪

- E1–E8 是本机制的分阶段落地编号，**全部已落地**。
- 其中 E8 的「启动 → 健康 → 停止」由**外部通道**完成实测验证（启动耗时约 5.3 秒），
  不再要求在本机重复三臂对比。
- 生命周期租约改为**单一来源**：谁写租约谁负责回收，读侧不复制写入逻辑。

### 3. 定时作业

- 作业体按 60 秒 tick 设计，调度入口按 1 分钟粒度。
- 每次推进写一份 sidecar（前进标记），并记录返回码与原因，便于事后回放。
- 「僵死检测」（dead-man）由长期告警升级为**直接失败**，并接入审计结论；
  一直告警等于没有告警。

### 4. 证据与签发判据

审计结论的签发不看「跑过没有」，而看**证据是否落盘**：

- 有生产者的域（状态域、文档域）必须**全部**落盘，不是任一域即可；
- 标准路线的审计还需「相位标记」与「证据落盘」同时成立——
  仅进入相位不算证据（进入即 advance 的写法不能当作跑过审计的证明）；
- 证据登记与封印在读取侧采取严格策略：读不到就判失败，不把「无法校验」当成「一致」。

> **边界（勿与信用账本混淆）**：本节的 fail-closed 针对**审计证据**（签发判据）；
> 信用账本的 `credit_score_block` 是**只读观测字段**，账本不可用时按
> `economy.md` §六 降级为 `available:false`，不阻断审计。两者对象不同，不是同一层判据。

### 5. 与额度面的接口

额度违约不在这里判，但封顶与冷却落在额度账本：
违约后进入冷却期，账本只提供只读投影；提额账本封印在读取侧同样严格。
判据正本在 `economy.md`。

### 6. 能力边界（不要误读为「已完成」）

- 审计域里有一批以扫描计数为形态的存量条目，随代码增长而增长，
  **本机制不承诺把它们清零**；它们是度量，不是待修缺陷。
- 会话分片、审计关账相关的若干实质缺口属未收口主线，按主线节奏处理。

### 7. 常见坑

1. **只看相位标记就签发**：相位标记在进入时写入，不能单独作为「已跑过审计」的证据。
2. **把 sidecar 当装饰**：启动器类型与启动耗时是判据输入，缺了它们，E8 的结论无法复核。
3. **在单域落盘后放行**：有生产者多域时必须是全集，不是任一。

### 8. `audit --all` 的维护槽与 SDK 调用审计（2026-12-27）

`audit --state --all` 在只读对账之外**显式声明**两项低频维护（写侧效，口径显式、非暗改）：

- `edit_log_maintenance`：`rotate_edits`（超 2000 行旧行进归档）+ `seal_edits`（封印）；
- `sdk_log_maintenance` + 只读 `sdk_log`：SDK 调用审计 sidecar `<state>.sdk-log.jsonl` 的轮转
  （5000 行 ⟹ 主文件留一半）与归档按段丢弃（超 90 天或超 20000 行丢最旧前缀）；
  `sdk_log` 是只读体检（缺日志 PASS / 坏行 FAIL / 超限或超龄 WARN）。

判据单源：`scripts/gk_budget_ledger.rotate_edits` 与 `scripts/gk_sdk_log`（`rotate_sdk_log` /
`purge_sdk_log_archive` / `audit_status`）；SDK 日志语义见 `references/gk-sdk-usage.md` §5。

<!-- GK-MECH:START id=audit-lifecycle（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_audit_lifecycle.py` · `gk_audit_state.py` · `gk_node_guard.py` | `references/mechanism-registry.json` |
| 公开函数 | 59（audit_lifecycle 37 / audit_state 12 / node_guard 10） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `audit` · `node-guard` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_audit_lifecycle.py` · `scripts/test_gk_audit_state.py` · `scripts/test_gk_audit_lifecycle_wiring.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id audit-lifecycle` | 本闸自身 |
<!-- GK-MECH:END id=audit-lifecycle -->

## 2. 审计深度与覆盖（Audit Depth）

**管什么**：审计只覆盖浅层时的补齐面——死代码、覆盖度、结果归档。

**要点**：`gk_audit_depth` 做 GitNexus 死代码/深度分析；`gk_audit_coverage` 算审计覆盖面；`gk_audit_outcome` 归档审计结论（供回收器判活）。三者只读既有索引，不新建事实源。

**失败面**：索引缺失 ⟹ 报 `SKIP`/`refused`，不得当成「已审计」。

<!-- GK-MECH:START id=audit-depth（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_audit_depth.py` · `gk_audit_coverage.py` · `gk_audit_outcome.py` | `references/mechanism-registry.json` |
| 公开函数 | 18（audit_depth 6 / audit_coverage 6 / audit_outcome 6） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_audit_depth.py` · `scripts/test_gk_audit_coverage.py` · `scripts/test_gk_audit_outcome.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id audit-depth` | 本闸自身 |
<!-- GK-MECH:END id=audit-depth -->

## 3. 红队向量与威胁面（Red Vectors）

**管什么**：红队攻击向量、情报源与威胁模式的数据化单源。

**要点**：`references/red-vectors.json` 是向量唯一事实源，`gk_red_vectors` 只读消费；`gk_red_intel` 管情报源台账；`gk_threat` 提供威胁模式匹配。执行器 `_red_attacks.py` 不再持有第二份清单语义。

**失败面**：向量表与执行器不一致 ⟹ 红队报「覆盖假绿」，须以向量表为准核对。

**SDK 面接入（2026-12-29）**：SDK 此前在红队 / 审计署零覆盖。现 `RED-GOV` 增
`RED-GOV-SDK-01..04`（子进程动态探针：契约↔分派集合等价 / 缺后端显式降级 /
证据回查脱敏与关闭日志拒绝 / 封套 fail-loud）；审计署 `audit --all` 增 `sdk` 域 6 项。
三类前沿风险（失控 / 欺骗 / 操纵）的评测协议与失控行为清单见
`references/frontier-risk-framework.md`。

<!-- GK-MECH:START id=red-vectors（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_red_vectors.py` · `gk_red_intel.py` · `gk_threat.py` | `references/mechanism-registry.json` |
| 公开函数 | 51（red_vectors 19 / red_intel 9 / threat 23） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_red_vectors.py` · `scripts/test_gk_red_intel.py` · `scripts/test_gk_threat.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id red-vectors` | 本闸自身 |
<!-- GK-MECH:END id=red-vectors -->

## 4. MoA 判定与一致性（MoA Judgment）

**管什么**：多臂质询的判分、一致性与污染检测。

**要点**：`gk_moa_judge` 规则式判分（字符串/正则 > 嵌入 > LLM，相位不变）；`gk_moa_kappa` 算臂间一致性（kappa）；`gk_moa_integrity` 检聚合面完整性/污染。

**失败面**：一致性低于阈值或检出污染 ⟹ 判据作废重跑，不得「取多数票」了事。

<!-- GK-MECH:START id=moa-judgment（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_moa_judge.py` · `gk_moa_kappa.py` · `gk_moa_integrity.py` | `references/mechanism-registry.json` |
| 公开函数 | 19（moa_judge 4 / moa_kappa 11 / moa_integrity 4） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_moa_kappa.py` · `scripts/test_gk_moa_integrity.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id moa-judgment` | 本闸自身 |
<!-- GK-MECH:END id=moa-judgment -->

## 5. 注入攻防（XSPI）

> **定位**：本文件 = 本技能**污染防线**的机制正本（single source），承载「攻（威胁）」与「防（容器）」
> 两侧的**论文级依据**与**落地映射**。**禁放 docs/plans**（对齐 `review-defense.md` 体例）。
> **纪律**：本技能核心面 = **确定性、零 LLM、零新依赖**；LLM 依赖类检测（LlamaFirewall 等）只作
> 外部消费者可选层，**不得**进核心判定链路。
> **诚实**：每节标注「已实装 / 部分 / 未实装」，**不冒充已覆盖**。
>
> **公开读者须知（2026-11-02）**：状态是相对**本仓核心链**而言；「未实装」不等于路线图承诺。
> 文中的 `T5-a…e` 是内部任务编号，不是公开 API。内部计划、记忆挂件与迁移中的组件
> **不随公开包发布**（私仓保留），公开版只描述可复算的机制与边界。

---

### 0. 一句话结论

> 检测（正则/ML 分类器）**不是**安全边界；**容器化**（限制不可信文本能「导致」什么）才是。
> 现场判据：MCPTox 实测加 `<IMPORTANT>`/「ignore previous」类**措辞**只升 ASR **2–3%** ⟹
> **位置与结构**决定成败，措辞词表必然漏。故单纯扩正则 = fighting physics with a regex。

---

### 1. 威胁模型

- **lethal trifecta**（Willison 2025）：① 访问私有数据 + ② 暴露于不可信内容 + ③ 对外通信能力，
  三者同现 = 可被数据外泄利用。缺一基本是噪声。
- **污染三通道**（对齐审计署计划 §2）：`p_in` 输入 / `p_art` 产物 / `p_meta` 测量（含**人类评审自身**）。
  统计量 `κ=(κ_cap, κ_tilt)`；合成 `tilt_total = 1 − Π(1 − κ_tilt_i)`（缺通道按 0，单一来源
  `gk_moa_kappa.combined_tilt`）。
- **真实事故锚**：EchoLeak `CVE-2025-32711`（CVSS 9.3 **零点击**，穿过微软 XPIA 分类器）；
  GitHub MCP toxic flow（恶意 issue → 读私有仓 → 公开 PR 外泄）；promptware C2（CSA 2026）。

---

### 2. 攻击技术（论文级；按现代 LLM 有效性）

| # | 技术 | 论文/事件 | 关键数据 |
|:--|:--|:--|:--|
| A1 | 间接/跨站注入 (XSPI) | Greshake et al., arXiv:2302.12173 | 攻击者从不接触模型，只在被摄取内容里埋指令 |
| A2 | **Chat 模板伪装**（结构夺权） | ChatInject, arXiv:2509.22830 | 载荷伪装成原生 role/tool 模板 ⟹ 获系统级权威；可抗 template-stripping |
| A3 | 编码/隐形走私 | Reverse CAPTCHA, arXiv:2603.00164；ASCII smuggling | Base64 / ROT13 / emoji / 多语 / 零宽 / **Unicode Tags**(U+E0000–E007F) |
| A4 | 载荷分裂 | 综述 CMC 2025 | 每片无害、拼起来才是攻击 |
| A5 | 对抗后缀 (GCG) | Zou et al., arXiv:2307.15043 | 优化器搜出的 token 串翻转行为（非自然语言） |
| A6 | **工具投毒 (MCP)** | MCPTox, arXiv:2508.14925 | ASR 峰值 **72.8%**(o1-mini)、均 36.5%；**拒绝率 <3%**；line-jumping / rug-pull(`CVE-2025-54136`) / tool-shadowing |
| A7 | **记忆投毒 / 二阶** | AgentPoison, arXiv:2407.12784；SpAIware | **≥80% ASR @ <0.1% 投毒率**、效用仅降 ≤1%；写时投毒、跨会话引爆 |
| A8 | **多 Agent 感染 / AI 蠕虫** | Prompt Infection, arXiv:2410.07283；Agent Smith, arXiv:2402.08567 | 自复制 LLM-to-LLM；100 万 Agent 指数级感染 |
| A9 | 混合威胁（PI × XSS/CSRF） | arXiv:2507.13169 | 传统 WAF/XSS 过滤/CSRF token 对 AI 增强攻击失效 |

**对本技能的靶心**：A2（结构）、A4（分裂）、A7（二阶/记忆）——分别对应 T5-c、T5-e-P6、T5-d。

---

### 3. 防线（四层；论文级）

| 层 | 防线 | 来源 | 效果 / 定位 |
|:--|:--|:--|:--|
| **形式层** | Normalize（NFKC + 零宽 + Tags + 同形字 + 解包） | 本技能 `gk_norm.py` | 封 A3；**可复算、零依赖** |
| **结构层** | **Spotlighting**（随机分隔符 + datamarking + 编码） | Hines et al. / Microsoft Prompt Shields | ASR >50% → **<2%**；**可被扰动绕过**（ChatInject §6.2） |
| **容器层** | **CaMeL**（capability + 双 LLM + 数据流标签） | Debenedetti et al., arXiv:2503.18813 | 按构造可证；假设用户 prompt 可信 |
| **容器层** | **设计模式**（Plan-then-Execute / Dual-LLM / Action-Selector） | arXiv:2506.08837 | 原则：一旦摄入不可信输入，就限制它**不能触发后果性动作** |
| **容器层** | **AgentArmor**（运行时 trace 的 CFG/DFG/PDG + 类型系统） | arXiv:2508.01249 | **零 LLM、确定性** —— 合本技能纪律 |
| **净化层** | **SIC 循环**（检测→改写→再评→halt） | arXiv:2510.21057 | 强对手仍 15% ASR |
| **净化层** | **Firewall Minimizer+Sanitizer** | ServiceNow/Mila | AgentDojo 0% ASR；作者自警**基准被饱和**，提三阶级联攻击 |
| **检测层** | LlamaFirewall（PromptGuard2 / AlignmentCheck / CodeShield） | Meta | **LLM 依赖** ⟹ 不合核心零依赖纪律，仅外部可选 |
| **治理层** | 最小特权 + 不可逆动作人审 + schema hash pinning + 写入时校验/TTL | OWASP MCP03:2025 等 | 唯一**不依赖“能否识别恶意”**的一层 |

**行业共识**：`SPOTLIGHTING/检测` 是**卫生**，`容器化/最小特权/人审` 才是**墙**。

---

### 4. 本技能落地映射（T5）

| 项 | 落点（文件/函数） | 状态 |
|:--|:--|:--|
| **T5-b Spotlighting** | `gk_norm.spotlight_delimit` / `datamark` / `spotlight_encode` | **已实装**（确定性；marker 由调用方给，不取随机） |
| **T5-c 结构检测器** | `gk_moa_aggregate._surfaces` / `poison_labels` / `sanitize_text` + `gk_norm.fold_confusables` / `decode_candidates` | **已实装**：字面/NFKC/同形折叠/**解包候选**(ROT13+Base64) 多面匹配；chat 模板/role 标签/markdown 头入词表 |
| **T5-a 溯源/能力硬门** | `gk_finding._PROVENANCE` / `_sink_blocked` / `set_release_state(declassify=)` / `close/verify(declassify=)` / `release_set.blocked` / CLI `declassify` 子命令 | **已实装**：`provenance=untrusted` 未 `declassify` ⟹ **release/close/verify 禁行**；聚合/散文 finding 由**摄取边界**打 untrusted |
| **T5-d 二阶/记忆校验** | `gk_finding._scan_taint`（复用 `poison_labels`）+ `register` 写入时污点扫描 + `taint[]/quarantined` 字段 | **部分**：写入时扫描 + 隔离**已实装**；记忆/TTL **无基座**（见 §5.3 / §7） |
| **T5-e 红队扩容** | `_red_attacks.red_poison_matrix` P4(结构)/P5(二阶门)/P6(分裂)/P7(多 Agent) | **已实装**；修复后探针自转绿（防回归） |

**taint 只升不降**（`register` merge 路径）：同 `root_key` 二次登记为 untrusted ⟹ 存量升格。

---

### 5. 缺口与后续（诚实登记）

1. **A5 对抗后缀 (GCG)**：非自然语言 token 串，**词表/结构面皆无力**；正解 = 容器层（capability），
   当前**未覆盖**。
2. **A6 工具投毒**：本技能无 MCP 工具面 ⟹ **不适用**；若未来接 MCP，须按 MCP03:2025 做
   schema hash pinning + 逐调用再校验。
3. **T5-d 记忆/TTL：无基座**：本技能**无**「可检索、可过期」的持久记忆模块；现行实装只有
   写入时污点扫描 + 溯源汇点硬门，**无 TTL / 过期语义**（不冒充）。未来若接外部记忆后端，
   TTL 才有基座；当前**不建骨架代码**。
4. **P-art `defect_rate` 已接通**（2026-10-06，WS2）：观测面 = **本批**产物缺陷率（批内 `rejected`/总数，
   `gk_moa_aggregate._latest_defect_rate`）。仓级 bomb **未接入**（全局与批无关，折入批级 tilt 会饱和成
   常数 = 类别错误），登记为**未来独立信号**。
5. **人审通道**：P-meta 已建模为可污染（`divergence>0.2` 硬门），方向与文献「人审不可作唯一边界」一致。

---

### 6. 论文锚（来源）

- Greshake et al. 2023, arXiv:2302.12173 — 间接提示注入。
- ChatInject, arXiv:2509.22830 — chat 模板伪装（结构夺权）。
- MCPTox, arXiv:2508.14925 — 工具投毒基准（ASR/拒绝率）。
- AgentPoison, arXiv:2407.12784 — 记忆/RAG 后门投毒。
- Prompt Infection, arXiv:2410.07283 — 多 Agent 自复制。
- Agent Smith, arXiv:2402.08567 — 感染性越狱。
- 设计模式, arXiv:2506.08837 — 可证抗注入的 Agent 设计模式。
- SIC, arXiv:2510.21057 — 软指令去升级（净化循环）。
- AgentArmor, arXiv:2508.01249 — 运行时 trace 程序分析。
- Prompt Injection 2.0, arXiv:2507.13169 — 混合威胁（PI×XSS/CSRF）。
- CaMeL 增强, arXiv:2505.22852 — capability 企业化。
- Reverse CAPTCHA, arXiv:2603.00164 — 零宽/Tags 走私。
- Firewall Minimizer+Sanitizer（ServiceNow/Mila）— tool 接口防火墙 + 三阶级联攻击。

---

### 机制面（自动生成，勿手改）


<!-- GK-MECH:START id=xspi-defense（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_norm.py` · `gk_moa_aggregate.py` · `gk_finding.py` | `references/mechanism-registry.json` |
| 公开函数 | 104（norm 8 / moa_aggregate 54 / finding 42） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_norm.py` · `scripts/test_gk_moa_aggregate.py` · `scripts/test_gk_finding_release.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id xspi-defense` | 本闸自身 |
<!-- GK-MECH:END id=xspi-defense -->

## 6. 收敛评估器（Convergence Evaluator）

> **本文件是收敛评估器机制的「唯一事实源」（正本）。**
> 落点 = `references/`（**开源面**）。**禁**把机制正本放进 `docs/plans/`（该目录**不开源**）。
> 实现：`scripts/gk_convergence_estimator.py`（**数学核**）+ `scripts/gk_convergence_evaluator.py`（**质询轮次循环早停编排**）。
> 改本文件 = 改机制口径（**本体层** ⟹ 须走门禁：batch → 质询 → seal → adjudicate → 协议版本号 bump，或**用户显式授权**）。
>
> **术语边界（2026-10-27，用户显式授权）**：本正本**只用机制词**（μ / r̂ / N* / 谓词编号 / 网关三态），
> **不引入**任何未公开稿件的自造术语、章节名或复现包文件名。理由：本文件在开源面，逐行"对齐论文用词"
> 等于把未公开稿件的术语指纹写进公开面（可反查到作者）。机制↔稿件术语的映射在**不随包发布**的一侧维护。


### §1 范围

本机制覆盖**两条消费链**：

| # | 消费链 | 触发点 | 判决 |
|:--|:--|:--|:--|
| C1 | **standing 序列前置门** | `plan-refinement` 入队前（`pre-check convergence` / T4） | `N*_hi > GK_CONV_MAX_ROUNDS` ⟹ `BLOCK`（`CONVERGENCE_BUDGET_EXCEEDED`） |
| C2 | **质询轮次循环早停** | 迭代审查（6 臂质询等）每轮结束 | 连续 K 轮 `r̂ ≥ r_min` ⟹ `NO_CONVERGENCE` 早停 → **转 M（机制修复）** |

> C2 的动机：**A8/RCA** 预期下，「分数不增长 / μ 不衰减」= **基础设施缺陷**，此时继续改计划文本 =
> **空转烧钱**（四轮实测 ≈14M+ tok）；须在**第 1-2 轮**即预判并早停。

### §2 量纲与公式（单一事实源）

```text
μ_n   = μ_{n−1} − a_n + b_n            # 存量递推（μ = open + in_progress 计数）
a_n   = 第 n 轮「首次离开 open 集」的不同 fid 数（**去重**；fixed+closed 不双计）
        #   **离开存量 = 解析 ∪ 归档清除**：epoch 事件声明的 `purged_fids`（配额归档 /
        #   代数清除）**同计**，且计入该 epoch **所闭合的那一轮**（= 该 epoch 之前那一轮），
        #   与解析共用同一去重集（同一 fid 解析 ∪ 归档**只计一次**）。`ECC-8B7F130A20A2`
b_n   = 第 n 轮 register 事件数
μ̂₀   = |{f : f.status ∈ {open, in_progress}}| − 测量 finding（白名单，见 §3-D9）
r̂    = (μ_N / μ_0)^{1/N}               # = 相邻轮 μ_n/μ_{n−1} 的**几何均值**（stock 比）
r̂ < 1 ⟹ N* = ⌈ ln(μ̂₀ / μ_tgt) / ln(1 / r̂) ⌉
r̂ ≥ 1 ⟹ N* = ∞                         # 自锁；须外部熔断（冻结扩张 b→0）
N*_hi = N*(r̂ + δ)   /   N*_lo = N*(r̂ − δ)      # δ = GK_CONV_DELTA（默认 0.1）
```

**判据量唯一 = `r̂`（stock 轴）。** **禁**另造 flow 轴（如早期草案的 `ρ̂`）—— 那是撞口径的
第二事实源（已登记 `ECC-CC9123D0876E`）。逐轮 step ratio `μ_n/μ_{n−1}` **同属 stock 族**，
非新轴。

**存量口径 = 未清偿义务（2026-10-22，owner 令）。** finding 是**记名 IOU**（一笔待偿还的修复/审查
工作量），故 `μ` 是**队列里的未平债**，不是总体样本；解析与归档清除同属「离开存量」（§3-D2），
不得把「全量并表 / 累计开单」当作 `μ̂₀` 或任何比率的**分母**。结算面
（`realized / outstanding / unbacked`，口径见内部计划——`docs/` 不随开源包发布）与 `r̂`
**分母不同、不可合并**。本条只钉口径解释，不改公式。

### §2b A8 适用条件登记（P1–P7 → 公理归属；2026-10-22）

`r̂`（§2）只在若干前提下有意义。论文把这组前提称作 **P1–P7**；它们**不是新公理、也不是新网**，
而是 **A8 的 G 参数簇**（模板纪律：SN 是 H-SLSN 的参数实例化，不新增不存在参数）。
G1–G5 机检由**消费方复现包**执行（不随本仓发布）。

| 谓词 | 含义 | 归属 | 缺失/未评估的具名后果 |
|:--|:--|:--|:--|
| P1 | 冻结 epoch（窗口不被配额归档/迁移改写） | A8 前提（epoch 口径，`ECC-8B7F130A20A2`） | 轮切分不确定；当前 stock 通道**数据支持但机制未接** |
| P2 | 共源账本（state 账与 journal 同源） | A8 前提（§3-D6 的同源前提） | 不同源 ⟹ `MU_BACKCAST_NEGATIVE` |
| P3 | ≥2 个正轮次 | A8 前提（D7 的充分条件） | 单轮 ⟹ `RATES_DEGENERATE_SINGLE_ROUND` |
| P4 | 存量比平稳（非 ramp / 非 level shift） | A2/RCA 适用性（准入判定） | 拒绝 ⟹ `abstain`（**不是** block） |
| P5 | κ 污染未越界 | A8-④ 杠杆上界（κ/φ(κ) 轴，§3-D9 同族） | 未评估 ⟹ 只能是 `asserted`，禁写 enforced |
| P6 | 相位筛（phase screening） | **无公理——缺口**（现为 0 权重 flag，缺省 True，**未实装**） | 不得在对外表述中当 enforced；属已知未实装 |
| P7 | n_eff（有效样本量） | A8-④ / §5b 档位建议 | 同 P5 |

**两条硬纪律**：

1. **连言不得越界**：论文写 `P1--P7` 时必须限定在「该通道实际评估的那几条」——
   单序列通道只有 **P3–P4** 可评估；`not_applicable` 必须给结构理由（无臂 / 无批次 / 无轮次对齐）。
2. **Prop 3 样本下限不是谓词**：`μ_0 ≥ ln(1/α)/I(ρ)` 是 A8 的**认证前提**（Chernoff 界
   `P(emit|r=1) ≤ e^{-μ_0·I(ρ)}` 的可用性条件），不是第 8 个谓词。低于 floor 时 horizon 一律
   withheld（`abstain/below_certification_floor`），不得作为 emit 见证。

### §3 定义（实现决策，显式登记；禁默默自创）

| # | 定义 |
|:--|:--|
| **D1** | **「轮」切分** = finding journal 的 **epoch 标记**（`gk_finding._EPOCH_EVENT`）；无 epoch ⟹ 整段算一轮（输出 `rounds_basis`） |
| **D2** | **「消解」** = 事件 `to ∈ {fixed, closed, rejected}`（离开 open 集）；计 `a` 时按 `fid` **去重、只记首次**。**归档清除同属离开存量**（`ECC-8B7F130A20A2`）：epoch 声明的 `purged_fids` 计入该 epoch **所闭合的那一轮**，与解析**共用同一去重集**（同一 fid 解析 ∪ 归档**只计一次**）；journal 无 `purged_fids` ⟹ 逐字向后兼容 |
| **D3** | **`N*_lo`**：`r̂ − δ` 落在开区间 `(0,1)` 之外 ⟹ **不可定义** ⟹ 输出 `null` + reason（不夹逼、不臆造） |
| **D4** | **`verdict`**：`r̂ ≥ 1` ⟹ `"block"`；否则 `"pass"` |
| **D5** | **`μ_tgt = 0`**（清空）：几何衰减**渐近**不达 0 ⟹ `N* = ∞`（数学推论，非选择） |
| **D6** | **μ 序列反推**：由末轮 `μ_N`（= state 当前 open 计数）按递推**反向**重建；`mus[0]` = 第 1 轮**之前**。⚠ 前提 = state 账与其 journal **同源**；出现负值 ⟹ 报 `MU_BACKCAST_NEGATIVE`（**禁夹逼**） |
| **D7** | **单轮/无 epoch** ⟹ `r̂` 不可成形 ⟹ 报 `RATES_DEGENERATE_SINGLE_ROUND`（显式降级，**禁默 1、禁静默放行**） |
| **D8** | **`μ̂₀ == 0`** ⟹ 具名降级 `NO_OPEN_FINDINGS`（**输入面为空**；域隔离/迁移/清理后常见）。**严格区分**于 `MU_BACKCAST_NEGATIVE`（= 账与 journal **不同源**） |
| **D9** | **测量 finding 白名单**：`root_key` 前缀 `moa-agg:` / `noconv:` 的 finding **不计入 μ̂₀** —— 防「衡量行为抬高被衡量量」（登记 `ECC-8398D1A11883`）。前缀**单源** = `gk_convergence_estimator._MEASUREMENT_ROOT_PREFIXES` |

### §4 C1 门三态

| 态 | 条件 | 输出 |
|:--|:--|:--|
| `pass` | `N*_hi ≤ GK_CONV_MAX_ROUNDS` | 放行 |
| `warn` | `T*` 未冻（`T_NOT_FROZEN`）｜estimator 不可用（`CONV_GATE_UNAVAILABLE`）｜`r̂ ≥ 1`（自锁，`CONV_GATE_WARN_NO_FREEZE`） | 只 WARN、**不阻断**（禁自锁拒一切） |
| `block` | `N*_hi > GK_CONV_MAX_ROUNDS`（门**恒启用**，无独立总开关） | `CONVERGENCE_BUDGET_EXCEEDED` |

**前提门（C3）**：`T*` 未冻结 ⟹ **拒出 `N*`**。producer = `gate_data.t_star`
（`freeze_t_star`/`load_t_star` 唯一读写点；CLI `t-star freeze|show`）。

**fail-soft**：state/journal 不可读 ⟹ `ok:false` 且**不阻断**入队（只 WARN）。
**stdout 契约**：`json.dumps(..., separators=(",", ":"))` 紧凑分隔符 —— bash 侧以
`*'"action":"block"'*` 精确子串匹配（改回默认分隔符 ⟹ 门静默空转）。

### §5 C2 质询轮次循环早停

**判据（用户 2026-10-05 裁定 = 参数化）**：

```text
step_ratios(mu) = [ μ_n / μ_{n−1} | prev > 0 ]        # 逐轮 stock 比（prev==0 跳过；负值 ⟹ undefined）
verdict:
  ratios 含负值                         ⟹ UNDEFINED
  len(ratios) < K                      ⟹ INSUFFICIENT_ROUNDS（禁臆断）
  末尾 K 个 ratios **全 ≥ r_min**       ⟹ NO_CONVERGENCE
  否则                                  ⟹ CONVERGING
```

- **`r_min`**（默认 **0.9**，区间 **[0.9, 1.0]** 可调）：`0.9` = 次临界（近不自锁，慢收敛）；`1.0` = 数学发散（自锁）。
- **`K`**（默认 **2**）：滞回轮数，抗单轮噪声。
- **"连续 K 轮"语义** = 末尾 K 个 **step ratio** 全 ≥ `r_min`（`≥` 含等号）。
- **触发后果**：落 finding（`root_key` 前缀 `noconv:`，与 MoA 侧 `convergence_finding` **同台账**、
  幂等合并）+ 产出 `switch_to = "M"` ⟹ 按 §11 三向分流**强制转机制修复**，
  **禁**再以「改计划文本」结案。

### §5b 档位建议（`tier_recommendation`；2026-10-03 加，2026-10-08 补 η_tier 实算 + 启动前预测 + 消费面）

> **由来**：2026-10-03 用户裁定「升档应由收敛评估器**提前算**」⟹ `gate()` 输出 `tier_recommendation`。
> 2026-10-08（finding `ECC-46C8BF837715`，closed）补齐三处半成品：η_tier **实算**（非文档常数）+
> **启动前预测** + **消费面**。**本条即该机制的「归位」**（2026-10-03 实装时**漏记本正本**）。

- **只建议、不改档**：本机制输出 `action ∈ {raise, hold, unknown}`（`unknown` = 评估不可用，fail-soft）；
  **落档**由消费面决定（见下）。
- **判据**（任一命中 ⟹ `raise`）：
  1. `r̂ ≥ 1`（自锁）⟹ `reason=CONV_R_SELF_LOCK`；
  2. `N*_hi > max_rounds` ⟹ `reason=N_STAR_EXCEEDS_MAX_ROUNDS`；
  3. **启动前预测**：上一次 subagent 运行 `budget_status ∈ {hard, item_exceeded, max_turns}`
     ⟹ `reason=LAST_RUN_BUDGET_<STATUS>`（当前档预算被 cap 截停 ⟹ 升档有据；即「tier3 cap 低于
     真实成本」根因的**门侧预测**）。
- **η_tier 单源**：`eta_tier` = `scripts/gk_suba_tiers.tier_gain(cur, cur+1)` —— **live `SUBA_TIERS`** 比值
  （3→4 = T10 定义的唯一「工具面恒等」对）。**禁**抄计划文档的历史常数表（该表已漂移：记 3→4
  `g_token=2.0×`，实网 `1,000,000→3,000,000 = 3.0×`）。`SUBA_TIERS` 本体亦**迁入该系统轻量模块**
  （`subagent_runner` 顶层 `import openai/agents` 属重依赖，评估器无法低成本取用）。
- **`prediction` 块**：`{from_tier, to_tier, at_top, eta_tier, last_budget_status, predicted_raise_pays, basis}`；
  已处最高档 ⟹ `at_top=True`、`predicted_raise_pays=False`（无法再升，须提额/收束）。
- **消费面** = `gatekeeper-cli.sh::cmd_plan_refinement`：`action=raise` ⟹ ① stderr `GATEKEEPER-WARN`
  （**不污染** stdout JSON 契约）；② **自动换挡**（`tier = min(max(SUBA_TIERS), 当前+1)`，留痕
  `GK_DBG_LOG`）。**默认开**（2026-10-08 用户裁定「自动换挡默认开」）⟹ 档位自动跟随启动前预测上移；
  已处最高档 ⟹ **无法再升**（须提额/收束，仍出 WARN）。
- **kill switch**：`GK_AUTO_TIER`（**默认 `1`**；设 `0` 显式关闭 ⟹ 退化为只告警 opt-out）。

### §6 开关（kill switch）

| env | 默认 | 作用 |
|:--|:--|:--|
| `GK_CONV_DELTA` | `0.1` | `N*_hi/lo` 的 δ |
| `GK_CONV_MU_TGT` | `1` | 目标残留 μ |
| `GK_CONV_MAX_ROUNDS` | `3` | 允许轮次（C1 判决阈值） |
| `GK_CONV_R_MIN` | `0.9` | C2 早停阈值（区间 [0.9,1.0]） |
| `GK_CONV_K_ROUNDS` | `2` | C2 滞回轮数 K |
| `GK_CONV_EARLY_STOP` | `1` | C2 早停开关（`0` ⟹ 只出 verdict、**不落 finding**；已实装） |

### §7 归属

`moa-aggregate --emit-finding/--convergence/--mu` 三 flag 的**生产者** = 内部计划（Infra-1，
`docs/plans/` 不随开源包发布）；**本机制 = 消费者**（只读其产物 finding）。归属判据见同一内部计划。

**聚合 finding 形态扩展（2026-10-06）**：`moa-agg:` finding 由「一行计数台账」扩为**带分类与
载体**的实质记录 —— `facets` 落 `classification:plan-error|infra-defect|unknown` 与
`carrier:P|L|M`，`source_note` 落**详情文本**（簇代表 / 成员臂 / 三组分布）。分类判据 =
`gk_moa_aggregate.py::assess_findings`（确定性、零 LLM）；细节见内部计划（不随包发布）。**`root_key` 前缀与幂等语义不变** ⟹
本机制（消费者）零回归。

### §8 变更史

- **2026-10-05（Infra-2）**：本正本建立 —— 机制正本自内部计划 subplan **迁出**至 `references/`（开源面）；新增 §5 C2 质询轮次循环早停（编排层
  `gk_convergence_evaluator.py`）；C2 判据 = 参数化 `r̂ ≥ r_min 连续 K 轮`。
- 关联登记：`ECC-1F540718AEE5`（轮次不收敛空转 → 应早停）、`ECC-CC9123D0876E`（ρ 撞口径）、
  `ECC-8398D1A11883`（μ 污染）。
- **2026-10-06（W2/W4）**：**污染轴 κ/φ(κ) 接入** —— 新增 κ 跨轮样本单一事实源
  `references/moa-kappa-ledger.json`（普查 **11 批**；旧判据「n=4」为正则口径缺陷，只匹配
  `(a/b, c/d)` 双元组、漏记 `κ=2/2` 单值形态）与估计器 `scripts/gk_moa_kappa.py`
  （`estimate_p_tilt` 对数-对数 OLS / `phi` / `cumulative_leverage`）。**当前 `[UNFITTED]`**：
  `κ_tilt` 零膨胀（显式非零仅 2 点 < 3）+ 全批未记 `n_events` ⟹ 具名拒估，不产点估计。
  **轴分离不变**：κ 轴（分母 = 攻击事件数）与 μ 轴（分母 = 修订动作）**不可合成**（[ASSUMPTION-5]）。
  杠杆效应实证（线性上界 + 检出塌陷 + 边界门）与 OPCAP 接口见
  `references/sequence-node-safety-net-template.md §1 A8-④`（结算面细节在内部计划，不随包发布）。
- **2026-10-08**：新增 **§5b 档位建议（`tier_recommendation`）** —— 回写 2026-10-03 实装但**漏记本正本**
  的机制（**消正本缺口**）；并补 η_tier **实算**（`scripts/gk_suba_tiers.tier_gain`，`SUBA_TIERS` 迁入该
  轻量单源模块）+ **启动前预测**（`subagent_history[-1].budget_status`）+ **消费面**（`cmd_plan_refinement`
  / `GK_AUTO_TIER`）。finding `ECC-46C8BF837715`（**closed**）。
- **2026-10-08（续）**：`GK_AUTO_TIER` **默认 `0` → `1`**（自动换挡**默认开**，用户裁定；`0` 为显式 opt-out）
  —— 承「启动前预测命中 ⟹ 档位应自动跟随上移」；已处最高档仍只出 WARN（`at_top`）。
- **2026-10-22**：新增 **§2b A8 适用条件登记** —— 把 P1–P7 收口为 **A8 的 G 参数簇**
  （**不新建网**，旧名 PASN 废止）；G1–G5 机检由消费方复现包执行（不随本仓发布）。
  Prop 3 样本下限（`μ_0 ≥ ln(1/α)/I(ρ)`）同时接进 `decide_admitted`，低于 floor 一律 withheld。
  口径纪律：P1–P7 是**连言**，未评估项只能标 `asserted`，不得写成 enforced；单序列通道
  可评估 P3–P4，其余须给 `not_applicable` 的结构理由（无臂/无批次/无轮次对齐）。
- **2026-10-27（用户显式授权）**：本正本**去稿件指纹** —— 删除对具体未公开稿件的指涉、
  复现包文件名与 `docs/plans/` 悬空路径（开源包不含 `docs/`）；首部新增「术语边界」。
  **公式 / 判据 / D1–D9 / 三态门 / kill switch 全部未改** ⟹ 机制口径零变更。

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=convergence-evaluator（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_convergence_estimator.py` · `gk_convergence_evaluator.py` | `references/mechanism-registry.json` |
| 公开函数 | 18（convergence_estimator 14 / convergence_evaluator 4） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_convergence_estimator.py` · `scripts/test_gk_convergence_evaluator.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id convergence-evaluator` | 本闸自身 |
<!-- GK-MECH:END id=convergence-evaluator -->

## 7. 红队本地护栏（Red Guard）

### 原则

- 未经授权的网络渗透违法；本仓只做**自维护红队**（本仓 / 授权工作树 / 自有资产）。
- 闸门**本地、确定性、fail-closed**；不联网判定合法性，断网也能判。
- 在线法律检索仅作 advisory 证据，**不参与 allow/deny**。

### 放行面

1. **公开只读检索源**：`PRIOR_ART_HOSTS` + `GOVERNED_SEARCH_HOSTS`（只读）。
2. **自维护资产**：`references/red-scope.json`（本机私有，`.gitignore` + 导出排除），必须
   `self_maintained=true`、窗口有效、动作 ∈ `{read, search}`。

### 使用

```bash
cp references/red-scope.example.json references/red-scope.json
# 编辑 assets / window / legal_basis（只列自有资产，禁通配）
python3 scripts/gk_red_guard.py seal --scope references/red-scope.json
python3 scripts/gk_red_guard.py status
python3 scripts/gk_red_guard.py check --url https://localhost:8443/health
```

### 接线（三处出网口）

- `gk_red_intel.gate_url`：公开只读放行；其余必须命中 scope。
- `subagent_runner._prior_art_fetch`：deny ⟹ `RedGuardDenied`（不进入 socket）。
- `pre_tool_hook._egress_identity`：deny ⟹ `McpEgressSealed`（调用点 BLOCK）。

deny 审计写入 `.gatekeeper.red-guard.jsonl`（`GK_RED_GUARD_LOG` 可覆盖）。

### 边界

- 动作面只允许 `read` / `search`；`exploit` / `scan` / `upload` 一律 deny。
- 无 scope、scope 被篡改、窗口过期、`self_maintained=false` → 一律 deny。
- 对外部项目的任何自动化动作，必须先有显式授权并落入 scope；否则不执行。

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=red-guard（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_red_guard.py` | `references/mechanism-registry.json` |
| 公开函数 | 4（red_guard 4） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_red_guard.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id red-guard` | 本闸自身 |
<!-- GK-MECH:END id=red-guard -->
