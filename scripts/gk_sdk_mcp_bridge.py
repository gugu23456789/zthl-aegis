#!/usr/bin/env python3
"""gk_sdk_mcp_bridge.py — gk-sdk/1 → MCP stdio 透传桥（S7，2026-12-27）。

定位
====
`gk_mcp_loader.py` 是「加载外来 MCP server 的声明/接线/决策安全网」；本模块是**提供方**侧的
最小配套：把 `gk-sdk/1` 的动词按 `references/gk-sdk-usage.md` §6 的工具名（`gk_<verb_underscored>`）
暴露为 MCP tools，**只做透传**：
  · 工具面 = `schema/gk-sdk-1.json` 的 verbs（无 execute 级；当前不存在 execute 动词）；
  · 参数过 `gk_sdk_schema.validate_request`；调用走 `gk_sdk.Client`（⟹ sdk-log 自动留痕）；
  · 不复制判据、不做 gate bypass/skip/force、不写 state（动词自身只读）。
传输：stdio JSON-RPC 2.0（每行一个消息，newline-delimited JSON）；stdlib only（不依赖 mcp 包）。
方法：initialize / notifications/initialized / ping / tools/list / tools/call。

宿主接入（声明面）：
  · 工具名由 `gk_mcp_loader.sdk_read_tools()` 自 `schema/gk-sdk-1.json` verbs **自动派生**
    （`gk_<verb_underscored>`；未登记默认拒）；
  · `mcp_manifest.example.json` 给出 local 服务器 `gk-sdk` 条目（integrity 由接入者按本机
    脚本实际 sha512 填写；模板里的 REPLACE_ME 仍会被 `gk_mcp_loader verify` 拒绝）。

过程探针（trace，2026-12-27）：
  · `--trace` 或 env `GK_SDK_MCP_TRACE=1` ⟹ 每条 RPC 落一行 JSON 到 **stderr**
    （`trace/event/ts_epoch/pid/method/id/tool/verb/ok/latency_ms`；start/exit 事件 +
    每次调用一条）；**绝不写 stdout**（stdout 只走 JSON-RPC），写 trace 失败不影响协议。

用法
====
  python3 scripts/gk_sdk_mcp_bridge.py --state <state> [--repo <repo>] [--trace]
  python3 scripts/gk_sdk_mcp_bridge.py --list-tools --json               # 离线看工具面（诊断）
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "gk-sdk-mcp"
TOOL_PREFIX = "gk_"


def tool_name(verb: str) -> str:
    """动词 → MCP tool 名（与 references/gk-sdk-usage.md §6.1 同形）。"""
    return TOOL_PREFIX + str(verb or "").replace(".", "_")


def _schema_verbs():
    import gk_sdk_schema as _S
    return (_S.load_schema().get("verbs") or {})


def tool_to_verb() -> dict:
    """工具名单源 = schema verbs（禁手写第二份清单）。"""
    return {tool_name(v): v for v in _schema_verbs()}


_JSON_TYPE = {"string": "string", "bool": "boolean", "int": "number", "number": "number",
              "array": "array", "object": "object", "any": "string"}


def input_schema(spec) -> dict:
    """schema 的 `request` 段 → MCP `inputSchema`（JSON Schema 子集）。"""
    req = (spec or {}).get("request") or {}
    props = {}
    types = req.get("types") or {}
    for key in list(req.get("required") or []) + list(req.get("optional") or []):
        props[str(key)] = {"type": _JSON_TYPE.get(str(types.get(key) or "string"), "string")}
    out = {"type": "object", "properties": props}
    if req.get("required"):
        out["required"] = [str(k) for k in req.get("required") or []]
    return out


def list_tools() -> list:
    """`tools/list` 的结果（确定性按 name 排序）。"""
    verbs = _schema_verbs()
    out = []
    for verb, spec in verbs.items():
        out.append({"name": tool_name(verb),
                    "description": "gk-sdk/1 verb `%s`（tier=%s；只读透传，经 gk_sdk.Client）"
                                   % (verb, (spec or {}).get("tier") or ""),
                    "inputSchema": input_schema(spec)})
    return sorted(out, key=lambda t: t["name"])


def _rpc_error(mid, code, message) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": int(code), "message": str(message)}}


def _rpc_result(mid, result) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def call_tool(client, name: str, arguments) -> dict:
    """执行一个 MCP tool 调用 → `{"content": [...], "isError": bool}`（透传 SDK 封套）。"""
    import gk_sdk_schema as _S
    mapping = tool_to_verb()
    verb = mapping.get(str(name or ""))
    if not verb:
        raise KeyError("unknown tool: %r" % (name,))
    args = arguments if isinstance(arguments, dict) else {}
    chk = _S.validate_request(verb, args)
    if not chk.get("ok"):
        env = client._err(verb, "INVALID_REQUEST")
    else:
        env = client.call(verb, **args)
    return {"content": [{"type": "text", "text": json.dumps(env, ensure_ascii=False)}],
            "isError": not bool(env.get("ok"))}


def handle_message(msg, client):
    """处理一条 JSON-RPC 消息 → 响应 dict | None（通知无响应）。"""
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    mid = msg.get("id")
    has_id = "id" in msg
    method = str(msg.get("method") or "")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if method == "initialize":
        res = {"protocolVersion": PROTOCOL_VERSION,
               "capabilities": {"tools": {"listChanged": False}},
               "serverInfo": {"name": SERVER_NAME, "version": "gk-sdk/1"}}
        return _rpc_result(mid, res)
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _rpc_result(mid, {})
    if method == "tools/list":
        return _rpc_result(mid, {"tools": list_tools()})
    if method == "tools/call":
        try:
            res = call_tool(client, params.get("name"), params.get("arguments"))
        except KeyError as e:
            return _rpc_error(mid, -32602, "Invalid params: %s" % e)
        except Exception as e:  # noqa: BLE001 — 透传层异常不让桥崩
            if not has_id:
                return None
            return _rpc_error(mid, -32603, "Internal error: %s: %s" % (type(e).__name__, e))
        return _rpc_result(mid, res)
    if not has_id:
        return None
    return _rpc_error(mid, -32601, "Method not found: %s" % method)


def trace_enabled() -> bool:
    """过程探针开关：`GK_SDK_MCP_TRACE=1|true|yes|on`（`--trace` 由 `serve(trace=True)` 覆盖）。"""
    return str(os.environ.get("GK_SDK_MCP_TRACE") or "").strip().lower() in (
        "1", "true", "yes", "on")


def _trace_write(stream, rec) -> None:
    """落一行 trace（stderr）；**永不抛出**（探针不得干扰 JSON-RPC 协议）。"""
    try:
        stream.write(json.dumps(rec, ensure_ascii=False) + "\n")
        stream.flush()
    except Exception:  # noqa: BLE001
        pass


def _trace_record(msg, resp, elapsed_ms: float) -> dict:
    """一条消息 → trace 记录（`tools/call` 才带 tool/verb；绝不带 payload 参数）。"""
    m = msg if isinstance(msg, dict) else {}
    params = m.get("params") if isinstance(m.get("params"), dict) else {}
    method = str(m.get("method") or "")
    rec = {"trace": "gk-sdk-mcp", "event": "rpc",
           "ts_epoch": round(time.time(), 3),
           "method": method, "id": m.get("id"),
           "latency_ms": round(float(elapsed_ms), 3)}
    if method == "tools/call":
        tool = str(params.get("name") or "")
        rec["tool"] = tool
        try:
            rec["verb"] = tool_to_verb().get(tool) or ""
        except Exception:  # noqa: BLE001
            rec["verb"] = ""
    if resp is None:
        rec["ok"] = True
        rec["notification"] = True
    elif isinstance(resp, dict) and "error" in resp:
        rec["ok"] = False
        try:
            rec["rpc_error"] = int((resp.get("error") or {}).get("code") or 0)
        except (TypeError, ValueError):
            rec["rpc_error"] = 0
    else:
        result = (resp or {}).get("result") if isinstance(resp, dict) else None
        if isinstance(result, dict) and "isError" in result:
            rec["ok"] = not bool(result.get("isError"))
        else:
            rec["ok"] = True
    return rec


def serve(client, stdin=None, stdout=None, trace=None) -> int:
    """stdio 主循环：每行一条 JSON-RPC 消息，逐条响应（通知无响应）。

    `trace=None` ⟹ 按 env `GK_SDK_MCP_TRACE`；True/False 显式开关（`--trace`）。
    """
    fin = stdin or sys.stdin
    fout = stdout or sys.stdout
    do_trace = trace_enabled() if trace is None else bool(trace)
    n_calls = n_errors = 0
    if do_trace:
        try:
            n_tools = len(list_tools())
        except Exception:  # noqa: BLE001
            n_tools = 0
        _trace_write(sys.stderr, {"trace": "gk-sdk-mcp", "event": "start",
                                  "ts_epoch": round(time.time(), 3),
                                  "pid": os.getpid(), "tools": n_tools})
    for line in fin:
        s = (line or "").strip()
        if not s:
            continue
        try:
            msg = json.loads(s)
        except ValueError as e:
            fout.write(json.dumps(_rpc_error(None, -32700, "Parse error: %s" % e),
                                  ensure_ascii=False) + "\n")
            fout.flush()
            if do_trace:
                _trace_write(sys.stderr, {"trace": "gk-sdk-mcp", "event": "parse_error",
                                          "ts_epoch": round(time.time(), 3), "ok": False})
            continue
        t0 = time.monotonic()
        resp = handle_message(msg, client)
        dt = (time.monotonic() - t0) * 1000.0
        if do_trace:
            rec = _trace_record(msg, resp, dt)
            if isinstance(msg, dict) and str(msg.get("method") or "") == "tools/call":
                n_calls += 1
                if not rec.get("ok"):
                    n_errors += 1
            _trace_write(sys.stderr, rec)
        if resp is not None:
            fout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            fout.flush()
    if do_trace:
        _trace_write(sys.stderr, {"trace": "gk-sdk-mcp", "event": "exit",
                                  "ts_epoch": round(time.time(), 3),
                                  "pid": os.getpid(), "calls": n_calls,
                                  "errors": n_errors})
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_sdk_mcp_bridge.py",
                                 description="gk-sdk/1 MCP stdio 透传桥（S7）")
    ap.add_argument("--state", default="", help="state 文件（缺省 = env STATE_FILE）")
    ap.add_argument("--repo", default="", help="技能仓根（缺省 = 本脚本所在仓）")
    ap.add_argument("--list-tools", action="store_true", help="打印工具面后退出（诊断）")
    ap.add_argument("--trace", action="store_true",
                    help="过程探针：RPC trace 逐行写 stderr（等价 GK_SDK_MCP_TRACE=1）")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    if ns.list_tools:
        tools = list_tools()
        print(json.dumps({"ok": True, "count": len(tools), "tools": tools},
                         ensure_ascii=False) if ns.json else "\n".join(t["name"] for t in tools))
        return 0
    import gk_sdk
    state = ns.state or os.environ.get("STATE_FILE") or ""
    client = gk_sdk.Client(state_file=state or "", repo=ns.repo or str(ROOT))
    return serve(client, trace=True if ns.trace else None)


if __name__ == "__main__":
    raise SystemExit(main())
