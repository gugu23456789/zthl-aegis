#!/usr/bin/env python3
"""Ed25519 验签安全闸（P5-P0，2026-12-22）。

病象（实测 2026-12-22）：`cryptography 50.0.2` 接受小阶公钥 —— 用恒等点公钥
（`01 00…00`）+ `R=identity, S=0` 可让**任意消息**验签通过（CVE-2026-125335 同类），
本仓 `gk_agent_identity.verify_ecc` 实测返回 `verified`。故在交给库之前先做三道检查：

  ① 公钥必须是 32 字节规范编码，且不在 8 个小阶点黑名单；
  ② 签名的 `R` 同样检查（小阶/非规范 ⟹ 拒绝）；
  ③ `S < L`（显式拒绝 `S+L` 可延展性；库虽已拒，仍钉住）。

只依赖 stdlib + 调用方已加载的 key 对象（duck typing：取 `public_bytes(Raw, Raw)`），
不新增依赖。异常统一 `UnsafeKey`（ValueError 子类），调用方按 invalid 处置。
"""
L = 2**252 + 27742317777372353535851937790883648493
_P = 2**255 - 19

# libsodium `ge25519_has_small_order` 黑名单（7 个规范编码；非规范编码由 y<P 兜底）
_SMALL_ORDER = frozenset(bytes.fromhex(h) for h in (
    "00" * 32,
    "01" + "00" * 31,
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
    "ec" + "ff" * 30 + "7f",
    "ed" + "ff" * 30 + "7f",
    "ee" + "ff" * 30 + "7f",
))


class UnsafeKey(ValueError):
    """公钥/签名点不安全（小阶、非规范、或 S 越界）⟹ 调用方按 invalid 处置。"""


def _point_ok(raw: bytes) -> bool:
    """32 字节压缩点：先剥 sign 位，再要求 y < p（规范编码）。"""
    if len(raw) != 32:
        return False
    y = int.from_bytes(raw, "little") & ((1 << 255) - 1)
    return y < _P


def assert_safe_pubkey(raw: bytes) -> None:
    """公钥：规范编码 + 不在小阶黑名单；不通过 ⟹ `UnsafeKey`。"""
    if not _point_ok(raw) or raw in _SMALL_ORDER:
        raise UnsafeKey("unsafe_public_key")


def assert_safe_sig(sig: bytes) -> None:
    """签名：64 字节 + `R` 规范且非小阶 + `S < L`；不通过 ⟹ `UnsafeKey`。"""
    if len(sig) != 64:
        raise UnsafeKey("bad_signature_len")
    r = sig[:32]
    s = int.from_bytes(sig[32:], "little")
    if not _point_ok(r) or r in _SMALL_ORDER:
        raise UnsafeKey("unsafe_R")
    if s >= L:
        raise UnsafeKey("noncanonical_S")


def assert_safe(public_key, sig: bytes) -> None:
    """便利入口：从已加载的 Ed25519 公钥对象取原始 32 字节，再做公钥 + 签名检查。"""
    from cryptography.hazmat.primitives import serialization as _s
    raw = public_key.public_bytes(_s.Encoding.Raw, _s.PublicFormat.Raw)
    assert_safe_pubkey(raw)
    assert_safe_sig(sig)
