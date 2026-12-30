# ZTHL Aegis v1.0.0 — 发布说明

> 本文件由 `scripts/gk_release_notes.py generate` 从 git 历史生成；两轮检测见 `check`。生成后仍须人工润色与事实核对。

## 性能红利（自动生成）

| 项 | 值 | 来源（可复算） |
|:--|:--|:--|
| 基线提交 | `36737ccc` | `bench-baseline.json:git_head` |
| 场景数 | state 12 / gate 10 / satellite 6 | 同上 `benchmarks.*.scenarios` |
| 过期阈值 | —（提交） | 同上 `stale_after_commits` |

本版触碰 **3** 个性能面机制模块 ⟹ 发布前须按 `scripts/gk_bench_{state,gate,satellite}.py --full` 重采基线，并确认差异属有意变更而非退化。

- `gatekeeper-cli.sh`
- `scripts/gk_json_utils.py`
- `scripts/gk_state_patch.py`

## 架构进化（自动生成）

| 机制 | 正本文档 | 触碰入口 |
|:--|:--|:--|
| `sdk-contract` | `references/plan-sdk.md` | `gk_sdk_schema.py` · `gk_sdk_log.py` · `gk_sdk_mcp_bridge.py` · `client.py` · `gk_mcp_loader.py` |
| `merge-gate` | `references/delivery-pipeline.md` | `gk_merge_cli.py` · `gk_merge_guard.py` · `gk_merge_hook.py` |
| `worktree-pool` | `references/runtime-base.md` | `gk_worktree_pool.py` · `gk_worktree_owner.py` · `gk_route_center.py` |
| `audit-lifecycle` | `references/review-defense.md` | `gk_audit_state.py` |
| `release-pipeline` | `references/delivery-pipeline.md` | `gk_public_bridge.py` · `gk_list_registry.py` |
| `release-cadence` | `references/delivery-pipeline.md` | `gk_release_cadence.py` |
| `hook-contract` | `references/runtime-base.md` | `pre_tool_hook.py` · `gk_branch_guard.py` |
| `state-storage` | `references/runtime-base.md` | `gk_json_utils.py` |
| `convergence-evaluator` | `references/review-defense.md` | `gk_convergence_estimator.py` · `gk_convergence_evaluator.py` |
| `credit-economy` | `references/economy.md` | `gk_budget_ledger.py` · `gk_quota_bank.py` |
| `xspi-defense` | `references/review-defense.md` | `gk_moa_aggregate.py` · `gk_finding.py` |
| `plan-writing-safety-net` | `references/plan-sdk.md` | `gk_plan_lint.py` |
| `plan-refinement` | `references/plan-refinement.md` | `gk_moa_aggregate.py` |
| `project-review` | `references/plan-sdk.md` | `gk_project_review.py` · `gk_project_review_calibrate.py` |
| `test-gate` | `references/delivery-pipeline.md` | `gk_test_gate.py` · `_accept_cli.sh` · `gk_watchdog.py` |
| `state-write-path` | `references/runtime-base.md` | `gk_state_patch.py` · `gk_state_route.py` |
| `session-bus` | `references/runtime-base.md` | `gk_session_mail.py` |
| `red-vectors` | `references/review-defense.md` | `gk_threat.py` |
| `moa-judgment` | `references/review-defense.md` | `gk_moa_kappa.py` |
| `self-check` | `references/maintenance-selfcheck.md` | `gk_self_check.py` |
| `doc-consistency` | `references/maintenance-selfcheck.md` | `gk_doc_align.py` · `gk_docgen_facts.py` · `gk_mechanism_docs.py` · `gk_mechanism_autogen.py` · `gk_postmerge_check.py` |
| `measure-collect` | `references/measure.md` | `gk_measure_collect.py` |
| `sdk-gap` | `references/plan-sdk.md` | `gk_sdk_gap.py` |
| `xplat-audit` | `references/xplat-audit.md` | `gk_xplat_audit.py` |
| `bench-chain` | `references/maintenance-selfcheck.md` | `gk_bench_chain.py` |

新增面（`v0.11.1..HEAD`：`references/` 45 份、`scripts/` 33 个）：

- `references/agent-families/F-plan-gate-L.json`
- `references/agent-families/F-plan-gate-M.json`
- `references/agent-families/F-plan-gate-P.json`
- `references/bench-coverage.md`
- `references/delivery-pipeline.md`
- `references/gk-sdk-usage.md`
- `references/kappa-reference/expected_kappa.txt`
- `references/kappa-reference/kappa-ledger-reference-11b.json`
- `references/maintenance-selfcheck.md`
- `references/measure.md`
- `references/measurements.json`
- `references/oneclick-chains.json`

## 安全哲学（自动生成）

| 不变式 | 主张 | 代码锚点（逐条验证） |
|:--|:--|:--|
| `single-entry` | 主干的任何前进都必须经过唯一合并入口，git 侧由 reference-transaction 钩子复判 | ✅ `scripts/gk_merge_hook.py` |
| `ticket-ttl` | 通行票据一次性、带签名、900 秒过期，绑定目标引用与旧值 | ✅ `scripts/gk_merge_hook.py` |
| `protected-region` | 门禁自身的受保护区不允许被任何合并削弱，缩水即拒绝 | ✅ `scripts/gk_merge_guard.py` |
| `export-allowlist` | 导出白名单制：默认全拒、显式放行，每条排除与豁免都必须写理由 | ✅ `references/oss-export-whitelist.json` |
| `no-force-push` | 发布桥没有 force push 路径，远端必须在允许清单内 | ✅ `scripts/gk_public_bridge.py` |
| `warn-not-red` | 预检只在 FAIL 时判红；WARN 表示环境能力不足或已确认可接受 | ✅ `scripts/gk_release_preflight.py` |
| `c4-private-only` | 提交数回环只在私仓生效，公开镜像的单提交历史不参与计数 | ✅ `scripts/gk_release_notes.py` |

## 新增

- 反查词表接入发布桥 + exported 语义修正 + PW-14 正本影响声明（`a21785dd`）
- 计划质询正本改为代码派生（gk_plan_refinement_doc）（`68a1d279`）
- 开源项目申报前置评审 v1 + 梯度校准（`a064601b`）
- 用例耗时采集钩子（每 worker JSONL，调度优化 A 步）（`b057eafc`）
- 心跳判活 + --heartbeat + EXIT_CODE 诊断（防长用例误杀）（`832c33cb`）
- 大删硬闸（仓库内递归删除无条件拦截）+ worktree 缺文件检测/恢复（`def7bac5`）
- 漂移分类分档 + 事实块限定 + 写作层插槽（`f703be63`）
- κ 冻结夹具 + parity 测试 + 写作参考模板自动生成（`bf8c8eba`）
- 会议六字段投影（post37）——_official_form + 机检 + review_form 配置（`01d127d6`）
- 魔搭优先 + 上游新版本探测（upstream_latest WARN）（`7ee72d6e`）
- PDF 标签闭合检查 + 可读性检查（post38）（`3d57f131`）
- pc-sim 增加随机极端模式（标准评审分布样本）（`1b2e5372`）
- 机械层 0-API 检查 + 深度评审表达必答块（`c75296a4`）
- 额度银行借贷 RFC + 最小实现（闲置额度/零利率/冻结+降 max）（`73b9471a`） `[计划]`
- 完整性事故防护（integrity_profile/precheck/full_hedge/集中度上限）（`aabbc125`）
- 合并后自动重算机制正本（GK-MECH 块）（`db55ea0f`）
- 方向偏好信号 schema + TTL 状态机 + 红队臂（顶会指挥棒·信号层）（`9ae62ba1`）
- 方向组合对冲 --hedge + hedge_report（集中度/重合/覆盖/正交四硬约束 + 红队臂）（`0a1d2afe`）
- gk_sdk_schema.py validate/--check + schema 请求响应契约（四动词）（`99008ee2`）
- gk_sdk Client + parity 对拍 + 生成式样例 + merge 闸接契约门（`7237f758`）
- propose 级三动词（release.preflight/chain.plan/key.rotate.propose）+ 只读不变量测试（`c75c908a`） `[计划]`
- 类型/枚举 + 协作式超时 + 资源上限（Client timeout/max_items）（`67c5c84c`）
- 收口小口子（锚签名/x-status 枚举/CLI 对拍/state_file 默认/status 过滤）（`7a0bd47f`）
- quickstart 参考客户端 + 夹具 + 结构测试（A 簇收尾）（`45f73c54`）
- review.aggregate 形状适配 + 委托 parity（复用 MoA，禁第二实现）（`14b50a82`）
- 申论视图（复用 render_html 基座）+ 四段证据锚机检 + 测试（`1520bf18`） `[计划]`
- capabilities 动词 + --check-coverage 双向覆盖 + 自动刷新正本 sdk-contract（`44a145e9`）
- 溢出逆出口(closed裁剪/byte方向/restore/核销回灌) + 会话间 mailbox（`149f49cf`）
- 测试统一中台（总时长红线 + 基线自修剪）+ R0.16b 入口闸 + 机制正本（`52d8fa11`）
- 顶层 mail CLI + S4 AMP message 采集接线；机制正本自动刷新补漏（合并闸 --staged 覆盖度 + audit-docs C9）（`f985dc91`） `[计划]`
- 信封限长/指针传递 + 广播独立配额 + peers 发现 + HMAC 验签（`884fe6ea`）
- 机制正本全自动吸收/扩展（合并闸内 autogen + 统一重算派生面）（`d45eb2a2`）
- 绑定键 set-top 由「告警」升级为「拒写」（方案 A 收口）（`9a59f288`）
- ATC evidence axis + measurement facts chain + undeclared-axis visibility (ECC-BF14780B03C8)（`016007e7`）
- delivery tracking + read receipt; fix(merge): mech-docs before facts (ECC-6DF22F4E5753, ECC-02950E71A537)（`bdf42e2c`）
- majority-axis load gate + standard_backing applicable=false for ATC（`40640618`）
- bench baseline as recomputable source + staleness/drift refresh check（`ba76abde`）
- 锚自动刷新 A+B；会话域桶收口多会话写面争用（`48a459c7`） `[计划]`
- fold runtime hotspots into version baseline and nightly compare（`6f0a9769`）
- 机制入口改动而正本未同批更新 ⟹ 非阻断 WARN（owner 2026-12-24 裁定）（`02837014`）
- gate release on baseline refresh and suite add/remove（`6a291711`）
- add mechanism-to-SDK gap analyzer with five reproducible criteria（`ae5a17db`）
- 同赛道近邻集（award/accepted/preprint 分层 + R1-R4 只读机检）（`a271c99e`）
- 语料可复算检查器 + case 记录入库（n=1 → 两种 n 分离）（`fddb978f`）
- 代表作调研首轮入档 11 篇（evidence_url+署名原文必填，六室口径校正）（`f664a4cd`）
- 第六套 chain（端到端链路 + 无门禁 baseline）+ 多轮中位口径（`99bbb9ed`）
- --repeat 落到全部套件（中位口径统一，合成实现单一）（`14e134de`）
- 机制到 bench 的映射维度（registry bench 块 + 三判据 + 覆盖矩阵）（`bf943d3c`）
- 机制到 bench 三判据 + 绝对不变量 + satellite 采样重定（b=1 1000->200）（`6ec13857`）
- 三会议 PC 落盘（USENIX Sec27 7 命中/EuroSP27 2 命中/CCS27 未公布 blocked）+ role_pool.by_edition 校验 + 导师名单脱敏结构摘要（`49f78c98`）
- 门灯/节点可行性/对冲健康度/时间面/数据债/矩阵 六块人读视图（`958c9b3a`）
- 节点在轨豁免（在审票结果日 ≤ required_by ⟹ 不做 near_term 判定）（`e9d1eb2b`）
- 协议不变量模型检查（I1-I6 + 红队 7 臂自检）（`ce87fbad`）
- 六套收敛到统一采集入口 + release 真实场景 + 事实表扩面（`8b5a8522`）
- 一键链/门禁表收敛为生成块（GK-CHAINS / GK-GATES）+ 悬空引用判红（`d3be22ee`）
- 新增跨平台一致性审计（R1–R5）+ 解释器运行时自证 + 修两处裸解释器（`e26fed1c`）
- xplat 接 crossfull E2 + SDK 动词 xplat.audit + SDK gap 门禁化 P0 试点（`43c919ef`）
- bench.reviews 复核锚点收口漂移 WARN（2026-12-27）（`d2d1deec`）
- 单文件硬上限 N 10→16（owner 2026-12-27 裁定）（`ec9947a3`）
- S2c 调用审计日志（P7 落地：gk_sdk_log sidecar + client 接线 + 体检）（`aa033a15`） `[计划]`
- S2b evidence.get 回查面（第 19 动词：按 request_id/evidence_id 读 sdk-log 脱敏记录）（`ddec9360`） `[计划]`
- S7 生效判据落地（MCP 透传桥 + gap F 判据）（`fabf30aa`） `[计划]`
- S7 接线收口——gk_* 白名单自 schema 自动派生 + 桥 trace 过程探针（`6b3fd982`） `[计划]`
- 接入写作风格画像 advisory style_fit（T1/T3）（`5cae7b9b`）
- 语料扩到 12 篇（8 子域全覆盖）+ 纯文本摘要兜底 + _TOL 留一法校准（`481dbec6`） `[计划]`
- 语料定向补审计/取证 3 篇（n=12->15），分层对拍确认全刊带未被拉偏（`920b374a`） `[计划]`
- PDF 版面渲染层（overfull 磅值 + bbox 压字/越界），T4（`75281768`） `[计划]`
- 工具链探测去隐性化（engine_source/engine_version/skip_reason + self-check 项）（`5aef686f`） `[计划]`

## 修复

- FACTS 步先 check 后 write + 事实生成不再 import 子代理 SDK（`4c0ec960`）
- P0 收尾 —— 槽标签永不构成身份 + 存量 claim 迁移入口（`feb46fa0`） `[计划]`
- 注释检查改用预建 def 索引，修重复读盘导致的 SIGSEGV（`3410f362`）
- P2 首刀 —— worktree 根/宿主配置根去硬编码用户（派生单源 + env 覆盖）（`e6ef1365`） `[计划]`
- 修 self-check 瘫痪面与诱饵注册表/台账伪造（`af11c7e3`）
- P2 #3/#4/#5 去硬编码 + self-check 新增 xplat_roots 闸（`8d3550fd`） `[计划]`
- 子进程显式 UTF-8 + errors=replace（Windows 原生 git 中文输出乱码崩溃）（`c077bb7c`）
- annotated tag 也带显式身份（Windows 原生无全局 git identity 时拒发）（`c7fd6b22`）
- worktree .keys 改建 junction（跨宿主可读）+ self-check 45（`d1587658`） `[计划]`
- acquire 先归档再清 + status 实测 orphan + self-check 46（`70929f32`）
- 原生长尾三因（mkstemp 仓库根挂死/联网 BPE/单测停顿）+ watchdog stall 闸（`5d899485`）
- Windows 原生基线 + tiktoken 有界装载单源 + probe 消费者端钉住（`6571c8ad`）
- 清理历史泄露的临时基线快照 + 基线机检守卫（`0a17743b`）
- facts_sha256 排除 parity 耗时，保证同 commit 稳定（`a0f1202e`）
- 发布账本落 docs/analysis + 指纹稳定化（`2a56dc86`）
- facts 指纹只反映机制事实（排除 commit/耗时）（`972de26f`）
- 下载超时 120s→300s（魔搭整包 6.3MB 需更长窗口）（`8f23ed7d`）
- model-radar 端点回退 hf-mirror（WSL 直连 huggingface.co 不可达，16/16 次 fetch_failed）（`27db3ed6`）
- hook_registration 走 hooks.json 候选（WSL root 下不再误报 absent）（`99ed6094`）
- dependencies 兜底 ~/.local/bin（pipx 装的 markitdown 不再误报缺失）（`85c95c8c`）
- L10b 裁决登记（gk_state_forms 豁免 + 4 个经 _state_write 的 bash 写函数）+ FILES.md 刷新（`8aa9bcfa`）
- reclaim 路由事务化 Windows 原生收口 + P0-b 关闭记录（`c4f402dc`） `[计划]`
- 去除导出禁词命中（2 处）避免公开导出拒发（`ee53aec0`）
- 导出树跳过被排除面机制 + xspi-defense 机制面块移入公开段（`519389be`）
- credit-economy 登记 gk_quota_bank.py（P3 额度借贷最小实现）（`64219562`）
- 闸① 双向复算回退臂 + merge-file 环境消毒（GIT_DIR=(NULL) 假失败）（`1912147d`） `[计划]`
- 跨平台余量收口（分隔符先归一 + 宿主形态臂宿主化）（`70340b3a`） `[计划]`
- Ed25519 验签小阶点加固（P0 审计触发）+ alg 标识（`b089ac66`） `[计划]`
- 池槽隔离三块漏洞（路径归一/查询假绿/TTL 归属兜底）（`cb4640a3`）
- --root 误传池目录前置拒绝（ROOT_IS_POOL_DIR）+ 回归臂（`3872c221`）
- 删除判定收敛单源 + reclaim dry-run 零写 + 保护名单前缀（`95a0dace`）
- 主树写面闸覆盖 branch/worktree/tag 写形态 + R0.17 补 --delete/worktree move（`b4b6f829`）
- -lc 包裹归一 + 尾引号剥离，堵 worktree prune/branch -d 旁路（`3dae4428`）
- 解硬币两面——受信入口豁免 + 未委托 cleanup 拦截（`2d558aba`）
- 清理闸逃生舱改扫命令串（`6aa694bd`）
- R0.17 按动词位置判引号，消除提交信息文本误拦（`2e143736`）
- 会话级槽解析根治并发死锁；pool-acquire 同步写面指针（`3e8557df`） `[计划]`
- 收掉全量 19 条 NEW 红（6 类漂移）+ 快跑门补 7 套（`7e436c13`）
- worktree+branch 原子绑定 + 属主校验（ECC-CB6714E69884）（`49b12aec`）
- merge 后补齐 test-gate.md 文件地图并重生成 GK-FACTS/GK-REFS（`09765d4a`）
- 收掉全量 4 条 NEW + 中台摘要覆盖 + 池指针原子绑定（`cfe5a3ad`） `[计划]`
- tamper 整树克隆容忍并发写告警（非放松判据）（`e77403a8`）
- mail 命令错误双输出 -- rc!=0 时只透传真实 error 并原样上抛 rc（`c1044652`）
- 去重合并正本残留 GK-MECH 块 + 重钉 xspi-defense 锚到 review-defense:301（anchor_existence 155/661）（`96f5a50b`） `[计划]`
- 全量体检 9 个会议档案 —— 重钉数据侧摘要 + usage 去手写名单 + ATC 正本订正（`f09c65ba`） `[计划]`
- 自动扩展边界修复（注释注解/class 路由/失败回滚/重名避让）；锚解析补 references/docs 候选（155→143）（`4e948435`）
- 过期租约恢复 —— 同 sid 就地续用 + hook 归因 POOL_LEASE_EXPIRED（`dd9dca78`）
- 对侧更正为 WorkBuddy(~/.workbuddy) + 私有区 deny + 边界表扩为五门（`3b2274a7`）
- 桩派发报告落点可隔离（GK_SUBAGENT_REPORT_DIR）；剪掉基线里已修的 9 条（`1946f791`）
- worktree 缺本机 pin 时回落主树 pin（修 accept 零用例 ENV_ERROR）（`db7858bb`）
- 锚解析候选补 docs/plans 与 docs/analysis；重算事实块（含并发分支新增 measure.md）（`c23d9e30`）
- GK-MECH rows are index not facts; topic axis covers red-team/intel (ECC-445AB1AD8EBE)（`599e9ef6`）
- 派生面早退漏重算修复 + 合并后一键验收 + worktrees_extra 副本收口（`67f01e36`）
- dedup A/C/E criteria and close public-API blind spots（`029e2c6d`）
- 科室映射按 2026-12 导师名单校正（六室=认知/九室=威胁分析/十室=评测）+ 代表作按证据等级分层 + 新增 cognition 镜头（`3552bd68`）
- 票据绑定合并来源 + 基线按中位口径重采（`795bbc69`）
- merge --abort 中断自愈（P1）+ µs 指标绝对容差底（P3）（`b4c8da26`）
- bench 漂移判据对齐工作区（含未提交改动）+ 覆盖矩阵重生成（`2180be42`）
- required_by 改用会议真实节点（真实日期来源 / null，不造节点）（`004b9b16`）
- p99 采样加预热轮，去掉「谁先跑」偏差（A 方案）（`2ba55c7d`）
- 把 gk_contracts.py 登记进 protocol-model 入口（补上一轮漏登记）（`fc2f32da`）
- check 摘要如实反映 8 个生成块（原硬编码「事实块 ×3」已过时）（`329b25c0`）
- 堵一键链三处路径归一化漏洞（实测复现，非推测）（`5eb43747`）
- PW-13 域路由预演透传 domain（ECC-CF5656FAAD53）（`395f6454`）
- plan-gate P/L/M 族路由（root_key/facets 入命中面 + F-plan-gate 三族）ECC-5D35F950B952（`c8a5f098`）
- P/L/M 分载体 commit 校验（message 带 finding id + 改动面约束）ECC-8DD8DB8AC8F6（`eb4b255c`）
- 缺 --chain 前置播报 + /gk-refine 参数完整性校验（required_flags）ECC-403CD2E3612D（`34fb1ddb`）
- 参数完整性 fail-loud + 一键链 required_flags 声明式校验（`8d13f647`）
- audit --pdg/--pr 补参数完整性 fail-loud（未知 flag 与多余位置参数 rc=2）（`54b2196d`）
- --adjudicate 成功回执补 hint（链尾跳过对 stdout 消费方可见）（`a02b3541`）
- /gk-refine 改 --task-from-plan + L 族落刀面收窄 + M 族禁 SDK 并发面（`eb0fbbdb`）
- 会议画像档案补全 + page_limit=null 合法化（master 既有红收口）（`b6866f65`）
- overfull 透传到评审输出；更正「本机无 LaTeX」误判（TinyTeX 未入 PATH 但可探测）（`6afd7b23`） `[计划]`
- state-patch --set-nested 改 edit_budget 时台账补记 value_from/value_to；改全局 max 且有会话盒时告警指路 sessions.<sid>.max（`a8b36209`）

## 性能

- 锚自动重钉 I/O 收口（212s → 10s）+ 正本补会话域桶写面（`4ca0f79a`）
- 派生面与合并后验收并行 + 纯文档改动跳过派生面 + 验收快档（`f95e70da`）
- doc_align 单次读盘 + list_registry token 集缓存 + 合并后验收快档 + 正本补并行/快档（`8b44bcf6`）
- check_comment_code_mismatch 19s→1.6s（并行读 + 注释块提取一次 + 正则预编译）（`6dd572cf`）
- check_anchor_existence 5.0s→1.3s（两阶段并行 stat/读 + blob.find nearest_hit）（`7493a6c6`）
- 重采 bench 基线 @18a3ebf4（doc-release 29.7s→14.5s / merge-guard 2.82s→2.18s）+ measurements 同步（`9be7faf7`）

## 重构

- 会话级槽解析抽为 _resolve_session_worktree + 4 臂测试（`a3b21664`）
- 票据状态机契约外置，科研风险对冲族整族闭源（`ca6d5d50`）
- R5 归一单源收口（_to_wsl/_to_win/wslpath → gk_host_paths 转发）（`36737ccc`）

## 测试

- 覆盖臂按宿主分隔符/路径形态断言（Windows 原生 54 passed）（`af912a5c`）
- git 助手显式 UTF-8；tag 臂显式身份（Windows 原生不依赖全局 config）（`3e28654b`）
- git 真身直连 + session 模板仓（原生 spawn 165→109）（`aa74e16a`）
- SDK 隔离机检（无评审/模型通道、不写 state、禁第二聚合实现）（`51c84045`）

## 文档

- 补发版节奏自述 + 修文件地图漂移 + 存量机制登记（`232080c1`）
- 明确审计证据 fail-closed 与信用账本 fail-open 的边界（`a60e53df`）
- v0.12.0 发布说明（从 git 历史生成，机检 OK）（`21cc2b20`）
- B4 拆分回填（P6 清单 B4a/B4b + RFC §6 附注 + SI3 口径）（`9dc4a009`） `[计划]`
- gk-sdk/1 对接说明 + 文档结构测试（R15 四件套齐）（`6931172c`） `[计划]`
- 补 sdk-contract.md 到 references 文件地图（C3 机检转绿）（`cc7621ff`）
- 刷新正本（branch-guard + hook 写形态闸）（`25d01329`）
- 刷新正本（_TRUSTED_ENTRY_SCRIPTS 等 76 entries）（`f6969f5e`）
- 刷新正本（逃生舱正则新增符号）（`5151adb7`）
- 机制落账（单源/零写/写面闸）+ CI 快跑门扩容（hook/池链）（`6daca440`）
- session mailbox 登记进 worktree-pool 正本；finding 溢出三轴与 restore 补进 state-storage（`cf747a73`） `[计划]`
- 21 篇机制正本按类收敛为 7 篇类正本（一类一正本 + 模块分节），补登 8 个缺正本机制（`258c6d05`）
- regen facts blocks after merge (refs index + CLI line count)（`0bd8af96`）
- record nightly/release baseline refresh and suite add-remove discipline（`baceb4c0`）
- 正本补派生面早退修/散文WARN/合并后一键验收/worktrees_extra 收口 + FILES 重算（`7aabf011`）
- 重采 bench 后同步 GK-FACTS（SKILL.md / architecture-overview.md）（`0c75f26d`）
- 维护正本补 bench 覆盖闸口径（同批补齐 doc-consistency 警示）（`b7543e3c`）
- 重采 bench 基线后刷新 GK-FACTS 块（SKILL.md + architecture-overview）（`42fc0a15`）
- 总述补发版路由与不变量机检/机制登记前置闸（`7d01f191`）
- 补齐三处文档缺口（路由指针 / 不变量门 / 英文同步）+ 摊平 bench 产物不入库（`36cbc6b4`）
- 正本同批记录 8 个生成块（GK-CHAINS / GK-GATES）（`d1313029`）
- 正本同批记录 --sync 一键链与三族只读复检（`ef14550f`）
- PW-13 域路由预演须透传 state_domain（ECC-CF5656FAAD53）（`469113da`）
- --sync 只读映射族补 check:xplat / check:sdk-gap（合并 WARN 收口）（`32cc8758`）
- maintenance-selfcheck 补记参数完整性（required_flags 必填键 + CLI fail-loud）（`a988dab7`）
- maintenance-selfcheck 补记 bench.reviews 复核锚点（清 doc-consistency 正本待补 WARN）（`26edc705`）
- 补记单文件硬上限正本（credit-economy 正本待补 WARN 收口）（`dcfb2fd6`）
- review-defense 补 §8 audit --all 维护槽（sdk-log）+ audit-lifecycle 复核锚点 aa033a15（`6322dc30`）
- 正本补登 pdf_layout / style_fit 机检项与 latex_build.overfull 语义（`df138ab7`）
- SDK 使用说明迁公开正本 + 自述/索引/机制正本刷新（发版前文档收口）（`41a3fae5`） `[计划]`

## 杂项

- 合并后同步 FILES.md / list-registry（`488b4ea3`）
- 入库评审资产 + 公开导出排除面扩展（`1a95ae52`）
- 重生成 references 索引事实块（合并后漂移修复）（`db514ca6`）
- 移除 FSE 2027 工业轨票（无工业合作背景，fit 不成立）（`afb60bf7`）
- 刷新文件地图/清单/索引 + 登记两个 worktree 工具豁免（v0.12.0 预检前置）（`9b181a1f`）
- 重采 v0.12.0 发布基线（state/gate/satellite --full，WSL 环境）（`456541ef`）
- list-registry 行号随 gk_self_check 编辑重算（`b90939df`）
- FILES.md 收录新并入文件（`c8ed9c22`）
- 刷新生成物归零存量漂移（FILES.md 1004 / list-registry 73）（`b1685c42`）
- 77 entries 同步（_resolve_session_worktree）（`b30b8367`）
- FILES.md 刷新（1030 files，含 gk_session_mail + test）（`7ca77a06`）
- 忽略运行期 _mail/ 会话邮箱目录（`50f98890`）
- 重生成 list-registry（gk_merge_cli 常量条目同步）（`e21fc875`）
- 巡检周期 90→7 天（owner 裁定）+ 条目有效期分离 + --due 视图（`f6c19354`）
- 基线六段重采（runs=3；satellite n200）+ measurements/正本随动（`7d51a3b9`）
- bench 基线重采后刷新 measurements（31 entries，bench.* 与基线一致）（`ec327d27`）
- 重采 v1.0.0 基线（head 7d01f191，六段全量）（`c30c898f`）
- R5 重构后重采基线（6 套 38 场景全 ok）+ 刷新事实/测量/覆盖矩阵 + 补 check:xplat 断言（`8bf02b1c`）
- audit-lifecycle 复核锚点 aa033a15（sdk-log maintenance 不改 admit 场景）（`c17f0d14`）
- FILES.md 重算（S2c 新增 gk_sdk_log.py / test_gk_sdk_log.py 入库后）（`dfa1982b`）
- 撤 audit-lifecycle 复核锚点（锚点提交未入 master 时 staged 检查判非祖先，改合并后再钉）（`0208c568`）

## 其它

- docs/release-line-v0111 → master（合并前置闸 R0.24）（`fa1fa2e9`）
- fix/2026-11-17-oss-gates → master（合并前置闸 R0.24）（`c60c47fb`）
- fix/2026-11-17-merge-facts → master（合并前置闸 R0.24）（`cf21b2e4`）
- feat/2026-11-17-release-cadence → master（合并前置闸 R0.24）（`f3b6a8fd`）
- fix/2026-11-17-p0-token-only-claim → master（合并前置闸 R0.24）（`40d4903d`）
- docs/2026-11-18-self-description-sync → master（合并前置闸 R0.24）（`1eae0e47`）
- docs/2026-11-18-plan-refinement-canon → master（合并前置闸 R0.24）（`e564c3fe`）
- fix/2026-11-18-docalign-def-index → master（合并前置闸 R0.24）（`fb6b0954`）
- fix/2026-11-18-xplat-roots → master（合并前置闸 R0.24）（`63e4cde1`）
- fix/2026-11-18-selfcheck-redteam → master（合并前置闸 R0.24）（`73ea4244`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a552b35d`）
- fix/2026-11-18-xplat-hardcodes-selfcheck → master（合并前置闸 R0.24）（`671e03ab`）
- fix/2026-11-18-xplat-tests-platform → master（合并前置闸 R0.24）（`a8dbcabe`）
- fix/2026-11-18-native-git-encoding → master（合并前置闸 R0.24）（`ae72d299`）
- fix/2026-11-18-native-tag-identity → master（合并前置闸 R0.24）（`100ad10b`）
- fix/2026-11-18-native-test-git-helper → master（合并前置闸 R0.24）（`f26e4a85`）
- fix/2026-11-18-bridge-test-fixtures → master（合并前置闸 R0.24）（`7a8f3302`）
- docs/2026-11-18-p2-testlayer-backfill → master（合并前置闸 R0.24）（`1c4ed45c`）
- fix/2026-11-18-keys-link-crosshost → master（合并前置闸 R0.24）（`6b1b6e02`）
- master into docs/2026-11-18-postmerge-sync（GK-FACTS 冲突 + 文档重算）（`400950aa`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`0d2174e0`）
- fix/2026-12-03-pool-lease-truth → master（合并前置闸 R0.24）（`def604f7`）
- fix/2026-12-03-test-durations → master（合并前置闸 R0.24）（`e362c16b`）
- fix/2026-12-03-watchdog-heartbeat → master（合并前置闸 R0.24）（`0921cdf1`）
- fix/2026-12-03-watchdog-heartbeat → master（合并前置闸 R0.24）（`db7be0b3`）
- fix/2026-12-03-win-baseline → master（合并前置闸 R0.24）（`604d01f6`）
- docs/2026-12-06-p5-crypto-agility → master（合并前置闸 R0.24）（`e5c08f2d`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ed3d328f`）
- docs/2026-12-06-p6-external-ref → master（合并前置闸 R0.24）（`9fe722c0`）
- Merge branch 'master' into docs/2026-11-18-postmerge-sync（`2f901729`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`6f0d2bd7`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`740c6c00`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ce8d6d63`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`97a70247`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`df766f34`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`226b3080`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`c98dda1f`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`133bf713`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`246c8090`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`949795c0`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e384994e`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`09b969dd`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`7283d83f`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`338bd5f7`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`123de51a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`11103289`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`80ff0644`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`eabd50ad`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d4741fde`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`dc12022b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`0f879677`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`caa7897a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e9c75510`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`049b5952`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`009c1864`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`209b9773`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`16232f19`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d50dce1f`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`97ccb198`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a185ab5b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`da136394`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ebe90bd1`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ec268518`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`0daa0228`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`15468f09`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`13cf3bbd`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`76e5ae79`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`c3dbf5a2`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`7fed85a4`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`1d18a2a5`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`56a1737a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`97d541b6`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a3d3b907`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a70c78c6`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`b8eaeafe`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d19ea896`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`8fe87e67`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a1d87e70`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`df2b733c`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`3ad7bd6b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`9ebf215a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`beea2962`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`0141da0a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`84985104`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d56968ef`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`9b1a1167`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`1254255a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`81e67585`）
- docs/2026-12-22-p6-408-archive → master（合并前置闸 R0.24）（`c048a015`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`06641382`）
- plan/2026-12-22-b4-p3-adjudication → master（合并前置闸 R0.24）（`72e4675d`）
- docs/2026-12-22-b4-p3-adjudication-rev → master（合并前置闸 R0.24）（`563e73f0`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`72498bfa`）
- fix/2026-12-22-pool-root-guard → master（合并前置闸 R0.24）（`6a876849`）
- docs/2026-12-22-b4-split-backfill → master（合并前置闸 R0.24）（`5055b4ef`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`998f7f44`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`873f8807`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`c8d554b3`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`6e7b01cc`）
- docs/2026-12-22-sdk-r22-r29 → master（合并前置闸 R0.24）（`74ec4664`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e826c123`）
- feat/2026-12-22-direction-hedge → master（合并前置闸 R0.24）（`e673fd3a`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`9e87531f`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d019d726`）
- feat/2026-12-22-atc-profile → master（合并前置闸 R0.24）（`8a63623d`）
- feat/2026-12-22-sdk-schema → master（合并前置闸 R0.24）（`657b4a31`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`aa366b51`）
- sdk-contract 漂移门接线（CI job + ci_smoke 条件块外 --check + fast pytest 登记）（`3f408c91`） `[计划]`
- feat/2026-12-22-s4-ci-wiring → master（合并前置闸 R0.24）（`d429c826`）
- feat/2026-12-22-sdk-parity → master（合并前置闸 R0.24）（`0194eaca`）
- feat/2026-12-22-s3-propose → master（合并前置闸 R0.24）（`27d72194`）
- feat/2026-12-22-s5-docs → master（合并前置闸 R0.24）（`a14f03bc`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`c816d2c0`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`f7285e07`）
- feat/2026-12-22-s1-limits → master（合并前置闸 R0.24）（`5bc810b1`）
- feat/2026-12-22-close-gaps → master（合并前置闸 R0.24）（`0b21f097`）
- docs/2026-12-22-review-capability → master（合并前置闸 R0.24）（`1b7816ff`）
- feat/2026-12-22-a3-quickstart-2 → master（合并前置闸 R0.24）（`6055e867`）
- docs/2026-12-22-plan-s6 → master（合并前置闸 R0.24）（`71bfd567`）
- docs/2026-12-22-s6-refine-target → master（合并前置闸 R0.24）（`8f9bed5d`）
- docs/2026-12-22-r8-moa → master（合并前置闸 R0.24）（`23f491e8`）
- docs/2026-12-22-s6-r31 → master（合并前置闸 R0.24）（`98da80be`）
- feat/2026-12-22-sdk-isolation → master（合并前置闸 R0.24）（`0728f59b`）
- feat/2026-12-22-review-aggregate → master（合并前置闸 R0.24）（`b81c0972`）
- docs/2026-12-22-r32 → master（合并前置闸 R0.24）（`2fcaaa93`）
- feat/2026-12-22-essay-view → master（合并前置闸 R0.24）（`d7add49f`）
- feat/2026-12-22-hedge-verbs → master（合并前置闸 R0.24）（`1067a7a7`）
- feat/2026-12-22-r33 → master（合并前置闸 R0.24）（`f3a3ea91`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`138d1647`）
- feat/2026-12-22-s6-rest → master（合并前置闸 R0.24）（`834d0063`）
- feat/2026-12-22-three-todos → master（合并前置闸 R0.24）（`df367034`）
- feat/2026-12-22-facts-layer → master（合并前置闸 R0.24）（`041506fa`）
- feat/2026-12-22-facts-layer → master（合并前置闸 R0.24）（`7e3f0588`）
- feat/2026-12-22-facts-layer → master（合并前置闸 R0.24）（`850c3c82`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`8d804668`）
- fix/2026-12-23-branch-guard → master（合并前置闸 R0.24）（`4448443b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`6251c6f9`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`914eb4f0`）
- fix/2026-12-23-branch-guard → master（合并前置闸 R0.24）（`b8c632e8`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`78ca777c`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`b861dd77`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`5f76a485`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e596c674`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e017f093`）
- fix/2026-12-23-branch-guard → master（合并前置闸 R0.24）（`67e67311`）
- fix/2026-12-23-branch-guard → master（合并前置闸 R0.24）（`11c3516c`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`8f4b19a4`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`dd81beef`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ec3f1729`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`d1c8f676`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e83c4290`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a77176f5`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`4630539b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`07970bba`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`6bfd4a20`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`e8ff255e`）
- merge master into docs/2026-11-18-postmerge-sync（解决 GK-FACTS 生成块冲突并重生成）（`b129348e`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`94dca590`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`b0506b56`）
- Merge branch 'master' into docs/2026-11-18-postmerge-sync（`62eaae9c`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`4eb9993d`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`17cf744b`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`ad17353d`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`db3a8802`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`33c919d2`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`2350ff48`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`cfc87b33`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`4dac92d5`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`bb5067de`）
- fix/2026-12-23-test-drift → master（合并前置闸 R0.24）（`879cc95b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`e3e8ded6`）
- Merge branch 'master' into feature/std-comment-plan（`1b399284`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ca5964cf`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a4ef6dfb`）
- Merge branch 'master' into feature/std-comment-plan（`2a4b28dc`）
- feature/std-comment-plan → master（mail 信封/配额/peers/HMAC + watch 对侧更正 WorkBuddy + accept-py worktree pin 回落）（`0a96d689`）
- feat/2026-12-24-atc-evidence-axis → master（合并前置闸 R0.24）（`ba1756a1`）
- fix/2026-12-24-docgen-after-mech → master（合并前置闸 R0.24）（`3187f32b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`4d618fa1`）
- feat/2026-12-24-mail-track-merge-order → master（合并前置闸 R0.24）（`c2224417`）
- feat/2026-12-24-axis-majority-gate → master（合并前置闸 R0.24）（`198a8789`）
- feat/2026-12-24-axis-majority-gate → master（合并前置闸 R0.24）（`16c99010`）
- feat/2026-12-24-axis-majority-gate → master（合并前置闸 R0.24）（`82adcd1d`）
- feat/2026-12-24-axis-majority-gate → master（合并前置闸 R0.24）（`1e1e8990`）
- gate nightly on measurement staleness/drift check（`4161fc87`）
- feat/2026-12-24-nightly-stale-gate → master（合并前置闸 R0.24）（`697e4eda`）
- master → docs/2026-11-18-postmerge-sync（解决 list-registry.json 生成物冲突=重生成；重算事实块）（`570cb289`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`72f5cce2`）
- feat/2026-12-24-bench-runtime-suite → master（合并前置闸 R0.24）（`d085a22c`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d536f289`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`f49871b2`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`7d854c36`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`5aac6acd`）
- feat/2026-12-24-atc-2027-signals → master（合并前置闸 R0.24）（`14807f4b`）
- docs/2026-12-24-atc-2027-signal-sync → master（合并前置闸 R0.24）（`cf5a1525`）
- feat/2026-12-24-release-bench-gate → master（合并前置闸 R0.24）（`e5a429a1`）
- docs/2026-12-24-measure-refresh-discipline → master（合并前置闸 R0.24）（`e5a806cf`）
- feat/2026-12-24-sdk-gap-analyzer → master（合并前置闸 R0.24）（`dc033f21`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`48b1922d`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`1095e5c1`）
- feat/2026-12-24-sdk-gap-analyzer → master（合并前置闸 R0.24）（`d31a13a7`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`9bac3ec4`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`18a3ebf4`）
- Merge branch 'master' into docs/2026-11-18-postmerge-sync（`ea421597`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`a7d459e7`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`891e88db`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`4e8c66a8`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`89aa355d`）
- feat/2026-12-25-bench-chain → master（合并前置闸 R0.24）（`2040e537`）
- feat/2026-12-25-bench-chain → master（--repeat 全量套件，R0.24）（`2429dec0`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`c15d7f01`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`bd76fdf7`）
- feat/2026-12-25-bench-chain -> master (ticket source binding + baseline re-measure, R0.24)（`2dd9d5b0`）
- Merge branch 'master' into feat/2026-12-25-bench-chain（`534b46ef`）
- feat/2026-12-25-bench-chain → master（合并前置闸 R0.24）（`6b80df0b`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`49caf994`）
- feat/2026-12-25-bench-chain → master（合并前置闸 R0.24）（`f2a291df`）
- feat/2026-12-25-bench-chain → master（合并前置闸 R0.24）（`0d478d77`）
- feat/2026-12-25-bench-chain → master（合并前置闸 R0.24）（`1e5b29c2`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`ee6713e3`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`eeb163fb`）
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`94145526`）
- 复核并重采 runtime/chain（WARN 归因=FS 冷热，非代码退化）（`17b75eb4`）
- v1.0.0 发布说明（v0.11.1..master，496 提交）（`a5e9ab3e`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`77e1e777`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`58e1d806`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`17192d9f`）
- master 并入 docs/2026-12-26-cybersecurity-extension（生成文档冲突按 master 基底 + docgen 重算）（`79f333de`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`d425fc1b`） `[计划]`
- master 并入 docs/2026-12-26-cybersecurity-extension（生成文档重算）（`e61f2cd8`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`3179d4d7`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`ccd5ec8e`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`5c427330`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`bac2f95b`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`55a946a0`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`cfe9d6ec`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`24c88d96`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`a122dd60`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`d7e90ad2`）
- Merge branch 'master' into docs/2026-12-26-cybersecurity-extension（`730e0a41`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`1fe16353`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`37c7a7b4`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`53f816dc`）
- master -> docs/2026-12-26-cybersecurity-extension（同步机制正本）（`82849e88`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`f3bac837`）
- master -> docs/2026-12-26-cybersecurity-extension（`c76e7c87`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`e46701e1`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`c96d8508`） `[计划]`
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`9191a8e9`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`eff8191e`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`0f4cc6c2`） `[计划]`
- master -> docs/2026-12-26-cybersecurity-extension（解冲突：判据6 保留符号锚 ::check_extension_diff，弃用 master 侧自动重钉的行锚 :1927-1941）（`1fdc97b7`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`db47a8d2`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`e01df5d1`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`43c66339`）
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`a9a7504c`） `[计划]`

## 计划与内部文档（不随公开包发布）

> `docs/` 属导出排除面；下列 commit **只**动内部计划/评审/备份，对外不可见，且**不代表已实施**。

- release-line 记 v0.11.1（公开 051d461）（`bf093172`）
- P2 测试层改造回填（git spawn 165→109，原生 37.28s→11.86s）（`b8a174b4`） `[计划]`
- P5 密码学敏捷性挂号（非阻塞，触发式处置）（`ce2c441f`） `[计划]`
- P6 外部参考移植清单复核（SDK 重写前置）（`7d53ec95`） `[计划]`
- 发布账本追加（mechanism-only 指纹）（`8f169b97`）
- 归档 P6 外部参考移植清单复核报告（sub-1797902399-5478-22498）（`3ff493c0`）
- B4 与 P3 额度银行冲突裁定计划（6 臂窄任务侧车本地生效）（`8df93fd3`） `[计划]`
- 质询目标改为维度式写法（消 enumerated_items 引导面）（`6e46ac6a`） `[计划]`
- B4×P3 六臂质询聚合（moa md/html）+ 臂报告 6 份归档（`16d86bdd`）
- B4 拆分裁定落地（B4a 保留 / B4b 银行层例外）+ 判据词边界与三处账实风险登记（`abb0dc9e`） `[计划]`
- R22-R29 修订（行锚去绑定 + 事实块单源 + B4b 口径），plan_lint 19->0（`75032964`） `[计划]`
- A 簇收尾 + S1/S2 状态 + R30/S6 评审系统原生 SDK 化（`a429aad8`） `[计划]`
- 质询目标切到 S6 评审原生化 + 6 臂窄任务（`28ec6942`） `[计划]`
- R8 方差/分歧复用 MoA 聚合（禁第二实现）+ S6 增 review.aggregate（`33b119f1`） `[计划]`
- S6 验收加固（隔离机检/顺序/口径/MoA 复杂度预算）+ R31（`e775d48b`） `[计划]`
- R32 人读面申论化（双轨同源 + render_html 复用 + 四段证据锚机检）（`2ceaa3b6`） `[计划]`
- 入库 6 份 subagent 计划质询报告（.gitignore 规则：.md 入库 / .json 不入库）（`f3b66518`）
- 互操作计划补 META refs_impact（plan_lint PW-REFS high 清零）（`ec07a88b`） `[计划]`
- SDK 计划按实况修订（状态/动词计数/前置关闭证据）（`c309581b`） `[计划]`
- 批量重钉 32 条低命中率符号绑定锚（dry-run 全 preview 后 apply；anchor 155→111）（`0c43ce0c`） `[计划]`
- 按唯一函数定义/模块常量重钉 45 条高命中锚（anchor 112→69）（`71af176b`） `[计划]`
- 按内容指纹重钉 21 条 gatekeeper-cli.sh 位移锚（69/661 保持）（`b52bd057`） `[计划]`
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`d05d75c6`） `[计划]`
- docs/2026-11-18-postmerge-sync → master（合并前置闸 R0.24）（`6134e1da`） `[计划]`
- 重钉 2 条 multi_hit 锚（doc_align 位移 1642→3014 / _TOP_DENY 233-237→239-248）（`9f4a216c`） `[计划]`
- Cybersecurity 扩展推进计划（D1+D2 实验与过门）（`27dd0a4a`） `[计划]`
- 按 6 臂 MoA 裁决修订 cybersecurity 扩展计划（判据/事实/范围/回退/前置）+ 质询产物（`d74e5ba0`） `[计划]`
- SDK 开放计划与实测对账（18 动词 / 零消费者 / 可观测缺口）（`8a3cf58e`） `[计划]`
- 二轮六臂 subagent 报告归档（batch 8604a8ea3516 证据链）（`3f5b825b`）
- cybersecurity 扩展计划按二轮质询 16 项修正（ECC-7FE1C783FEA2）（`ad20722e`） `[计划]`
- 按第 2 轮 6 臂质询修 cybersecurity 扩展计划 9 处（ECC-7FE1C783FEA2）（`7a8e7eda`） `[计划]`
- cybersecurity 扩展计划 C 类收尾（机检实测锚/成本/ACCEPT/规格落刀点/--json 纠错）（`1e6b3015`） `[计划]`
- cybersecurity 计划写入 2026-12-27 实测读数（扩展门 0.256 / 机检四项 / L0-b 状态）（`b7ecf3dd`） `[计划]`
- 按第 3 轮 6 臂质询修关键硬伤（判据 5/6/10/11 + 符号锚）并收口（`3ffbf25f`） `[计划]`
- docs/2026-12-26-cybersecurity-extension → master（合并前置闸 R0.24）（`fe4c2e74`） `[计划]`
- S7 实测读数更新——真实 state sdk-log entries=8 + 宿主同形命令启动测试通过（`6cdb9916`） `[计划]`
- 清第 3 轮质询的文本类遗留项并归档残余任务（§8）（`bdf45b7e`） `[计划]`
- cybersecurity 计划新增 §9 写作风格画像 4 步后续任务（`909c8033`） `[计划]`
- §9.3 登记风格画像两项待办（T1 advisory 接入 / T2 语料扩到 10-20 篇）+ T3 接入后回归（`8d556384`） `[计划]`

> 说明：本页仅列出与运行期机制相关的变更；内部面向条目属导出排除面，不随公开包发布。
