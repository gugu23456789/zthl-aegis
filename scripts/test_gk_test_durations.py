"""test_gk_test_durations.py — 用例耗时采集钩子（2026-12-03，调度优化 A 步）。

钩子必须**只读**：任何写入异常都不得改变测试结果；`GK_TEST_DURATIONS=0` 必须能整体关闭；
每 worker 独立文件（xdist 并发追加不得交错）。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _child_env(out, **extra):
    """子 pytest 环境：清掉 xdist 身份（否则文件名被加上 worker 后缀）。"""
    env = dict(os.environ, GK_TEST_DURATIONS=str(out), PYTHONIOENCODING="utf-8")
    for k in ("PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT",
              "PYTEST_XDIST_TESTRUNUID", "PYTEST_ADDOPTS"):
        env.pop(k, None)
    env.update(extra)
    return env


def _run_child(env, *args):
    """在 scripts/ 下起一个干净的子 pytest（无缓存插件，避免互踩）。"""
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=str(HERE), env=env, capture_output=True, text=True, timeout=300)


def test_duration_hook_writes_jsonl(tmp_path):
    """跑一个 4 用例文件 ⟹ JSONL 含每条用例 call 段的非负耗时。"""
    out = tmp_path / "dur.jsonl"
    r = _run_child(_child_env(out), "test_gk_host_paths.py")
    assert r.returncode == 0, (r.stdout + r.stderr)[-800:]
    recs = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()]
    calls = [x for x in recs if x["when"] == "call" and x["outcome"] == "passed"]
    assert len(calls) >= 3, recs
    assert all(x["duration"] >= 0 for x in calls)


def test_duration_hook_disabled_by_zero(tmp_path):
    """`GK_TEST_DURATIONS=0` ⟹ 一行都不落（逃生口）。"""
    out = tmp_path / "off.jsonl"
    r = _run_child(_child_env(out, GK_TEST_DURATIONS="0"),
                   "test_gk_host_paths.py::test_host_config_roots_derive_from_user_home")
    assert r.returncode == 0, (r.stdout + r.stderr)[-800:]
    assert not out.exists()
