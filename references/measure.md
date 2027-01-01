# 实测事实聚合器（2026-12-24，证据轴素材链）。

<!-- DOC-META
title: 实测事实聚合器（2026-12-24，证据轴素材链）。
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-24
-->

> 本类正本由 `scripts/gk_mechanism_autogen.py` 自动建立（origin=auto），请 owner 后续补一段定位综述；每节尾 `GK-MECH` 块由 `scripts/gk_mechanism_docs.py` 生成。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 实测事实聚合器（2026-12-24，证据轴素材链）。 | `measure-collect` |

## 1. 实测事实聚合器（2026-12-24，证据轴素材链）。

gk_measure_collect.py — 实测事实聚合器（2026-12-24，证据轴素材链）。

### 1.0 一键链 `--sync`（2026-12-26）

为什么有它：合并路径只自动刷**派生物**（`GK-FACTS` / `GK-MECH` / `FILES.md` / list-registry），
而 `bench-baseline.json` 与 `measurements.json` 是**人刷**（禁 CI 改基线）⟹ 顺序没人管就静默
漂移：基线滚了不重算，事实表留着上一版数字；覆盖矩阵不重算，registry 的 `suite:scenario` 悬空、
合并前置闸拦下整次合并（2026-12-26 实测）。

固定顺序（顺序本身就是语义，机检臂断言的也是这个序）：采集六套 → 写基线 → 重算
`measurements.json` → `GK-FACTS` → 覆盖矩阵 → **复检**。

复检分三层：

| 层 | 内容 | 缺前提时 |
|:--|:--|:--|
| 生成块 | `gk_docgen_facts check` / `gk_mechanism_docs --check` / 本文件的 `--check` | —— |
| 只读映射族 | 红队向量 `gk_red_vectors.py check`、SDK 契约 `gk_sdk_gate_align.py --json`、跨平台一致性 `gk_xplat_audit.py --json`、SDK gap 门禁 `gk_sdk_gap.py --strict`、SDK 调用审计 sidecar `gk_sdk_log.py check --json` | 脚本不在裁剪包 ⟹ 显式 skip |
| 跨仓 | 论文事实包 `gk_paper_bridge.py check --paper-id … --paper-dir …` | 未配 `--paper-dir` ⟹ 显式 skip |

**这些族没有写面**（红队向量 / SDK 契约 / SDK gap 豁免是人工登记，「代码是真相、登记表是声明」；
跨平台一致性与 SDK gap 是只读静态分析；SDK 调用审计是 sidecar 只读体检；论文仓在另一棵树），
所以纳入方式只能是**每次验一遍**，而不是「刷新」。skip 不是失败，但会写进 `steps` —— 不静默。

- `--sync` 的 `--paper-id` 为**可选**（默认空：未显式给出时不传该参数，不再写死某篇稿件 id；2026-12-29 去硬编码）；跨仓复检缺 `--paper-dir` 仍显式 skip。

**路径归一化（2026-12-27，实测三处，owner 经验「一键链总会有归一化漏洞」）**：

| 病灶 | 症状（实测） | 修法 |
|:--|:--|:--|
| 子进程继承调用方 cwd + 相对 `--out-dir` 原样下传 | 从别的目录跑 `--collect`，六份报告写到调用方目录，**不报错** | `cwd` 固定为 `scripts/`，相对 `--out-dir` 按技能根绝对化 |
| `--baseline` 默认值是相对串 | `cd /tmp` 后跑直接报「基线不存在」 | 仓库内文件（基线）按**技能根**解析；其余输入输出仍按调用方 cwd（保持既有语义） |
| 路径形态 ↔ 解释器平台不匹配 | Windows Python 收 `/mnt/…`、POSIX Python 收 `C:\…` ⟹ `.exists()` 为假 ⟹ 被当成「没数据」**静默 skip** | `--sync` 入口 `path_shape_issue()` fail-loud（列表第一项 `path-shape`），不启任何子进程 |

设计取舍：编排层**不猜**路径 —— 相对路径要么有明确归属（仓库内文件 → 技能根），要么保持
调用方语义；猜测式「cwd 有就用 cwd、没有就拼根」会让同一命令在不同目录做不同事。

### 1.1 刷新与增删纪律（2026-12-24，owner 裁定）

- **夜间**：`bench-nightly` 跑六套 full 后与入库基线对比（`--no-ratio` 只把 ratio 降 WARN，硬失败仍红），
  并跑 `--check`（陈旧 90 天 / 漂移 / 缺时间戳）。
- **发版**：`release.yml` 的 verify job 用更严口径 —— `--check --max-age-days 30
  --expect-suites state,satellite,gate,release,runtime,chain`。**每次发版都要重采基线**：
  刷新时间戳只解决「旧」，套件集合核对才解决「增删」（新套件没滚进基线、基线残留已不跑的套件，都会红）。
- **谁改基线**：只有人复核后 `gk_bench_compare.py --init-baseline` 滚动；CI 永不自动改基线
  （否则门禁变成自证）。新增/退役套件时，同一版必须同步改 `--expect-suites` 与基线。
- **并行采集（2026-12-30）**：六套件互不共享状态（各自独立 JSON / 各自 out 文件）⟹ collect_suites
  并发跑子进程（**默认串行**；GK_BENCH_JOBS=N 显式开启）。**严格全量不变**：不减套件、不减
  场景，结果按 SUITE_SPEC 顺序装配（ex.map 保序）⟹ 与串行确定性一致。实测（state/gate/runtime，
  quick）27.10s → 17.45s（1.55×），套件与场景集合逐项相同。但 2026-12-30 CI 实测：并发 3 路
  在共享 runner 上抬高噪声 ⟹ inv.tail_mult（p99/p50<=10）直接判红，故并发**只作显式开关**，
  默认串行；发版/CI 不走并发。
- **重复测量（2026-12-25，owner 裁定）**：单次采集等于随机数 —— 同一套件三次重采，state p99 走
  563.7 → 774.6 → 569.2（±35%），写放大 6.32× → 5.24×。凡是要进论文/发版说明的数字，
  **必须多轮取中位并同时报离散度**（`spread_cv` = p95 相对极差）。**六套件均已内建 `--repeat`**
  （smoke 默认 1，quick/full 默认 3；`chain-merge` 强制 1），合成实现唯一：`gk_bench_common.median_rows`
  （禁各套件各写一份）；`spread_cv > 0.20` 写 `noise` WARN，提示加重复而非判红
  （环境抖动不该阻断发版，但必须被看见）。基线里每个场景带 `runs`，`runs=1` 就是「还没按本口径采」的标记。
- **第六套 `chain`（端到端链路）**：admit-on / admit-off 共用同一段「读 state → 改 gate_data →
  写 state」代码，唯一差别是**是否执行闸判定** ⟹ `on − off` = 闸本身，`off` 就是
  **无门禁 baseline**；另加 `chain-merge`（真 tag..HEAD 全扫）与 `chain-review`（纯 CPU 对照）。
  比对时除 p95/p99 外还比 `chain.gate_share`（on/off 比值）：它上升 = 闸变贵，而不是状态路径变慢。
- **采样重定（2026-12-25，owner 裁定「基准抓痛点，不是搞固定时间开销」）**：satellite full 的
  `b=1` 从 1000 条降到 **200 条** —— 逐条 append 的成本是**每次调用固定 ~0.5s**，1000 条只是把
  同一个数字重复 1000 遍（单轮 27 分钟、三轮 ≈80 分钟），200 条仍能给出 p50/p95 并证明
  「逐条 vs 批 100」的 100× 摊薄差。场景名随 n 变（`*-n200-b1-*`）⟹ **基线必须同批重采**；
  旧 `n1000` 数值留在 git 历史，不再进基线。
- **绝对不变量（2026-12-25，`gk_bench_compare.py` 的 `inv.*`）**：不吃基线、不吃机器快慢，只判
  **形状** —— 尾放大 `p99/p50 ≤ 10`、写放大 `≤ 8`（state/satellite）、gate 状态斜率
  `4× state ≤ 6× 成本`、批摊薄 `b=1 / b=100 的每条成本 ≥ 20×`、闸占比 `on/off p95 ≤ 2.0`。
  带 `noise` 标记的场景降级 WARN（噪声里的形态偏差不判红，但必须露头）。
- **µs 级指标的绝对容差底（2026-12-25，P3 = ECC-0DAD768C782C）**：`runtime` 的
  `route-resolve` / `rate-guard` 等是 15–330µs 量级，25% 相对容差**小于**实测噪声
  （同日 3 轮 cv 0.29–0.40）⟹ 两端都 <1ms 且绝对差 ≤0.25ms 时 `_ratio` 降级 WARN
  （标 `abs_floor`）；绝对差 >0.25ms 仍判红。只对 `_ms` 指标生效，写放大/吞吐等
  非时长指标不受影响。
- **SDK 进 `runtime`（2026-12-29，撤 `sdk-contract` 的旧 waiver）**：原豁免理由「契约层是
  schema/能力覆盖，无运行期热路径」被实测证伪 —— 每次**成功**动词调用都要走 `_finish` 的封套校验，
  旧实现每次都读盘解析 `schema/gk-sdk-1.json`（/mnt/c p50 9.9ms，占一次 `state.get` 的 96%）。
  因此 `runtime` 加两条：`sdk-envelope`（封套 + 契约校验，日志**关**）与 `sdk-log-append`
  （`gk_sdk_log.record`，digest + flock）。两条必须分列：日志落盘跨平台差 170×
  （WSL 0.17ms / Windows 27ms），混成一条只会得到「看机器」的数字；阈值按平台上界给
  （20ms / 200ms），`sdk-envelope` 先热身一次以剔除契约冷解析（否则 smoke 的小样本被冷启动吃掉）。
  契约新鲜度用「进程内快照 + `clear_schema_cache` 显式失效」而不是每次 stat：跨盘 `os.stat`
  实测 8.1ms，与读盘同级 ⟹ 每次探测等于没省（延迟可见的边界写在 `load_schema` 文档与单测里）。
- **评测协议与抗噪（2026-12-29）**：bench 定位为**可复现评测协议 + 系统性量化报告**，与红队 / 审计署
  / 前沿风险评测共用同一证据口径（见 `references/frontier-risk-framework.md`）。
  · **state 场景修复**：每 worker 先跑 3 笔预热（丢弃，剔除模块懒加载/首次 IO 冷路径）；
    按 writers 定每 worker 笔数（w1=300 / w8=80 / w32=30，每轮样本 ≈300–960，p99 不再是 max）；
    quick 与 full 同场景同样本口径（挡位只决定场景集合与崩溃注入次数）。
  · **比对抗噪**：尾部 p99 任一侧样本 <200 ⟹ 降级 WARN（`low_sample`）；超 1.25× 但 ≤ 噪声上界
    `1+2×spread_cv`（优先 `spread_cv_p99`）⟹ 降级 WARN（`noise_cv`），超上界仍判红。
  · **治理场景**：`runtime` 增 `state-verify`（准入前完整性校验）与 `evidence-lookup`（证据回查），
    分别认领到 `state-storage` / `sdk-contract` 的 `bench.map`。
  · **增量重采（加速，2026-12-29）**：`gk_bench_compare.py --collect --only-suites state,runtime
    --reuse-suites --init-baseline ...` 只采改动套件，未改动套件沿用旧基线（基线仍记录本次
    `git_head`/`created_at`，被沿用套件见命令输出的 `reused` 清单）。实测：只重采
    state（新样本口径）+ runtime（新治理场景）约 50s，全量六套约 15min+（satellite 的 n3000
    批量用例最慢）。也可先落盘分套件报告再用 `--state ... --runtime ... --reuse-suites` 拼基线。
- **机制 → benchmark 映射（2026-12-25）**：`references/mechanism-registry.json` 的 `bench` 块是
  单一事实源（`bench.map` 场景引用 / `bench.waivers` 豁免理由 / `bench.orphans` 未认领豁免）。
  三条判据：引用的场景必须在基线存在（**悬空** = 红）、基线每个场景必须被 ≥1 机制认领
  （**孤儿** = 红）、机制入口自基线 `git_head` 以来有改动 ⟹ 该机制的 bench 场景标
  **需复核**（WARN，进 `bench-coverage.md` 的「待复核」段）。覆盖矩阵由
  `gk_mechanism_docs.py --write` 生成到 `references/bench-coverage.md`，**禁手改**。
- **漂移 WARN 的收口（2026-12-27）**：`bench.reviews[<机制 id>] = {head, reason}` 是
  「人已复核到 `head`」的**锚定声明**——入口自基线以来的改动全部落在 `head` 之前 ⟹ 不再 WARN，
  改在 `head` 之后 ⟹ WARN 变为「复核锚点之后入口又有改动」并复现。锚点不在 HEAD 祖先链上、
  或 `reason` 为空 ⟹ **红**（复核是绑定提交的复核，不是静默开关；免测仍走 `bench.waivers`）。
  实测来历：`43c919ef` 给 `_REVIEW_DET_SUBS` 加了一个字符串常量，基线 `36737ccc` 早于它 ⟹
  覆盖矩阵对他们长期挂着一条「需复核」；全量重采（六套）代价过大而改动确非热路径 ⟹ 用锚点收口。

<!-- GK-MECH:START id=measure-collect（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_measure_collect.py` · `gk_token_ledger.py` · `gk_wall_profile.py` | `references/mechanism-registry.json` |
| 公开函数 | 23（measure_collect 11 / token_ledger 7 / wall_profile 5） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_measure_collect.py` · `scripts/test_gk_token_ledger.py` · `scripts/test_gk_wall_profile.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id measure-collect` | 本闸自身 |
<!-- GK-MECH:END id=measure-collect -->
