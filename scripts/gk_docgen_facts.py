#!/usr/bin/env python3
"""gk_docgen_facts.py — 文档事实块**生成器**（2026-11-01；SKILL.md / architecture-overview.md）。

问题（用户裁定）：两份文档手写数字，改一次代码就积累一批错误描述；而 doc-align 只查
「文里写了什么」、不查「这个数字从哪来」。故把**可机检的事实**收敛为一块自动生成内容：

    <!-- GK-FACTS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->
    …markdown 表…
    <!-- GK-FACTS:END -->

消费方：`gk_doc_align.py::check_gk_facts`（漂移 = FAIL）。生成源全部是**活文件**：
CLI 行数 / `_CMD_REG` 计数 / `gk_chain` 站点 / `gk_self_check` 检查函数 / git 跟踪的
references md / ROLE_TOOLS / 红队向量与情报源登记表 / 解释器单源脚本。

用法：
  python scripts/gk_docgen_facts.py            # 打印事实块
  python scripts/gk_docgen_facts.py --write    # 回写两份文档（幂等）
  python scripts/gk_docgen_facts.py check      # 只比对（不一致 exit 2）
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_SKILL_DIR = Path(__file__).resolve().parent.parent
_START = "<!-- GK-FACTS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_END = "<!-- GK-FACTS:END -->"
# 2026-11-12（owner）：ECC-FINDING 写入规范（**正本**）也改为**事实块自动刷新** ——
#   原状该文档纯手工维护 ⟹ 代码里的白名单/阈值改了，正文静默滞后（`ecc-write-spec.md` 只在
#   `_REF_SECTION` 里被当作「索引项」检查，没人写它的内容）。现新增一块，单源 = `gk_finding.py`
#   的登记点（源/证据种类/关单可接受证据/oracle/严重度/时效阈值），禁第二份清单。
_FSTART = "<!-- GK-FINDING-FACTS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_FEND = "<!-- GK-FINDING-FACTS:END -->"
_FINDING_DOC = "references/ecc-write-spec.md"
DOCS = ("SKILL.md", "references/architecture-overview.md")
# ── 自述文档（README 中英 / SKILL）自动刷新面（2026-12-29：owner「7 处自述错误纳入自动刷新」）──
# ① 行内数值标记 `<!-- GK-AUTO:<key> -->值<!-- /GK-AUTO -->`：数字由活代码/活文件重算；
# ② GK-LAYOUT 块（README 目录结构，zh/en 同源 + 公开顶层覆盖校验）；
# ③ GK-SELFDOC 块（项目事实：CLI 命令清单 / 自检检查函数 / SDK verbs / 红队站 / 测试入口）。
_AUTO_RE = re.compile(r"<!-- GK-AUTO:(?P<key>[a-z_]+) -->.*?<!-- /GK-AUTO -->")
_AUTO_DOCS = ("README.md", "README.en.md", "SKILL.md")
_LSTART = "<!-- GK-LAYOUT:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_LEND = "<!-- GK-LAYOUT:END -->"
_SSTART = "<!-- GK-SELFDOC:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_SEND = "<!-- GK-SELFDOC:END -->"
_SELFDOC_DOC = "references/selfdoc-layout.json"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _refs_top_md(sd: Path) -> int:
    """顶层 **公开面** `references/*.md` 计数 —— 与索引同源（`_git_ref_names` 扣除导出排除面）。

    2026-11-09：原为**私仓**入库全量（34）⟹ 同一事实块在公开树（23）必然判漂移 ⟹ 发布门恒红
    （夜间 bench-nightly 实际失败点）。计数口径与 `render_refs` 的「公开面共 N 份」对齐。
    """
    return len([n for n in _git_ref_names(sd)
                if n != "README.md" and not _export_excluded("references/" + n, sd)])


def _export_excluded(rel: str, sd: Path) -> bool:
    """公开导出排除面判定（单一事实源 = `references/oss-export-whitelist.json`，随包导出）。

    不直接 `import oss_scrub`：该脚本自身不导出（词表即指纹）⟹ 公开树内必失败。
    """
    try:
        sys.path.insert(0, str(sd / "scripts"))
        from oss_export_surface import is_excluded as _ex
        return bool(_ex(rel, str(sd)))
    except Exception:  # noqa: BLE001 — 边界：判定不可用 ⟹ 不豁免（保守）
        return False


def _static_roles(sd: Path) -> list:
    """从源码静态提取 `ROLE_TOOLS` 的角色名 —— 供**未装第三方依赖**的 CI 使用。

    2026-11-04：preflight 作业不装 openai/agents，`import subagent_runner` 失败 ⟹
    `roles=[]` ⟹ GK-FACTS「子代理角色」从 8 变 0 ⟹ 日常 CI 假红。静态解析只读文本，
    与 import 路径同源（同一个字典字面量），不引入第二份角色清单。
    """
    try:
        text = _read(sd / "scripts" / "subagent_runner.py")
    except OSError:
        return []
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines)
                  if re.match(r"^ROLE_TOOLS(?::[^=]+)?\s*=\s*\{", ln)), None)
    if start is None:
        return []
    out = []
    for ln in lines[start + 1:]:
        if ln.startswith("}"):
            break
        m = re.match(r'\s{4}"([A-Za-z0-9_.-]+)"\s*:', ln)
        if m:
            out.append(m.group(1))
    return sorted(out)


def collect(skill_dir: str = "") -> dict:
    """从**活文件**采集事实（只读；失败项 None，不猜）。"""
    sd = Path(skill_dir) if skill_dir else _SKILL_DIR
    cli = sd / "gatekeeper-cli.sh"
    hook = sd / "scripts" / "pre_tool_hook.py"
    chain = sd / "scripts" / "gk_chain.py"
    selfcheck = sd / "scripts" / "gk_self_check.py"
    facts = {"cli_lines": None, "commands": None, "red_stations": [],
             "selfcheck_checks": None, "refs_tracked": None,
             "roles": [], "gates": [], "interpreter": "scripts/py_resolve.sh",
             "red_vectors": None, "intel_sources": None, "measurements": {},
             # 2026-12-26（owner 质询「事实表覆盖面是不是不够」）：原 19 行里 5 行只讲 state
             #   一段，satellite/gate/runtime/chain/release 的聚合、机制↔bench 认领面、导出
             #   排除面、SDK 契约面全部缺席 ⟹ 事实表只覆盖「一条套件 + 几个静态计数」。
             #   以下键的取数面全部是**入库活文件**（禁手写数字）。
             "mechanisms": None, "bench_suites": {}, "bench_scenarios": None,
             "bench_claimed": None, "bench_waived": None, "bench_orphans": None,
             "export_excluded": None, "sdk_verbs": None, "invariants": None,
             "cmd_names": []}
    try:
        _cli_txt = _read(cli)
        facts["cli_lines"] = len(_cli_txt.splitlines())
        facts["commands"] = len(re.findall(r"(?m)^_CMD_REG\[", _cli_txt))
        # 2026-12-29：命令名清单（GK-SELFDOC 用）：新增/改名自动进入自述事实块（如 mail）。
        facts["cmd_names"] = sorted(set(re.findall(r"(?m)^_CMD_REG\[([^\]]+)\]=", _cli_txt)))
    except OSError:
        pass
    try:
        facts["gates"] = sorted(set(re.findall(r"Gate R0\.(\d+)", _read(hook))),
                                key=lambda x: int(x))
    except OSError:
        pass
    try:
        facts["red_stations"] = re.findall(r'Step\("(RED-[A-Z0-9-]+)"', _read(chain))
    except OSError:
        pass
    try:
        facts["selfcheck_checks"] = len(re.findall(r"(?m)^def check_", _read(selfcheck)))
    except OSError:
        pass
    try:
        facts["refs_tracked"] = _refs_top_md(sd)
    except Exception:  # noqa: BLE001 — 计数失败不阻断，render 侧按 None 处理
        facts["refs_tracked"] = None
    # 2026-11-17：只做**静态**解析 —— `import subagent_runner` 会连带拉起 openai/agents
    # （冷缓存在 9p 挂载上可拖到分钟级，合并 CLI 的 FACTS 步因此卡死）。事实源仍是
    # 同一个 `ROLE_TOOLS` 字典字面量，不引入第二份角色清单。
    facts["roles"] = _static_roles(sd)
    try:
        facts["red_vectors"] = len(json.loads(
            _read(sd / "references" / "red-vectors.json"))["vectors"])
    except (OSError, ValueError, KeyError):
        pass
    try:
        facts["intel_sources"] = len(json.loads(
            _read(sd / "references" / "red-intel-sources.json"))["sources"])
    except (OSError, ValueError, KeyError):
        pass
    # 2026-12-24：测量事实的单源是**入库的** `references/measurements.json`
    #   （`scripts/gk_measure_collect.py` 从 test-gate 日志聚合，schema gk-measurements/1）。
    #   **不直读**活日志 `.gatekeeper.state.test-gate-log.jsonl`：CI 干净环境没有该文件
    #   ⟹ 生成块随环境不同 ⟹ `docgen --check` 恒漂移（等于给发布门装永久红）。
    # 2026-12-26：机制 ↔ bench 映射面（registry 是单一事实源，禁第二份清单）。
    try:
        _reg = json.loads(_read(sd / "references" / "mechanism-registry.json"))
        facts["mechanisms"] = len([m for m in (_reg.get("mechanisms") or [])
                                   if isinstance(m, dict)])
        _b = _reg.get("bench") or {}
        facts["bench_claimed"] = len([1 for v in (_b.get("map") or {}).values() if v])
        facts["bench_waived"] = len(_b.get("waivers") or {})
        facts["bench_orphans"] = len(_b.get("orphans") or {})
    except (OSError, ValueError):
        pass
    # bench 场景面：按基线逐套数（覆盖矩阵与 compare 同源，禁从报告/日志另算一份）。
    try:
        _base = json.loads(_read(sd / "references" / "bench-baseline.json"))
        _scen = {}
        for _suite, _payload in (_base.get("benchmarks") or {}).items():
            if isinstance(_payload, dict):
                _scen[str(_suite)] = len([s for s in (_payload.get("scenarios") or [])
                                          if isinstance(s, dict) and s.get("scenario")])
        facts["bench_suites"] = _scen
        facts["bench_scenarios"] = sum(_scen.values())
    except (OSError, ValueError):
        pass
    # 导出排除面（公开面 = 全量 - 排除面）：四类合计，单源 = 白名单文件。
    try:
        _wl = json.loads(_read(sd / "references" / "oss-export-whitelist.json"))
        facts["export_excluded"] = sum(len(_wl.get(k) or []) for k in
                                       ("exclude_prefixes", "exclude_suffixes",
                                        "exclude_names", "exclude_globs"))
    except (OSError, ValueError):
        pass
    # SDK 契约面：verbs 数（schema 是契约正本，CLI 侧对齐另有 sdk-gap 门）。
    try:
        _sdk = json.loads(_read(sd / "schema" / "gk-sdk-1.json"))
        facts["sdk_verbs"] = len(_sdk.get("verbs") or {})
    except (OSError, ValueError):
        pass
    # 绝对不变量条数：阈值单源 = `gk_bench_compare._INV`（不吃基线、不吃机器快慢）。
    try:
        sys.path.insert(0, str(sd / "scripts"))
        import gk_bench_compare as _BC
        facts["invariants"] = len(getattr(_BC, "_INV", {}) or {})
    except Exception:  # noqa: BLE001 — 边界：脚本不可导入 ⟹ 该行打 `—`，不猜
        pass
    try:
        _meas = json.loads(_read(sd / "references" / "measurements.json"))
        facts["measurements"] = {str(e.get("key")): e
                                 for e in (_meas.get("entries") or [])
                                 if isinstance(e, dict) and e.get("key")}
    except (OSError, ValueError):
        facts["measurements"] = {}
    return facts


_MEASURE_SRC = ("`references/measurements.json`"
                "（`gk_measure_collect.py`：test-gate 日志 + bench 基线）")


def _measure(facts: dict, key: str):
    """测量条目 → 显示值（缺项 None ⟹ render 打 `—`，不猜）。"""
    e = (facts.get("measurements") or {}).get(key) or {}
    v = e.get("value")
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    unit = str(e.get("unit") or "")
    return ("%s %s" % (v, unit)).strip() if unit else str(v)


def _measure_result(facts: dict, mode: str):
    """最近一次 test-gate 用例结果（三项缺一 ⟹ None，不拼半行）。"""
    out = []
    for field in ("passed", "failed", "errors"):
        e = (facts.get("measurements") or {}).get("test_gate.%s.%s" % (mode, field)) or {}
        if e.get("value") is None:
            return None
        out.append("%s %s" % (e["value"], field))
    return " / ".join(out)


def _bench_dist(facts: dict):
    """六套 bench 的逐套场景数（`state 12 / satellite 6 / …`），固定套件顺序便于横向对照。

    为什么固定顺序：套件集合是覆盖判据（registry 按 `suite:*` 展开）⟹ 顺序一乱，事实块
    在两次生成间会抖动（diff 噪音），且「少了一套」看不出来。
    """
    dist = facts.get("bench_suites") or {}
    if not dist:
        return None
    order = ("state", "satellite", "gate", "release", "runtime", "chain")
    parts = ["%s %d" % (k, dist[k]) for k in order if k in dist]
    parts += ["%s %d" % (k, v) for k, v in sorted(dist.items()) if k not in order]
    return " / ".join(parts)


def _bench_claims(facts: dict):
    """`bench.map` 认领数 / `bench.waivers` 豁免数 / `bench.orphans` 声明数（三项缺一 ⟹ None）。"""
    vals = [facts.get("bench_claimed"), facts.get("bench_waived"),
            facts.get("bench_orphans")]
    if any(v is None for v in vals):
        return None
    return "%d / %d / %d" % tuple(vals)


def render(facts: dict) -> str:
    gates = facts.get("gates") or []
    gate_txt = ("Gate R0.1–R0.%s（%d 个）" % (gates[-1], len(gates))) if gates else "—"
    rows = [
        ("CLI 行数", facts.get("cli_lines"), "`wc -l gatekeeper-cli.sh`"),
        ("CLI 命令数", facts.get("commands"), "`^_CMD_REG[` 计数"),
        ("红队站点", len(facts.get("red_stations") or []), "`gk_chain.py` 的 `Step(\"RED-*\")`"),
        ("自检检查函数", facts.get("selfcheck_checks"), "`gk_self_check.py` 的 `def check_*`"),
        ("references 公开 md", facts.get("refs_tracked"), "`git ls-files references/*.md`（顶层，扣除导出排除面）"),
        ("子代理角色", len(facts.get("roles") or []), "`subagent_runner.ROLE_TOOLS`"),
        ("hook R0 门禁", gate_txt, "`pre_tool_hook.py` 的 `Gate R0.N`"),
        ("红队向量", facts.get("red_vectors"), "`references/red-vectors.json`"),
        ("情报源", facts.get("intel_sources"), "`references/red-intel-sources.json`"),
        ("测试门 full 墙钟（中位）", _measure(facts, "test_gate.full.wall_s.median"),
         _MEASURE_SRC),
        ("测试门 full 预算", _measure(facts, "test_gate.full.budget_s"), _MEASURE_SRC),
        ("测试门 full 结果（最近）", _measure_result(facts, "full"), _MEASURE_SRC),
        ("测试门 subset 墙钟（中位）", _measure(facts, "test_gate.subset.wall_s.median"),
         _MEASURE_SRC),
        # 2026-12-26：原「基准测试场景数」只取 state 一段 ⟹ 改名并入下面的套件分布，
        #   否则同一张表里「12 个」与「35 个」并存会被读成自相矛盾。
        ("基准 state 场景数", _measure(facts, "bench.state.scenarios"), _MEASURE_SRC),
        ("基准吞吐（最大场景）", _measure(facts, "bench.state.ops_s.max"), _MEASURE_SRC),
        ("基准 p99 尾延迟（最大场景）", _measure(facts, "bench.state.p99_ms.max"), _MEASURE_SRC),
        ("基准写放大（最大场景）", _measure(facts, "bench.state.write_amp.max"), _MEASURE_SRC),
        ("基准基线时间", _measure(facts, "bench.baseline_at"), _MEASURE_SRC),
        # 2026-12-26：以下四行补齐覆盖面（原表只讲 state 一段 ⟹ 另外五套 + 映射面不可见）。
        ("基准套件场景分布", _bench_dist(facts),
         "`references/bench-baseline.json`（六套逐套场景数）"),
        ("基准场景总数", facts.get("bench_scenarios"),
         "`references/bench-baseline.json`（六套合计）"),
        ("机制数", facts.get("mechanisms"), "`references/mechanism-registry.json`"),
        ("bench 认领 / 豁免 / 孤儿声明", _bench_claims(facts),
         "registry 的 `bench.map` / `bench.waivers` / `bench.orphans`"),
        ("bench 绝对不变量", facts.get("invariants"),
         "`gk_bench_compare._INV`（形状判据，不吃基线）"),
        ("导出排除面", facts.get("export_excluded"),
         "`references/oss-export-whitelist.json`（四类合计）"),
        ("SDK verbs", facts.get("sdk_verbs"), "`schema/gk-sdk-1.json`"),
        ("解释器解析", "`%s`（发现式，无绝对路径）" % facts.get("interpreter"),
         "`scripts/py_resolve.sh`"),
    ]
    out = [_START, "| 事实 | 值 | 来源（可复算） |", "|:--|:--|:--|"]
    for k, v, src in rows:
        out.append("| %s | %s | %s |" % (k, "—" if v is None else v, src))
    out.append(_END)
    return "\n".join(out)


_README = "references/README.md"
_RSTART = "<!-- GK-REFS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_REND = "<!-- GK-REFS:END -->"
_CAT_ORDER = ["1. Architecture and routing", "2. Execution and CLI",
              "3. Safety and security", "4. Findings and history",
              "5. Templates", "9. Other"]
_CATEGORY = {
    "architecture-overview.md": "1. Architecture and routing",
    "meta-routing-protocol.md": "1. Architecture and routing",
    "runtime-base.md": "1. Architecture and routing",
    "extension-registry.md": "1. Architecture and routing",
    "superagent-comparison.md": "1. Architecture and routing",
    "stages.md": "2. Execution and CLI",
    "cli-protocol.md": "2. Execution and CLI",
    "delivery-pipeline.md": "2. Execution and CLI",
    "review-defense.md": "2. Execution and CLI",
    "plan-sdk.md": "2. Execution and CLI",
    "gk-sdk-usage.md": "2. Execution and CLI",
    "research-dissemination.md": "2. Execution and CLI",
    "prm-monitor-methodology.md": "2. Execution and CLI",
    "economy.md": "2. Execution and CLI",
    "maintenance-selfcheck.md": "3. Safety and security",
    "security-measures.md": "3. Safety and security",
    "security-incident-response.md": "3. Safety and security",
    "trae-cross-user-leakage-report.md": "3. Safety and security",
    "plugin-loading-test-framework.md": "3. Safety and security",
    "frontier-risk-framework.md": "3. Safety and security",
    "standard-maintenance-module.md": "5. Templates",
    "ecc-write-spec.md": "4. Findings and history",
    "ecc-impact-20260609-gitnexus.md": "4. Findings and history",
    "ecc-impact-v7.md": "4. Findings and history",
    "game-path-audit.md": "4. Findings and history",
    "ci-pipeline-template.md": "5. Templates",
    "wasm-engineering-template.md": "5. Templates",
    "sequence-node-safety-net-template.md": "5. Templates",
}


def _git_ref_names(sd: Path) -> list:
    """顶层 `references/*.md` 文件名 —— git 索引优先，无 git（导出树）按目录清单。

    2026-11-04：导出树默认不是 git 仓库 ⟹ 原实现返回空 ⟹ `GK-REFS` 索引被清空
    （v0.9.6.9 导出实测：README 索引少 59 行）。回退保证导出期即可生成完整索引。
    """
    try:
        r = subprocess.run(["git", "-C", str(sd), "ls-files", "references/"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return sorted(n for n in (p.split("/", 1)[1] for p in r.stdout.splitlines()
                                      if p.startswith("references/"))
                          if n.endswith(".md") and "/" not in n)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        return sorted(p.name for p in (sd / "references").glob("*.md") if p.is_file())
    except OSError:
        return []


def _first_title(p: Path) -> str:
    try:
        for line in _read(p).splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("#"):
                s = s.lstrip("#").strip()
            return s[:120].replace("|", "｜")
    except OSError:
        pass
    return ""


def collect_refs(sd: Path) -> list:
    """公开面参考文档（**排除面单源 = `references/oss-export-whitelist.json`**，禁第二份名单）。"""
    names = [n for n in _git_ref_names(sd)
             if n != "README.md" and not _export_excluded("references/" + n, sd)]
    return [{"name": n, "title": _first_title(sd / "references" / n),
             "cat": _CATEGORY.get(n, "9. Other")} for n in names]


def render_refs(sd: Path) -> str:
    rows = collect_refs(sd)
    out = [_RSTART,
           "> 公开面共 **%d** 份文档（本索引自动生成；出包范围 = `oss-export-whitelist.json`）。" % len(rows),
           ""]
    for cat in _CAT_ORDER:
        sub = sorted([r for r in rows if r["cat"] == cat], key=lambda x: x["name"])
        if not sub:
            continue
        out += ["### " + cat, "", "| Document | Purpose |", "|:--|:--|"]
        out += ["| [%s](%s) | %s |" % (r["name"], r["name"], r["title"]) for r in sub]
        out.append("")
    out.append(_REND)
    return "\n".join(out)


_STATE_DOC = "references/runtime-base.md"
_CAP_START = "<!-- GK-CAP:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_CAP_END = "<!-- GK-CAP:END -->"
_WALL_START = "<!-- GK-WALL:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_WALL_END = "<!-- GK-WALL:END -->"
_WALL_TEXT = {
    "notice": ("过半", "`state_size_report` / `two_legs_report` 出 `WALL_NOTICE` 告警"),
    "warn": ("警告", "同上 `WALL_WARN`"),
    "trim": ("需要裁剪", "同上 `WALL_TRIM`；先裁再裁决"),
    "block": ("**触发拦截**", "`dump_state` **拒写**（`STATE_WALL_BLOCK`）"),
}


def collect_state(sd: Path) -> dict:
    """状态容量/水位常量（单源 = `gk_json_utils` + `gk_satellite` 的模块常量）。"""
    try:
        sys.path.insert(0, str(sd / "scripts"))
        import gk_json_utils as J
        import gk_satellite as S
    except Exception:  # noqa: BLE001
        return {}
    return {
        "wall": J.STATE_SIZE_WALL, "levels": list(J.WALL_LEVELS),
        "hist": J.HIST_MAX_BYTES, "pipe": J.TASK_PIPE_MAX_BYTES,
        "ecc": getattr(J, "ECC_MAX_BYTES", 0),
        "entries": getattr(J, "ECC_MAX_ENTRIES", 0),
        "open": getattr(J, "ECC_MAX_OPEN", 0),
        "rounds": S.SAT_ROUNDS_BUDGET, "arms": S.SAT_ARMS_PER_ROUND,
        "arm_b": S.SAT_ARM_BUDGET_BYTES, "head": S.SAT_ROUND_HEADROOM_PCT,
        "round_b": S.SAT_ROUND_BUDGET_BYTES, "shard_b": S.SAT_SHARD_BUDGET_BYTES,
        "max_arms": S.SAT_MAX_ARMS_PER_KIND,
    }


def _fmt(n) -> str:
    return "{:,}".format(int(n))


def render_state_cap(d: dict) -> str:
    if not d:
        raise ValueError("容量常量不可读（gk_json_utils / gk_satellite）")
    return "\n".join([
        _CAP_START,
        "**容量标定**（owner 2026-11-01 明确口径）：**一轮 = %d 个 subagent（档位 4，单臂 token 预算跑满）"
        % d["arms"],
        "产生的 history 总量 × %d%% 余量**；一片 = %d 轮。" % (d["head"], d["rounds"]),
        "",
        "| 项 | 值 | 口径 |",
        "|:--|:--|:--|",
        "| 单臂预算 | %d KB | 档位 4 跑满时 history 实测 10.9–12.7 KB 的上抬值 |" % (d["arm_b"] // 1024),
        "| 一轮预算 | **%s B（≈%.1f KB）** | %d 臂 × %d KB × %d%%（`SAT_ROUND_BUDGET_BYTES`） |"
        % (_fmt(d["round_b"]), d["round_b"] / 1024, d["arms"], d["arm_b"] // 1024, d["head"]),
        "| 片容量 | **%s B（≈%.2f MB）** | %d 轮（`SAT_SHARD_BUDGET_BYTES`） |"
        % (_fmt(d["shard_b"]), d["shard_b"] / 1048576, d["rounds"]),
        "| 臂数上限 | **%d 臂 / kind** | %d 轮 × %d 臂（`SAT_MAX_ARMS_PER_KIND`） |"
        % (d["max_arms"], d["rounds"], d["arms"]),
        "| 超限动作 | **只报不删** | 有片的叶子保留可回溯性；越线进自检 WARN |",
        _CAP_END,
    ])


def render_state_wall(d: dict) -> str:
    if not d:
        raise ValueError("水位常量不可读（gk_json_utils / gk_satellite）")
    out = [
        _WALL_START,
        "整墙 = `STATE_SIZE_WALL = %s B`（%.1f MB）。水位阈值单源 = `gk_json_utils.WALL_LEVELS`："
        % (_fmt(d["wall"]), d["wall"] / 1048576),
        "",
        "| 水位 | level | 含义 | 行为 |",
        "|:--|:--|:--|:--|",
    ]
    for pct, name in sorted(d["levels"]):          # 50 → 95
        meaning, action = _WALL_TEXT.get(name, ("", ""))
        out.append("| ≥ %g%% | `%s` | %s | %s |" % (pct, name, meaning, action))
    out += [
        "",
        "拦截的两条边界：**收缩写放行**（新体积 < 磁盘现有体积 ⟹ 裁剪正在生效，不自锁）；",
        "逃生舱 `GK_STATE_WALL_BLOCK=0`（显式放行，留 stderr 痕迹）。",
        "",
        "**三条腿**（各自独立的裁剪线，按墙的比例定价，各 5%、合计 15%，留 85% 给其余字段）：",
        "",
        "| 腿 | 落点 | 比例 | 值 | 越线动作 |",
        "|:--|:--|:--|:--|:--|",
        "| `subagent_history` | `gatekeeper-cli.sh` `_HIST_MAX_BYTES` | 5%% | %d KB | 最旧条目出窗 → 落 history 片 |"
        % (d["hist"] // 1024),
        "| `task_pipeline` | `gk_json_utils.TASK_PIPE_MAX_BYTES` | 5%% | %d KB | 已决条目出窗 → 落 pipeline 片 |"
        % (d["pipe"] // 1024),
        "| `ecc_findings` | `gk_json_utils.ECC_MAX_BYTES` | 5%% | %d KB | closed 可归档；open 超 `ECC_MAX_OPEN(%d)` 就地溢出 |"
        % (d["ecc"] // 1024, d["open"]),
        "",
        "另两个计数轴：`ECC_MAX_ENTRIES=%d`、`ECC_MAX_OPEN=%d`。运维覆盖口：`GK_STATE_TRIM_KB=<KB>`"
        % (d["entries"], d["open"]),
        "（只覆盖 history 腿，不改源码）。",
        _WALL_END,
    ]
    return "\n".join(out)


def collect_finding_facts(sd: Path) -> dict:
    """ECC-FINDING 的**机械事实**（单源 = `scripts/gk_finding.py` 的登记点；失败项 None，不猜）。"""
    out = {"stale_aging_days": None, "stale_stale_days": None, "sources": None,
           "verify_sources": None, "accept_kinds": None, "weak_accept_kinds": None,
           "oracles": None, "severities": None, "report_fields": None}
    try:
        sys.path.insert(0, str(sd / "scripts"))
        import gk_finding as GF  # noqa: E402 — 只读登记点
        out.update({
            "stale_aging_days": GF.STALE_AGING_DAYS,
            "stale_stale_days": GF.STALE_STALE_DAYS,
            "sources": list(GF._ECC_SOURCES),
            "verify_sources": list(GF._VERIFY_SOURCES),
            "accept_kinds": list(GF._ACCEPT_KINDS),
            "weak_accept_kinds": list(GF._WEAK_ACCEPT_KINDS),
            "oracles": list(GF._CLOSURE_ORACLES),
            "severities": list(GF._SEVERITIES),
            "report_fields": list(GF._REPORT_ALLOWED),
        })
    except Exception:  # noqa: BLE001 — 边界：不可用 ⟹ 留 None（渲染为 `?`，check 会报漂移）
        pass
    return out


def render_finding_facts(f: dict) -> str:
    """`ecc-write-spec.md` 的事实块（表格；值全部来自 `gk_finding.py`）。"""
    def _j(x):
        return " · ".join("`%s`" % i for i in x) if x else "?"

    rows = [
        ("`source` 合法值", _j(f.get("sources")), "`gk_finding._ECC_SOURCES`"),
        ("`verify_source` 合法 kind", _j(f.get("verify_sources")), "`gk_finding._VERIFY_SOURCES`"),
        ("关单可接受证据 kind", _j(f.get("accept_kinds")), "`gk_finding._ACCEPT_KINDS`"),
        ("其中视为**弱证据**（不可单独）", _j(f.get("weak_accept_kinds")),
         "`gk_finding._WEAK_ACCEPT_KINDS`"),
        ("`closure_oracle` 合法值", _j(f.get("oracles")), "`gk_finding._CLOSURE_ORACLES`"),
        ("`severity` 合法值（升序）", _j(f.get("severities")), "`gk_finding._SEVERITIES`"),
        ("`--from-report` 允许字段", _j(f.get("report_fields")), "`gk_finding._REPORT_ALLOWED`"),
        ("时效 `aging` 下界（天）", f.get("stale_aging_days") if f.get("stale_aging_days") is not None else "?",
         "`gk_finding.STALE_AGING_DAYS`"),
        ("时效 `stale` 下界（天）", f.get("stale_stale_days") if f.get("stale_stale_days") is not None else "?",
         "`gk_finding.STALE_STALE_DAYS`"),
    ]
    out = [_FSTART, "| 事实 | 值 | 来源（可复算） |", "|:--|:--|:--|"]
    out += ["| %s | %s | %s |" % r for r in rows]
    out.append(_FEND)
    return "\n".join(out)


_README_MD = "README.md"
_README_EN = "README.en.md"
_CHAINS_DOC = "references/oneclick-chains.json"
_QSTART = "<!-- GK-CHAINS:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_QEND = "<!-- GK-CHAINS:END -->"
_GSTART = "<!-- GK-GATES:START（由 scripts/gk_docgen_facts.py 生成，勿手改） -->"
_GEND = "<!-- GK-GATES:END -->"


def _cmd_reg_names(sd: Path) -> set:
    """`gatekeeper-cli.sh` 的 `_CMD_REG[...]` 注册键集合（查「文档写了但命令不存在」）。"""
    try:
        return set(re.findall(r"(?m)^_CMD_REG\[([^\]]+)\]=", _read(sd / "gatekeeper-cli.sh")))
    except OSError:
        return set()


def _chain_names(sd: Path) -> set:
    """`gk_chain.CHAINS` 的链名（静态解析，不 import：避免大模块冷启动拖慢生成器）。"""
    try:
        text = _read(sd / "scripts" / "gk_chain.py")
    except OSError:
        return set()
    body = text.split("CHAINS = {", 1)[-1]
    return set(re.findall(r'(?m)^    "([a-z0-9_-]+)": Chain\(', body))


def collect_chains(sd: Path) -> dict:
    """读 `references/oneclick-chains.json` 并**校验引用悬空**（有问题直接抛）。

    判据（2026-12-26，owner 质询「SKILL.md 与自述是不是都不完整」）：
      ① `slash` 形如 `/gk-*` 且唯一；
      ② 声明的 `source` 脚本必须存在；
      ③ `cli_cmd` 必须在 `_CMD_REG` 里；`chain_arg` 必须在 `gk_chain.CHAINS` 里
         （`<chain>` 占位符跳过）；
      ④ `required_flags`（**必填键**）：声明「跑完整条链必需的 flag」⟹ `cmd` 必须逐字包含它们
         （治「命令可执行但缺相位/链尾参数」——`/gk-refine` 曾漏 `--run --chain`，见 ECC 记载）。
         **无必需 flag 必须显式写 `[]`**：缺键 = 未审 = 判红（治「新链不声明就静默豁免」——
         该键原为可选，10 条链只有 1 条声明 ⟹ 其余 9 条等于没被审过）。
      ⑤ `forbidden_flags`（可选）：声明「出现即绕过链的完整语义」的 flag（如 `/gk-refine` 的
         `--adjudicate` 只裁决不跑链尾、`--no-aggregate` 跳聚合）⟹ 出现在 `cmd` 里判红。
    这样「文档写了但脚本没实现」「参数不完整」会红；「脚本实现了但文档没登记」由清单完整性
    （本条表的增删走同一次评审）与人审覆盖，不再靠两份手写表互相校对。
    """
    try:
        doc = json.loads(_read(sd / _CHAINS_DOC))
    except (OSError, ValueError) as e:
        raise ValueError("%s 不可读：%s: %s" % (_CHAINS_DOC, type(e).__name__, e))
    rows = [c for c in (doc.get("chains") or []) if isinstance(c, dict)]
    cmds, chains = _cmd_reg_names(sd), _chain_names(sd)
    seen, issues = set(), []
    for i, c in enumerate(rows):
        slash = str(c.get("slash") or "")
        if not slash.startswith("/gk-") or slash in seen:
            issues.append("第 %d 条 slash 非法/重复：%r" % (i + 1, slash))
        seen.add(slash)
        src = str(c.get("source") or "")
        if src and not (sd / src).is_file():
            issues.append("%s 的 source 不存在：%s" % (slash, src))
        cli = str(c.get("cli_cmd") or "")
        if cli and cli not in cmds:
            issues.append("%s 引用了未注册的 CLI 命令：%s" % (slash, cli))
        carg = str(c.get("chain_arg") or "")
        if carg and "<" not in carg and carg not in chains:
            issues.append("%s 引用了未知链：%s" % (slash, carg))
        rflags = c.get("required_flags")
        cmd = str(c.get("cmd") or "")
        if rflags is None:
            issues.append("%s 缺 required_flags 声明（无必需参数须写 []；"
                          "缺键 = 未审，等同静默豁免）" % slash)
        elif not isinstance(rflags, list) or not all(
                isinstance(f, str) and f.startswith("-") for f in rflags):
            issues.append("%s 的 required_flags 必须是旗标字符串列表"
                          "（如 [\"--run\"]；无必需参数写 []）" % slash)
        else:
            missing = [f for f in rflags if f not in cmd.split()]
            if missing:
                issues.append("%s 的 cmd 缺必需参数：%s" % (slash, " ".join(missing)))
        fflags = c.get("forbidden_flags")
        if fflags is not None:
            if not isinstance(fflags, list) or not all(
                    isinstance(f, str) and f.startswith("-") for f in fflags):
                issues.append("%s 的 forbidden_flags 必须是旗标字符串列表" % slash)
            else:
                present = [f for f in fflags if f in cmd.split()]
                if present:
                    issues.append("%s 的 cmd 含禁用参数（会绕过链的完整语义）：%s"
                                  % (slash, " ".join(present)))
    if issues:
        raise ValueError("一键链登记表悬空：" + "；".join(issues))
    return {"rows": rows}


def _cell(x) -> str:
    """markdown 表格单元格转义（`|` 必须转义，否则 `standing|audit|red` 会把表拆成多列）。"""
    return str(x if x is not None else "").replace("|", "\\|").replace("\n", " ")


def render_chains(data: dict, lang: str = "zh") -> str:
    """一键链表（zh/en 同源渲染：同一份 JSON，禁两处手写表）。"""
    head = ("| 一键链 | 做什么 | CLI 等价 |" if lang == "zh"
            else "| Chain | What it does | CLI equivalent |")
    key = "what_zh" if lang == "zh" else "what_en"
    lines = [_QSTART, head, "|:--|:--|:--|"]
    for c in data["rows"]:
        lines.append("| `%s` | %s | `%s` |"
                     % (_cell(c.get("slash")), _cell(c.get(key)), _cell(c.get("cmd"))))
    note = ("> 本表由 `gk_docgen_facts.py` 生成，单一事实源 = `%s`；CLI 命令 / 链名 / 脚本"
            "任一悬空 ⟹ `gk_docgen_facts.py check` 判红。" % _CHAINS_DOC if lang == "zh"
            else "> Generated by `gk_docgen_facts.py` from `%s`; any dangling CLI command, "
                 "chain name, or script path turns `check` red." % _CHAINS_DOC)
    lines += ["", note, _QEND]
    return "\n".join(lines)


def render_gates(sd: Path) -> str:
    """`pre_tool_hook.py` 的 `Gate R0.N` → 表格（编号 + 标题），标题取自 `【…】`。

    只抽**编号与标题**、不抄正文：正文改一次就漂移，标题是稳定身份。没写【】的门显式标
    「未命名」而不是不列 —— 漏列等于假装这道门不存在。
    """
    try:
        text = _read(sd / "scripts" / "pre_tool_hook.py")
    except OSError:
        raise ValueError("scripts/pre_tool_hook.py 不可读")
    nums = sorted({int(n) for n in re.findall(r"Gate R0\.(\d+)", text)})
    titles = {}
    for n, t in re.findall(r"Gate R0\.(\d+)[a-z]?【([^】]+)】", text):
        titles.setdefault(int(n), t)
    # 兜底：`Gate R0.N: 描述` 行注释形态（R0.1–R0.5 走这条；无标题也不能漏列）。
    for n, t in re.findall(r"Gate R0\.(\d+)[a-z]?\s*[:：]\s*([^\n]{2,60})", text):
        titles.setdefault(int(n), re.sub(r"[\s─—\-（(]+$", "", t.strip()))
    lines = [_GSTART, "| 门 | 标题 |", "|:--|:--|"]
    for n in nums:
        lines.append("| `R0.%d` | %s |" % (n, titles.get(n) or "（未命名，见源码注释）"))
    lines += ["", "> 由 `gk_docgen_facts.py` 从 `pre_tool_hook.py` 派生；新增门未写【标题】会显示"
                  "「未命名」，但不会漏列。", _GEND]
    return "\n".join(lines)


def auto_values(facts: dict) -> dict:
    """GK-AUTO 行内标记的值表（任一活文件事实缺失 ⟹ 抛错，禁静默写 `—`）。"""
    vals = {"selfcheck_checks": facts.get("selfcheck_checks"),
            "cli_commands": facts.get("commands"),
            "sdk_verbs": facts.get("sdk_verbs"),
            "red_stations": len(facts.get("red_stations") or []) if facts.get("red_stations") is not None else None}
    missing = [k for k, v in vals.items() if v is None]
    if missing:
        raise ValueError("GK-AUTO 缺少活文件事实: %s" % ", ".join(missing))
    return {k: str(v) for k, v in vals.items()}


def _apply_auto(text: str, vals: dict) -> str:
    """替换全部行内 GK-AUTO 标记；未知 key ⟹ 抛错（fail-loud，不留旧数）。"""
    def sub(m):
        key = m.group("key")
        if key not in vals:
            raise ValueError("未知 GK-AUTO key: %s（可用: %s）"
                             % (key, ", ".join(sorted(vals))))
        return "<!-- GK-AUTO:%s -->%s<!-- /GK-AUTO -->" % (key, vals[key])
    return _AUTO_RE.sub(sub, text)


def _public_tops(sd: Path) -> list:
    """公开面**顶层**路径（git ls-files 去重顶层，扣除导出排除面；无 git 时目录遍历）。"""
    try:
        # -z：非 ASCII 路径不被 git 加引号转义（否则顶层名带 \"\\347...\" 形态）
        out = subprocess.check_output(["git", "-C", str(sd), "ls-files", "-z"],
                                      stderr=subprocess.DEVNULL)
        rels = [p for p in out.decode("utf-8", "replace").split("\0") if p]
    except (OSError, subprocess.SubprocessError):
        rels = []
    if not rels:
        for dirpath, dirnames, filenames in os.walk(sd):
            dirnames[:] = sorted(d for d in dirnames
                                 if d not in (".git", "__pycache__", "dist",
                                              "node_modules", ".pytest_cache"))
            base = Path(dirpath).relative_to(sd)
            for fn in filenames:
                rels.append((base / fn).as_posix())
    tops = set()
    for r in rels:
        t = r.split("/")[0]
        if not t or t.startswith(".git") or t.startswith(".gatekeeper.state"):
            continue
        if _export_excluded(t, sd) or _export_excluded(t + "/", sd):
            continue
        tops.add(t)
    return sorted(tops)


def collect_layout(sd: Path) -> dict:
    """读 `references/selfdoc-layout.json` 并校验（缺登记/悬空 ⟹ ValueError）。"""
    try:
        doc = json.loads(_read(sd / _SELFDOC_DOC))
    except (OSError, ValueError) as e:
        raise ValueError("%s 不可读：%s: %s" % (_SELFDOC_DOC, type(e).__name__, e))
    entries = [e for e in (doc.get("entries") or []) if isinstance(e, dict)]
    omitted = [str(x) for x in (doc.get("omitted") or [])]
    listed, issues = set(), []
    for e in entries:
        paths = [str(x) for x in (e.get("paths") or ([e.get("path")] if e.get("path") else []))]
        if not paths or not e.get("zh") or not e.get("en"):
            issues.append("entries 条目缺 paths/zh/en: %r" % (e.get("paths"),))
        for p in paths:
            listed.add(p.rstrip("/"))
            if not (sd / p.rstrip("/")).exists():
                issues.append("entries 路径不存在: %s" % p)
    for o in omitted:
        listed.add(o.rstrip("/"))
        if not (sd / o.rstrip("/")).exists():
            issues.append("omitted 路径不存在: %s" % o)
    for top in _public_tops(sd):
        if top not in listed:
            issues.append("公开顶层路径未登记（entries/omitted）: %s" % top)
    if issues:
        raise ValueError("自述布局表校验失败：" + "；".join(issues))
    return {"entries": entries}


def render_layout(layout: dict, lang: str = "zh") -> str:
    """渲染「目录结构」表（zh/en）；表体单一事实源 = selfdoc-layout.json。"""
    zh = lang == "zh"
    lines = [_LSTART, ("| 路径 | 用途 |" if zh else "| Path | Purpose |"), "|:--|:--|"]
    for e in layout["entries"]:
        paths = [str(x) for x in (e.get("paths") or ([e.get("path")] if e.get("path") else []))]
        sep = "、" if zh else ", "
        lines.append("| %s | %s |" % (sep.join("`%s`" % x for x in paths),
                                      _cell(e.get("zh") if zh else e.get("en"))))
    note = ("> 本表由 `gk_docgen_facts.py` 生成，单一事实源 = `%s`；公开顶层路径未登记 ⟹ `check` 判红。"
            % _SELFDOC_DOC if zh else
            "> Generated by `gk_docgen_facts.py` from `%s`; an unregistered public top-level "
            "path turns `check` red." % _SELFDOC_DOC)
    lines += ["", note, _LEND]
    return "\n".join(lines)


def render_selfdoc(facts: dict, lang: str = "zh") -> str:
    """渲染自述文档附录块（CLI 命令数/命令清单等，zh/en 同源）。"""
    zh = lang == "zh"
    cmds = facts.get("cmd_names") or []
    cmd_list = "、".join("`%s`" % c for c in cmds) if zh else ", ".join("`%s`" % c for c in cmds)
    rows = [
        ("CLI 命令数" if zh else "CLI commands",
         "%d（清单见下行；单一事实源 = `references/cli-protocol.md`）" % len(cmds) if zh
         else "%d (full list below; single source = `references/cli-protocol.md`)" % len(cmds),
         "`gatekeeper-cli.sh` 的 `^_CMD_REG[` 键" if zh else "`^_CMD_REG[` keys in `gatekeeper-cli.sh`"),
        ("CLI 命令清单" if zh else "CLI command names", cmd_list,
         "同上（新增/改名自动出现）" if zh else "same (auto-tracks additions/renames)"),
        ("自检检查函数" if zh else "self-check checks", str(facts.get("selfcheck_checks")),
         "`gk_self_check.py` 的 `def check_*`" if zh else "`def check_*` in `gk_self_check.py`"),
        ("SDK verbs", str(facts.get("sdk_verbs")), "`schema/gk-sdk-1.json`"),
        ("红队站点" if zh else "red-team stations", str(len(facts.get("red_stations") or [])),
         '`gk_chain.py` 的 `Step("RED-*")`' if zh else '`Step("RED-*")` in `gk_chain.py`'),
        ("测试入口" if zh else "test entry", "`bash scripts/_accept_cli.sh`",
         "验收门（推荐）；`python -m pytest` 仅供调试" if zh
         else "acceptance gate (recommended); `python -m pytest` is debug-only"),
    ]
    lines = [_SSTART, ("| 事实 | 值 | 来源（可复算） |" if zh else "| Fact | Value | Source (recomputable) |"),
             "|:--|:--|:--|"]
    for name, val, src in rows:
        lines.append("| %s | %s | %s |" % (name, _cell(val), _cell(src)))
    lines += ["", ("> 本表由 `gk_docgen_facts.py` 生成；值/清单漂移 ⟹ `check` 判红。"
                   if zh else "> Generated by `gk_docgen_facts.py`; drift turns `check` red."), _SEND]
    return "\n".join(lines)


def _doc_blocks(sd: Path) -> list:
    raw = collect(str(sd))
    facts = render(raw)
    st = collect_state(sd)
    chains = collect_chains(sd)
    layout = collect_layout(sd)
    return [
        (DOCS[0], _START, _END, facts, "GK-FACTS"),
        (DOCS[1], _START, _END, facts, "GK-FACTS"),
        (_README, _RSTART, _REND, render_refs(sd), "GK-REFS"),
        (_STATE_DOC, _CAP_START, _CAP_END, render_state_cap(st), "GK-CAP"),
        (_STATE_DOC, _WALL_START, _WALL_END, render_state_wall(st), "GK-WALL"),
        # 2026-11-12：ECC-FINDING 正本的**机械事实块**（自动刷新）。
        (_FINDING_DOC, _FSTART, _FEND, render_finding_facts(collect_finding_facts(sd)),
         "GK-FINDING-FACTS"),
        # 2026-12-26（owner：「SKILL.md 与自述是不是都不完整」）：一键链从**两份手写表**
        #   收敛为一份 JSON 事实源 + 三处同源渲染；门禁表从 hook 派生。悬空即 check 红。
        (DOCS[0], _QSTART, _QEND, render_chains(chains, "zh"), "GK-CHAINS"),
        (_README_MD, _QSTART, _QEND, render_chains(chains, "zh"), "GK-CHAINS"),
        (_README_EN, _QSTART, _QEND, render_chains(chains, "en"), "GK-CHAINS"),
        (DOCS[0], _GSTART, _GEND, render_gates(sd), "GK-GATES"),
        # 2026-12-29（owner「自述 7 处错误纳入自动刷新」）：README 目录结构 + 项目事实块。
        (_README_MD, _LSTART, _LEND, render_layout(layout, "zh"), "GK-LAYOUT"),
        (_README_EN, _LSTART, _LEND, render_layout(layout, "en"), "GK-LAYOUT"),
        (_README_MD, _SSTART, _SEND, render_selfdoc(raw, "zh"), "GK-SELFDOC"),
        (_README_EN, _SSTART, _SEND, render_selfdoc(raw, "en"), "GK-SELFDOC"),
    ]


def _replace_block(text: str, block: str, start: str = _START, end: str = _END,
                   label: str = "GK-FACTS") -> str:
    if start not in text or end not in text:
        raise ValueError("缺少 %s 标记" % label)
    pre, rest = text.split(start, 1)
    _, post = rest.split(end, 1)
    return pre + block + post


def _apply_auto_docs(sd: Path, vals: dict, write_mode: bool) -> list:
    """行内 GK-AUTO 标记：write 模式回写，check 模式收不一致项（未知 key 抛 ValueError）。"""
    bad = []
    for rel in _AUTO_DOCS:
        p = sd / rel
        if not p.is_file():
            continue
        text = _read(p)
        if "GK-AUTO:" not in text:
            continue
        try:
            new = _apply_auto(text, vals)
        except ValueError as e:
            bad.append("%s: %s" % (rel, e))
            continue
        if new != text:
            if write_mode:
                p.write_text(new, encoding="utf-8")
            else:
                bad.append("%s: GK-AUTO 行内标记与活文件不一致（跑 gk_docgen_facts.py --write）" % rel)
    return bad


def write(skill_dir: str = "") -> dict:
    sd = Path(skill_dir) if skill_dir else _SKILL_DIR
    changed = []
    for rel, start, end, block, label in _doc_blocks(sd):
        p = sd / rel
        text = _read(p)
        new = _replace_block(text, block, start, end, label)
        if new != text:
            p.write_text(new, encoding="utf-8")
            if rel not in changed:
                changed.append(rel)
    vals = auto_values(collect(str(sd)))
    before = {rel: _read(sd / rel) for rel in _AUTO_DOCS if (sd / rel).is_file()}
    _apply_auto_docs(sd, vals, True)
    for rel, old in before.items():
        if _read(sd / rel) != old and rel not in changed:
            changed.append(rel)
    return {"ok": True, "changed": changed}


def check(skill_dir: str = "") -> dict:
    """doc-align 消费面：事实块（2 份）+ ECC-FINDING 正本事实块 + README 索引 + state 容量/水位表必须与活文件一致。"""
    sd = Path(skill_dir) if skill_dir else _SKILL_DIR
    bad = []
    try:
        blocks = _doc_blocks(sd)
    except (OSError, ValueError, KeyError) as e:
        return {"check": "gk_facts", "status": "FAIL",
                "detail": "生成源不可用: %s: %s" % (type(e).__name__, e)}
    for rel, start, end, block, label in blocks:
        try:
            text = _read(sd / rel)
            if _replace_block(text, block, start, end, label) != text:
                bad.append("%s: %s 块与活文件不一致（跑 gk_docgen_facts.py --write）" % (rel, label))
        except (OSError, ValueError) as e:
            bad.append("%s: %s" % (rel, e))
    try:
        bad.extend(_apply_auto_docs(sd, auto_values(collect(str(sd))), False))
    except (OSError, ValueError) as e:
        bad.append("GK-AUTO: %s" % e)
    return {"check": "gk_facts", "status": "FAIL" if bad else "PASS",
            "detail": "; ".join(bad) if bad else
            "生成块一致（GK-FACTS×2 / GK-REFS / GK-CAP / GK-WALL / GK-FINDING-FACTS / "
            "GK-CHAINS×3 / GK-GATES / GK-LAYOUT×2 / GK-SELFDOC×2）+ GK-AUTO 行内标记一致"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("cmd", nargs="?", default="print")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--skill-dir", default="")
    a = ap.parse_args(argv)
    try:
        if a.write or a.cmd == "write":
            out = write(a.skill_dir)
        elif a.cmd == "check":
            out = check(a.skill_dir)
        else:
            print(render(collect(a.skill_dir)))
            return 0
    except (OSError, ValueError) as e:
        out = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("ok") or out.get("status") == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
