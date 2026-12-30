# gk-sdk/1 使用说明（契约 · 调用 · 审计 · MCP · 宿主接入）

> 契约**单源** = `schema/gk-sdk-1.json`；实现 = `gk_sdk/client.py`；漂移门 =
> `python3 scripts/gk_sdk_schema.py --check`（CI job `sdk-contract` + 合并前置闸 `SDK_CONTRACT_DRIFT`）。
> 本文件是**公开使用说明**（不随私仓计划走）：判据以 schema 与代码为准，禁在此复制第二份判据。

## 1. 概览与边界

- 19 个动词，全部属于 **read / evaluate / propose** 级；**不含 execute 级**，不提供 gate bypass / skip / force。
- SDK 层**零业务判断**：每个动词只落到既有模块/CLI；execute 级一律走 `gatekeeper-cli.sh`（门禁/计费/审计在内）。
- 只读：不写 state 本体（调用审计写 sidecar `<state>.sdk-log.jsonl`，见 §5）。
- 不新增第三方依赖（stdlib only）；不发布包（无 pyproject，import 走仓库根）。
- 不做 LLM 调环（不替代 `subagent_runner`）；不做 DSH 等宿主专用适配（只用通用 MCP / JSON-RPC 形态）。

## 2. 快速开始与示例

```python
from gk_sdk import Client

c = Client(state_file=".gatekeeper.state")
print(c.state_get("gate_data.edit_budget"))
print(c.plan_lint("docs/plans/2026-11-05-sdk-ification-plan.md"))
```

可运行的最小参考客户端（stdio 零额外依赖，3 个动词）：

```bash
python3 examples/sdk_quickstart.py
```

MCP 桥离线看工具面（19 个 `gk_*` 工具）：

```bash
python3 scripts/gk_sdk_mcp_bridge.py --list-tools --json
```

## 3. 动词表（19，集合以 schema 为单源）

| 动词 | tier | 作用 | 底层入口 | 审计面 | 请求（必填；可选） | `data` 必含 |
|:--|:--|:--|:--|:--|:--|:--|
| `state.get` | read | 读 state 顶层/嵌套视图（不写） | `gk_state_query.py::main` | registry | `path`；`state_file` | `value` |
| `finding.list` | read | 读 finding 台账（含状态过滤） | `gk_finding.py::load_findings_union` | registry-readonly-subcommand | —；`status`, `state_file` | `findings` |
| `plan.lint` | evaluate | 计划机检（L-VENUE / 结构 / 锚点） | `gk_plan_lint.py::lint` | registry | `plan`；`repo` | `findings` |
| `repo_index.check` | evaluate | 索引完整性（缺失/多余/符号锚） | `gk_release_preflight.py::repo_index_check` | sdk-readonly | —；`repo` | — |
| `release.preflight` | propose | 发版预检建议（不执行发布） | `gk_release_preflight.py::run_all` | registry | — | `result` |
| `key.rotate.propose` | propose | 密钥轮换建议（不落盘；当前显式 `GATE_REQUIRED`） | `gk_key_meta.py::main` | sdk-readonly | — | `proposal` |
| `chain.plan` | propose | 序列/链编排计划（不执行） | `gk_chain.py::run_chain` | sdk-readonly | `name`；`steps` | `result` |
| `review.aggregate` | evaluate | 多评审聚合：方差聚类/分歧统计（复用 MoA，禁第二实现） | `gk_moa_aggregate.py::cluster_references` | sdk-readonly | `rows` | `clusters` / `consensus` / `dispersion` |
| `paper.venue.signals` | read | 读会议画像与 `preference_signals`（含 TTL 状态） | `gk_paper_spec.py::signals_digest` | sdk-readonly | — | `venues` |
| `portfolio.hedge` | evaluate | 方向组合对冲检查（集中度 / claims 重叠 / 正交轴） | `gk_paper_spec.py::hedge` | sdk-readonly | `portfolio` | `verdict` / `fails` |
| `capabilities` | read | 能力清单（`sdk/waived/n/a` + 调用面 + `log` 态） | `gk_sdk_schema.py::capabilities_payload` | sdk-readonly | — | `schema_version` / `verbs` / `features` |
| `evidence.get` | read | 证据回查（按 `request_id` / `evidence_id` 读 sdk-log 脱敏记录） | `gk_sdk_log.py::find_evidence` | sdk-readonly | —；`request_id`, `evidence_id` | `record`（+ `matches`） |
| `project.review.score` | evaluate | 项目申报 5 维评分（静态证据） | `gk_project_review.py::review` | sdk-readonly | `repo`, `profile`；`manifest` | `result` |
| `project.review.calibrate` | evaluate | 评分校准（锚点与幅度） | `gk_project_review_calibrate.py::run` | sdk-readonly | `dataset`, `profile` | `result` |
| `paper.review.machine_checks` | evaluate | 论文机检（逐层过关） | `gk_paper_review.py::run_machine_checks` | sdk-readonly | `venue`, `papers_dir` | `checks` |
| `test.gate.run` | evaluate | 跑一次测试统一中台（委托 `_accept_cli.sh`；总时长红线） | `gk_test_gate.py::cmd_run` | sdk-readonly | `mode`；`files`, `budget_s`, `refresh` | `verdict` |
| `test.gate.status` | read | 读最近一次中台报告（零写盘） | `gk_test_gate.py::_latest` | sdk-readonly | — | — |
| `test.gate.budget` | read | 总时长红线：默认预算 / 上次墙钟 / 余量 | `gk_test_gate.py::cmd_budget` | sdk-readonly | — | `default_budget_s` |
| `xplat.audit` | evaluate | 跨平台一致性审计（AST 只读） | `gk_xplat_audit.py::audit` | sdk-readonly | —；`skill_dir` | `ok` / `violations` / `warnings` / `stats` |

**边界**：`propose` 级动词只产建议，落盘必须走对应 CLI / 后续动词；SDK 不写 state、不做 LLM 调环。

## 4. 响应封套与错误码

```json
{"ok": true, "verb": "state.get", "tier": "read",
 "data": {"value": 1}, "error": null,
 "evidence_id": "0123456789abcdef", "request_id": "abc123def456"}
```

- 固定七字段：`ok` / `verb` / `tier` / `data` / `error` / `evidence_id` / `request_id`（未知字段一律拒）
- `ok=false` ⟹ `data=null` 且 `error` 必填；`ok=true` ⟹ `error=null`
- 错误码固定集：`INVALID_REQUEST` / `UNKNOWN_VERB` / `STATE_UNAVAILABLE` / `GATE_REQUIRED` / `TIMEOUT` / `RESOURCE_LIMIT` / `INTERNAL`
- **私仓后端动词（公开包）**：`paper.venue.signals` / `portfolio.hedge` / `paper.review.machine_checks` 的 `x-source` 在导出排除面（`gk_paper_spec.py` / `gk_paper_review.py`）⟹ 公开包未出货后端，调用固定返回 `STATE_UNAVAILABLE`（不伪装成功、不新增错误码）
- `evidence_id` = 请求+响应的确定性纯哈希（16 位小写 hex）；回查面 = `evidence.get`（只读，**不返回 payload**）
- `Client(timeout=秒, max_items=N)`：超时为**协作式**判定（返回后按 elapsed 降级 `TIMEOUT`）；结果超 `max_items` ⟹ `RESOURCE_LIMIT`（不静默截断）

## 5. 调用审计与证据回查

每次动词调用（成功与失败都算）在 `<state>.sdk-log.jsonl` 落一条**脱敏**记录（sidecar，与 edit-log 同族，
**不写 state 本体、不进 `gate_data`**）；字段集 = `gk_sdk_log.RECORD_FIELDS`：

`ts` / `ts_epoch` / `verb` / `tier` / `ok` / `error` / `evidence_id` / `request_id` /
`request_digest`（sha256 前 16）/ `request_shape`（键 → 类型:长度）/ `latency_ms` / `caller` / `pid` / `host` / `sid` / `sdk_version`

- **脱敏**：默认 `GK_SDK_LOG_LEVEL=digest` 只记 digest + 形状，**不落 payload**；`full`（opt-in）才额外记 `request` 原值；`off` 等同关。
- **开关**：`GK_SDK_LOG=0` 关闭；`capabilities` 响应的 `data.log = {enabled, level, path}` 会自曝（**禁静默关闭**）。
- **失败面**：写日志失败**不影响**调用结果（只 stderr 一行 `gk_sdk_log: write skipped: …`）；无 `state_file` ⟹ 不落盘。
- **生命周期**：5000 行轮转 → `<state>.sdk-log-archive.jsonl`（主文件留一半）；归档超 90 天或超 20000 行按**段**丢最旧前缀；
  维护挂 `audit --state`（`sdk_log_maintenance`），体检 = `python3 scripts/gk_sdk_log.py check --json`
  与 `self-check` 的 `check_sdk_log`（缺日志 = 尚无调用 ⟹ PASS；坏行 ⟹ FAIL；超限/超龄 ⟹ WARN）。
- **回查**：`evidence.get` 按 `request_id` / `evidence_id` 检索（归档 + 主文件；同 `request_id` 取最新），
  只回传白名单字段 `gk_sdk_log.EVIDENCE_FIELDS`（**永不**含 `request` 原值）；未命中 / 日志关闭 /
  无 `state_file` ⟹ `STATE_UNAVAILABLE`（封套无 `detail` 位，日志态看 `capabilities.log.enabled`）；
  两者都空 ⟹ `INVALID_REQUEST`。

## 6. 如何用 MCP 暴露（透传桥）

映射纪律：MCP 适配层**只做透传**——不复制判据、不做 gate bypass/skip/force、不把 `execute` 级动词暴露为 tool。
工具名 = `gk_` + verb 点换下划线（19 个，从 schema verbs 自动派生）。

### 6.1 MCP 工具对照表

| 动词 | MCP tool 名 | 参数 |
|:--|:--|:--|
| `state.get` | `gk_state_get` | `path`（必填）；`state_file` |
| `finding.list` | `gk_finding_list` | `status`, `state_file` |
| `plan.lint` | `gk_plan_lint` | `plan`（必填）；`repo` |
| `repo_index.check` | `gk_repo_index_check` | `repo` |
| `release.preflight` | `gk_release_preflight` | — |
| `key.rotate.propose` | `gk_key_rotate_propose` | — |
| `chain.plan` | `gk_chain_plan` | `name`（必填）；`steps` |
| `review.aggregate` | `gk_review_aggregate` | `rows`（必填） |
| `paper.venue.signals` | `gk_paper_venue_signals` | — |
| `portfolio.hedge` | `gk_portfolio_hedge` | `portfolio`（必填） |
| `capabilities` | `gk_capabilities` | — |
| `evidence.get` | `gk_evidence_get` | `request_id`, `evidence_id` |
| `project.review.score` | `gk_project_review_score` | `repo`, `profile`（必填）；`manifest` |
| `project.review.calibrate` | `gk_project_review_calibrate` | `dataset`, `profile`（必填） |
| `paper.review.machine_checks` | `gk_paper_review_machine_checks` | `venue`, `papers_dir`（必填） |
| `test.gate.run` | `gk_test_gate_run` | `mode`（必填）；`files`, `budget_s`, `refresh` |
| `test.gate.status` | `gk_test_gate_status` | — |
| `test.gate.budget` | `gk_test_gate_budget` | — |
| `xplat.audit` | `gk_xplat_audit` | `skill_dir` |

### 6.2 桥协议与过程探针

`scripts/gk_sdk_mcp_bridge.py`（stdlib-only stdio JSON-RPC 2.0：`initialize` / `notifications/initialized` /
`ping` / `tools/list` / `tools/call`）。参数过 `validate_request`、调用走 `gk_sdk.Client`
（⟹ `<state>.sdk-log.jsonl` 自动留痕）；不写 state、不复制判据。

stdio 示例（每行一条 JSON-RPC；`tools/call` 的 result 里 `content[0].text` = SDK 封套 JSON）：

```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "demo", "version": "0"}}}
{"jsonrpc": "2.0", "method": "notifications/initialized"}
{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "gk_state_get", "arguments": {"path": "gate_data.edit_budget"}}}
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "gk_state_get", "arguments": {}}}
```

第二条 `tools/call` 缺必填参数 ⟹ tool result `isError=true` 且封套 `error=INVALID_REQUEST`（不得静默成功）。
未知工具 ⟹ JSON-RPC error `-32602`。

过程探针：`--trace` 或 env `GK_SDK_MCP_TRACE=1` ⟹ 每条 RPC 一行 JSON trace 写 **stderr**
（`trace/event/ts_epoch/pid/method/id/tool/verb/ok/latency_ms`；start/rpc/exit 事件；不含 payload、不写 stdout）。
离线核工具面：`python3 scripts/gk_sdk_mcp_bridge.py --list-tools --json`。

### 6.3 宿主接入步骤

1. **声明面**：复制模板 `mcp_manifest.example.json` 为**本机** `mcp_manifest.json`（本机运行期文件，不入库），
   把 `gk-sdk` 条目的 `integrity` 换成桥脚本实际 `sha512-<hex>`；
   `gk_*` 只读白名单由 `gk_mcp_loader.sdk_read_tools()` 自 schema verbs **自动派生**（禁手写；schema 不可读 ⟹ 空集 fail-closed）。
2. **门禁自检**：`python3 scripts/gk_mcp_loader.py verify --manifest mcp_manifest.json --json`；`connect`；`check`（= `load` 才算通过）。
3. **宿主配置**（宿主级 `mcp.json` 属本机配置，**不**原样入库）：追加一个 server 条目，command 指向桥，参数给出
   `--state <state 文件>` 与 `--repo <技能仓根>`；需要逐条 trace 时在 `env` 设 `"GK_SDK_MCP_TRACE": "1"`。
4. **刷新/重载**：在宿主 MCP 面板刷新该 server；列表里出现 `gk-sdk` 且状态为已连接即生效。
5. **验证调用**：调用 `gk_capabilities` / `gk_state_get`，确认 `<state>.sdk-log.jsonl` 新增记录且 `gk_evidence_get` 可回查。

## 7. 自检与漂移门

| 目的 | 命令 |
|:--|:--|
| 契约漂移门（schema 结构 + 样例 + 锚） | `python3 scripts/gk_sdk_schema.py --check` |
| 能力覆盖 | `python3 scripts/gk_sdk_schema.py --check-coverage` |
| SDK 日志体检 | `python3 scripts/gk_sdk_log.py check --json` |
| 运行证据缺口（F 判据；low 不判红） | `python3 scripts/gk_sdk_gap.py --json` |
| 能力清单（自曝 verbs/waived/log 态） | `capabilities`（SDK）/ `gk_capabilities`（MCP） |

## 8. 非目标

- 不暴露 `execute` / gate bypass；不写 state；不做 LLM 调环
- `evidence.get` 只读回查，仅返回脱敏白名单字段（**不返回 payload**）
- 不发布包（无 pyproject）；import 走仓库根
- 不做 DSH 专用插件适配（只用通用 MCP / JSON-RPC 形态）
