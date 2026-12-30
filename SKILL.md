---
name: "spz-gatekeeper-r-sequence"
description: "ZTHL Aegis — trusted execution and verifiable governance for AI agent runtimes: deterministic gates, replayable evidence (gk-sdk/1 envelopes + audit sidecars), reproducible benchmarks and frontier-risk evaluation (loss of control / deception / manipulation). Routes any gatekeeper-related request by change type: (1) plan phase advance (R-sequence / standing sequences), (2) skill self-maintenance (hook / gates / scripts), (3) ad-hoc patches, (4) cross-review / red-team / audit sequences, (5) finding registration. Invoke when entering, changing, or advancing ANY plan phase; when running cross-review/red-team/audit; or when a defect must be registered and closed. Trigger words: '推进' 'advance' 'R阶段' '交叉审查' '红队' '审计' 'standing' '提PR' '收尾' '计划评估' '发现登记' '技能自维护'."
---

# ZTHL Aegis（SPZ Gatekeeper）— 路由与契约层

本文件只做**路由与契约**；细节的单一事实源在 `references/`。执行任何阶段前必须 `Read` 对应文件，禁止凭记忆总结。

## ⛔ 硬约束：门禁域禁止裸 `Task`

本技能管辖的一切工作（技能自维护 / 阶段推进 / 交叉审查 / 计划质询 / 红队·审计序列 / 验收复验）**禁止**用宿主默认 `Task` 派子 agent，必须走 CLI 受约束通道：

| 场景 | 唯一通道 |
|:--|:--|
| 交叉审查 / 后 R 双独立 | `monitor --subagent --crossrev "<任务>"`（后 R 双独立用具名角色：`--role auditor` / `--role exploiter`） |
| 计划质询 | `plan-refinement <plan> --run --task "<任务>"`（单入口：enqueue → adjudicate → 3×K fan-out → 聚合） |
| 红队角色 | `monitor --subagent RED-SCOPE\|RED-EXPLOIT\|RED-POSTEX\|RED-REPORT` |
| 自由文本窄任务 | `monitor --subagent "<任务>" --default-reason "<为什么不用具名角色>"`（落 default 必须显式说明；档位 = env `SUBAGENT_TIER=1-4`，无 `--tier` flag） |

理由：宿主默认 Task 无工具白名单、无 token/item 预算、无轮数上限、不产生 audit/finding 留痕 ⟹ 治理不可审计。

## 零参入口（裸调用契约）

用户只发技能名而**没有任务描述**时，唯一允许的行为是**先出状态、再等指令**：

1. `bash gatekeeper-cli.sh state`：有 active 阶段 ⟹ 打印阶段 / 分支 / worktree / 编辑预算 / 下一步建议，然后停。
2. IDLE / DONE ⟹ 读 state 的 `project_type` / `target_repo` / `gate_data` 摘要；**只有 state 缺失**才跑 `discover` 重建。随后列出三选一：新序列 / standing 序列 / 临时补丁。
3. 只有 1、2 双双失败才允许提问，且必须附失败原文。

## 变更类型路由

| 用户说 | 变更类型 | 路由目标 |
|:--|:--|:--|
| `上游更新` / `依赖升级` | 外部冲击 | standing (ECO-RESEARCH) → 评估 → ECC-IMPACT |
| `开始下一个版本` | 内部需求 | standing → 规划 → ECC-PLAN → 执行 |
| `改技能自身` / `修 hook` | 技能自维护 | ECO-RESEARCH → 登记 finding/plan → 落刀 → 复验 |
| `进入 R<N>` / `推送` / `提PR` / `收尾` | 标准执行 | STAGE 0-5 |
| `修个小 bug` / hotfix | 临时补丁 | **未实装**：CLI 无 hotfix/patch 命令；当前只能走 STAGE 1-2 手工流程（勿宣称「直通 CI」） |
| `记录发现` | 内部发现 | 写 ECC-FINDING |
| `重写计划` / `挑刺` / `质询` | 计划维护 | `plan-refinement` + 写侧机检 |
| `发版` / `导出面` / `1.0.0` | 发布 | `gk_release_preflight.py`（硬门）→ `gk_public_bridge.py release --version <v>`（缺省 dry-run）→ tag；排除面见 `references/oss-export-whitelist.json` |

详细流程与 **STAGE-DUTY-MAP**（段职责 + 硬门 gate-id 清单，单一事实源）见 `references/meta-routing-protocol.md`。

## 事实基线（自动生成，勿手改）

<!-- GK-FACTS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| CLI 行数 | 13499 | `wc -l gatekeeper-cli.sh` |
| CLI 命令数 | 53 | `^_CMD_REG[` 计数 |
| 红队站点 | 16 | `gk_chain.py` 的 `Step("RED-*")` |
| 自检检查函数 | 45 | `gk_self_check.py` 的 `def check_*` |
| references 公开 md | 29 | `git ls-files references/*.md`（顶层，扣除导出排除面） |
| 子代理角色 | 9 | `subagent_runner.ROLE_TOOLS` |
| hook R0 门禁 | Gate R0.1–R0.25（25 个） | `pre_tool_hook.py` 的 `Gate R0.N` |
| 红队向量 | 198 | `references/red-vectors.json` |
| 情报源 | 24 | `references/red-intel-sources.json` |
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
| 机制数 | 29 | `references/mechanism-registry.json` |
| bench 认领 / 豁免 / 孤儿声明 | 8 / 21 / 1 | registry 的 `bench.map` / `bench.waivers` / `bench.orphans` |
| bench 绝对不变量 | 5 | `gk_bench_compare._INV`（形状判据，不吃基线） |
| 导出排除面 | 89 | `references/oss-export-whitelist.json`（四类合计） |
| SDK verbs | 19 | `schema/gk-sdk-1.json` |
| 解释器解析 | `scripts/py_resolve.sh`（发现式，无绝对路径） | `scripts/py_resolve.sh` |
<!-- GK-FACTS:END -->

> 漂移由 `doc-align` 的 `gk_facts` 项守护；更新跑 `python scripts/gk_docgen_facts.py --write`。

## SDK 对接（gk-sdk/1）

- 契约单源：`schema/gk-sdk-1.json`（<!-- GK-AUTO:sdk_verbs -->19<!-- /GK-AUTO --> 动词，read/evaluate/propose；无 execute 级、不写 state、不绕门）。
- 公开使用说明：`references/gk-sdk-usage.md`（动词表 / 封套错误码 / 调用审计与 `evidence.get` /
  MCP 透传桥与宿主接入）；最小参考客户端 `python3 examples/sdk_quickstart.py`；
  离线看 MCP 工具面 `python3 scripts/gk_sdk_mcp_bridge.py --list-tools --json`。
- 调用审计 sidecar `<state>.sdk-log.jsonl`（脱敏）与体检 `python3 scripts/gk_sdk_log.py check --json`。

## 不变量机检与机制登记（改动前后各跑一次）

- **协议不变量**：`python scripts/gk_protocol_model.py check` —— 票据状态机 8 态穷举，守 I1 单活跃票 / I2 票据来源绑定 / I3 准入面集中度 / I4 fail-closed / I5 审计可重建 / I6 abort 幂等；输出 violation + 最短反例轨迹。判据（I1–I6）见 `scripts/gk_protocol_model.py` docstring（私仓正本 `references/research-dissemination.md` §6，属导出排除面）。
- **机制登记（硬前置）**：新增或改名任何 `scripts/gk_*.py` 后，先跑 `python scripts/gk_mechanism_autogen.py --dry-run`。它模拟合并后置的兜底：未登记脚本会被自动造成 `origin: auto` 机制并推导正本路径 `references/<stem>.md`，**正本不存在即合并永久 BLOCK**（2026-12-26 实测）。红了就先补 `references/mechanism-registry.json` 的 `entrypoints` 或 `coverage.waivers`（必须写 reason），再跑 `gk_mechanism_docs.py --check --json` 看 `issues[]`，不要只看退出码。

## CLI 与门禁

- `bash gatekeeper-cli.sh <cmd>` — 确定性执行层，CLI 支持 <!-- GK-AUTO:cli_commands -->53<!-- /GK-AUTO --> 命令（清单单一事实源 = `references/cli-protocol.md`；未知命令/参数 → `exit 2` + `help [cmd]`）。
- **区外安全闸**（受保护区禁改 ⟹ 不入 `_CMD_REG`、在区外独立分派）：`premerge --source <branch> [--target master]`（只读体检：退化/回退/冲突/受保护区/暂存删除，每条 BLOCK 带可执行 `next`）、`merge --source <branch>`（**唯一**合并入口：闸①→merge→闸②→提交，自动签发一次性放行票据）、`merge-hook install|uninstall|status`（git 侧 `reference-transaction` 钩子，拦人手/脚本的裸合并）。
- hook 门禁：`pre_tool_hook.py`（Gate 0-9 + R0.x 家族，含 R0.24 裸合并落主树）；治理范围 = 技能目录 + `.gatekeeper.scopes.json` 登记项目，范围外放行。
- 解释器：一律经 `scripts/py_resolve.sh` 发现式解析（`GK_PYTHON` → 本机 pin → 仓内 `.venv` → 通配 → PATH），**禁止写死个人 venv 路径**。
- 文档对齐：`doc-align`（0 API、IDLE 可用）；每轮 commit 前跑一次。

**hook 门禁表**（机器生成，勿手改；新增 `Gate R0.N` 自动出现，没写【标题】会标「未命名」）：

<!-- GK-GATES:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
| 门 | 标题 |
|:--|:--|
| `R0.1` | WSL quoting trap (PS host expands / strips quotes before wsl |
| `R0.2` | W4 危险命令普适拦截（p0-analysis §1.2，类2 高危破坏） |
| `R0.3` | 脚本内容级扫描（2026-08-15，堵"危险命令藏脚本内部"向量） |
| `R0.4` | 插件调用强制统一入口（2026-08-27，插件加载安全网硬门禁） |
| `R0.5` | 工具失效→提权绕过拦截（2026-09-02，防线③ 权限边界） |
| `R0.6` | 蓝色大肥鱼与powershell之间不得不说的故事 |
| `R0.7` | 蓝色大肥鱼与wsl之间不得不说的故事 |
| `R0.8` | 明文 API key / 私钥字面量拦截（2026-09-24 用户裁定「加个 hook 拦截明文写 api key」） |
| `R0.9` | Windows 侧 git 写操作硬拦（2026-09-26，跨 OS 抢锁预防） |
| `R0.10` | 质询派发并行闸 |
| `R0.11` | merge 前孤儿锁闸 |
| `R0.12` | 蓝色大肥鱼与PowerShell别名之间不得不说的故事 |
| `R0.13` | 蓝色大肥鱼与PowerShell解析器之间不得不说的故事 |
| `R0.14` | 蓝色大肥鱼与章鱼浏览器之间不得不说的故事：单出网口闸 |
| `R0.15` | 蓝色大肥鱼与主树之间不得不说的故事 |
| `R0.16` | 蓝色大肥鱼与配好的解释器之间不得不说的故事 |
| `R0.17` | worktree 建树单一入口闸 |
| `R0.18` | 蓝色大肥鱼与章鱼浏览器工具面：install / record 写面闸 |
| `R0.19` | 恶意代码模式拦截（EDIT 载荷，2026-11-04） |
| `R0.20` | 非交互凭据闸 |
| `R0.21` | 直推主线（`git push … master|main`）──────────── 2026-11-10 |
| `R0.22` | worktree 不可共享 |
| `R0.23` | 让攻击不划算 |
| `R0.24` | 裸合并落主树 ⟹ BLOCK（2026-11-13，owner 令「不能以任何形式绕过」） |
| `R0.25` | 蓝色大肥鱼与注释模版之间不得不说的故事 |

> 由 `gk_docgen_facts.py` 从 `pre_tool_hook.py` 派生；新增门未写【标题】会显示「未命名」，但不会漏列。
<!-- GK-GATES:END -->

## 一键链（斜杠命令 ↔ CLI 等价）

零参路由只认 `state`；一键链是**人触发**的编排层，底层全部是上面这些确定性命令（禁第二实现）。
表**不是手写的**：单一事实源 = `references/oneclick-chains.json`，本文件 / `README.md` /
`README.en.md` 三处同源渲染（`gk_docgen_facts.py --write`），任一处悬空即 `check` 判红。

<!-- GK-CHAINS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
| 一键链 | 做什么 | CLI 等价 |
|:--|:--|:--|
| `/gk-chain` | 跑序列链：`run standing\|audit\|red`，支持 `--only`、`--from/--to`、`--dry-run` | `python3 scripts/gk_chain.py run <chain> [flags]` |
| `/gk-audit` | 审计署：先 `plan_lint`，再逐站审计序列或 `audit --all` | `python3 scripts/gk_chain.py run audit` |
| `/gk-red` | 红队序列：16 个 `RED-*` 站，可逐站组合 | `python3 scripts/gk_chain.py run red [--only ...]` |
| `/gk-refine` | 计划质询：`plan_lint` → 六臂 → MoA 聚合/HTML | `bash gatekeeper-cli.sh plan-refinement <plan> --task-from-plan --run --chain` |
| `/gk-accept` | 验收：受影响子集或全量回归 | `bash scripts/_accept_cli.sh` |
| `/gk-finding` | finding 台账：`dup-check` / `register` / `verify` / `close` / `status` | `bash gatekeeper-cli.sh finding <sub> ...` |
| `/gk-status` | 只读总览：阶段、预算、未审债、finding、worktree | `bash gatekeeper-cli.sh state` |
| `/gk-selfcheck` | 环境自检：state 完整性、provider、图基线、子代理环境 | `bash gatekeeper-cli.sh self-check` |
| `/gk-doc` | 文档同步：`docgen --check` → `docgen` → `doc-align` | `bash gatekeeper-cli.sh docgen --check` |
| `/gk-bench` | 基准/测量链：采六套 bench → 滚基线 → `measurements.json` → 事实块 → 覆盖矩阵 → 复检（含红队向量 / SDK 契约 / 论文事实包） | `python3 scripts/gk_measure_collect.py --sync` |

> 本表由 `gk_docgen_facts.py` 生成，单一事实源 = `references/oneclick-chains.json`；CLI 命令 / 链名 / 脚本任一悬空 ⟹ `gk_docgen_facts.py check` 判红。
<!-- GK-CHAINS:END -->

**基准/测量链**（2026-12-26 补，此前无入口）：`python3 scripts/gk_measure_collect.py --sync`
—— 采齐六套 bench → 写 `bench-baseline.json` → 重算 `measurements.json` → `GK-FACTS` →
覆盖矩阵 → 三项复检（facts/coverage/measurements）。只重算下游（基线不动）加 `--no-collect`。

> 为什么它必须存在：合并路径只自动刷**派生物**（GK-FACTS / GK-MECH / FILES.md / list-registry），
> 而基线 `bench-baseline.json` 与 `measurements.json` 是**人刷**（禁 CI 改基线）。两者之间的
> 顺序没人管就会静默漂移：基线滚了不重算 ⟹ 事实表留着上一版数字、覆盖矩阵里的
> `suite:scenario` 悬空、合并前置闸拦下整次合并（2026-12-26 实测）。

口径与判据（按需 Read，禁凭记忆）：

- 测量口径 / 旧数据为何不能用：`references/measure.md`
- 机制 × bench 覆盖矩阵（机器生成，勿手改）：`references/bench-coverage.md`
- 命令清单与参数公式（单一事实源）：`references/cli-protocol.md`

## 状态与容量

`.gatekeeper.state` 是单源（2.6 MB 墙，50/80/90/95% 水位，95% 拒写）。形态分工（base / domain / legacy_plan / worktree_local / artifact）、卫星片容量（10 轮 × 6 臂）、TTL/GC 与回收判据见 `references/runtime-base.md`。

> 写入语义边界：`_checksum` 与 `state_lock` 只覆盖主 state 写路径；派生/归档写面是裸 `json.dump` ⟹ 不得宣称「所有 state 写入原子/带校验」。

## 子代理与工具面

- 工具面单源 = `scripts/subagent_runner.py::ROLE_TOOLS`（逃生位 `SUBAGENT_TOOLS` > 角色表 > 档位阶梯）。
- 红队三角色（scanner / exploiter / auditor）额外持有 `red_search` / `red_fetch`：只读文本、**禁下载**、`risk_tier=high` 的情报源须 `GK_RED_INTEL_SANDBOX=1` + KVM probe 通过（fail-closed）。
- 出网单口：`gk_web_tools` → `gk_evidence.record_egress`（链式台账）；**不新建出网口**。

## 红队与审计

- 16 站序列见 `scripts/gk_chain.py`；向量登记表 = `references/red-vectors.json`（代码只做执行器，`gk_red_vectors.py check` 守护双向集合等价）。
- 情报源登记 = `references/red-intel-sources.json`（顶会/预印本/厂商/高校/挑战库/CVE）。
- finding → 向量晋升须 `confirmed` + `repro_cmd` + `pre_fix_commit`；红队自产还须 `independent_verification`（防飞轮自证）。

## 跨阶段不变量（仍可执行的部分）

| 规则 |
|:--|
| 代码只在 feature worktree 改；主树只读（`pre-tool-check` + `cmd_push` 阶段门） |
| 计划不入 git（`docs/plans/` 被 gitignore），备份在 `docs/plan-backup/` |
| 推送 / PR 走 `git-workflow`，token 不入库、不进日志 |
| 每次改动后跑对应验证；禁止同文件 sed + Python 混改 |
| 复杂脚本 → 先 Write 落盘再执行（规避 WSL 引号逃逸链） |
| `state_lock` 唯一持有者 = python（`gk_json_utils.state_lock`，可重入） |
| 编辑预算按会话隔离；单文件编辑有硬上限（`GK_EDIT_FILE_CAP` 可调） |
| 工具调用（edit/commit/push）前先 `pre-tool-check`；阶段 IDLE/DONE 时阻断编辑 |

## 死代码检测

三关（**不可停在第 1 关**）：① `context` 的 incoming 为空 → ② 查生产入口（可执行入口 / 图级 PDG 可达性 = `audit --pdg`）→ ③ plan 对应阶段显式登记消费目标。**只被 `test_*` 调用 = 测试自循环 = 死代码**。自动化：`monitor --local` 的 dead_code_gate1/2/3、`audit --depth`。

## Red Flags — STOP

- `pre-tool-check` 返回 BLOCK → STOP，先补阶段/门禁。
- 裸 `Task` 派子 agent → 违规（无 hook 兜底，只在事后审计里表现为证据链缺失）。
- 保护区编辑：行级命中 = WARN 放行 + 强制留痕；落刀须 commit + 文档双留痕。
- 跨 OS 跑 git **写**操作 → 统一 `wsl git -C`（抢锁/refs 丢失面）。
- `git reset --hard` / `git push --force` 未备份 → STOP。
- 危险命令藏脚本内 → Gate R0.3 逐行扫描；测试脚本禁含指向自身/未备份目录的 `rm -rf`。
- 文档-代码对齐靠手比 → 跑 `doc-align`（有 `gk_facts` 自动事实块与文件地图机检）。
- 给用户阶段指令前不 Read 对应 reference → step omission（见 `agent-self-correction`）。

## Stage Detail Files（按需加载）

| Stage | Reference | 何时读 |
|:--|:--|:--|
| STAGE 0 | `references/stage-0-start.md` | "进入 R<N>" |
| STAGE 1 | `references/stage-1-code.md` | 开始编码 / 首次 push 前 |
| STAGE 2 | `references/stage-2-ci.md` | "推送然后监控" / CI 失败 |
| STAGE 3 | `references/stage-3-review.md` | "CI 过了" / "跑交叉审查" |
| STAGE 4 | `references/stage-4-merge.md` | "提PR" / "PR 已合并" |
| STAGE 5 | `references/stage-5-retire.md` | "收尾" |
| STAGE 5b | `references/stage-5b-retrospective.md` | 每轮结束后的回顾 |
| 发布 / 发版 | `references/delivery-pipeline.md` | "发版" / "该发版了吗" / 发布预检 |
| 流程 A/B/C | `references/meta-routing-protocol.md`（含 STAGE-DUTY-MAP） | 路由 / 门禁来源 |
| R6 工作流 | `references/stage-6-r6-flow.md` | "进入 R6" |
| WASM / CI 模板 | `references/wasm-engineering-template.md` / `references/ci-pipeline-template.md` | 新项目初始化 / workflow 改动 |
| 插件加载安全网 | `references/plugin-loading-test-framework.md` | 新增按需加载插件 |
| 序列节点安全网 | `references/sequence-node-safety-net-template.md` | 新增/强化序列节点 |
| 标准维护模块 | `references/standard-maintenance-module.md`（实存能力 + 未接线缺口表；约定本身失效时的发现→归属→修复→回归） | 改标准/模板/维护约定 |
| 红先测试模版 | `references/red-arm-templates.json` + `scripts/gk_red_arm_gen.py` | 写红先臂；`classify` 自动判复用/新增，`scaffold` 出骨架，`promote` 红→绿回灌 |
| 注释模版 | `references/comment-template.md` + `references/comment-templates.json` + `scripts/gk_comment_scaffold.py` | **写任何代码注释前**先取骨架：`scaffold "<意图>" --position <pos>`；落盘后 `check <file> --changed-only`（裸 TODO / what 注释 / 未填槽位 = 机检 ERROR）。**自动提示**：hook Gate R0.25 在新增 def/class 且无意图注释时把这两条命令推到 stderr（`GK_COMMENT_TEMPLATE_HINT=0` 关） |
| 红队向量登记 | `references/red-vectors.json` + `scripts/gk_red_vectors.py` | 加/改/复核向量 |
| 红队情报准入 | `references/red-intel-sources.json` + `scripts/gk_red_intel.py` | 红队联网检索 |

> 给用户阶段指令前，必须 Read 对应的 reference 文件，禁止凭记忆总结。
