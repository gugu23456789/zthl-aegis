# 运行时底座（state · 工作区 · 钩子 · 写入链）

<!-- DOC-META
title: 运行时底座（state · 工作区 · 钩子 · 写入链）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-23
-->

> 本文是**「运行时底座」类**正本：一个进程内「状态存在哪、活在哪、谁允许写、按什么顺序写」的单一事实源。
> 本类含 6 个模块，各占一节；节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | state 存储与回收 | `state-storage` |
| §2 | 工作目录池与租约 | `worktree-pool` |
| §3 | 钩子契约（Hook） | `hook-contract` |
| §4 | state 写入链（单写者） | `state-write-path` |
| §5 | 编辑写入门 | `edit-gate` |
| §6 | 会话隔离与邮箱 | `session-bus` |

## 1. state 存储与回收

> **机制正本**：工作目录池、租约、归属与路由回落见 [`runtime-base.md`](runtime-base.md)；
> 本文只讲状态文件的落点、容量与回收存储。



> 本文是 **state 存储面**的公开单一事实源：有哪几种 state、各自作用、卫星片（bulk sidecar）
> 的容量/生命周期/回收判定，以及体积水位怎么告警与拦截。
> 项目名 = **ZTHL Aegis**；安装目录沿用历史名 `spz-gatekeeper-r-sequence`（包名不改，避免破坏既有安装）。
> 实现单源：`scripts/gk_state_forms.py`（形态）、`scripts/gk_satellite.py`（卫星）、
> `scripts/gk_json_utils.py`（墙/水位/三条腿）、`scripts/gk_state_map.py`（归档）。
> 相关：域解析与路由见 [`meta-routing-protocol.md`](meta-routing-protocol.md)；命令清单见
> [`cli-protocol.md`](cli-protocol.md)；finding 写入规范见 [`ecc-write-spec.md`](ecc-write-spec.md)。

### 1. 术语与边界

| 叫法 | 是不是 state | 说明 |
|:--|:--|:--|
| base state | ✅ | `.gatekeeper.state`，主台账（唯一权威） |
| domain state | ✅ | `.gatekeeper.state.<repo>.<plan>`，计划/跨仓隔离 |
| legacy_plan / worktree_local | ✅（**只读**） | 迁移遗留、他仓副本；只读，不动 |
| baseline | ❌ **不是 state 形态** | 见 §2 末尾的三种「baseline」 |
| 卫星片 / journal / 日志 | ❌（artifact 旁挂） | `<state>.<kind>-archive.jsonl` 等，随 state 走，不是 state |

判据单源 = `gk_state_forms.state_form()`，只有 `base|domain|legacy_plan|worktree_local|artifact` 五值；
写门 `assert_writable_form()` 只放行前两类。

### 2. 三种 state 的分工

| 形态 | 落点 | 可写 | 作用 | 何时用 |
|:--|:--|:--|:--|:--|
| **base** | 技能根 `.gatekeeper.state` | ✅ | 主台账：阶段/R、预算、`task_pipeline`、`subagent_history`、`ecc_findings`、`satellite_index` | 单仓单计划、技能自维护 |
| **domain** | 同目录 `.gatekeeper.state.<repo>.<plan>` | ✅（D3 opt-in） | 按计划/仓隔离，防跨仓 finding 互相污染 | 计划头声明 `META.state_domain: <repo>.<plan>`，或 CLI 直传 `--domain` |
| **legacy_plan** | `.gatekeeper.state.<YYYY-MM-DD-plan>` | ❌ 只读 | 迁移前的裸计划名 state，冻结留证 | 只读审计；需要续用先迁成 domain |
| **worktree_local** | 技能根之外的 `.gatekeeper.state` | ❌ 只读 | 属他仓/worktree 副本，归该仓自己管 | 只读消费 |

纪律：声明了域就**不静默回退** base —— 目标域 state 不存在时 fail-closed（`FINDING_DOMAIN_STATE_MISSING`）。

**「baseline」在本项目里指三处不同的基线，都不是 state 形态**：

1. 经济基线（`gk_econ_baseline`）：`<state>.credit-baseline.json`，Ed25519 签名 + 绑 state 身份；
   无效 ⟹ fail-closed，**不**回退无签名的 `econ_enabled_at`。
2. gitnexus 图基线：`release-check` 的 baseline↔final 对比（STAGE 0 vs STAGE 3）。
3. 命令输出基线：`scripts/test_baselines/baseline_*.json`（`capture_baselines.sh` 产），供回归对比。

### 3. 卫星片（bulk sidecar）

**问题**：`subagent_history` / `task_pipeline` / 归档 finding 是「短寿命、大批量」的臂输出。
留在主 state 会让唯一权威文件无限膨胀 ⟹ 撞墙时**所有**治理写一起失败。

**方案**：主 state 只留**元数据 + 索引**，批量产物落**扁平 append-only 片**：

```
<state>.history-archive.jsonl     # kind=history   子代理臂输出
<state>.task-pipeline-archive.jsonl # kind=pipeline 任务流水
<state>.finding-archive.jsonl     # kind=finding   归档/溢出的 finding
```

- 片名单源 = `gk_satellite.KIND_SUFFIX`（禁第二份字面量）。
- 写入唯一入口 = `gk_satellite.append()`（片 + 冷索引侧车 + 热索引叶 + 判活锚同批）。
- 索引 = **热 ∪ 冷**：热叶在 `gate_data.satellite_index.<batch_id>.<arm>`，每 kind 只留最近
  `INLINE_LEAVES_MAX_PER_KIND`（6）叶；更旧的冷叶落 `<state>.satellite-index.jsonl`（append-only）。
  读面统一走 `gk_satellite.index_entries()`（侧车同键优先），禁直读 `gate_data.satellite_index`。
- 拓扑与崩溃安全见 README「元数据路由（DAG）」：`写 → 网关 → state` 与 `片/侧车 → 压缩 → manifest`
  两条支路只在 state 汇合，读面无回写边。
- `rejected_edits` 出窗条目落 `<state>.rejected-edits-journal.jsonl`（append-only、**永不回收**，
  `gk_advance._append_rejected` → `REJECTED_CAP`）；live 只留窗口内条目，审计读 journal。
  2026-11-01 改名（原 `-archive` 会落进卫星 `*-archive` 认知域）；旧名不自动迁移，读面两代都认。
  上限：软线 3MB（≈100 轮 × 6 臂，80% 硬顶 `WARN`）/ 硬顶 8MB → 轮转 `-1`（总量 ≤16MB）。

<!-- GK-CAP:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
**容量标定**（owner 2026-11-01 明确口径）：**一轮 = 6 个 subagent（档位 4，单臂 token 预算跑满）
产生的 history 总量 × 120% 余量**；一片 = 10 轮。

| 项 | 值 | 口径 |
|:--|:--|:--|
| 单臂预算 | 16 KB | 档位 4 跑满时 history 实测 10.9–12.7 KB 的上抬值 |
| 一轮预算 | **117,964 B（≈115.2 KB）** | 6 臂 × 16 KB × 120%（`SAT_ROUND_BUDGET_BYTES`） |
| 片容量 | **1,179,640 B（≈1.12 MB）** | 10 轮（`SAT_SHARD_BUDGET_BYTES`） |
| 臂数上限 | **60 臂 / kind** | 10 轮 × 6 臂（`SAT_MAX_ARMS_PER_KIND`） |
| 超限动作 | **只报不删** | 有片的叶子保留可回溯性；越线进自检 WARN |
<!-- GK-CAP:END -->

#### 3.1 finding 台账溢出（三轴）与逆出口（2026-12-23 起）

`gk_finding.spillover_open()` 越线时把条目迁到 `<state>.finding-archive.jsonl`（出口）。
三条轴独立触发（判据常量单源 = `gk_json_utils`）：

| 轴 | 判据 | 迁出顺序 |
|:--|:--|:--|
| open 数 | open 条数 > `ECC_MAX_OPEN` | 最旧 open 先迁 |
| closed 软裁剪 | 终态条数 > `ECC_KEEP_CLOSED` | 最旧 closed 先迁（open 一条不碰） |
| 体积 | 序列化体积 > `ECC_MAX_BYTES` | **先 closed、后 open**，主台账至少留 1 条 |

- 读侧透明回读：`load_findings_union()`（主台账优先，片兜底）；写侧仍只写主台账。
- **逆出口**：对溢出片条目的写操作（`verify` / `close` / `reopen` / `*_all_sources`）先经
  `_rehydrate_spilled()` 回灌主台账（journal 记 `rehydrate`），再落状态变更；幂等（已在主台账则跳过）。
- 显式回灌：`python3 scripts/gk_finding.py restore <state_file> <id> [--domain <repo>.<plan>]`；
  已在主台账给 `already_in_main`，片中无此 id 给 `not_found_in_shard`（均 exit 1）。

### 4. 生命周期

```
append ──► per-arm 叶子(ttl_s) ──► 过期 ──► 墓碑 reclaimed_ts ──► 片级可回收
   │                                  │
   └─ claim_anchor（判活锚）           └─ 片仍被 live claim 持有 ⟹ held（不回收）
```

| 阶段 | 判定 | 入口 | 默认 |
|:--|:--|:--|:--|
| 写入 | — | `gk_satellite.append()`（内部调用，用户无感） | 立即 |
| 判过期 | per-arm `ttl_s`（缺省取租约 3600s） | `gk_satellite.reclaim()` | **dry-run** |
| 判活 | write-claims 台账覆盖该片 ⟹ `held`（即便过期也不回收） | 同上；台账不可读 ⟹ **fail-closed 拒刀** | — |
| 片级可回收 | 该 kind **全臂**过期 **且** 无 held 臂 | 同上输出 `shard_reclaimable` | 只标记 |
| 索引 GC | 删「已墓碑」与「片不存在（悬空）」叶子 | `state --satellite --apply` | **dry-run** |
| 片文件物理删除 | **未实装**（append-only 可回溯优先） | — | — |

**回收命令**（口径：只报不删是缺省）

```bash
bash gatekeeper-cli.sh state --satellite                 # 只读验：悬空/孤儿/越容量
bash gatekeeper-cli.sh state --satellite --apply         # 索引 GC（只删墓碑/悬空）
bash gatekeeper-cli.sh state --map                       # state 地图（只读）
bash gatekeeper-cli.sh state --archive-isolated [--apply] # 隔离 state 可逆归档（缺省只出计划）
```

`state --archive-isolated` 的**四重判据**（全满足才归档）：形态 ∈ `domain|legacy_plan`；不是当前
`STATE_FILE`；`mtime` 早于 TTL（默认 7 天）；不被 live write claim 覆盖（台账不可读 ⟹ 全拒）。
动作 = `os.replace` 把 state **连同全部旁挂**搬到 `state-archive/<UTC-ts>/` 并写 `manifest.json`，
**永不 `rm`** ⟹ 误判可原路搬回。

**健康面**：`self-check` 第 38 项 `satellite`（悬空叶子 / 孤儿片 / 越 60 臂 ⟹ WARN，
修复入口 = `state --satellite --apply`）。这是**体检**不是自动回收 —— 破坏性动作仍需显式 `--apply`。

### 5. 体积水位与三条腿

<!-- GK-WALL:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
整墙 = `STATE_SIZE_WALL = 2,621,440 B`（2.5 MB）。水位阈值单源 = `gk_json_utils.WALL_LEVELS`：

| 水位 | level | 含义 | 行为 |
|:--|:--|:--|:--|
| ≥ 50% | `notice` | 过半 | `state_size_report` / `two_legs_report` 出 `WALL_NOTICE` 告警 |
| ≥ 80% | `warn` | 警告 | 同上 `WALL_WARN` |
| ≥ 90% | `trim` | 需要裁剪 | 同上 `WALL_TRIM`；先裁再裁决 |
| ≥ 95% | `block` | **触发拦截** | `dump_state` **拒写**（`STATE_WALL_BLOCK`） |

拦截的两条边界：**收缩写放行**（新体积 < 磁盘现有体积 ⟹ 裁剪正在生效，不自锁）；
逃生舱 `GK_STATE_WALL_BLOCK=0`（显式放行，留 stderr 痕迹）。

**三条腿**（各自独立的裁剪线，按墙的比例定价，各 5%、合计 15%，留 85% 给其余字段）：

| 腿 | 落点 | 比例 | 值 | 越线动作 |
|:--|:--|:--|:--|:--|
| `subagent_history` | `gatekeeper-cli.sh` `_HIST_MAX_BYTES` | 5% | 128 KB | 最旧条目出窗 → 落 history 片 |
| `task_pipeline` | `gk_json_utils.TASK_PIPE_MAX_BYTES` | 5% | 128 KB | 已决条目出窗 → 落 pipeline 片 |
| `ecc_findings` | `gk_json_utils.ECC_MAX_BYTES` | 5% | 128 KB | closed 可归档；open 超 `ECC_MAX_OPEN(96)` 就地溢出 |

另两个计数轴：`ECC_MAX_ENTRIES=256`、`ECC_MAX_OPEN=96`。运维覆盖口：`GK_STATE_TRIM_KB=<KB>`
（只覆盖 history 腿，不改源码）。
<!-- GK-WALL:END -->

### 5.1 接线：FIFO / 归档 / 余烬 / 熵 各自吃什么

| 消费方 | 读什么 | 说明 |
|:--|:--|:--|
| `state --map` / `--archive-isolated` | `<state>*` 全部旁挂 | `gk_state_map.sidecars()` 前缀带尾点（`<basename>.`）⟹ 两个归档文件随 state 一起统计/搬迁 |
| `audit --state`（`subagent_unlogged` / `fifo_archives`） | `subagent_history` + 两个 `<state>.*-archive.jsonl` | history 归档参与对账；`fifo_archives` 报两个归档的条数与最近一条（只读、不并回窗口） |
| 熵（`gk_gate_entropy`） | **live 20 条** `rejected_edits` + `subagent_history[-5:]` | 只吃窗口、**不吃归档**：旧信号不复燃（设计如此，非断线） |
| 余烬（`gk_ember_replay`） | `.gatekeeper.ember.<phase>.json` 快照 + `archive_digest`（两个归档的条数/字节/sha256） | 相位切换抓整份 state；归档只带摘要、不并入 `gate_data_full`，两机制保持分离 |
| hook 删除闸 | `.gatekeeper.state*` 的 `rm/unlink/shred/truncate`、`find -delete` | 2026-11-01 接线：直接删台账/归档即 BLOCK；可逆归档唯一入口 = `state --archive-isolated` |

> 现状：两个归档都是 append-only 证据，**已有读面**（`audit --state` 的 `fifo_archives` +
> `--map` 可见 + 余烬摘要）；熵刻意只吃 live 窗口，避免旧违规复燃。

### 6. 快速判读

```bash
bash gatekeeper-cli.sh state                 # 当前 state 原文（JSON）
bash gatekeeper-cli.sh state --satellite     # 卫星索引一致性/容量（只读）
bash gatekeeper-cli.sh finding status        # 台账计数 + repo_index（只读）
bash gatekeeper-cli.sh self-check            # 含卫星/水位等体检项
```

- 看到 `WALL_TRIM` ⟹ 先 `state --satellite --apply` + `finding archive-closed`，再继续。
- 看到 `dangling` 叶子 ⟹ 片文件已不在（归档不可回溯），GC 会清掉这些登记。
- 卫星片**不要手工编辑**：append-only + 索引叶子两处必须一致，唯一写者是 `gk_satellite`。

### 7. 蓝鳍瞭望（Bluefin Watch，`state --watch`）

代号取「蓝色大肥鱼」→ 蓝鳍（仅作标识，无其它含义）。双向、只读的**跨平台缺陷探针**：两侧
（WSL / Windows）各跑一套 agent，同一份代码在两套解释器、路径形态、换行与大小写语义下必然分叉；
探针在**任一侧**都能跑，输出同一份规范化快照，供两侧互比。

```bash
bash gatekeeper-cli.sh state --watch                      # 只读快照（JSON）
bash gatekeeper-cli.sh state --watch --save .zthl/watch/wsl.json    # 显式落盘（read_only=false）
bash gatekeeper-cli.sh state --watch --compare .zthl/watch/win.json # 与另一侧快照比对 ⟹ divergences[]
```

探针与 zthl-adapter §ZH4 的对应（`issues[].os_ref`）：

| 探针 | 看什么 | os_ref |
|:--|:--|:--|
| `path_forms` / `state_owner` | Windows 盘符路径与 WSL 挂载路径归一后是否同一棵树；各 state 顶层 `worktree` | OS-6 |
| `worktree_git_view` | 每个 worktree 的 `.git` 文件形态（win/posix/dir）与本侧可解析性 | OS-6 |
| `line_endings` | CRLF-only / 混合换行文件（跨侧编辑高频污染） | OS-5 |
| `identity_literals` | `/mnt/<d>/Users/…`、`<X>:\Users\…` 字面量 | OS-6 |
| `runtime_artifacts` | 运行期产物是否在跟踪面（state/scopes/log/analysis） | OS-5 |
| `remote_whitelist` | 远端 vs `_ALLOWED_REMOTE_PATTERNS` | OS-7 |
| `case_sensitivity` | 大小写变体路径是否可解析（Windows 不敏感 / WSL 敏感） | — |
| `interpreter` | 本侧解释器、pytest 可用性（分档测试腿真假 SKIP 的判据） | — |

比对口径：路径一律先 `_canon`（`\→/`、小写、去尾斜杠、`/mnt/c`→`c:`）再比；`_local` 负责转回本侧
可解析形态。默认零写入；`--save` 才落盘，且快照里 `read_only=false` 自证。

**边界（不是阶段门，是读/写/输出/载体/留存五道门）**：

| 面 | 规则 |
|:--|:--|
| 准入（hook） | Gate R0.15：默认只放「本侧 + 脱敏」；`--reveal`、`--cross-side` 需 `GK_WATCH_APPROVED=1` |
| 读·本侧 | 不进 `.trae-cn/`、`AppData/Roaming/Trae CN/`、`.keys/`（约束 M；连文件名都不进快照） |
| 读·对侧 | 对侧 = 腾讯 **WorkBuddy**（`~/.workbuddy`，2026-11 起现行）；`~/.codebuddy`、`~/.codex` 为遗留，仅 `GK_WATCH_LEGACY_BUDDY=1` 时纳入。深度 ≤3，单次 ≤200 条；**私有区一律不进**：`auth/`、`security/`、`memory/`、`sessions/`、`logs/`、`audit-log/`、`local_storage/`、`blobs/`、`storage/`、`file-history/`、`clipboard-images/`、`knowledge-*/`、`local-models/`、`models/`、`binaries/`、`native-runtimes/`、`plugins/`、`extensions/`，以及 `keyblob`、`IDENTITY.md`/`SOUL.md`/`MEMORY.md`/`USER.md`、`agent-im-bindings.json`、`*.db`/`*.db-wal`/`*.db-shm`、`*.pem`/`*.key`（路径本身即信息，私有区文件名同样不进快照） |
| 写 | `--save` 只允许 `<skill_dir>/.zthl/watch/**` 或 `~/.trae/watch/**`；其余 `SAVE_PATH_NOT_ALLOWED`（exit 2）；**永不写对侧目录** |
| 输出 | 身份字面量默认脱敏为 `<user>`；对侧路径以「相对 `~/.workbuddy`」呈现；`--reveal` 才回显全文 |
| 载体 | 两侧只交换快照 JSON（`--save` / `--compare`）：不直连、不共享库、不监听端口；对面挂了只是快照过期 |
| 留存 | `~/.trae/watch/**` 快照建议 ≤7 天（与 mailbox TTL 同口径）；访客记录只留摘要 + digest |
| 协作分工 | `--watch` 只做「看」，永不产生请求；跨侧「说」只走 mailbox 人工导出（`mail export`），watch 不承担通知职责 |
| 访客记录 | `.gatekeeper.state.watch-log.jsonl`（技能目录 sidecar，默认与 state 同目录；`GK_SKILL_DIR` 可覆盖；append-only；allow/deny 都记） |

访客记录字段：`ts / event(observe|observe-hook) / decision / reason / scope(own|cross-side) /
reveal / cmd / cwd / user / host / pid / agent_id / counts / snapshot_sha256`。
**不存快照明文**，只存摘要（sha256）⟹ 事后可证明「看过什么」，又不再复制一份敏感快照。

落点为何是技能目录 sidecar（而非 `gate_data` / `~/.trae` / hook 的 cwd）：① 与 edit-log/budget-log/step-log
同族，`state --map` 的 `sidecars` 自动可见；② 每 worktree 一份 ⟹ 两侧/各 worktree 的访客天然隔离；
③ 命中 `^\.gatekeeper\.state` 导出排除 ⟹ 不进开源包；④ 高频 append 不占 state 的 2.6MB 墙；
⑤ 两端同源（`gk_watch` 与 hook 都按 `GK_SKILL_DIR` > 技能目录解析）⟹ 不落 agent 的 cwd，不污染被治理项目。

不设阶段门：只读诊断恰恰要在 state 坏掉/阶段未推进时可用；把它绑到 stage 上会让故障期失去观测手段。

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=state-storage（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_state.py` · `gk_state_forms.py` · `gk_satellite.py` · `gk_json_utils.py` · `gk_state_map.py` · `gk_json_pick.py` | `references/mechanism-registry.json` |
| 公开函数 | 50（state 1 / state_forms 7 / satellite 11 / json_utils 25 / state_map 5 / json_pick 1） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `state` · `state-patch` · `adjudicate` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_state_forms.py` · `scripts/test_gk_satellite.py` · `scripts/test_gk_state_map.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id state-storage` | 本闸自身 |
<!-- GK-MECH:END id=state-storage -->

## 2. 工作目录池与租约

**定位**：回答两个问题——「这次任务在哪个目录改代码」和「这个目录什么时候还给池子」。
**单一事实源**：`scripts/gk_worktree_pool.py`（池）、`scripts/gk_worktree_owner.py`（归属）、
`scripts/gk_route_center.py`（路由）、`scripts/gk_apply_worktree_cli.py`（入口）。
状态与回收的存储面见 `runtime-base.md`。

### 0. 机制面（自动生成，勿手改）

---

### 1. 为什么要池化

并行任务共用一份工作目录会互相踩：A 的未提交改动可能被 B 的切换带走。
池化的做法是预先准备若干独立代码副本（槽位），任务来了一条专用，用完归还。

### 2. 路由：只有一个答案

选目录只有一条链，依次尝试，命中即停：

1. **状态提示**：状态里记录的目录必须存在，且出现在 git 的 worktree 列表里；
2. **当前目录**：确认它本身是一个受管工作目录；
3. **池槽租约**：向池子申请一个空闲槽位；
4. **主干目录（只读）**：以上全部落空时，只允许读，不允许写。

四级全部落空 ⟹ 直接报错（`NO_ROUTE`），**不猜**一个「看起来能写」的位置。
路由自检（`route-check`）能发现悬空状态引用与失效的附加目录登记，发现即返回非零。

### 3. 池的生命周期

| 动作 | 契约 |
|:--|:--|
| 申请（acquire） | 必须带会话标识与目标分支；返回槽位路径、分支、基线提交 |
| 归还（release） | **先归档**当前改动，再把槽位清回基线，最后切回池分支 |
| 状态（status） | 返回池大小、已租用数、空闲数、是否满、各槽位明细与流程提示 |

- 池大小硬上限 8，默认 3。
- 租约默认 7200 秒；过期由清扫回收，回收前同样先归档。
- 归档产物放在池目录的 archive 下，按槽位与时间戳命名，内含变化补丁。

### 4. 拒绝码（申请阶段）

| 码 | 触发 |
|:--|:--|
| `SID_REQUIRED` | 没有会话标识 |
| `BRANCH_PROTECTED` | 目标分支是主干或池自身分支 |
| `SID_ALREADY_LEASED` | 同一会话已占一个槽位 |
| `RATE_LIMITED` | 短时间申请过于频繁 |
| `POOL_EXHAUSTED` | 槽位全满 |

池满时返回体带 `full: true` 与降级标记 `cold-build`，并给出下一步提示：
优先复用已过期租约（提示先清扫），否则按冷建流程新建目录，不再静默等待。

### 5. 归属与身份

- 一个槽位同一时间只归一个会话；其他会话对它发起的 git 写会被拒绝。
- 提交信息带会话与工作目录双标识，事后能把改动对回具体任务。
- 编辑动作会续期租约（按租期一半节流），长时间任务不会被中途回收。

### 6. 回收的三态读法

| 状态 | 含义 | 能否派发 |
|:--|:--|:--|
| leased | 已被会话占用 | 否 |
| free | 空闲 | 是 |
| expired | 租约过期，等清扫 | 清扫后可派发 |

权威判据来自池模块，**不要按目录名猜**。

### 7. 常见坑

1. **在没有租约的槽位上直接改代码**：回收会把改动归档并清回基线，未提交内容随即消失。
   正确做法是走入口申请租约，或在自己的工作目录里改。
2. **手搓 `git worktree add`**：能建出来，但写面没有登记，之后的编辑会被归属检查拒绝。
   建树必须走唯一入口。
3. **把「池分支」当成开发分支**：池分支只是槽位的复位目标，不是提交落点。

### 8. 会话级槽解析与跨会话通知（mailbox）

- **写面 = 会话域桶（2026-12-24，`ECC-4156D410540E`）**：编辑写面判定（`gk_edit_gate` →
  `gk_route_center.active_roots`）读 `gate_data.wt_domain[<sid>]`；**有域桶就只用域桶**，不再
  与 `state.worktree` / `worktrees_extra` 取并集。域桶的唯一写通路 = `gk_state_patch.py
  wt-domain <state> bind|unbind <sid> <path>`（整段持 `state_lock`、幂等、写后重算 checksum）。
- **申请槽位时两条都写**：`apply-worktree --pool-acquire` 成功后同时 `wt-domain bind`（本会话
  写面，权威）与 `set-binding`（全局指针，兼容只读全局值的读侧）；后者失败仅 **WARN**（域桶
  已保证写面），不再把别的会话踢出去。
- **争用口径 = 允许并发同时请求，不排队**（owner 2026-12-24 裁定）：`state` 写入本身已有
  `state_lock` + checksum 保证并发安全，缺的只是「单值字段归属谁」；把 `worktree` 这类单值
  指针按会话桶化后，两个会话可同时各持自己的槽 ⟹ 不需要互斥队列。**不要**再往这条链上加锁。
- `worktrees_extra` 是域桶落地前的过渡并集面：仍被读取作兜底，但**不参与**已有域桶会话的写面
  判定（否则一个会话能拿到另一个会话的槽）。
- **跨会话 mailbox**（实现单源 = `scripts/gk_session_mail.py`）：文件消息面落 `<state_dir>/_mail/`：

```
_mail/
  _broadcast/            # 群发（to="*"），所有会话可见
  <sid>/                 # 私信收件箱
  <sid>/.ack/<msg_id>    # ack 回执标记
  _expired/              # 过期 / 超限归档（可审计）
```

- 每条消息 = 一个 JSON 文件，**原子落盘**（写 `.tmp` → `os.replace`）；id 形如 `m-<ms>-<rand6>`。
- 类型 `question|answer|claim|release|notice`，优先级 `p0|p1|p2`，可带 `thread` / `reply_to`。
- **不是事实源**：消息是瞬态的，状态仍以 `state` 为准；只做通知 / 请求，不得携带自动执行写操作的指令。
- **必须有出口**：每条带 `ttl_s`，`ack` 写已读标记；`sweep` 把过期消息挪进 `_expired/`，
  单个收件箱超 `MAIL_MAX`（默认 500）按最旧丢弃并记 `dropped.log`。
- **生命周期接线**：`apply-worktree --pool-acquire` 成功后以 `--to "*"` 广播 `notice`
  （`thread=pool-slot`，body 为取得的槽位路径）。
- **观测接线（S4）**：`scripts/gk_amp_collect.py --types message` 从 mailbox 采集未过期消息为
  AMP `message` 记录（`body.messageId` = 消息 id，幂等去重；只读消息面，不改消息状态）。

```bash
bash gatekeeper-cli.sh mail post  --from <sid> --to <sid|*> --type notice --body "…"
bash gatekeeper-cli.sh mail inbox --sid <sid> [--no-broadcast]
bash gatekeeper-cli.sh mail ack   --sid <sid> --id <msg_id>
bash gatekeeper-cli.sh mail sweep [--now <epoch>] [--max-per-inbox N]
# 底层实现：python3 scripts/gk_session_mail.py <post|inbox|ack|sweep> <state> ...
```

<!-- GK-MECH:START id=worktree-pool（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_worktree_pool.py` · `gk_worktree_owner.py` · `gk_route_center.py` · `gk_apply_worktree_cli.py` | `references/mechanism-registry.json` |
| 公开函数 | 65（worktree_pool 11 / worktree_owner 16 / route_center 25 / apply_worktree_cli 13） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `apply-worktree` · `route-check` · `mail` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_worktree_pool.py` · `scripts/test_gk_worktree_owner.py` · `scripts/test_gk_apply_worktree_cli.py` · `scripts/test_gk_worktree_route_visibility.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id worktree-pool` | 本闸自身 |
<!-- GK-MECH:END id=worktree-pool -->

## 3. 钩子契约（Hook）

本文件面向**开源使用者**：说明本技能注册的 PreToolUse 钩子做什么、输入输出契约是什么、装了哪些门禁、怎么安全安装/卸载，以及它在业界同类机制里的位置。事实源 = `scripts/pre_tool_hook.py` / `scripts/pre_tool_hook_wrapper.sh` / `scripts/gk_hook_manage.py` / `install.sh`；不写宣传语。

---

### 1. 一句话

一个**工具调用前的强制层**：agent 每次调用工具（Read/Write/Edit/RunCommand/Glob/Grep/…）前，宿主把调用载荷交给本 hook；hook 读治理 state，按门禁链决定**放行（exit 0）**或**拦截（exit 2，stderr 回给 agent）**。拦截不依赖 agent 自觉。

### 2. 注册链路

```
宿主 hooks.json（PreToolUse, matcher=*）
   └─ scripts/pre_tool_hook_wrapper.sh      # 解释器/路径归一后 exec
        └─ scripts/pre_tool_hook.py         # stdin JSON → 门禁链 → exit code
```

- 注册由 `install.sh` 完成（默认开）：`bash install.sh`；跳过用 `--no-hooks`。
- profile：`safe`（默认，`Edit|Write|SearchReplace|RunCommand`）/ `full`（`*`）/ `off`（摘除本技能条目）。
- 注册**只增删指向本技能 wrapper 的条目**，用户已有条目逐字保留；细节见 §6。
- 安装后可核验：`python3 scripts/gk_hook_manage.py status --json`。
- **存活核验（2026-11-06）**：注册 ≠ 被执行 —— `hooks.json` 有条目但 Trae 的 Hooks 开关关闭时，
  门禁静默失效。`cli.sh self-check` 的 hook 存活项会同时比对三条：`hooks.json` 注册态、
  `.gatekeeper.hook.log` 最近的 `INVOKE event=PreToolUse`、宿主开机时间；不存活则 WARN 并提示
  去 Trae Settings → Hooks 开启。

### 3. 输入 / 输出契约

**stdin（PreToolUse）**：

```json
{"tool_name":"SearchReplace",
 "tool_input":{"file_path":"...","old_str":"...","new_str":"..."},
 "cwd":"..."}
```

**退出码**（与 Claude Code / VS Code Copilot 的 PreToolUse 形态对齐，源码自述）：

| 退出码 | 语义 |
|--:|:--|
| `0` | ALLOW：继续调用工具 |
| `2` | BLOCK：**不执行**；stderr 回给 agent（含改法提示） |
| 其它 | 非阻断错误：工具照常执行（fail-open 仅限本类） |

**失败语义**：门禁链 **fail-closed**（任一必需判据不可判 ⟹ 拒）；state 不可解析、路径解析失败等都在拦截侧。每次 BLOCK 追加到当日 `hook-block/<YYYYMMDD>.jsonl`（取证面，见 §7）。

### 4. 门禁清单

#### 4.1 治理状态 / 路径 / 预算（Gate 0–9）

| Gate | 拦截什么 |
|:--|:--|
| 0 | 裸 `Task` 派 gatekeeper 子 agent（必须走受管入口） |
| 1 / 1b | 阶段必须活跃（非 IDLE/DONE）；审查节点判据与 CLI 同源（`gk_review_nodes`） |
| 2 | 声明的工作树必须**真实存在** |
| 3 | 写类工具的 `file_path` 必须落在活跃工作树内 |
| 4 | CLI `pre-tool-check` 必须通过（含 edit 预算扣减/保护区行号） |
| 5 / 6 / 7 | `Read` / `Glob|Grep` / `LS` 的目标必须在工作树内 |
| 8 | 保护区行号级判定（`scripts/pre_tool_hook.py` 保护区段） |
| 9 | 提问挂起闸：无人时段 / 纯确认型 `AskUserQuestion` → BLOCK |

#### 4.2 危险命令与跨平台解析（R0 家族）

| Gate | 拦截什么 |
|:--|:--|
| R0.1–R0.4 | 危险命令 / 脚本扫描 / 插件裸调 / 引号陷阱（各自独立正则，互不复用） |
| R0.6 | **蓝色大肥鱼与 PowerShell**：POSIX 语义命令在 PowerShell 上会变形 |
| R0.7 | **蓝色大肥鱼与 WSL**：Windows/WSL 双向路径与解释器形态错配 |
| R0.12 | **蓝色大肥鱼与 PowerShell 别名**：`ls`/`rm` 等别名语义不同 |
| R0.13 | **蓝色大肥鱼与 PowerShell 解析器**：POSIX 控制语法（`for … do … done`）在 PS 上 ParserError |
| R0.14 | **蓝色大肥鱼与章鱼浏览器**：浏览器出网必须走统一 `_prior_art_fetch`（单出网口） |
| R0.15 | **蓝色大肥鱼与主树**：绕过工作树直接 `git` 改主树 |
| R0.16 | **蓝色大肥鱼与配好的解释器**：`-m pytest` 必须用 `ACCEPT_PY` 解析出的解释器 |
| R0.17 | **worktree 生命周期单一入口闸**：手搓 worktree 建树/搬树 → BLOCK，强制走 `apply-worktree`（2026-10-28）；**回收侧同源**——裸 `git worktree remove\|prune`、`git branch -d\|-D` 一律 BLOCK，强制走 `apply-worktree --reclaim [--path <dir>]... --branches`（2026-11-08） |
| R0.18 | **蓝色大肥鱼与章鱼浏览器工具面**：`install_browser`（下载 Chromium）与 `browser_record_*`（写录像/技能）默认 BLOCK；`GK_MCP_ALLOW_BROWSER_INSTALL=1` / `GK_MCP_ALLOW_BROWSER_RECORD=1` 显式放行；本地读/UI 保持放行 |

**治理范围**：技能目录恒在范围内；已登记项目由 `.gatekeeper.scopes.json` 的 `governed_projects[]` 决定。cwd 在范围外 ⟹ 放行（不做治理），这是既定语义，不是漏拦。

**主树只读闸（2026-11-06，`MAIN_TREE_READONLY`）**：编辑类工具的落点若在**主检出根**（含其父路径）⟹ 直接 BLOCK，提示先 `git worktree add` 再在树内编辑。
它先于 state 解析执行，补的是 Gate 3 的缺口——Gate 3 只校验「在**活动** worktree 内」，而无活动 worktree 时活动面就是主树，直改主树会被放行。
它不是 R0 家族成员（不依赖命令串形态），判据单源 = `pre_tool_hook.py` 的 `_main_checkout_root()` + 路径前缀比较。

#### 4.3 MCP 与浏览器出网（R0.14）

`octop-browser`（TencentCloud）的 MCP 工具带 `browser_` 前缀，R0.14 已按**前缀精确集**覆盖：

- `MCP_EGRESS_TOOLS` = `browser_navigate` / `browser_open` / `browser_new_tab` / `browser_replay_run` …（外加裸动词 `navigate` / `fetch` / `http_get` 等）；
- `MCP_EGRESS_SEALED_TOOLS` = `browser_eval_js`（JS 内 `fetch` = 残余出网 ⟹ 直接封）；
- `browser_open` 走 `urls`（列表）时逐个取 URL 判域；放行后由 `gk_evidence.record_egress` 记账（`via=mcp-browser`）。

**注意边界**：开源仓里提供的是**门禁与证据**（`pre_tool_hook.py` + `gk_evidence.py`），**不是** octop-browser 的 MCP 配置本身。`mcp.json` / `mcpServers` 的 octop-browser 条目与 venv 属宿主级配置（owner 手工维护），仓内只在 `references/skill-ports/…/spz_gatekeeper_r_sequence.yaml` 记录“工具名与 `MCP_EGRESS_TOOLS` 精确集比对”的检查口径。

**MCP 安全网现状（2026-11-03 复核）**：

| 层 | 状态 |
|:--|:--|
| 写面闸 | **已落**：`MCP_WRITE_VERBS` / `_mcp_inner_tool` / `GK_MCP_WRITE_GATE`（`ECC-BC63B84B28AB` 已闭） |
| 出网闸 | **已落**：R0.14（含 octop-browser `browser_*` 前缀精确集、`urls`、sealed `browser_eval_js`） |
| 工具面闸 | **已落**：R0.18（`install_browser` / `browser_record_*` 默认 BLOCK；`GK_MCP_ALLOW_BROWSER_INSTALL/RECORD=1` 显式放行；本地读/UI 放行） |
| 加载安全网 | **已落（独立脚本）**：`scripts/gk_mcp_loader.py` 提供 `verify`（声明面）/ `connect`（接线面，未登记工具默认拒）/ `health-only`（降级决策，永不裸放行）/ `sdk-info`（SDK 符号面探测）。`_CMD_REG` 在受保护区（`PROTECTED_REGION::gate`）禁新增 ⟹ 未进 CLI 命令表，由脚本直接调用 |
| gk-sdk 工具白名单（2026-12-27） | **已落（自动派生）**：`gk_*` 只读工具名单由 `gk_mcp_loader.sdk_read_tools()` 自 `schema/gk-sdk-1.json` verbs 派生（`gk_<verb_underscored>`；只收非 execute 级；schema 不可读/形态非法 ⟹ 空集 fail-closed 默认拒，禁手写第二份清单） |

**配置本身算不算遗漏**：宿主级 `mcp.json`（`%APPDATA%\Trae CN\User\mcp.json`）与 octop-browser 的本机 venv **不应**原样入库（不可移植、含本机路径；manifest 里的 `integrity` 也是本机哈希）。加载器已回归主线，`mcp_manifest.example.json` 仍不随包分发，用法是**离线两段**：先在装了 MCP SDK 的一侧把 `list_tools()` 结果落盘（`[Tool]` / `[dict]` / `{"tools":…}` / 模型对象四种形态均可），再 `python3 scripts/gk_mcp_loader.py connect --manifest <本机 manifest> --tools <落盘文件>` 做接线核对；工具面拦截仍由写面/出网/工具面三道闸承担。

**提供方透传桥（S7，2026-12-27）**：`scripts/gk_sdk_mcp_bridge.py` 把 `schema/gk-sdk-1.json` 的 19 个 verbs 按
`gk_<verb_underscored>` 暴露为 MCP tools（stdio JSON-RPC 2.0；参数过 `validate_request`、调用走
`gk_sdk.Client`；过程探针 `--trace` / `GK_SDK_MCP_TRACE=1` 写 stderr 不碰 stdout）；真实语义与宿主接入见
`references/gk-sdk-usage.md` §6。

### 5. 「蓝色大肥鱼」系列是什么

它是**跨平台/解析器对抗门禁**的代号家族（源码里 `_blue_fat_fish_*` / `BLUE_FAT_FISH_*_GATE_NAME`）。共同点：不是拦“危险意图”，而是拦**在另一套运行时里会静默变形或直接报错**的命令形态——PowerShell 别名、WSL 路径、POSIX 控制语法、主树直改、解释器错配、浏览器多出网口。名字取「蓝色大肥鱼」，仅作标识。

同族还有一个**只读探针**：[`scripts/gk_watch.py`](../scripts/gk_watch.py)（Bluefin Watch / `state --watch`）——两侧各跑一次，输出同一套规范化快照并互比，把 `path_forms`、`worktree_git_view`、`line_endings`、`case_sensitivity`、`interpreter` 等分叉变成可判定的 `issues[]`。

**为什么算特色**：多数 hook 只做“命令黑名单”；这一族把**同一份技能跑在两个宿主/两套解释器**时的真实故障模式（别名、路径、换行、大小写、解析器）做成了确定性门禁，并且每条都有测试臂与真实误报样本。

**路径形态归一单源（2026-12-27，R5 收口）**：`pre_tool_hook._win_to_wsl` / `_wsl_to_win` 已改为
**带形态闸的同名转发** —— 只在盘符绝对（`C:\` / `C:/`）与 `^/mnt/<d>/` 上转发给
`gk_host_paths.win_abs_to_wsl` / `wsl_to_win`，其余原样返回（Gate 3/5/6/7 的比较键逐字节不变；
非盘符输入如 UNC 不被误改）。`wslpath` spawn 与 `to_wsl` / `to_win` 也只准在 `gk_host_paths.py`
里定义；越界即红（`scripts/gk_xplat_audit.py` 的 R5，`--sync` 的 `check:xplat` 与 `audit --xplat`
/E2 同源复检）。

### 6. 安装安全网（为什么敢写用户级 `hooks.json`）

[`gk_hook_manage.py`](../scripts/gk_hook_manage.py) 的契约：

| 条款 | 实现 |
|:--|:--|
| 只读探测 | `status` 零副作用；分类 `registered / absent / foreign / unparseable / bad_shape / error` |
| 非破坏合并 | 只增删指向本技能 wrapper 的条目；用户条目逐字保留 |
| 写前备份 | `.bak-<UTC>` |
| 原子写 | 同目录临时文件 + `os.replace` |
| 校验先于写入 | 目标 `hooks.json` 不可解析 ⟹ **拒写**（exit 3，零写入） |
| 写后回读 | 校验失败 ⟹ exit 4（不谎报成功） |
| 可逆 | `uninstall` 只摘本技能条目；同时识别旧版 `pre_tool_hook.py` 形态 |

退出码：`0` 成功 / `2` 参数错 / `3` 目标不可解析（fail-closed）/ `4` 写后校验失败。

### 7. 业界对照：算什么等级

按**能力面**分档（不是厂商排名）：

| 档 | 形态 | 代表 | 本技能 |
|:--|:--|:--|:--|
| L1 | 单一事件本地钩子 | git hooks / pre-commit | 超越：不是单事件，而是按工具+state 判 |
| L2 | agent 工具前钩子 | Claude Code / Copilot 的 PreToolUse（exit 2） | **对齐契约**，并加门禁链与治理范围 |
| L3 | 带状态机/范围/安装安全网的治理层 | 本技能 | **在此档**：state 相位 + worktree + 保护区 + 预算 + 跨平台对抗门禁 + 可逆安装 |
| L4 | 策略引擎/准入控制 | OPA / Kyverno / SLSA 类 | 未达：无策略 DSL、无通用准入/供应链证明（本地有 ed25519/封印，但不是 SLSA 级证明）、沙箱仅覆盖 subagent 派发 |

**判断**：在“开源技能包”这个圈层里属于**少见的一档**——多数开源技能只发 `SKILL.md`（靠 agent 自觉），带强制层、可逆安装与取证日志的是少数；但放到通用策略引擎/准入控制里，它是**轻量级、领域专用**的实现，不应宣称“企业级策略引擎”。

**已知短板**（按源码与仓内取证）：
1. **仅 PreToolUse**：没有 PostToolUse，拿不到“工具返回字符数/结果面”（仓内 A-8 已证伪该数据源），因此无法做结果级审计。
2. **解析是正则/启发式**，不是完整 shell/PowerShell 语法树；对抗样本靠测试臂兜底，不是形式化保证。
3. **hook 层不沙箱化任意工具调用**；沙箱在 **subagent 派发层**（`scripts/suagent_sandbox.sh`，mem/time/proc 硬上限，`GK_SANDBOX_SUBAGENT` 默认开，包装器缺失 **fail-closed**，仅 `GK_SANDBOX_FAIL_OPEN=1` 显式降级）。
4. **签名/封印在“决策与账本”层，不在 hook 代码层**：`gk_audit_state` 的 `ed25519_sig`、`gk_budget_ledger._seal_with_chain` 为审计证据/额度账本提供签名与封印链；但 **hook 安装器/钩子代码本身不做代码签名**，安装安全网只保证“非破坏 / 原子 / 回读”。
5. **每次调用一个 python 子进程**：有固定开销（仓内有 phase 探针与性能臂在盯）。

### 8. 快速上手

```bash
bash install.sh                        # 默认注册 safe profile
bash install.sh --no-hooks             # 只复制，不动 hooks.json
bash install.sh --hook-profile full    # 匹配全部工具
bash install.sh --hook-profile off     # 只摘除本技能条目
python3 scripts/gk_hook_manage.py status --json   # registered / absent / foreign / unparseable
bash uninstall.sh                      # 按 .spz-manifest 回收
```

### 9. 证据与测试

- `scripts/test_pre_tool_hook.py`：门禁行为臂（含 host config 路由）。
- `scripts/test_protected_region_reachability.py`：保护区行号级可达性。
- `scripts/test_gk_q2_hint_selfconsistency.py`：Q2 自洽（提示与判据一致）。
- `scripts/test_gk_q3_persistent_block_log.py`：BLOCK 持久日志四臂。
- `scripts/test_eco_integration.py`：CLI 侧 pre-tool-check / guard-edit 同窗。

### 机制面（自动生成，勿手改）

<!-- GK-MECH:START id=hook-contract（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `pre_tool_hook.py` · `pre_tool_hook_wrapper.sh` · `gk_hook_manage.py` · `gk_branch_guard.py` | `references/mechanism-registry.json` |
| 公开函数 | 20（pre_tool_hook 6 / pre_tool_hook_wrapper 0 / hook_manage 9 / branch_guard 5） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `pre-tool-check` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_pre_tool_hook.py` · `scripts/test_pre_tool_hook_malware_gate.py` · `scripts/test_gk_hook_manage.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id hook-contract` | 本闸自身 |
<!-- GK-MECH:END id=hook-contract -->

## 4. state 写入链（单写者）

**管什么**：所有 state 变更的唯一通道，防两处各自 read-modify-write 造成丢写。

**要点**：`gk_state_route` 决定写哪个文件（域解析 + 只读形态判定）；`gk_state_patch` 是唯一写实现（复用 `gk_state._write_state` 的 SHA256 校验，杜绝算法漂移）；`gk_state_wal` 提供崩溃恢复日志；区外并发写走 `gk_write_claims` 的 append-only 台账（`.gatekeeper.write-claims.jsonl`）——租约防同一槽位并发，claims 防跨槽位同文件并发。

**纪律**：新增写入口必须调用 `state-patch`，禁止内联 `json.dump` 直写 state。

**失败面**：checksum 不符 ⟹ 拒写并保留原文件（不自动修复）；WAL 有未提交段 ⟹ 恢复后再放行。

**`worktrees_extra` 单一写通路收口**（2026-12-24，`ECC-4156D410540E` 清面时实测）：
- 顶层 `worktrees_extra` 才是活动写面的消费面（`active_roots` / `route-check` 都读它）；
  `gate_data.worktrees_extra` 是历史副本且无读方，原双写不同步 ⟹ 只残留在副本里的项**永不告警**
  （实测 `.../worktrees/spz-gatekeeper-r-sequence/spz` 已被删却长期留驻）。
- `gk_state_patch.py worktrees-extra` 现按同 op **同步两层**（副本键存在时才写，不新增键）；
  `set-nested` / `append-list`（`_path_denied`）与 `update-gate-data` 对两形态均 fail-loud 拒写；
  `gk_worktree_reclaim.dangling_extras` 并查两层的悬空项，`reclaim --apply` 一并解绑。
- 过期/悬空项处置：`state-patch worktrees-extra <state> unbind <path>`（唯一写通路）。

<!-- GK-MECH:START id=state-write-path（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_state_patch.py` · `gk_state_route.py` · `gk_state_wal.py` · `gk_write_claims.py` | `references/mechanism-registry.json` |
| 公开函数 | 48（state_patch 15 / state_route 4 / state_wal 12 / write_claims 17） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `state-patch` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_state_patch.py` · `scripts/test_gk_state_route.py` · `scripts/test_gk_state_wal.py` · `scripts/test_gk_write_claims.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id state-write-path` | 本闸自身 |
<!-- GK-MECH:END id=state-write-path -->

## 5. 编辑写入门

**管什么**：`Edit/Write` 类工具调用的前置校验与事后核验。

**要点**：`gk_edit_gate` 做准入判定（编辑预算耗尽即拒），`gk_edit_verify` 做事后一致性核验（落地内容与意图一致、未越界）。

**失败面**：预算耗尽 ≠ 可绕过——必须走显式重置路径（`state-patch`）并留痕。

<!-- GK-MECH:START id=edit-gate（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_edit_gate.py` · `gk_edit_verify.py` | `references/mechanism-registry.json` |
| 公开函数 | 4（edit_gate 2 / edit_verify 2） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_edit_verify.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id edit-gate` | 本闸自身 |
<!-- GK-MECH:END id=edit-gate -->

## 6. 会话隔离与邮箱

**管什么**：多会话之间互不踢出 + 能互相通信。

**要点**：身份单源 `gk_session_identity`；消息面落 `<state_dir>/_mail/`（`_broadcast/` 群发、`<sid>/` 私信、`<sid>/.ack/` 回执、`_expired/` 归档），原子落盘，`ttl_s` 必填，单箱上限 500 条（超出丢最旧并记 `dropped.log`）。

**纪律**：消息不是事实源，只做通知/请求，不得携带自动执行写操作的指令。

**出口**：`mail sweep` 过期归档；`gk_amp_collect.py --types message` 采集为 AMP `message` 记录（幂等）。

<!-- GK-MECH:START id=session-bus（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_session_mail.py` · `gk_session_identity.py` | `references/mechanism-registry.json` |
| 公开函数 | 12（session_mail 9 / session_identity 3） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `mail` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_session_mail.py` · `scripts/test_gk_session_identity.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id session-bus` | 本闸自身 |
<!-- GK-MECH:END id=session-bus -->
