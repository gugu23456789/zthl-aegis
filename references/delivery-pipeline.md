# 交付流水线（合并 · 测试 · 发布 · 节奏）

<!-- DOC-META
title: 交付流水线（合并 · 测试 · 发布 · 节奏）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-23
-->

> 本文是**「交付流水线」类**正本：从分支合入到对外发版的四道闸与节奏判据。
> 本类含 4 个模块，各占一节；节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 合并前置闸（Merge Gate） | `merge-gate` |
| §2 | 测试统一中台（test-gate） | `test-gate` |
| §3 | 发布管线（Release Pipeline） | `release-pipeline` |
| §4 | 发版节奏（Release Cadence） | `release-cadence` |

## 1. 合并前置闸（Merge Gate）

**定位**：主干（`master` / `main`）的**唯一写入口**，以及它在 git 层的那道不可绕过防线。
本文是判据与失败态的正本；阶段流程视角见 `stage-4-merge.md`。

**单一事实源**：`scripts/gk_merge_cli.py`（编排）、`scripts/gk_merge_guard.py`（判定）、
`scripts/gk_merge_hook.py`（git 钩子实现）、`scripts/gk_merge_hook_install.py`（安装/卸载）。
本文只描述契约，判据以脚本为准。

### 0. 机制面（自动生成，勿手改）

---

### 1. 为什么要两道

只在代理侧拦（命令字符串检查）挡不住人手在终端敲 `git merge`，也挡不住脚本直接提交。
因此同一判据必须在**两处**生效：

| 层 | 位置 | 拦什么 |
|:--|:--|:--|
| 代理面 | 工具调用前置检查（Gate R0.24） | 裸 `git merge` / 直接往主干 `commit` / 直推主干 |
| git 面 | `.git/hooks/reference-transaction` | 任何人、任何脚本对主干的引用更新 |

两层的判据必须同源；改一处忘另一处就会出现「代理说安全、git 说拒绝」的错觉。

### 2. 票据机制

- 合并入口先跑闸①（合并前体检），通过后签发**一次性**票据；提交时由钩子验票并立即消费。
- 票据 = HMAC-SHA256 签名，密钥保存在仓库公共目录（不进 git、不进 state）。
- 票据绑定三元组：**目标引用 + 旧值（old）+ 来源分支**；三者任一不符即拒。
- 有效期 900 秒，覆盖「闸① → 解冲突 → 闸② → 提交」的正常耗时；超时即拒。

### 3. 判定面

- **主干任何前进**都需要票据：不再区分「合并」还是「单条直接提交」。
- **删除主干**一律拒绝：删分支不可恢复，且没有「删除票据」通道。
- **新建主干**（`old` 为零值）放行：仓库初始化阶段没有既存主干可保护。
- 非主干引用（特性分支、tag）不受本闸管辖。

### 4. 闸①（合并前）检查项

- 退化 / 回退检测（目标分支内容是否被削弱）
- 受保护区检查（门禁自身的关键区段不得减少行数）
- 事实数据块是否需重算（触碰事实源时）
- 暂存面删除清单
- 等价补丁检测（避免造出无内容的合并）

### 5. 闸②（暂存后）检查项

- 暂存删除清单（需显式声明才放行）
- 合并结果中受保护区是否缩水
- 归档式改名识别（避免把「移动」误判成「删除」）

### 6. 副作用

- 触碰事实源时自动重算 GK-FACTS 并**显式入暂存**（否则工作区恒脏，下一次合并会被「本地改动会被覆盖」挡住）。
- 机制正本（GK-MECH 块）漂移时自动重算并**显式入暂存**（2026-12-22）：先 `gk_mechanism_docs.py --check`，
  漂移才 `--write`，复检通过后把 changed 文档 `git add` 进同一合并提交；复检仍失败 ⟹
  恢复工作区 + `git merge --abort` + `MECH_DOCS_SYNC_FAILED`（fail-closed，不留脏文件）。
  此前 GK-MECH 块只有人工 `--write`（合并闸只管 GK-FACTS，发版预检只 `--check`）。
- **派生面收口不依赖机制是否漂移**（2026-12-24）：`_sync_derived` 对 GK-FACTS / repo-index /
  list-registry 逐项 `--check`，**非零才** `--write` 并复检、变更入暂存；早退分支（机制正本
  未漂移）同样执行 —— 原实现只在漂移分支重算，只改常量/函数名的合并会在 master 留
  `list_registry --check` / `repo_index --check` DRIFT（实测两次，靠人工 `--write` + 二次合并补回）。
  三项检查**并行**子进程跑（串行 ≈ 38s → 并行 ≈ 最慢项）；本批未触 `scripts/` 且无增删/
  改名文件（纯文档内容改动）⟹ `_derived_maybe_stale` 直接跳过整段。

### 7. 中断自愈（`merge --abort`，2026-12-25）

执行面会在任意时刻 SIGKILL（实测：闸② SAFE 后 8–10s、长任务在 ~70 分钟被回收），
中断现场 = `MERGE_HEAD` + 暂存面 + 未消费票据。一条命令回滚：

    bash gatekeeper-cli.sh merge --abort [--repo <path>]

- **幂等**：干净仓返回 `NOTHING_TO_ABORT`；merge 态 ⟹ `git merge --abort` + 删残留票据。
- **存活保护**：先拿 `.git/gatekeeper-merge.lock` 的 flock，拿不到 ⟹ `MERGE_BUSY`
  （绝不动别人正在用的票据）。
- 与 `MERGE_IN_PROGRESS` 联动：合并入口检测到残留时直接指向这条命令，而不是让人手敲
  `git merge --abort`。
- **正本散文漂移只出非阻断 WARN**（2026-12-24）：本批触及某机制入口脚本、而其正本文档未同批
  更新 ⟹ `warnings` 一条随 heartbeat 打出（不进 `issues`、不阻断合并）；事实块仍由 `--check`
  硬判（不可漂移）。
- **合并后一键验收**（2026-12-24）：合并提交落盘后自动跑 `scripts/gk_postmerge_check.py`
  （canonical checks 一条命令：mech_docs / facts / repo_index / list_registry / doc_align），
  结果写入 JSON 的 `postmerge` 字段与 heartbeat；**不阻断**（提交已落，失败标红供复核）。
  入口侧传 `--fast` 快档（跳过最慢的 `doc_align`，其余四项并行）以压缩合并尾部耗时；
  完整五项在人工/发版预检口径跑（并行后 ≈ 最慢项 `doc_align`）。
  配套性能（2026-12-25）：`gk_doc_align` 注释扫描**单次读盘**（原 262 脚本读 4 遍）；
  `gk_list_registry` 预切标识符 token 集（原 80 条目 × 每脚本正则 search ≈ 11s）。
- 提交前清空外部注入的作者/提交者环境变量，防止伪造来源。

### 7. 失败态

| 报错 | 含义 | 处置 |
|:--|:--|:--|
| `NO_TICKET` | 没走唯一入口 | 改用合并入口命令 |
| `TICKET_STALE_OLD` | 票据签发后主干又被推进 | 重新走入口 |
| `TICKET_EXPIRED` | 超过有效期 | 重新走入口 |
| `PROTECTED_REGION_SHRINK` | 合并结果削弱了受保护区 | 恢复该区段后再合并 |
| `MERGE_DELETES_TARGET_FILES` | 源分支删了主干仍在用的文件 | 确认是有意清理后显式声明 |
| `MECH_DOCS_SYNC_FAILED` | 机制正本自动重算后复检仍 FAIL（登记表/正本标记/缺失脚本） | 修 `gk_mechanism_docs.py --check --json` 指出的问题后重新合并 |

### 8. 常见坑

1. **Windows 上的解释器桩**：`python3` 可能是应用商店的 0 字节别名，`command -v` 能找到但执行必失败。
   钩子若按「存在即使用」选解释器，会 fail-closed 拒绝**一切**引用更新（连打 tag 都被拒）。
   现行修法：钩子先验证解释器真能执行（`import sys`）再采纳。
2. **跨系统 git 混用**：同一仓库被 Windows 与 WSL 两套 git 同时写会抢锁、损坏引用；
   写操作统一走一个通道。
3. **受保护区注释行也算内容**：删掉几行说明性注释同样会触发缩水判定，改代码时不要顺带删注释。

<!-- GK-MECH:START id=merge-gate（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_merge_cli.py` · `gk_merge_guard.py` · `gk_merge_hook.py` · `gk_merge_hook_install.py` | `references/mechanism-registry.json` |
| 公开函数 | 19（merge_cli 3 / merge_guard 5 / merge_hook 5 / merge_hook_install 6） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `merge` · `premerge` · `merge-hook` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_merge_cli.py` · `scripts/test_gk_merge_guard.py` · `scripts/test_gk_merge_hook.py` · `scripts/test_gk_merge_cleanup_remote.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id merge-gate` | 本闸自身 |
<!-- GK-MECH:END id=merge-gate -->

## 2. 测试统一中台（test-gate）

**正本**：测试执行的唯一入口、总时长红线、基线自动刷新的语义，以本文为准。
登记：`references/mechanism-registry.json` → `id: test-gate`。执行器**不是**本文新造的：
委托 `scripts/_accept_cli.sh`（并行 / 看门狗 / 基线 diff / `--full` 互斥锁均为其既有能力）。

### 1. 为什么存在（2026-12-23 事故）

`_accept_cli.sh` 已经够好，但它**不是强制入口**：任何调用方都能直接 `pytest`，或自搓
`for` 循环串行跑全量。实测后果三连：

1. **无总时长红线** —— 一轮人肉串行全量跑了 **244 min**（其中一批还被 WSL 9p RPC 卡了 55 min），
   而中台的看门狗（`ACCEPT_WATCHDOG_IDLE_S=180` / `WALL_S=2700`）全程未参与；
2. **红条不进基线** —— 一次全量暴露 **19 条 NEW**，全部是历史漂移（实现改了、测试没跟），
   因为这套文件不在快跑门、也没有"总时长 + 结果"的账本；
3. **绕过不可见** —— 没有任何记录表明"这次是不是走的中台"。

### 2. 唯一入口与判据

```
python3 scripts/gk_test_gate.py run --full [--budget-s 1800] [--refresh auto|off|force]
python3 scripts/gk_test_gate.py run --files scripts/test_a.py ...
python3 scripts/gk_test_gate.py run --changed
python3 scripts/gk_test_gate.py status | budget
```

**唯一性由闸保证，不靠自觉**：`scripts/pre_tool_hook.py` Gate **R0.16b** 在命令位看到
`pytest` / `python -m pytest` 而 ① 未声明 `GK_TEST_VIA_GATE=1`、② 未走中台/`ci_smoke.sh`/
`_redfirst_cli.sh`、③ 不是 `--collect-only`/`--version` ⟹ **BLOCK**（与 R0.16「解释器」互补：
R0.16 管用哪个 Python，R0.16b 管从哪个门进）。

### 3. 总时长红线

`--budget-s`（默认 `1800`，env `GK_TEST_BUDGET_S` 覆盖）。超预算 = **红**（exit 3 +
`verdict=BUDGET_EXCEEDED`），不是"还没跑完"；超时即 kill 进程组并落账。预算与墙钟写入
`<state>.test-gate-log.jsonl`，`budget` 子命令给出 `headroom_s`。

### 4. 自动刷新（正本语义：单向安全）

| 模式 | 行为 |
|:--|:--|
| `auto`（默认，**仅 `--mode full` 生效**） | 把本次实测 **FIXED**（基线里有、本次已通过）的条目从 `scripts/_accept_baseline.txt` **删除**；头部注释逐字保留 |
| `off` | 完全不碰基线 |
| `force` | 委托 `_accept_cli.sh --snapshot` 重建基线；须显式 `GK_TEST_GATE_ALLOW_SNAPSHOT=1`，否则 exit 2 |

**红线（改语义须走 plan 评审）**：`auto` **只做自修剪**——只删"实测已修好"的条目，
**永不**把 NEW 写进基线。新增红必须走 finding 分诊（`gk_finding register`），
否则基线会退化成"把回归洗白"的橡皮擦。

为什么子集模式不刷新：`_accept_cli.sh` 的 FIXED 只在全量口径成立（子集里未被本跑覆盖的
基线条目也会"不再失败" ⟹ 假 FIXED，实测 3 文件子集刷出 29 条）。

### 事实块

<!-- GK-MECH:START id=test-gate（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_test_gate.py` · `_accept_cli.sh` · `gk_watchdog.py` | `references/mechanism-registry.json` |
| 公开函数 | 10（test_gate 7 / _accept_cli 0 / watchdog 3） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_test_gate.py` · `scripts/test_hook_test_gate.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id test-gate` | 本闸自身 |
<!-- GK-MECH:END id=test-gate -->

## 3. 发布管线（Release Pipeline）

**定位**：从「代码就绪」到「公开仓有 tag、有发布页、有账本」的完整流程与全部安全闸。
**单一事实源**：`scripts/gk_release_preflight.py`（预检）、`scripts/gk_public_bridge.py`（单向发布桥）、
导出过滤器（私仓内部工具，不随包）、`scripts/gk_release_notes.py`（说明机检）、
`scripts/gk_repo_index.py` 与 `scripts/gk_list_registry.py`（索引与清单）。

### 0. 机制面（自动生成，勿手改）

---

### 1. 五个阶段

1. **预检**：19 项检查全过才允许往下走；
2. **导出**：按排除面生成过滤快照（干净的单提交树，不带历史）；私仓存在
   `docs/oss/forbidden-terms.txt` 时，发布桥自动把反查词表传给导出器（`--forbidden-terms`），
   命中即拒发；
3. **镜像**：整树同步到公开工作副本（多余的删掉，版本库目录永不动）；
4. **提交与双 tag**：公开仓提交，同一版本号在两仓各打一个带说明的 tag；
5. **推送与记账**：推送分支与 tag，并把「版本 ↔ 私仓提交 ↔ 公开提交 ↔ 导出文件数」写进账本。

### 2. 预检 19 项

| 类别 | 检查 |
|:--|:--|
| 打包 | 打包脚本参数契约、打包产物四件套（压缩包 / 校验和 / 清单 / 来源说明） |
| 文档 | 事实块一致、文档特性覆盖、文档对齐、裁决面清单无漂移、**机制正本无漂移** |
| 包 | 包完整性（命令/插件/钩子必须都有载体）、仓库索引无漂移、第三方件指纹 |
| CI | 最小权限、动作按 SHA 固定、`run` 注入面 |
| 发布 | 发布说明存在且措辞机检通过、上传件齐全、工作流路径契约 |
| 性能 | 基线新鲜度、三套基准回归 |

第 17–19 项（2026-12-29 新增；2026-12-30 补**棘轮**口径）：

> comment_integrity 的断言只对「增量改动」有意义；公开仓是**孤儿快照/整体导入**形态 ⟹「最近 20
> 提交」会把 v0.10–v1.0 的既有文件全判成新增（一次 200+ 条误报）。故加**棘轮基线**
> references/comment-integrity-baseline.json：冻结存量缺口（键 <rel>:<name> / <rel>:<module> /
> <rel>:path:<ref>，含示例与虚构对照名），只对**基线外**新增缺口判红；占位符/冲突标记不参与冻结
> （永不豁免）；基线缺失或坏 JSON ⟹ 空集（fail-closed）。基线只减不增。


- **`comment_integrity`**：最近 20 个提交触及的 Python 文件须有模块 docstring；新增行中的公开
  `def`/`class` 须有 docstring；新增行不得残留 TODO/FIXME/XXX/TBD/WIP 或冲突标记；注释点名的仓库路径必须存在。
- **`commit_message`**：最近 20 个提交须符合 Conventional Commits（允许 `a+b` 复合类型与 scope）、
  摘要非空、无占位符、标题 ≤140 字符。
- **`paper_facts`**：论文可用事实块刷新与增量扩展完整性 —— `references/measurements.json`
  与 `bench-baseline.json` 一致且覆盖全部套件（`--expect-suites`）；论文仓可经
  `GK_PAPERS_DIR` / `scripts/_papers.local` 到达时跑 `gk_paper_facts.check_papers_framework_drift`，
  不可达则显式记原因（不假绿）。

第 20–23 项（2026-12-30 新增，公开发布面）：

> 触发事件：v1.0.0 首次推公开仓时暴露两件事 —— ① 公开仓 main 被推入未发版快照，历史里带着已撤回
> 的排除面文件；② Release Notes（发布账本）原样进了公开 Release 正文，124 行投稿/期刊面外泄。
> 共同点：**校验只覆盖「当前 HEAD 树」，不覆盖「公开面状态、历史与文字」**。

- **`public_history`**：公开工作副本（`GK_PUBLIC_DIR`）的**未发布增量**里不得出现导出
  排除面路径。判据 = 上个已发布 tag（`ref^` 的最近 tag）之后 `--diff-filter=A --name-only` 的
  新增路径 ∩ `oss_scrub.is_excluded`。只判分支（tag 是已发布不可变基线，不参与）；
  无公开副本 / 无 oss_scrub ⟹ SKIP。
- **`public_head_match`**：公开 HEAD 树须与当前导出树**逐文件一致**，清单以 `git ls-files`（入库
  内容）为准 ⟹ 运行期产物（`gk_dbg.log` / `*.sdk-log.jsonl` / `.keys/`）天然不在清单内。
  私仓（含 `docs/`）⟹ SKIP。
- **`public_tag_registry`**：公开 tag 必须 ⊆ `docs/oss/release-line.json` 登记版本 ∪
  `references/public-tag-baseline.json` 冻结基线；新增 tag 未登记即红。事故里的 `v0.12.0` 正是让
  泄露快照永久可达的那个 tag，而按 tag 求 range 的历史检查恰好把它排除在外。
- **`zenodo_contract`**：归档面离线契约 —— `archive.json` 标识完整；`gk_zenodo_sync.py` 保留
  `_RETRY_STATUSES` 退避重试与 `_UPLOAD_TIMEOUT >= 300s`（防被删回退成「一次 504 判死发布」）；
  `zenodo-archive.yml` 补档入口在位；`dist` 单文件超 100MB 记 WARN（不判红）。
- **`release_notes`（口径扩展）**：导出树里 Release Notes 必须**零命中**研究 / 投稿面
  （`venue|openreview|rebuttal|投稿|期刊|审稿|论文|抽奖|票仓|paper|ccf|dissemination|opcap|post36|atc 20`），
  私仓（账本，允许含内部面）跳过。配套两处：`oss_scrub` 导出时对 `RELEASE-NOTES/*.md` 整行过滤
  （`redact_research_lines`）；`release.yml` 禁止 `--generate-notes` 回退（否则 commit message 直接上墙）。

第 16 项 **`mechanism_docs`**（2026-11-16 新增）：登记在 `references/mechanism-registry.json`
的每个机制，其正本文档里的事实块必须与活代码一致（入口脚本 / 公开函数数 / CLI 入口 / 测试 /
校验命令，由 `scripts/gk_mechanism_docs.py --write` 生成）；`上一版..HEAD` 新增的机制脚本
必须登记，否则要么补正本、要么在登记表里写**带理由**的豁免。没有这道闸，新机制可以只进代码、
不进文档，文档面就重回「靠人记」。2026-12-22 起合并闸（`gk_merge_cli.py`）在合并提交前自动
检测 GK-MECH 漂移并回写（先 check、漂移才 write、复检通过后入暂存）；本项预检仍是发版前的
独立复核（只 check 不写）。

判定纪律：

- **FAIL 才红**；SKIP 表示「当前树里该项不适用」（例如导出树没有 `docs/`）；
- **WARN 不判红**，但会打印原因——WARN 的语义是「已确认可接受 / 环境能力不足」；
- 依赖缺失（例如镜像里没有 YAML 解析库）记 WARN 跳过，**不算违规**。

### 3. 单向发布桥

- 方向唯一：私仓 → 公开仓；**绝不回灌**。
- 默认 dry-run，只有显式落刀才写；缺省不推。
- 拒绝条件（任一命中即零写）：版本号已存在于任一仓、公开副本有未提交改动、
  公开目录不是 git 仓或不在主分支、私仓不干净、版本说明缺失、远端不在允许清单。
- **没有 force push 路径**。
- 生成物与账本分离：账本在私仓 `docs/` 下，`docs/` 属导出排除面，不会外泄。
- 默认公开目录走单一事实源 `gk_host_paths.user_home()`（`GK_PUBLIC_DIR` 可覆盖）——不写死用户名/机器路径（2026-12-29 去硬编码）。
- 说明机检的禁词表（`gk_release_notes.FORBIDDEN_TOKENS`）以拼接构造：禁连续字面量把词表自身打成导出缺陷。
- 导出时会过滤 `references/mechanism-registry.json`：正本/入口落排除面的私仓机制整条不入公开包，对应 bench 认领转 `bench.orphans`（附 reason）并重算覆盖矩阵。

### 4. 发布说明的机检（C1–C5）

| 规则 | 内容 | 是否阻断 |
|:--|:--|:--|
| C1 | 公开面禁词（内部路径、真实账号、论文面标识） | 阻断 |
| C2 | 同一行混用「已完成」与「计划/草案」 | 阻断 |
| C3 | 提交主题覆盖度提示 | 仅提示 |
| C4 | **数字回环**：说明声明的「N 个提交」必须等于 `上一版..本版` 的实际提交数 | 阻断 |
| C5 | **安全锚点**：说明里的安全主张必须能在活代码里找到锚点 | 阻断 |

C4 是 2026-11-16 补的：此前数字靠手填，写错也能通过（首版把 260 写成 171）。
两条口径约定：

- 比较基准取**同名 tag**（发布口径 = tag 所指提交），避免说明写完后主干再提交造成假红；
- **只在私仓生效**：公开仓是过滤镜像，一次发布只产生一个提交，用它算提交数必然误判。

### 5. 导出树自洽

公开树没有 `docs/`，因此：

- 文档对齐检查在导出树里以「发布模式」运行，缺席的排除面文档记 SKIP；
- 裁决面清单在导出树内按导出集重新生成，避免「清单里有一堆不随包的文件」。

判据统一为「`docs/` 是否随包」，**不要用「有没有 `.git`」判断**——公开副本本身也是 git 仓。

### 6. 棘轮

- 内联脚本片段数量有硬上限（当前 88 条），只许调低；
- 需要新增片段时，先把等量的旧片段下沉到独立脚本或改用 shell 算术；
- 受保护区（门禁自身关键区段）不计入可改写范围，合并闸会校验其未缩水。

### 7. 常见故障

| 现象 | 根因 | 处置 |
|:--|:--|:--|
| 推送时弹密码框并挂住 | 子进程继承了编辑器设置的 `GIT_ASKPASS` | 桥内固定剔除 askpass 并设「无凭据立即失败」 |
| 打 tag 被拒（钩子报错） | Windows 上 `python3` 是商店占位别名，钩子解释器不可执行 | 钩子先验证解释器可执行再采纳 |
| 推送被拒（权限范围不足） | 令牌缺少工作流文件权限 | 给令牌补权限，或改用已授权的凭据源 |
| 版本已存在 | 重复发版 | 先确认是否为重建 tag 场景，再按纪律处理 |

### 8. 纪律

1. tag 只打在**干净的私仓主干**上；发版前先推主干，避免「tag 有了、分支落后」。
2. 账本只在私仓维护，不进公开包。
3. 重建 tag 属于发布面操作，须显式说明原因，并保证公开仓与私仓的 tag 同名同指向内容。

<!-- GK-MECH:START id=release-pipeline（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_release_preflight.py` · `gk_public_bridge.py` · `gk_release_notes.py` · `gk_repo_index.py` · `gk_list_registry.py` · `gk_install_surface.py` · `gk_claim_facts.py` | `references/mechanism-registry.json` |
| 公开函数 | 69（release_preflight 31 / public_bridge 10 / release_notes 9 / repo_index 9 / list_registry 2 / install_surface 4 / claim_facts 4） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_release_preflight.py` · `scripts/test_gk_public_bridge.py` · `scripts/test_gk_release_notes.py` · `scripts/test_pack_release.py` · `scripts/test_install_uninstall.py` · `scripts/test_gk_claim_facts.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id release-pipeline` | 本闸自身 |
<!-- GK-MECH:END id=release-pipeline -->

## 4. 发版节奏（Release Cadence）

> 回答一个只靠人记的问题：**「现在该不该发版了？」** 以及「这版一句话是什么」。
> 判据全部来自既有事实源（发布账本 + git 提交），不新增手工计数。

### 1. 判据

| 要素    | 单一事实源                                              | 说明                                           |
| :---- | :------------------------------------------------- | :------------------------------------------- |
| 基准提交  | `docs/oss/release-line.json` 最后一条 `private_commit` | 账本缺失时退回最近 tag                                |
| 领先提交数 | `git rev-list --count <base>..HEAD`                | 实算，禁止手写数字                                    |
| 等级    | 阈值比较                                               | `QUIET` / `DUE`（默认 ≥100）/ `OVERDUE`（默认 ≥150） |
| 主题    | commit 的 conventional type 分布 + 触碰面目录分布            | 确定性派生，不调模型                                   |

### 2. 用法

```bash
python scripts/gk_release_cadence.py              # 报告（退出码 0）
python scripts/gk_release_cadence.py --check      # 定时任务用：DUE=1 / OVERDUE=2
python scripts/gk_release_cadence.py --warn 80 --overdue 120 --json
```

等级含义：

* `QUIET`：距上次发版还早，不打扰；

* `DUE`：领先量到阈值，**提醒排期发版**（预检 → 导出 → 镜像 → 双 tag → 记账）；

* `OVERDUE`：明显滞后，提醒升级为「先发版再开新功能」；

* `UNKNOWN`：既无账本也无 tag（新仓库首次发版前），不判红。

### 3. 主题怎么生成

1. 取 `<base>..HEAD` 的提交主题，按 `type(scope):` 归类（feat/fix/docs/test/perf/refactor/…）；
2. 取该区间 `git diff --name-only`，按目录归到 `机制 / 正本 / 文档 / 流水线 / 说明 / 测试`；
3. 输出形如：`修复为主（57/103），其次文档（12） · 触及 机制/正本/文档`。

主题是**发版说明的输入**，不是替代：`gk_release_notes.py generate` 仍按三节（性能红利 / 架构进化 / 安全哲学）展开。

### 4. 机制面（自动生成，勿手改）

### 5. 非目标

* 不自动发版、不自动打 tag（发版仍需人过预检与发布桥）；

* 不判断「变更重不重要」——只回答「领先量是否该发」；语义判断留在人侧。

<!-- GK-MECH:START id=release-cadence（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_release_cadence.py` | `references/mechanism-registry.json` |
| 公开函数 | 6（release_cadence 6） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_release_cadence.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id release-cadence` | 本闸自身 |
<!-- GK-MECH:END id=release-cadence -->
