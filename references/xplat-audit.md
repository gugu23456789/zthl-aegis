# 跨平台一致性审计（2026-12-27，裸解释器 / cwd / 路径字面量 / 双源）【机制正本】

<!-- DOC-META
title: 跨平台一致性审计（裸解释器 / cwd 契约 / 相对路径字面量 / 双源归一）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-27
-->

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 跨平台一致性审计 | `xplat-audit` |

## 1. 为什么需要它（owner 2026-12-27）

跨平台抽象（`py_resolve.sh` / `_gk_fwd` / `wslpath` / `gk_accept_py`）是 2026-11 前后做的，
**此后又合并了大量机制**。新代码可以很容易绕过既有防护重新裸奔，而既有门禁都不看这一面：
`doc_align` 查文档、`protocol_model` 查协议、`sdk_gap` 查契约 —— **没有一项检查「子进程怎么被
拉起、cwd 是谁、路径从哪来」**。本轮实测到三处真实漏洞（报告写错目录、基线读不到、形态不匹配
被当成 `skip`），共同点是**不报错**，所以只能靠事后踩坑发现。

审计就是把这个面变成「新增代码即红」的前置闸。

## 2. 五条判据（R1–R3 红，R4 WARN，R5 红）

| 规则 | 判据 | 为什么是它 |
|:--|:--|:--|
| `R1.bare-interp` | `subprocess` 的 argv 首元素是 `python`/`python3` 字面量 | 绕过 `py_resolve`/`gk_accept_py` ⟹ 用 PATH 上的系统解释器（依赖/版本随机器漂） |
| `R2.cwd-contract` | 调 `_CWD_SENSITIVE`（bench 六套 + `gk_bench_compare` + `gk_measure_collect`）却未显式 `cwd=` | 这些脚本内部用相对 out / 相对 git ⟹ 行为随调用方目录漂移 |
| `R3.path-literal` | 给子进程传 `--out-dir/--init-baseline/--from-log/--log/--skill-dir/--paper-dir/--baseline/--out` 时用**相对字面量** | 相对串只对某个 cwd 成立；一律要求绝对或来自变量 |
| `R4.interp-source` | 编排层用 `sys.executable` 但文件内无 `gk_accept_py`/`py_resolve`/`GK_PY`/`ACCEPT_PY` 痕迹 | `sys.executable` 只保证「同一解释器」，不保证「该用的那个」 |
| `R5.dual-source` | 归一层**函数定义**体内自带 `/mnt/` 字符串手术或 spawn `wslpath`，且定义不在 `gk_host_paths.py` | 多源漂移：一侧修了另一侧不修，症状是「只在某台机器上错」 |

**判据边界（诚实写清）**：`R2` 只覆盖 argv/关键字**表达式内**出现的脚本基名；argv 完全由变量
拼出来（如 `collect_suites` 的 `SUITE_SPEC`）静态判不到 —— 那类靠 `R3`（路径绝对化）+ `R4`
（解释器痕迹）+ 人工复核。**假阳性比漏报更毁门**，所以宁可窄。

`R5` 的口径同样是「窄但可判」：

- 只看**模块级函数定义**，不看提及 —— `import gk_host_paths` / 单测夹具 / 文档串里出现符号名是
  **消费**，不是第二份真相。旧实现按全文件子串计数，`win_abs_to_wsl` 里也含 `_to_wsl` ⟹ 21 个
  文件恒红、永远收敛不了，等于没有判据（2026-12-27 实测）。
- **跳过 docstring** —— 转发器与调用方的说明里常把「`/mnt/c/x` ⇒ `C:/x`」当例子写，那是注释。
- 证据面 = 定义体（非 docstring）里出现 `/mnt/` 字面量 **或** `wslpath` spawn。
  ⟹ 纯转发（`return _host_paths.win_abs_to_wsl(p)`）与同名导入自动绿。
- 唯一家 = `gk_host_paths.py`；`test_*.py` 豁免（夹具自带 helper 属正当）。

## 2.1 R5 收敛实录（2026-12-27）

| 调用方 | 收敛前 | 收敛后 |
|:--|:--|:--|
| `gk_main_repo` | 自带 `_wslpath`（timeout 5s）+ `_to_wsl`/`_to_win` | 三器同名转发 |
| `gk_gitnexus` | 自带 `_to_wsl`/`_to_win`（timeout 10s，无字符串兜底） | 同名转发（合并为**超集**：spawn 失败再按 `/mnt/<d>/` 反解） |
| `pre_tool_hook` | 自带 `_win_to_wsl`/`_wsl_to_win` 正则手术 | **带形态闸**的同名转发（只在盘符绝对 / `^/mnt/<d>/` 上转发，非盘符输入仍原样 ⟹ 比较键逐字节不变） |
| `gk_finding_embed` | 自带 `_wsl_to_win` | 同名导入（定义删除，调用点零改动） |
| `subagent_runner` | 已是转发 | 不动（作为既有范式） |
| `gk_host_paths` | 只有纯字符串两器 | 增 `wslpath`（唯一 spawn 点）/ `to_wsl` / `to_win` |

`gk_host_paths` 内部刻意保留**两档**实现，不是双源：`win_abs_to_wsl`/`wsl_to_win` 是**零 spawn**
的字符串归一（高频、无子进程约束的调用面）；`to_wsl`/`to_win` 走 `wslpath`（信任宿主的映射：
自定义 automount 根、`\\\\wsl$\\…` 只有 `wslpath` 认得）。**同一文件、同一模块、有明确分工** ≠ 多源漂移。

## 3. 运行时自证（不是静态能覆盖的部分）

`gk_measure_collect.py --sync` 额外落一条 `interp` 事实：本进程解释器 vs `gk_accept_py.resolve()`
（与 `py_resolve.sh` 同序）。`match=false` 记 WARN 不判红 —— 两侧合法解释器都可能跑通，判红会
误伤 CI matrix；但「谁在跑」必须是显式记录，不能靠推断。

## 4. 接入点

| 场景 | 怎么跑 |
|:--|:--|
| 一键链 | `gk_measure_collect.py --sync` 的 `check:xplat`（复检层） |
| 交叉审查 | `audit --crossfull` 确定性车道 **E2 `xplat-audit`**（`audit --xplat` → `gk_xplat_audit.py --json`；skill 目标专属，非技能目标显式 SKIP）。E2 在 `DETERMINISTIC_IDS` 内 ⟹ 红即早停，不白烧 LLM 车道；`pre_tool_hook._REVIEW_DET_SUBS` 已收 `audit --xplat`（0-API，任意 active 阶段可跑） |
| SDK | 动词 `xplat.audit`（`tier: evaluate` / `x-audit: sdk-readonly` / `x-source: scripts/gk_xplat_audit.py::audit`）；`gk_sdk.Client(repo=…).xplat_audit()` 返回同一份结果 |
| 开发期 | `python3 scripts/gk_xplat_audit.py`（摘要）/ `--json` |
| 发版/合并 | 由 `--sync`、合并后置与 `audit --crossfull` 间接覆盖；审计本身只读，不写任何文件 |

## 5. 豁免（禁在代码里静默放过）

| 面 | 豁免理由 |
|:--|:--|
| `gk_host_paths.py`（唯一家） | 形态语义只能在这里定义；两档实现有明确分工（§2.1 末段） |
| `test_*.py` | 夹具自带 helper 属正当（`test_eco_integration._to_wsl_path`）；判据只管生产面 |
| 非模块级定义 | 类方法 / 嵌套闭包不计：归一 helper 一律顶格定义，捷径不猜 |

**R5 已收敛（2026-12-27）**：`_to_wsl` / `_to_win` / `wslpath` 的多源实现已全部改为
`gk_host_paths` 转发，「WARN 可见」的过渡态结束 —— 现在 R5 是**红**判据：再写第二份实现即
`--sync` 的 `check:xplat` 变红。

<!-- GK-MECH:START id=xplat-audit（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_xplat_audit.py` | `references/mechanism-registry.json` |
| 公开函数 | 3（xplat_audit 3） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_xplat_audit.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id xplat-audit` | 本闸自身 |
<!-- GK-MECH:END id=xplat-audit -->
