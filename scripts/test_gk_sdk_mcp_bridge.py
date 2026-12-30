"""test_gk_sdk_mcp_bridge.py — S7 MCP 透传桥（stdio JSON-RPC 2.0，2026-12-27）

钉住：
  ① `initialize` 回 serverInfo + tools 能力；`tools/list` 的工具面 = schema verbs 同形派生（全 gk_*）；
  ② `tools/call` 透传：`gk_state_get` 走 Client（写 sdk-log）；`gk_evidence_get` 能回查刚产生的记录；
  ③ 未知工具 ⟹ JSON-RPC -32602；缺必填参数 ⟹ tool result `isError=true` + 封套 INVALID_REQUEST；
  ④ 通知（`notifications/initialized`）无响应；`ping` 有响应；
  ⑤ `--list-tools --json` 离线工具面与运行时一致（单一事实源 = schema verbs）；
  ⑥ 过程探针（trace）：`GK_SDK_MCP_TRACE=1` / `--trace` ⟹ stderr 逐行 JSON trace
     （start/rpc/exit；含 latency_ms；不含 payload），默认关；
  ⑦ 闭环探针：桥真实调用 → sdk-log → `usage_counts` → `gk_sdk_gap` F 判据（unused low）。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import gk_sdk_log as L
import gk_sdk_schema as S

HERE = Path(__file__).resolve().parent
BRIDGE = HERE / "gk_sdk_mcp_bridge.py"


def _state(tmp_path):
    st = tmp_path / ".gatekeeper.state"
    st.write_text(json.dumps({"gate_data": {"k": 1}}), encoding="utf-8")
    return str(st)


class _Bridge:
    def __init__(self, state, trace=False, trace_via_flag=False):
        env = dict(os.environ)
        env.pop("GK_SDK_LOG", None)
        env.pop("GK_SDK_LOG_LEVEL", None)
        env.pop("GK_SDK_MCP_TRACE", None)
        args = [sys.executable, str(BRIDGE), "--state", state, "--repo", str(HERE.parent)]
        if trace_via_flag:
            args.append("--trace")
        elif trace:
            env["GK_SDK_MCP_TRACE"] = "1"
        self.p = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=env)

    def send(self, obj):
        self.p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.p.stdin.flush()

    def recv(self):
        line = self.p.stdout.readline()
        assert line, "bridge 无响应：stderr=%s" % (self.p.stderr.read()[-600:],)
        return json.loads(line)

    def call(self, mid, method, params=None):
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        return self.recv()

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            self.p.kill()


def _schema_tool_names():
    return {("gk_" + v.replace(".", "_")) for v in (S.load_schema().get("verbs") or {})}


def test_initialize_and_tools_list(tmp_path):
    br = _Bridge(_state(tmp_path))
    try:
        init = br.call(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                         "clientInfo": {"name": "t", "version": "0"}})
        assert init["result"]["serverInfo"]["name"] == "gk-sdk-mcp"
        assert "tools" in init["result"]["capabilities"]
        tl = br.call(2, "tools/list", {})
        tools = tl["result"]["tools"]
        names = [t["name"] for t in tools]
        assert set(names) == _schema_tool_names(), names
        assert "gk_state_get" in names and "gk_evidence_get" in names
        assert all(t["inputSchema"].get("type") == "object" for t in tools)
    finally:
        br.close()


def test_tools_call_passthrough_logs_and_evidence(tmp_path):
    st = _state(tmp_path)
    br = _Bridge(st)
    try:
        res = br.call(1, "tools/call", {"name": "gk_state_get", "arguments": {"path": "gate_data.k"}})
        assert res["result"]["isError"] is False, res
        env = json.loads(res["result"]["content"][0]["text"])
        assert env["ok"] and env["verb"] == "state.get"
        recs = [json.loads(x) for x in L.log_path(st).read_text(encoding="utf-8").splitlines() if x.strip()]
        assert recs and recs[-1]["verb"] == "state.get"
        ev = br.call(2, "tools/call", {"name": "gk_evidence_get",
                                       "arguments": {"evidence_id": env["evidence_id"]}})
        env2 = json.loads(ev["result"]["content"][0]["text"])
        assert env2["ok"], env2
        assert env2["data"]["record"]["verb"] == "state.get"
        assert "request" not in env2["data"]["record"]
    finally:
        br.close()


def test_unknown_tool_and_invalid_args(tmp_path):
    br = _Bridge(_state(tmp_path))
    try:
        bad = br.call(1, "tools/call", {"name": "gk_nope", "arguments": {}})
        assert bad.get("error", {}).get("code") == -32602, bad
        miss = br.call(2, "tools/call", {"name": "gk_state_get", "arguments": {}})
        assert miss["result"]["isError"] is True, miss
        env = json.loads(miss["result"]["content"][0]["text"])
        assert env["ok"] is False and env["error"] == "INVALID_REQUEST", env
    finally:
        br.close()


def test_notification_has_no_response_and_ping_works(tmp_path):
    br = _Bridge(_state(tmp_path))
    try:
        br.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        pong = br.call(2, "ping", {})
        assert pong["id"] == 2 and pong["result"] == {}, pong
    finally:
        br.close()


def test_list_tools_cli_matches_schema(tmp_path):
    p = subprocess.run([sys.executable, str(BRIDGE), "--list-tools", "--json"],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-400:]
    d = json.loads(p.stdout)
    assert d["ok"] is True and d["count"] == len(S.load_schema().get("verbs") or {})
    assert {t["name"] for t in d["tools"]} == _schema_tool_names()


# ── 过程探针（trace，2026-12-27）──────────────────────────────────────────────
def test_trace_probe_writes_stderr_jsonl_not_stdout(tmp_path):
    """`GK_SDK_MCP_TRACE=1` ⟹ stderr 逐行 JSON trace（start/rpc/exit），stdout 仍是纯 JSON-RPC。"""
    br = _Bridge(_state(tmp_path), trace=True)
    try:
        br.call(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                  "clientInfo": {"name": "t", "version": "0"}})
        ok = br.call(2, "tools/call",
                     {"name": "gk_state_get", "arguments": {"path": "gate_data.k"}})
        assert ok["result"]["isError"] is False, ok
        bad = br.call(3, "tools/call", {"name": "gk_nope", "arguments": {}})
        assert bad.get("error", {}).get("code") == -32602, bad
        br.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        br.call(4, "ping", {})
    finally:
        br.close()
    lines = [x for x in br.p.stderr.read().splitlines() if x.strip()]
    recs = [json.loads(x) for x in lines]          # stderr 每行都是合法 JSON（无杂讯）
    assert recs[0]["event"] == "start" and recs[0]["tools"] == len(S.load_schema().get("verbs") or {})
    assert recs[-1]["event"] == "exit" and recs[-1]["calls"] == 2 and recs[-1]["errors"] == 1
    rpcs = [r for r in recs if r.get("event") == "rpc"]
    call_ok = [r for r in rpcs if r.get("tool") == "gk_state_get"][0]
    assert call_ok["verb"] == "state.get" and call_ok["ok"] is True
    assert isinstance(call_ok["latency_ms"], (int, float)) and call_ok["latency_ms"] >= 0
    assert "arguments" not in call_ok and "gate_data" not in json.dumps(call_ok)
    err = [r for r in rpcs if r.get("tool") == "gk_nope"][0]
    assert err["ok"] is False and err.get("rpc_error") == -32602
    notif = [r for r in rpcs if r.get("method") == "notifications/initialized"][0]
    assert notif["notification"] is True


def test_trace_off_by_default_and_flag(tmp_path):
    """默认不写 trace（stderr 空）；`--trace` 等价 env 开关。"""
    st = _state(tmp_path)
    br = _Bridge(st)
    try:
        assert br.call(1, "ping", {})["result"] == {}
    finally:
        br.close()
    assert br.p.stderr.read() == ""
    br2 = _Bridge(st, trace_via_flag=True)
    try:
        br2.call(1, "ping", {})
    finally:
        br2.close()
    recs = [json.loads(x) for x in br2.p.stderr.read().splitlines() if x.strip()]
    assert recs and recs[0]["event"] == "start" and recs[-1]["event"] == "exit"


# ── 闭环探针：桥 → sdk-log → usage_counts → gap F 判据 ──────────────────────────
def test_e2e_probe_bridge_log_usage_gap_f(tmp_path, monkeypatch):
    """真实调用一次桥 ⟹ sdk-log 可读 ⟹ `gk_sdk_gap`（usage=None）自动消费并报 F/unused(low)。"""
    import gk_sdk_gap as G
    st = _state(tmp_path)
    br = _Bridge(st)
    try:
        res = br.call(1, "tools/call",
                      {"name": "gk_state_get", "arguments": {"path": "gate_data.k"}})
        assert res["result"]["isError"] is False, res
    finally:
        br.close()
    u = L.usage_counts(st)
    assert u["available"] is True and u["by_verb"].get("state.get") == 1, u
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "schema").mkdir()
    (repo / "scripts" / "a.py").write_text('__all__ = ["f"]\ndef f():\n    return 1\n',
                                           encoding="utf-8")
    (repo / "schema" / "gk-sdk-1.json").write_text(json.dumps({"verbs": {
        "state.get": {"tier": "read", "x-source": "scripts/a.py::f", "x-cli": None},
        "capabilities": {"tier": "read", "x-source": None, "x-cli": None}}}),
        encoding="utf-8")
    monkeypatch.setenv("STATE_FILE", st)
    res = G.analyze(str(repo), min_importers=99)
    assert res["usage"]["available"] is True
    assert res["usage"]["unused"] == ["capabilities"]
    fg = [g for g in res["gaps"] if g["kind"] == "F"]
    assert [g["symbol"] for g in fg] == ["capabilities"] and fg[0]["priority"] == "low"
    assert res["ok"] is True
