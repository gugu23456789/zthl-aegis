"""test_gk_sdk_isolation.py — SDK 隔离机检（R31，2026-12-22）

六臂 batch `b4ad8ab6f1ca` 裁决要求「隔离有测试钉住」。四条不变量：
  ① **不触达评审/模型通道**：SDK 源码不得出现 subagent_runner / --subagent / openai / anthropic / requests / urllib；
  ② **不写 state**：源码不得出现写盘原语（json.dump 到文件、write_text、os.replace、gk_state_patch）；
  ③ **不复制聚合算法**：不得出现聚类/方差自实现（def cluster / def _var / def variance）；review.aggregate
     若存在必须委托 gk_moa_aggregate（源码须出现该导入名）；
  ④ **运行时不改 state**：调用只读动词前后 state mtime+sha256 不变。
"""
import hashlib
import json
import os

import gk_sdk
import gk_sdk_schema as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_FILES = [os.path.join(ROOT, "gk_sdk", "__init__.py"),
             os.path.join(ROOT, "gk_sdk", "client.py")]


def _src():
    out = ""
    for p in SRC_FILES:
        with open(p, encoding="utf-8") as fh:
            out += fh.read() + "\n"
    return out


def test_no_review_or_model_channel():
    src = _src()
    for bad in ("subagent_runner", "--subagent", "openai", "anthropic",
                "requests", "urllib", "http://", "https://"):
        assert bad not in src, "SDK 不得触达评审/模型/网络通道: " + bad


def test_no_state_writes_in_source():
    src = _src()
    for bad in ("write_text", "os.replace", "gk_state_patch",
                "json.dump(", '"w"', "'w'"):
        assert bad not in src, "SDK 不得写 state/写盘: " + bad


def test_no_second_aggregation_impl():
    src = _src()
    for bad in ("def cluster", "def _cluster", "def _var", "def variance",
                "def _jaccard", "def _mean"):
        assert bad not in src, "SDK 不得自实现聚合/方差算法: " + bad
    if "review.aggregate" in (S.load_schema().get("verbs") or {}):
        assert "gk_moa_aggregate" in src, "review.aggregate 必须委托 gk_moa_aggregate（禁第二实现）"


def test_runtime_does_not_touch_state(tmp_path):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")

    def digest():
        return (round(os.path.getmtime(st), 6),
                hashlib.sha256(st.read_bytes()).hexdigest())

    before = digest()
    c = gk_sdk.Client(state_file=str(st), repo=ROOT)
    c.state_get("gate_data.k")
    c.finding_list()
    c.key_rotate_propose()
    assert digest() == before, "只读动词不得改 state（mtime+sha256 均须不变）"


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
