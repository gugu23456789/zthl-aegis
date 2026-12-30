"""P5-P0 红先臂（2026-12-22）：小阶点/非规范 S 必须在验签前被拒。

臂：
  ① 恒等点/零点公钥 ⟹ `UnsafeKey`；
  ② 恒等点 `R` + `S=0` 的伪造签名 ⟹ `UnsafeKey`（库本身会接受，故必须先拦）；
  ③ `S+L` 非规范签名 ⟹ `UnsafeKey`；
  ④ 正常密钥/签名 ⟹ 放行；
  ⑤ 集成：`gk_agent_identity.verify_ecc` 喂恒等点 PEM + 伪造 sig ⟹ 不得 `verified`；
  ⑥ 集成：`gk_crypto_cli verify-raw` 喂恒等点公钥 + 伪造 sig ⟹ `ok:false`。
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_ed25519_guard as G

IDENTITY = bytes([1] + [0] * 31)
ZERO = bytes(32)
L = G.L


def _pem(raw: bytes) -> bytes:
    return ed25519.Ed25519PublicKey.from_public_bytes(raw).public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def test_small_order_pubkeys_rejected():
    for raw in (IDENTITY, ZERO):
        with pytest.raises(G.UnsafeKey):
            G.assert_safe_pubkey(raw)


def test_identity_forgery_rejected():
    """R=identity + S=0：cryptography 会接受，guard 必须先拒。"""
    with pytest.raises(G.UnsafeKey):
        G.assert_safe_sig(IDENTITY + bytes(32))


def test_s_plus_l_rejected():
    priv = ed25519.Ed25519PrivateKey.generate()
    sig = priv.sign(b"x")
    s = int.from_bytes(sig[32:], "little") + L
    if s >= 2**256:
        pytest.skip("S+L 溢出 32 字节，当前密钥不适用")
    with pytest.raises(G.UnsafeKey):
        G.assert_safe_sig(sig[:32] + s.to_bytes(32, "little"))


def test_valid_key_and_sig_pass():
    priv = ed25519.Ed25519PrivateKey.generate()
    sig = priv.sign(b"hello")
    G.assert_safe(priv.public_key(), sig)


def test_agent_identity_rejects_identity_key(tmp_path):
    import gk_agent_identity as A
    pub = ed25519.Ed25519PublicKey.from_public_bytes(IDENTITY)
    pid = A.pubkey_id_of(pub)
    (tmp_path / (pid + ".pem")).write_bytes(_pem(IDENTITY))
    ecc = {"subagent_id": "evil", "agent_identity": {
        "agent_id": "evil", "pubkey_id": pid, "alg": "ed25519",
        "sig": base64.b64encode(IDENTITY + bytes(32)).decode()}}
    out = A.verify_ecc(ecc, str(tmp_path))
    assert out["status"] != "verified", out


def test_crypto_cli_verify_raw_rejects_identity_key(tmp_path):
    script = Path(__file__).resolve().parent / "gk_crypto_cli.py"
    data = tmp_path / "d.bin"
    data.write_bytes(b"any message")
    pub_f = tmp_path / "id.pem"
    pub_f.write_bytes(_pem(IDENTITY))
    forged = base64.b64encode(IDENTITY + bytes(32)).decode()
    r = subprocess.run([sys.executable, str(script), "verify-raw",
                        str(data), forged, "", str(pub_f)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r
    out = json.loads(r.stdout)
    assert out.get("ok") is False, out
