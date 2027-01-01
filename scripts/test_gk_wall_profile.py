#!/usr/bin/env python3
"""test_gk_wall_profile.py — CLI/链站 wall 汇总基线与漂移对比测试（T1a）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gk_wall_profile as WP  # noqa: E402
import gk_chain as C  # noqa: E402


def _mk_logs(tmp_path: Path):
    """构造 CLI/链站墙钟夹具日志（含失败/重复 target/坏行/未知 stage）。"""
    cli = tmp_path / "cli-wall.jsonl"
    rows = [
        {"ts": 1, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 100, "exit": 0},
        {"ts": 2, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 300, "exit": 1},
        {"ts": 3, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 200, "exit": 0},
        {"ts": 4, "stage": "ECO-EDIT", "cmd": "check-changes", "target": "doc", "wall_ms": 50, "exit": 0},
        {"ts": 5, "cmd": "audit", "target": "", "wall_ms": 20, "exit": 0},
    ]
    cli.write_text("\n".join(json.dumps(x) for x in rows) + "\n{not json\n", encoding="utf-8")
    chain = tmp_path / "chain-wall.jsonl"
    chain.write_text("\n".join(json.dumps(x) for x in [
        {"ts": 10, "chain": "standing", "node": "ECO-EDIT", "wall_ms": 120, "cpu_ms": 80,
         "maxrss_kb": 1000, "rc": 0, "ok": True},
        {"ts": 11, "chain": "standing", "node": "ECO-VERIFY", "wall_ms": 500, "cpu_ms": 400,
         "maxrss_kb": 2000, "rc": 1, "ok": False},
    ]) + "\n", encoding="utf-8")
    return cli, chain


def test_build_aggregates_stage_command_and_chain(tmp_path):
    """stage/命令/链站聚合：计数、分位、失败率、重复 target、CPU/RSS 高水位。"""
    cli, chain = _mk_logs(tmp_path)
    doc = WP.build(cli_wall=[str(cli)], chain_wall=[str(chain)])
    assert doc["schema"] == WP.SCHEMA
    assert doc["sources"]["cli_records"] == 5 and doc["sources"]["cli_bad_lines"] == 1
    st = doc["cli"]["by_stage"]["ECO-VERIFY"]
    assert st["calls"] == 3 and st["exit_nonzero"] == 1, st
    assert st["wall_ms_sum"] == 600.0 and st["wall_ms_p50"] == 200.0, st
    assert st["wall_ms_p95"] == 290.0 and st["wall_ms_max"] == 300.0, st
    assert st["commands"]["advance"]["calls"] == 3
    assert doc["cli"]["by_stage"]["ECO-EDIT"]["calls"] == 1
    assert "unknown" in doc["cli"]["by_stage"], "缺 stage 记录应归 unknown"
    assert doc["cli"]["by_command"]["advance"]["calls"] == 3
    rep = doc["cli"]["repeat_targets"]
    assert rep and rep[0]["target"] == "ECO-VERIFY" and rep[0]["calls"] == 3, rep
    ne = doc["chain"]["by_node"]["standing|ECO-VERIFY"]
    assert ne["calls"] == 1 and ne["exit_nonzero"] == 1 and ne["cpu_ms_p95"] == 400.0, ne
    assert ne["maxrss_kb_max"] == 2000.0, ne
    assert doc["signals"]["failing"], doc["signals"]


def test_write_check_and_tamper_failure(tmp_path):
    """正向基线自洽；失败臂：改坏合计/分位单调性 ⟹ check FAIL。"""
    cli, chain = _mk_logs(tmp_path)
    out = tmp_path / "wall-baseline.json"
    WP.write(str(out), cli_wall=[str(cli)], chain_wall=[str(chain)])
    ok, detail = WP.check(str(out))
    assert ok, detail
    d = json.loads(out.read_text(encoding="utf-8"))
    d["cli"]["total"]["wall_ms_sum"] += 999
    out.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    ok, detail = WP.check(str(out))
    assert not ok and "wall_ms_sum" in detail, detail
    # 还原后破坏分位单调
    WP.write(str(out), cli_wall=[str(cli)], chain_wall=[str(chain)])
    d = json.loads(out.read_text(encoding="utf-8"))
    d["cli"]["by_command"]["advance"]["wall_ms_p95"] = 1.0
    out.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    ok, detail = WP.check(str(out))
    assert not ok and "单调" in detail, detail


def test_compare_detects_drift_and_new_failures(tmp_path):
    """对比：同输入无漂移；p95 放大 / 新增失败命令判漂移。"""
    cli, chain = _mk_logs(tmp_path)
    base = tmp_path / "base.json"
    WP.write(str(base), cli_wall=[str(cli)], chain_wall=[str(chain)])
    ok, detail, _ = WP.compare(str(base), cli_wall=[str(cli)], chain_wall=[str(chain)])
    assert ok, detail
    slow = tmp_path / "slow.jsonl"
    slow.write_text("\n".join(json.dumps(x) for x in [
        {"ts": 1, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 900, "exit": 0},
        {"ts": 2, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 900, "exit": 1},
        {"ts": 3, "stage": "ECO-VERIFY", "cmd": "advance", "target": "ECO-VERIFY", "wall_ms": 900, "exit": 0},
    ]), encoding="utf-8")
    ok, detail, doc = WP.compare(str(base), cli_wall=[str(slow)], chain_wall=[str(chain)])
    assert not ok and doc["drifts"], detail
    kinds = {x["kind"] for x in doc["drifts"]}
    assert "p95_drift" in kinds and "wall_sum_drift" in kinds, kinds
    newf = tmp_path / "newf.jsonl"
    newf.write_text("\n".join(json.dumps(x) for x in [
        {"ts": 1, "stage": "NEW-STAGE", "cmd": "newcmd", "target": "", "wall_ms": 5, "exit": 1},
    ]), encoding="utf-8")
    ok, detail, doc = WP.compare(str(base), cli_wall=[str(newf)], chain_wall=[str(chain)])
    assert not ok and any(x["kind"] == "new_failing_stage" for x in doc["drifts"]), detail


def test_chain_run_writes_chain_wall_log(tmp_path):
    """gk_chain 执行每站后默认追加 <STATE_FILE>.chain-wall.jsonl（含 wall/cpu 字段）。"""
    state = tmp_path / ".gatekeeper.state"
    state.write_text(json.dumps({"stage": "STAGE_0", "gate_data": {}}), encoding="utf-8")

    class _R:
        def __call__(self, argv, env, cwd):
            return 0, '{"ok":true,"node":"AUDIT-STATE"}', ""

    res = C.run_chain("audit", C.select_steps("audit", only=["AUDIT-STATE"]),
                      state=str(state), runner=_R(), skill_dir=tmp_path)
    assert res["ok"] is True
    rec = res["steps"][0]
    assert isinstance(rec["wall_ms"], float) and rec["wall_ms"] >= 0
    log = Path(str(state) + ".chain-wall.jsonl")
    assert log.exists(), "缺 chain-wall 旁挂日志"
    rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert rows and rows[-1]["chain"] == "audit" and rows[-1]["node"] == "AUDIT-STATE"
    assert "cpu_ms" in rows[-1] and "maxrss_kb" in rows[-1]


if __name__ == "__main__":
    raise SystemExit("use pytest")
