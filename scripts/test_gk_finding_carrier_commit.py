#!/usr/bin/env python3
"""P/L/M 分载体 commit 机检红先臂（2026-12-27）。

病象：`_accept_gate` 只校验 `commit:<sha>` 能在候选仓解析（真实 sha 即可），
      ⟹ P/L/M 三类载体 finding 可以拿**混合改动**（或与 finding 无关）的提交关单，
      也无从追溯「哪个提交关哪条」。
修法：对 `carrier:P|L|M`（或 `root_key=plm:X:…`）的 finding，`commit:<sha>` 证据须
      ① commit message 含 finding id（CARRIER_COMMIT_TRACE_MISSING）；
      ② 改动文件落在该载体允许面内（P→docs/plans/；L→scripts/+references/；
         M→gatekeeper-cli.sh+scripts/+references/）（CARRIER_COMMIT_SCOPE_VIOLATION）。
      非载体 finding 零回归（不判）。
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import gk_finding as GF  # noqa: E402

FID = "ECC-TESTCARRIER1"


def _state(tmp_path, carrier="P", fid=FID):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"ecc_findings": [{
        "id": fid, "title": "carrier commit fixture", "source": "review", "status": "open",
        "anchors": [], "facets": (["carrier:" + carrier] if carrier else []),
        "family": "plan-gate", "cover_layers": [], "gap": False, "cover_warnings": [],
        "root_key": ("plm:%s:fixture" % carrier) if carrier else "",
        "closure_oracle": "mechanical", "source_note": "", "evidence_hash": "x",
        "release_state": "none", "provenance": "trusted", "declassified": False,
        "taint": [], "quarantined": False}]}}), encoding="utf-8", newline="\n")
    return str(st)


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True, check=True)


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    return r


def _commit(repo, rel, msg, content="x\n"):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                   text=True).strip()


def _gate(tmp_path, monkeypatch, repo, st, vsrc):
    monkeypatch.setenv("GK_FINDING_REPOS", str(repo))
    monkeypatch.delenv("GK_FINDING_ACCEPT", raising=False)
    monkeypatch.delenv("GK_FINDING_ACK_ACCEPT", raising=False)
    return GF._accept_gate(st, FID, vsrc)


def test_p_carrier_commit_in_plans_with_id_passes(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    sha = _commit(repo, "docs/plans/x.md", "docs(plan): fix clause %s" % FID)
    st = _state(tmp_path, "P")
    _gate(tmp_path, monkeypatch, repo, st, "commit:" + sha)


def test_p_carrier_commit_touching_scripts_is_violation(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    sha = _commit(repo, "scripts/x.py", "fix: mixed change %s" % FID)
    st = _state(tmp_path, "P")
    with pytest.raises(ValueError) as e:
        _gate(tmp_path, monkeypatch, repo, st, "commit:" + sha)
    assert "CARRIER_COMMIT_SCOPE_VIOLATION" in str(e.value), e.value


def test_m_carrier_commit_without_finding_id_is_trace_missing(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    sha = _commit(repo, "gatekeeper-cli.sh", "fix: no trace id")
    st = _state(tmp_path, "M")
    with pytest.raises(ValueError) as e:
        _gate(tmp_path, monkeypatch, repo, st, "commit:" + sha)
    assert "CARRIER_COMMIT_TRACE_MISSING" in str(e.value), e.value


def test_m_carrier_commit_on_cli_with_id_passes(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    sha = _commit(repo, "gatekeeper-cli.sh", "fix(gate): preflight note %s" % FID)
    st = _state(tmp_path, "M")
    _gate(tmp_path, monkeypatch, repo, st, "commit:" + sha)


def test_non_carrier_finding_is_regression_free(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    sha = _commit(repo, "scripts/x.py", "chore: unrelated")
    st = _state(tmp_path, carrier="")
    _gate(tmp_path, monkeypatch, repo, st, "commit:" + sha)
