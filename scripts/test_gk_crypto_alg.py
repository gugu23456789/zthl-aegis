"""test_gk_crypto_alg.py — CA1 红先臂（2026-12-31，锚 ECC-8149BF3E44FE）：算法提供者注册表。

臂：
  ① 默认算法 = ed25519，字段齐全（name / sig_len == 64 / sign / verify / assert_safe）；
  ② 未知算法 ⟹ UnknownAlgorithm（fail-loud，不静默回落默认）；
  ③ 生命周期表：ed25519 条目字段齐全 + 来源 URL；LIFECYCLE 键 ⊆ PROVIDERS；
  ④ 端到端：ed25519 provider sign → verify 闭环；篡改后 verify 抛 InvalidSignature；
  ⑤ 安全闸：恒等点公钥 / 伪造签名 ⟹ provider.assert_safe 抛 UnsafeKey。
"""
import os
import sys

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_crypto_alg as A
import gk_ed25519_guard as G


def test_default_provider_is_ed25519():
    p = A.get()
    assert p.name == "ed25519" and p.name == A.DEFAULT_ALG
    assert p.sig_len == 64
    for attr in ("sign", "verify", "assert_safe"):
        assert callable(getattr(p, attr))


def test_unknown_algorithm_fails_loud():
    with pytest.raises(A.UnknownAlgorithm):
        A.get("nope")
    with pytest.raises(A.UnknownAlgorithm):
        A.lifecycle("nope")


def test_lifecycle_table_shape():
    assert set(A.LIFECYCLE) <= set(A.PROVIDERS)
    e = A.lifecycle("ed25519")
    assert e["deprecated"] == "2026-12-30"
    assert e["last_day"] == "2027-12-31"
    assert e["legacy_verify"] is True and e["hybrid_ok"] is True
    assert e["source"].startswith("https://csrc.nist.gov/")


def test_sign_verify_roundtrip_and_tamper():
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key()
    p = A.get("ed25519")
    sig = p.sign(priv, b"hello")
    assert len(sig) == p.sig_len
    p.assert_safe(pub, sig)
    assert p.verify(pub, sig, b"hello") is None
    with pytest.raises(InvalidSignature):
        p.verify(pub, sig, b"tampered")


def test_guard_rejects_identity_key():
    ident = bytes([1] + [0] * 31)
    pub = ed25519.Ed25519PublicKey.from_public_bytes(ident)
    forged = ident + bytes(32)
    with pytest.raises(G.UnsafeKey):
        A.get("ed25519").assert_safe(pub, forged)
