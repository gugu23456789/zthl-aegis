# 维护与自检（自检 · 文档一致性 · 视图 · 基准）

<!-- DOC-META
title: 维护与自检（自检 · 文档一致性 · 视图 · 基准）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-23
-->

> 本文是**「维护与自检」类**正本：系统自我诊断与文档/索引自维护的单一事实源。
> 本类含 4 个模块，各占一节；节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 自检（Self-Check） | `self-check` |
| §2 | 文档一致性（Doc Consistency） | `doc-consistency` |
| §3 | 视图投影（Views） | — |
| §4 | 基准与实验（Bench / Phase） | — |
| §5 | 端到端链路微基准（准入 / 无门禁对照 / 合并闸 / 机检）。 | `bench-chain` |

## 1. 自检（Self-Check）

**管什么**：一条命令跑完环境面诊断（state 完整性、provider 连通、gitnexus、subagent env 等）。

**要点**：`gk_self_check` 是唯一全局诊断入口；检查项分 PASS/WARN/FAIL/na 四态，`na` 必须写理由。只读为主，修复动作由外部按报告执行。

**失败面**：`FAIL` 不得当成 WARN 放过；自检不通过时的推进结论一律无效。

<!-- GK-MECH:START id=self-check（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_self_check.py` | `references/mechanism-registry.json` |
| 公开函数 | 49（self_check 49） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `self-check` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_self_check.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id self-check` | 本闸自身 |
<!-- GK-MECH:END id=self-check -->

## 2. 文档一致性（Doc Consistency）

**管什么**：文档 ↔ 代码 ↔ 索引的漂移，以及机制正本的自动刷新。

**要点**：`gk_docgen_facts` 生成 `GK-FACTS` / `GK-CAP` / `GK-WALL` / `GK-REFS` 事实块；`gk_mechanism_docs` 生成 `GK-MECH` 机制块并做覆盖度闸（新增 `scripts/gk_*.py` 必登记）；`gk_doc_align` 做 C1–C9 文档审查（含回写对齐、模板登记、事实块、机制正本）。
**2026-12-26 扩面**：`gk_docgen_facts` 现共产出 **8 个生成块** —— 新增 `GK-CHAINS`（一键链，
单一事实源 = `references/oneclick-chains.json`，`SKILL.md` / `README.md` 中文 + `README.en.md`
英文三处同源渲染）与 `GK-GATES`（门禁表，从 `pre_tool_hook.py` 的 `Gate R0.N` 派生）。登记表里
CLI 命令 / 链名 / 脚本路径任一悬空 ⟹ 生成即抛错、`check` 判红，取代此前「两份手写表互相校对」。
**2026-12-27 参数完整性（声明式）**：`GK-CHAINS` 的登记表校验把 `required_flags` 升级为
**必填键** —— 无必需参数须显式写 `[]`，缺键 = 未审 = 判红（该键曾可选 ⟹ 10 条链只有 1 条声明，
其余等于没被审过）；并新增 `forbidden_flags`（出现在 `cmd` 即判红，如 `/gk-refine` 禁
`--adjudicate` / `--no-aggregate`，堵「用豁免参数绕过链尾」）。CLI 侧同批补 fail-loud：
`plan-refinement` 的未知/拼错 flag 与第二位置参数、`audit` 四个探针分支（`--coverage` /
`--crossfull` / `--pdg` / `--pr`）的未知 flag 与多余位置参数一律 rc=2（曾静默吞参 ⟹
错参不报错、假证据照出）。测试：`test_gk_docgen_facts.py`（缺键 /
禁用参数 / 真实登记表全链声明）+ `test_gk_arg_completeness.py`（5 臂行为 + 静态形态）。
**全自动吸收/扩展（2026-12-23，3 会话并发）**：`gk_mechanism_autogen` 在合并队列锁内处理未登记新脚本——
脚本头 `# GK-MECH: id=<id> [doc=…]` 声明优先；否则按唯一家族吸收进已有机制（≥2 token 前缀或唯一 first-token）；
否则按 `classes[].keywords` 在最接近类正本末尾追加新机制节（`origin=auto`）；无类匹配则自动新建类正本
`references/<slug>.md` 并登记 `classes`；声明冲突/文档缺失才 fail-loud。合并闸随后统一重算
`GK-MECH` / `GK-FACTS` / `FILES.md` / `list-registry` 并复检入库，会话 worktree 不写正本。

**失败面**：生成物漂移 ⟹ `docgen --check` 红；自动吸收/扩展无法判定（声明冲突/文档缺失）⟹ 合并闸 fail-closed 回滚。

**性能口径（2026-12-25）**：`gk_doc_align.check_comment_code_mismatch` 改为**单次读盘**（`all_texts`
供 `_def_names(texts=…)` 与三处注释扫描复用：原 262 脚本被读 4 遍 ≈ 1000 次 open/read）；
`gk_list_registry.build_registry` 预切 token 集（`symbol in tokens[name]`，替代 80 条目 × 每脚本
正则 search）；`gk_postmerge_check` 五项并行 + `--fast` 快档（合并闸收尾用）。判据与逐次读取逐字一致。

**性能口径·二段（2026-12-25，`check_comment_code_mismatch` 19s → 1.6s）**：① 805 个脚本
（263 生产 + 542 测试）9p 上逐文件 open 延迟主导（串行 6.5s）⟹ **线程池 16 路并行读**（0.73s，
`ex.map` 保序、结果逐字节一致；文件 ≤32 个不开线程池）；② `cli_text` / 自身文本并入同一批读；
③ 注释块 + 引用提取**每文件一次**（`refs_by_file` 缓存，原循环 ①/② 各跑一遍 `_comment_chunks`
+ `_refs_from_comment`，2.8 万次调用）；④ 正则**模块级预编译**（`_RX_SCRIPT_REF` 等四个）。
判据/问题顺序与旧实现逐字一致（`problems` 顺序 ① 先 ② 后）。

**性能口径·三段（2026-12-25，`check_anchor_existence` 5.0s → 1.3s）**：① **两阶段 + 并行 I/O** ——
原逐锚内联 `target` 解析（7 候选 `is_file()` = stat，488 次 = 2.1s）与串行读 187 个目标文件（1.5s）
⟹ 改为先扫文档收集全部锚、再用 `ThreadPoolExecutor(16)` 并行做唯一 `rel` 解析（`_anchor_resolve`，
候选序不变）与唯一目标文件读取（`_anchor_body`）；`ex.map` 保序，`resolve_cache` 外露契约不变
（`auto_plan` 仍共享同一份）；② `nearest_hit` 改用**每文件缓存的小写全文** `blob.find` + 行号
`blob.count("\n",0,pos)+1`（原每词逐行 `t.lower()` 153 万次 = 0.58s，C 级 find 等价且 O(n)）；
③ 文档读取（69 篇）并入同一线程池。输出哈希与旧实现**逐字节一致**（md5 对比实测）。

<!-- GK-MECH:START id=doc-consistency（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_doc_align.py` · `gk_docgen_facts.py` · `gk_mechanism_docs.py` · `gk_mechanism_autogen.py` · `gk_postmerge_check.py` | `references/mechanism-registry.json` |
| 公开函数 | 68（doc_align 36 / docgen_facts 19 / mechanism_docs 9 / mechanism_autogen 2 / postmerge_check 2） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | `docgen` · `doc-align` | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_doc_align.py` · `scripts/test_gk_docgen_facts.py` · `scripts/test_gk_mechanism_docs.py` · `scripts/test_gk_mechanism_autogen.py` · `scripts/test_gk_postmerge_check.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id doc-consistency` | 本闸自身 |
<!-- GK-MECH:END id=doc-consistency -->

## 3. 视图投影（Views）

**管什么**：把状态派生成人读/机读视图（冲突视图、进展视图等）。

**要点**：`gk_views` 只做投影，**不写** state；逐个显式动词，拒绝泛化派发。

**失败面**：视图与 state 不一致时以 state 为准，重建视图而不是回写。

## 4. 基准与实验（Bench / Phase）

**管什么**：写路径/状态/运行时基准，以及 phase 探针与统计实验。

**要点**：`gk_bench_*` 产出可比基线（`scripts/test_baselines/`）；`gk_phase_*` 提供相位探针与统计，MoA 相位不变性口径见 `oss-moa-phase-provenance.md`。

**机制 → bench 覆盖闸（2026-12-25）**：每个机制必须在 `references/mechanism-registry.json` 的
`bench.map` 声明场景（`suite:scenario` / `suite:*`），或在 `bench.waivers` 写豁免理由；基线场景
必须被认领（孤儿 = 红）；机制入口自基线 `git_head` 以来有改动（**含未提交改动**）⟹ 该机制的
bench 标「需复核」。覆盖矩阵 `references/bench-coverage.md` 由 `gk_mechanism_docs.py --write`
生成，`--check` 校验一致性与悬空/孤儿。

**「需复核」的收口 = 复核锚点（2026-12-27）**：`bench.reviews[<机制 id>] = {head, reason}` 声明
「人已复核到 `head`」。入口改动全部落在锚点之前 ⟹ 不再 WARN，覆盖矩阵进「已复核」段（抑制留痕，
不是静音）；锚点之后入口**再有**改动 ⟹ WARN 变为「复核锚点之后入口又有改动」并复现。锚点不在
HEAD 祖先链上、`head` 非法、`reason` 为空、或给豁免机制登记复核 ⟹ **红**。免测仍走 `bench.waivers`
——复核只回答「这次改动要不要重采」，不回答「这个机制要不要测」。

**导出面过滤（2026-12-29）**：`oss_scrub.py export` 会过滤 `references/mechanism-registry.json`——
正本或入口落在导出排除面的私仓机制整条移出公开包（其 waiver 同步清除、已认领场景转
`bench.orphans` 并写 reason）；导出树内 `gk_mechanism_docs.py --write` 按过滤后的登记表重算
GK-MECH 块与 `references/bench-coverage.md`（`write()` 对导出树内被排除文档缺席显式跳过，与
`check()` 的 export_mode 同源）。

**合并态复核锚点与文档索引（2026-12-29）**：合并进行中 HEAD 仍指向目标分支，复核锚点若指向
被合分支的提交 ⟹ `_is_ancestor` 以 `MERGE_HEAD` 兜底判定（否则恒报「锚点无效」而阻断合并）；
`references/README.md` 分类表登记 `frontier-risk-framework.md`。bench 抗噪与增量重采口径见
`references/measure.md`；发版预检 19 项（含 `comment_integrity` / `commit_message` / `paper_facts`）
见 `references/delivery-pipeline.md`。

**失败面**：基线缺失即无法判回归——不得用「肉眼看着差不多」代替基线对比。

## 5. 端到端链路微基准（准入 / 无门禁对照 / 合并闸 / 机检）。

gk_bench_chain.py — 端到端链路微基准（准入 / 无门禁对照 / 合并闸 / 机检）。

<!-- GK-MECH:START id=bench-chain（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_bench_chain.py` | `references/mechanism-registry.json` |
| 公开函数 | 5（bench_chain 5） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_bench_chain.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id bench-chain` | 本闸自身 |
<!-- GK-MECH:END id=bench-chain -->
