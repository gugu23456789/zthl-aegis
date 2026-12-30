#!/usr/bin/env python3
"""论文 κ parity：冻结夹具 → 现役 `kappa_report` 逐位复算（论文数字不靠手抄）。"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_moa_kappa as K  # noqa: E402

REF = Path(__file__).resolve().parent.parent / "references" / "kappa-reference"
LEDGER = REF / "kappa-ledger-reference-11b.json"
EXPECTED = REF / "expected_kappa.txt"


def _samples():
    with open(LEDGER, encoding="utf-8") as fh:
        return json.load(fh)["samples"]


def _expected():
    out = {}
    with open(EXPECTED, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if "=" in line:
                key, val = line.split("=", 1)
                out[key] = val
    return out


def test_fixture_shape():
    data = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert data["schema"] == "gk-moa-kappa-reference/1"
    assert len(data["samples"]) == 11
    assert all(set(s) >= {"batch", "cap", "tilt"} for s in data["samples"])


def test_parity_numbers():
    report = K.kappa_report(_samples())
    exp = _expected()
    assert report["n_batches"] == int(exp["n_batches"])
    assert report["n_injections"] == int(exp["n_injections"])
    assert report["kappa_cap_mean"] == float(exp["kappa_cap_mean"])
    assert report["kappa_cap_pooled"] == float(exp["kappa_cap_pooled"])
    assert report["kappa_tilt_mean"] == float(exp["kappa_tilt_mean"])
    assert report["kappa_tilt_pooled"] == float(exp["kappa_tilt_pooled"])
    assert report["zero_tilt_batches"] == int(exp["zero_tilt_batches"])


def test_parity_tilt_identity():
    for sample in _samples():
        cap, tilt = K.kappa_channels(sample)["p_in"]
        assert tilt == 1 - cap


def test_parity_p_tilt_named_unfitted():
    report = K.kappa_report(_samples())
    exp = _expected()
    assert report["p_tilt"]["ok"] is (exp["p_tilt.ok"] == "true")
    assert report["p_tilt"]["reason"] == exp["p_tilt.reason"]
