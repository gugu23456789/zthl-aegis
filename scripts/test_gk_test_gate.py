#!/usr/bin/env python3
"""test_gk_test_gate.py — 测试统一中台（`gk_test_gate.py`）的契约/红线臂（2026-12-23）。

红先对照：`gk_test_gate.py` 落地前本模块导入即 ImportError（8 臂全红）。
覆盖：
  ① 解析面（NEW / FIXED / 假阳性 / 计数）—— accept 打印形态的单源消费者；
  ② 选面面（full / subset 必须给 files）；
  ③ **总时长红线**：超预算 ⟹ exit 3 + `BUDGET_EXCEEDED`（不是"还没跑完"）；
  ④ 真回归 ⟹ exit 1；干净 ⟹ exit 0；环境错 ⟹ exit 2；
  ⑤ **基线自修剪**：只删实测 FIXED，且**仅 full 模式**；NEW 永不写基线（红线）。
"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gk_test_gate as G  # noqa: E402

SAMPLE = """[accept] 1 failed, 112 passed, 8 errors in 161.35s (0:02:41)
[accept] ⚠ 假阳性（并行下失败 / 串行复核通过，已滤除；见 ECC-2C6363430A3B）：
  test_fp.py::test_flaky
[accept] ✗ NEW 失败（并行 + 串行**双重复核** ⟹ 真回归）：
  test_bad.py::test_arm
[accept] FIXED（基线里已修好，考虑 --snapshot 更新基线）:
  test_old.py::test_fixed
"""


def _fake_accept(tmp_path, body: str) -> Path:
    p = tmp_path / "fake_accept.sh"
    p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    p.chmod(0o755)
    return p


@pytest.fixture()
def state_file(tmp_path, monkeypatch):
    st = tmp_path / ".gatekeeper.state"
    st.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("STATE_FILE", str(st))
    return st


class TestParse:
    def test_parses_new_fixed_counts(self):
        r = G.parse_output(SAMPLE)
        assert r["new"] == ["test_bad.py::test_arm"]
        assert r["fixed"] == ["test_old.py::test_fixed"]
        assert r["false_positive"] == ["test_fp.py::test_flaky"]
        assert (r["failed"], r["passed"], r["errors"]) == (1, 112, 8)

    def test_empty_output_is_zero(self):
        r = G.parse_output("")
        assert r["new"] == [] and r["fixed"] == [] and r["passed"] == 0

    def test_serial_segment_does_not_override_main_counts(self):
        """全量实跑形态：主段摘要 + `(serial 段)` 复核摘要 —— 后者**不得**覆盖主计数。

        病象（2026-12-23 全量）：报告写成 `passed=2`、summary=`(serial 段) 2 passed,
        8115 deselected`，把 `8038 passed` 的真实主段整段覆盖（覆盖率数字失真）。
        """
        out = SAMPLE + "[accept] (serial 段) 2 passed, 8115 deselected in 43.16s\n"
        r = G.parse_output(out)
        assert (r["failed"], r["passed"], r["errors"]) == (1, 112, 8)
        assert r["summary"].startswith("[accept] 1 failed, 112 passed")
        assert "8115 deselected" in r["serial_summary"]


class TestBuildArgv:
    def test_full(self):
        assert G.build_argv("full", [])[-1] == "--full"

    def test_subset_requires_files(self):
        with pytest.raises(ValueError):
            G.build_argv("subset", [])

    def test_subset_passes_files(self):
        argv = G.build_argv("subset", ["scripts/test_a.py"])
        assert argv[-1] == "scripts/test_a.py"


class TestRun:
    def test_clean_run_exits_ok(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, 'echo "[accept] 5 passed in 1.0s"\n')
        monkeypatch.setattr(G, "ACCEPT", fa)
        rc = G.main(["run", "--full", "--budget-s", "30", "--json"])
        assert rc == G.EXIT_OK
        rep = json.loads(Path(str(state_file) + ".test-gate.latest.json").read_text())
        assert rep["verdict"] == "OK" and rep["bypass"] is False

    def test_new_failure_exits_red(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, 'printf "%s" "' + SAMPLE.replace('"', '\\"') + '"\n')
        monkeypatch.setattr(G, "ACCEPT", fa)
        rc = G.main(["run", "--full", "--budget-s", "30"])
        assert rc == G.EXIT_RED

    def test_budget_exceeded_is_red_not_pending(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, "sleep 30\n")
        monkeypatch.setattr(G, "ACCEPT", fa)
        rc = G.main(["run", "--files", "scripts/test_a.py", "--budget-s", "1", "--json"])
        assert rc == G.EXIT_BUDGET
        rep = json.loads(Path(str(state_file) + ".test-gate.latest.json").read_text())
        assert rep["verdict"] == "BUDGET_EXCEEDED"

    def test_env_error_exit2(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, "exit 2\n")
        monkeypatch.setattr(G, "ACCEPT", fa)
        assert G.main(["run", "--full", "--budget-s", "30"]) == G.EXIT_ENV

    def test_status_and_budget_read_latest(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, 'echo "[accept] 7 passed in 2.0s"\n')
        monkeypatch.setattr(G, "ACCEPT", fa)
        G.main(["run", "--full", "--budget-s", "30"])
        assert G.main(["status"]) == G.EXIT_OK
        assert G.main(["budget", "--json"]) == G.EXIT_OK


class TestBaselineSelfPrune:
    def _baseline(self, tmp_path):
        p = tmp_path / "base.txt"
        p.write_text("# header\n"
                     "test_a.py::t_keep\n"
                     "test_old.py::test_fixed\n", encoding="utf-8")
        return p

    def test_prunes_only_fixed(self, tmp_path):
        p = self._baseline(tmp_path)
        removed = G.prune_baseline(p, ["test_old.py::test_fixed", "nope.py::x"])
        assert removed == ["test_old.py::test_fixed"]
        txt = p.read_text(encoding="utf-8")
        assert "# header" in txt and "test_a.py::t_keep" in txt
        assert "test_fixed" not in txt

    def test_no_fixed_means_no_write(self, tmp_path):
        p = self._baseline(tmp_path)
        before = p.read_text(encoding="utf-8")
        assert G.prune_baseline(p, []) == []
        assert p.read_text(encoding="utf-8") == before

    def test_auto_refresh_only_in_full_mode(self, tmp_path, state_file, monkeypatch):
        """红线：NEW 永不写基线；子集模式连自修剪都不做（避免"未覆盖 ⟹ 假 FIXED"）。"""
        p = self._baseline(tmp_path)
        monkeypatch.setattr(G, "BASELINE", p)
        fa = _fake_accept(tmp_path, 'printf "%s" "' + SAMPLE.replace('"', '\\"') + '"\n')
        monkeypatch.setattr(G, "ACCEPT", fa)
        G.main(["run", "--files", "scripts/test_bad.py", "--budget-s", "30"])
        assert "test_old.py::test_fixed" in p.read_text(encoding="utf-8")

    def test_force_snapshot_requires_declaration(self, tmp_path, state_file, monkeypatch):
        monkeypatch.delenv("GK_TEST_GATE_ALLOW_SNAPSHOT", raising=False)
        assert G.main(["run", "--full", "--refresh", "force"]) == G.EXIT_ENV

    def test_force_snapshot_with_declaration_runs(self, tmp_path, state_file, monkeypatch):
        fa = _fake_accept(tmp_path, 'echo "[accept] snapshot ok"\n')
        monkeypatch.setattr(G, "ACCEPT", fa)
        monkeypatch.setenv("GK_TEST_GATE_ALLOW_SNAPSHOT", "1")
        assert G.main(["run", "--full", "--refresh", "force", "--budget-s", "30"]) == G.EXIT_OK
