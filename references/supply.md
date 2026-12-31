# 三方物取证与机检（Supply Verify · 分层）

<!-- DOC-META
title: 三方物取证与机检（Supply Verify · 分层）
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-31
-->

> 本文是**「三方物取证」类**正本：外部包 / 技能包 / 依赖产物进入仓内前后的哈希取证与机检的单一事实源。
> 节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 三方物取证与机检（L0/L1/L2 分层） | `supply-verify` |

## 1. 三方物取证与机检（Supply Verify）

**管什么**：把「一份外部产物是否与登记哈希一致」「这份产物里有没有可疑自启动面」做成可复算的机检，
替代"人眼看一眼就放进仓库"的口头承诺。账本 = `references/supply-ledger.json`（每条 = id + 文件名 +
sha256 + 来源 + 角色），脚本 = `scripts/gk_supply_verify.py`。

**分层纪律**（2026-12-31 定案，**三层不得互相越权**）：

| 层 | 入口 | 性质 | 失败语义 |
|:--|:--|:--|:--|
| L0 | `check-tree` | **强制**：离线、无网、只比对账本 | 缺账 / 哈希不符 ⟹ 非零退出（fail-loud），进 `ci_smoke.sh` 与 `self-check` 第 48 项 |
| L1 | `inspect` | **建议**：静态体检（可疑自启动、超大条目、双扩展名…） | 只出 `advisory: true` 告警，**永不阻断** |
| L2 | `query` | **可选**：向外部机构查询哈希 | 默认关闭；未配置即报 `SKIP`，不联网、不阻断 |

**边界（硬约束）**：

1. **L0 只认账本**：不猜、不下载、不"自动修复"。账本里没有的产物 ⟹ 红；要入账必须显式 `record`。
2. **L1 只读不判罪**：命中规则只说明"值得人看"，脚本不给"恶意"结论，也不删改被检文件。
3. **L2 只读哈希、禁 upload**：请求体只有 `{"hash": ...}`，**不上传文件本体**；token 只从环境变量
   `GK_SUPPLY_EXTERNAL_TOKEN` 读，**不入库**。外部机构不可达 ⟹ 结论保持 `advisory`，不得据此放行或拦停。

**失败面**：L0 判红时**不得**用 L1/L2 的结论抵消（"体检没发现问题"不是哈希不符的解药）；L2 的沉默也不构成清白。

<!-- GK-MECH:START id=supply-verify（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_supply_verify.py` | `references/mechanism-registry.json` |
| 公开函数 | 10（supply_verify 10） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_supply_verify.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id supply-verify` | 本闸自身 |
<!-- GK-MECH:END id=supply-verify -->
