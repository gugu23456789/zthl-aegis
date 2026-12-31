#!/usr/bin/env python3
# GK-MECH: id=crypto-agility doc=references/crypto-agility.md
"""gk_crypto_alg.py — 加密敏捷层：签名算法提供者注册表（CA1，2026-12-31；锚 ECC-8149BF3E44FE）。

背景
====
本仓签名 / 验签面全部是 Ed25519 且硬编码散落（22 个生产脚本 148 处，实测 2026-12-31）；
NIST crypto-transitions（2026-12-30）把 P-256 / Ed25519 列为 deprecated、2027-12-31 后
禁止新签名 / 新密钥建立（legacy 验签仍允许）⟹ 换算法必须收敛成「改一个 provider」，
而不是 148 处散落改动。本模块是加密敏捷层的**唯一算法事实源**。

职责（只做算法层；不改调用面、不改落盘契约）
==============================================
  1. `PROVIDERS`：算法名 → `Provider`（`name` / `sig_len` / `sign` / `verify` / `assert_safe`）；
  2. `get(name)`：取提供者（缺省 `DEFAULT_ALG`）；未知算法 **fail-loud**（`UnknownAlgorithm`），
     不静默回落；
  3. `LIFECYCLE`：生命周期**数据表**（deprecated / last_day / legacy_verify / source）——
     日期是数据不是散落注释；`lifecycle(name)` 取只读副本；
  4. 默认算法 `DEFAULT_ALG = "ed25519"`：`assert_safe` 委托 `gk_ed25519_guard.assert_safe`
     （Ed25519 专用数学：小阶点 / 非规范 S；**不重写**）。

纪律
====
  · 不新增依赖（只用 `cryptography` 已带的 Ed25519）；
  · 不读写任何持久化文件、不改 state；
  · 验签算法由调用方按 seal 自带的 alg/mode 传入 —— 不得读当前配置（否则换算法当天旧封印全红）。
"""
from __future__ import annotations

import gk_ed25519_guard as _EG

DEFAULT_ALG = "ed25519"

# 生命周期数据表（来源：NIST crypto-transitions 门户，2026-12-30 更新）。
# 口径边界：新日期目前只在网页 + 数据文件；SP 800-131A / IR 8547 新修订版截至 2026-12-31
# 未发布（正本待发）；约束对象是美国联邦系统（NSS 走 NSA CNSA 2.0），非全球强制。
LIFECYCLE = {
    "ed25519": {
        "deprecated": "2026-12-30",
        "last_day": "2027-12-31",     # 之后禁止新签名 / 新密钥建立
        "legacy_verify": True,        # 老签名验签仍允许（legacy use）
        "hybrid_ok": True,            # 与 ML-KEM / ML-DSA 组合仍可用
        "source": "https://csrc.nist.gov/projects/crypto-transitions/timelines",
        "note": ("<384 位椭圆曲线（含 P-256 / Ed25519）即日 deprecated；2027-12-31 后 "
                 "disallowed（新签名 / 新密钥建立）；正本（SP 800-131A / IR 8547 修订）待发"),
    },
}


class UnknownAlgorithm(KeyError):
    """未知签名算法 ⟹ fail-loud（调用方不得静默回落默认算法）。"""


class Provider:
    """签名算法提供者（鸭子类型；字段只读）。

    `sign(priv, data)` / `verify(pub, sig, data)` 的 `priv` / `pub` 是已加载的密钥对象
    （由调用方按各自算法 load；本层不做 PEM 解析）；`verify` 通过 = 静默返回，不通过 = 抛异常。
    """

    __slots__ = ("name", "sig_len", "_sign", "_verify", "_assert_safe")

    def __init__(self, name, sig_len, sign_fn, verify_fn, assert_safe_fn):
        self.name = str(name)
        self.sig_len = int(sig_len)
        self._sign = sign_fn
        self._verify = verify_fn
        self._assert_safe = assert_safe_fn

    def sign(self, priv, data: bytes) -> bytes:
        return self._sign(priv, data)

    def verify(self, pub, sig: bytes, data: bytes) -> None:
        return self._verify(pub, sig, data)

    def assert_safe(self, pub, sig: bytes) -> None:
        return self._assert_safe(pub, sig)


def _ed25519_sign(priv, data: bytes) -> bytes:
    return priv.sign(data)


def _ed25519_verify(pub, sig: bytes, data: bytes) -> None:
    pub.verify(sig, data)          # 不通过 ⟹ cryptography.exceptions.InvalidSignature


def _ed25519_assert_safe(pub, sig: bytes) -> None:
    _EG.assert_safe(pub, sig)      # 小阶点 / 非规范 S ⟹ gk_ed25519_guard.UnsafeKey


PROVIDERS = {
    "ed25519": Provider("ed25519", 64, _ed25519_sign, _ed25519_verify, _ed25519_assert_safe),
}


def available() -> list:
    """已注册算法名（排序）。"""
    return sorted(PROVIDERS)


def _key_of(name) -> str:
    return DEFAULT_ALG if name in (None, "") else str(name).strip().lower()


def get(name=None) -> Provider:
    """取提供者；`name` 缺省 = `DEFAULT_ALG`；未知算法 ⟹ `UnknownAlgorithm`（fail-loud）。"""
    key = _key_of(name)
    p = PROVIDERS.get(key)
    if p is None:
        raise UnknownAlgorithm("unknown algorithm: %r (available: %s)" % (name, ", ".join(available())))
    return p


def lifecycle(name=None) -> dict:
    """生命周期条目只读副本；未知算法 ⟹ `UnknownAlgorithm`。"""
    key = _key_of(name)
    entry = LIFECYCLE.get(key)
    if entry is None:
        raise UnknownAlgorithm("unknown algorithm: %r (available: %s)" % (name, ", ".join(available())))
    return dict(entry)
