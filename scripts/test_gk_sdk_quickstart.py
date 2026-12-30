"""test_gk_sdk_quickstart.py — A3 quickstart 结构验收（2026-12-22）

三条（不做字面输出断言，R3/R10）：
  ① 端到端跑通：rc=0 且末行 JSON `ok=true, steps=3`；
  ② 双形态：源码不得含 `/mnt/c` 或 `C:\\` 绝对路径；
  ③ 零依赖：只 import stdlib 与本仓模块（禁 pip/requests 等第三方）。
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "sdk_quickstart.py")


def _src():
    with open(EX, encoding="utf-8") as fh:
        return fh.read()


def test_quickstart_end_to_end():
    proc = subprocess.run([sys.executable, EX], capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-800:]
    last = json.loads(proc.stdout.strip().splitlines()[-1])
    assert last["ok"] is True and last["steps"] == 3


def test_no_host_specific_paths():
    src = _src()
    assert "/mnt/c" not in src
    assert "C:\\" not in src
    assert "C:/" not in src


def test_no_third_party_deps():
    src = _src()
    for bad in ("import requests", "import numpy", "pip install", "from pydantic"):
        assert bad not in src


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
