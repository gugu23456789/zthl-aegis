# 加密敏捷层（Crypto Agility）—— 算法提供者注册表与生命周期

<!-- DOC-META
title: 加密敏捷层（Crypto Agility）—— 算法提供者注册表与生命周期
type: reference
owner: spz-gatekeeper-r-sequence
status: public
updated: 2026-12-31
-->

> 本文是**「加密敏捷层」**正本：签名算法提供者注册表与生命周期数据表的单一事实源。
> 节尾 `GK-MECH` 事实块由 `scripts/gk_mechanism_docs.py` 从活代码派生（禁手写数字）。

## 0. 模块索引

| 章节 | 模块 | 机制 id |
|:--|:--|:--|
| §1 | 加密敏捷层（算法提供者注册表 · CA1） | `crypto-agility` |

## 1. 加密敏捷层（Crypto Agility）

**管什么**：把「签名算法」从调用面收敛成一个可替换的提供者注册表（`scripts/gk_crypto_alg.py`）。
换算法 = 改一个 provider / 一个配置，而不是 148 处散落改动。

**契约**：

| 项 | 约定 |
|:--|:--|
| 提供者接口 | `name` / `sig_len` / `sign(priv, data)` / `verify(pub, sig, data)` / `assert_safe(pub, sig)` |
| 默认算法 | `DEFAULT_ALG = "ed25519"`（`assert_safe` 委托 `gk_ed25519_guard.assert_safe`，不重写数学） |
| 未知算法 | **fail-loud**（`UnknownAlgorithm`）—— 不静默回落默认算法 |
| 生命周期 | `LIFECYCLE` 数据表（deprecated / last_day / legacy_verify / hybrid_ok / source）；日期是数据，不是散落注释 |
| 验签选算法 | 由调用方按 seal 自带的 alg/mode 传入，**不得**读当前配置（否则换算法当天旧封印全红） |

**口径边界（外部）**：NIST crypto-transitions（2026-12-30）把 <384 位椭圆曲线（含 P-256 / Ed25519）
列为即日 deprecated、2027-12-31 后 disallowed（**新签名 / 新密钥建立**）；老签名验签属 legacy use 仍允许；
与 ML-KEM / ML-DSA 组合仍可用。新日期目前只在网页 + 数据文件，SP 800-131A / IR 8547 新修订版
截至 2026-12-31 未发布（正本待发）；约束对象是美国联邦系统（NSS 走 NSA CNSA 2.0），非全球强制。

**范围声明（CA1 + CA2）**：算法注册表与生命周期数据（CA1）+ `gk_crypto_cli.py` 5 动词接
提供者（CA2：`--alg` > `GK_CRYPTO_ALG` > 按 PEM 密钥类型推断 > 默认 ed25519；未知算法 fail-loud
rc=2；`alg` 输出动态、验签长度取 provider `sig_len`；落盘字段契约不变，非默认算法追加 `sig_alg`）。
**不改**门禁判定 / 哈希契约 / 密钥文件位置；已登记的直签点（`gk_budget_ledger._sign` /
`gk_pr_score._sign` / `gk_discover_archive` 内联 seal）尚未接入本层。

<!-- GK-MECH:START id=crypto-agility（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->
| 事实 | 值 | 来源（可复算） |
|:--|:--|:--|
| 入口脚本 | `gk_crypto_alg.py` · `gk_crypto_cli.py` | `references/mechanism-registry.json` |
| 公开函数 | 9（crypto_alg 3 / crypto_cli 6） | `^def <name>` 计数（入口脚本合计） |
| CLI 入口 | — | `gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派） |
| 测试 | `scripts/test_gk_crypto_alg.py` · `scripts/test_gk_crypto_cli.py` | `scripts/` |
| 校验 | `python scripts/gk_mechanism_docs.py --check --id crypto-agility` | 本闸自身 |
<!-- GK-MECH:END id=crypto-agility -->
