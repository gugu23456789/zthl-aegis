#!/usr/bin/env python3
"""gk_sdk_gap.py — 机制正本/代码/`gk-sdk/1` 契约的 SDK 化差距分析（2026-12-24）。

为什么需要
----------
`gk-sdk/1` 定义了 verb 契约（`schema/gk-sdk-1.json`），但「**谁该进契约**」一直是人工判断：
新增机制后，正本里的「公开函数」可能仍是脚本内部实现，外部（论文桥 / 公开桥 / 插件清单 /
其他 agent）只能 shell 调用或直接 import 私有函数。缺一个**可复算**的「建议 SDK 化」清单。

判据（每条都带证据，只读、不执行被分析代码）
--------------------------------------------
A 事实公共 API：被 ≥3 个非测试模块 import 的模块级函数，却不在该模块 `__all__` 里
  ⟹ 公开面失控（别人已经在依赖，但你从没声明它是 API）。
B CLI-only：`_CMD_REG` 注册的命令在 `gk-sdk/1` 里没有对应 verb（`x-cli` 命中命令，或
  `x-source` 指向该命令的实现函数）⟹ 只能 shell 调用，无法进程内集成。
C 公开面不明：模块被其他模块 import，但没有 `__all__`（无法判断哪些符号是 API）。
D 跨仓接口未冻结：跨仓消费者（论文桥 / 公开桥 / 插件清单）import 的模块既无 `__all__`、
  也无任何 verb 指向 ⟹ 外部集成的接口是「碰巧能用」。
E 先补测试：被外部 import 的函数在测试文件里没有被直接引用（`from m import f` / `m.f`）
  ⟹ SDK 化之前先补测试，否则一冻结就锁死未验证行为。
F 无运行证据（S7，2026-12-27）：`<state>.sdk-log.jsonl` 可读但某 verb 0 次调用 ⟹ `unused`
  （priority=low，**永不判红**；只让「契约就绪 ≠ 已生效」可见）。日志文件不存在 ⟹ 不报 F。

用法
----
  python3 scripts/gk_sdk_gap.py             # 人类可读摘要（按优先级）
  python3 scripts/gk_sdk_gap.py --json      # 机读（CI / 聚合）
  python3 scripts/gk_sdk_gap.py --strict    # 存在**未豁免** high / 悬空豁免 ⟹ exit 1
  python3 scripts/gk_sdk_gap.py --root <dir>  # 指定仓根（测试用）

门禁化（2026-12-27，P0 试点；治「--strict 常红 = 没有判据」）
--------------------------------------------------------------
1. **A/C 收窄到契约落点模块**：schema 有 verb 时，只有 `x-source` 指向的模块（verb 的
   落点）按公开面判 A/C；其余模块属内部实现（被 import 数不构成对外承诺），不报 gap，
   只计 `suppressed`（可见，不静默）。schema 为空/不存在时不收窄（兼容最小仓 / 单测夹具）。
2. **显式豁免**：`references/sdk-gap-waivers.json`（`gk-sdk-gap-waivers/1`），键 =
   `kind:module:symbol`，每条必须带 ≥1 行 `reason`。豁免条目对应 gap 已消失 ⟹ `悬空豁免`
   （红，必须删）；缺 reason ⟹ 红。豁免文件缺失 = 无豁免（不报错）。
3. `--strict` 只对「新出现的、未豁免 high」变红：新增未包面先加 verb 或显式写豁免。

退出码：0=分析完成；1=--strict 有未豁免 high / 悬空豁免；2=用法/IO 错误。
"""
import argparse
import ast
import json
import os
import re
import sys

SCHEMA = "gk-sdk-gap/1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 跨仓消费者：它们的 import 面就是「别人已经在依赖」的事实证据。
# 2026-12-25（ECC-F3624433DE8E）：原表只列 3 个，漏了 registry 自己声明的消费方
# （合并 CLI / 发版预检 / 机制正本生成 / 发版说明）⟹ 补全。
CROSS_REPO = ("gk_paper_bridge.py", "gk_public_bridge.py", "gk_plugin_manifest.py",
              "gk_merge_cli.py", "gk_release_preflight.py", "gk_mechanism_docs.py",
              "gk_release_notes.py")
MIN_IMPORTERS = 3
WAIVERS_REL = os.path.join("references", "sdk-gap-waivers.json")
WAIVERS_SCHEMA = "gk-sdk-gap-waivers/1"


def contract_modules(verbs):
    """契约落点模块：schema 每个 verb 的 `x-source` 路径去目录与 `.py`。"""
    mods = set()
    for spec in (verbs or {}).values():
        src = str((spec or {}).get("source") or "")
        b = os.path.basename(src.split("::")[0])
        if b.endswith(".py"):
            mods.add(b[:-3])
    return mods


def gap_key(g):
    """豁免键：`kind:module:symbol`（B 命令的 module = gatekeeper-cli.sh）。"""
    return "%s:%s:%s" % (g["kind"], g["module"], g["symbol"])


def load_waivers(root):
    """读 `references/sdk-gap-waivers.json` → `(map, issues)`；文件缺失 = 空（不报错）。"""
    p = os.path.join(root, WAIVERS_REL)
    if not os.path.isfile(p):
        return {}, []
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError) as e:  # noqa: BLE001
        return {}, ["waivers 文件不可读: %s" % e]
    ws = d.get("waivers") if isinstance(d, dict) else None
    if not isinstance(ws, dict):
        return {}, ["waivers 文件形态非法（须为 {waivers: {key: {reason}}}）"]
    out, issues = {}, []
    for k, v in ws.items():
        reason = v.get("reason") if isinstance(v, dict) else (v if isinstance(v, str) else "")
        if not str(reason or "").strip():
            issues.append("豁免缺 reason: %s" % k)
            continue
        out[str(k)] = str(reason).strip()
    return out, issues


def _iter_modules(root):
    d = os.path.join(root, "scripts")
    for name in sorted(os.listdir(d)):
        if not name.endswith(".py") or name.startswith("test_"):
            continue
        yield name, os.path.join(d, name)


def scan_module(path):
    """AST 扫描：顶层函数 / `__all__` / 模块级 import（不执行代码）。"""
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {"funcs": set(), "all": None, "imports": set()}
    funcs, classes, all_names, imports, publics = set(), set(), None, set(), set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.add(node.name)
            publics.add(node.name)
        elif isinstance(node, ast.ClassDef):
            classes.add(node.name)
            publics.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if not isinstance(t, ast.Name):
                    continue
                if t.id == "__all__":
                    try:
                        all_names = set(ast.literal_eval(node.value))
                    except (ValueError, SyntaxError, TypeError):
                        all_names = set()
                elif not t.id.startswith("__"):
                    publics.add(t.id)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imports.add(node.module.split(".")[-1])
        elif isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name.split(".")[-1])
    if all_names is not None and not all_names:
        all_names = None          # 空 __all__ 等于没声明（防假绿）
    return {"funcs": funcs, "classes": classes, "all": all_names,
            "imports": imports, "publics": publics}


def scan_tests(root):
    """测试文件里对符号的直接引用：`from m import f` 与 `m.f`。"""
    d = os.path.join(root, "scripts")
    used = set()
    if not os.path.isdir(d):
        return used
    for name in sorted(os.listdir(d)):
        if not (name.startswith("test_") and name.endswith(".py")):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                mod = node.module.split(".")[-1]
                for a in node.names:
                    used.add((mod, a.name))
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                used.add((node.value.id, node.attr))
    return used


def load_verbs(root):
    """`schema/gk-sdk-1.json` → {verb: {cli, source}}（缺失 → 空表，不猜）。"""
    p = os.path.join(root, "schema", "gk-sdk-1.json")
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for name, spec in ((d.get("verbs") or {}) if isinstance(d, dict) else {}).items():
        if not isinstance(spec, dict):
            continue
        out[name] = {"cli": spec.get("x-cli"), "source": str(spec.get("x-source") or "")}
    return out


_CMD_RE = re.compile(r'^_CMD_REG\[([^\]]+)\]="([^|]*)\|', re.M)


def scan_cmd_reg(root):
    """`gatekeeper-cli.sh` 的 `_CMD_REG[cmd]="func|..."` → {cmd: func}。"""
    p = os.path.join(root, "gatekeeper-cli.sh")
    try:
        with open(p, encoding="utf-8") as fh:
            txt = fh.read()
    except OSError:
        return {}
    return {m.group(1): m.group(2) for m in _CMD_RE.finditer(txt)}


def analyze(root=None, min_importers=MIN_IMPORTERS, waivers=None, usage=None):
    """读正本/代码/契约 → `{schema, ok, gaps, summary}`（确定性：按 kind/module/symbol 排序）。

    `waivers`：`None` = 读 `<root>/references/sdk-gap-waivers.json`；传 dict = 直接当豁免表
    （单测夹具用；键 `kind:module:symbol` → reason 串）。
    `usage`：`None` = 读 sdk-log 聚合（`gk_sdk_log.usage_counts`）；传 dict = 直接注入（单测夹具）。
    """
    root = root or ROOT
    mods = dict(_iter_modules(root))
    scanned = {name: scan_module(path) for name, path in mods.items()}
    known = {name[:-3] for name in mods}

    # 引用图：(被 import 的模块, 符号) → 引用它的模块集合
    refs = {}
    for name, info in scanned.items():
        importer = name[:-3]
        for target in info["imports"]:
            if target not in known or target == importer:
                continue
            # 模块级 import 只证明依赖关系，不证明符号级依赖
            refs.setdefault((target, ""), set()).add(importer)
    # 符号级依赖：from m import f
    d = os.path.join(root, "scripts")
    mod_files = sorted(os.listdir(d)) if os.path.isdir(d) else []
    for name in mod_files:
        if not name.endswith(".py") or name.startswith("test_"):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError):
            continue
        importer = name[:-3]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                target = node.module.split(".")[-1]
                if target not in known:
                    continue
                for a in node.names:
                    refs.setdefault((target, a.name), set()).add(importer)

    verbs = load_verbs(root)
    cmd_reg = scan_cmd_reg(root)
    tested = scan_tests(root)
    contract_mods = contract_modules(verbs)
    waiver_map, waiver_issues = (load_waivers(root) if waivers is None
                                 else (dict(waivers), []))
    suppressed = {"A": 0, "C": 0}
    gaps = []

    # A / C / E：模块级（A/C 仅对「契约落点模块」；schema 有 verb 时才收窄，否则保持旧口径）
    for name, info in scanned.items():
        mod = name[:-3]
        narrow = bool(contract_mods) and mod not in contract_mods
        exports = info["all"] if info["all"] is not None else set()
        consumers = refs.get((mod, ""), set())
        sym_consumers = {}
        for (t, s), who in refs.items():
            if t == mod and s:
                sym_consumers[s] = set(who)
        a_count = 0
        for sym, who in sorted(sym_consumers.items()):
            if sym == "*":
                if narrow:
                    suppressed["A"] += 1
                    continue
                a_count += 1
                gaps.append({"kind": "A", "module": mod, "symbol": "*", "priority": "high",
                             "symbol_type": "module",
                             "evidence": "被 import * 整体依赖（无法判定实际用到的符号）",
                             "suggestion": "禁止 import *：改为显式符号，并补 __all__ 声明公开面"})
                continue
            if sym not in info["publics"]:
                continue            # 只判模块级公开面（函数 / 类 / 常量）
            if len(who) >= min_importers and sym not in exports:
                if narrow:
                    suppressed["A"] += 1
                    continue
                a_count += 1
                private = sym.startswith("_")
                stype = ("function" if sym in info["funcs"]
                         else "class" if sym in info["classes"] else "const")
                gaps.append({"kind": "A", "module": mod, "symbol": sym, "priority": "high",
                             "symbol_type": stype,
                             "evidence": "被 %d 个模块 import（%s），不在 __all__"
                                         % (len(who), ", ".join(sorted(who)[:5])),
                             "suggestion": ("跨模块依赖私有符号：提升为公开 API（去下划线）"
                                            "或收敛到单一访问器" if private else
                                            "声明为公开 API 并登记 gk-sdk/1 verb")})
            if sym in exports and (mod, sym) not in tested:
                # E 只报「已冻结但无验证」：未声明符号归 A，不重复计数
                gaps.append({"kind": "E", "module": mod, "symbol": sym, "priority": "low",
                             "evidence": "已在 __all__ 声明，但测试未直接引用",
                             "suggestion": "先补直接测试，再冻结为 SDK 接口（已冻结缺验证）"})
        if (consumers or sym_consumers) and info["all"] is None and info["publics"] and not a_count:
            if narrow:
                suppressed["C"] += 1
            else:
                gaps.append({"kind": "C", "module": mod, "symbol": "__all__", "priority": "medium",
                             "evidence": "%d 个模块依赖它，无 __all__（%d 个顶层公开符号，无 A 级个体缺口）"
                                         % (len(consumers) + len(sym_consumers), len(info["publics"])),
                             "suggestion": "补 __all__ 明确公开面（只列真正对外的符号）"})

    # B：CLI-only 命令
    covered_cmds, covered_src = set(), set()
    for _v, spec in verbs.items():
        if spec["cli"]:
            covered_cmds.add(str(spec["cli"]).split(":")[-1].strip())
        if spec["source"]:
            covered_src.add(spec["source"].split("::")[-1].strip())
    for cmd, func in sorted(cmd_reg.items()):
        if cmd in covered_cmds or func in covered_src:
            continue
        gaps.append({"kind": "B", "module": "gatekeeper-cli.sh", "symbol": cmd, "priority": "high",
                     "evidence": "_CMD_REG 注册（%s），gk-sdk/1 无对应 verb" % func,
                     "suggestion": "加 verb（x-cli=%s 或 x-source=…::%s），或显式标注 sdk-readonly 豁免" % (cmd, func)})

    # D：跨仓消费者
    for consumer in CROSS_REPO:
        info = scanned.get(consumer)
        if not info:
            continue
        for target in sorted(info["imports"]):
            if target not in known:
                continue
            tinfo = scanned[target + ".py"]
            has_verb = any(
                str(s["source"]).split("::")[0].split("/")[-1] == target + ".py"
                for s in verbs.values())
            if tinfo["all"] is None and not has_verb:
                gaps.append({"kind": "D", "module": target, "symbol": consumer[:-3],
                             "priority": "medium",
                             "evidence": "跨仓消费者 %s import 它，但无 __all__ 且无 verb" % consumer,
                             "suggestion": "冻结接口：补 __all__ + 至少一个 verb（或说明为何不冻结）"})

    # F（S7，2026-12-27）：运行证据 —— sdk-log 聚合 `by_verb`；**日志存在**但某动词 0 次 ⟹ unused（low，不判红）。
    if usage is None:
        try:
            _sd = os.path.join(root, "scripts")
            if _sd not in sys.path:
                sys.path.insert(0, _sd)
            import gk_sdk_log as _L
            _st = os.environ.get("STATE_FILE") or os.path.join(root, ".gatekeeper.state")
            usage = _L.usage_counts(_st)
        except Exception:  # noqa: BLE001 — 裁剪包无 gk_sdk_log ⟹ 视为无运行证据（不报 F）
            usage = {"available": False, "entries": 0, "by_verb": {}}
    usage = dict(usage or {})
    by_verb = dict(usage.get("by_verb") or {})
    unused = []
    if usage.get("available"):
        for v in sorted(verbs):
            if by_verb.get(v, 0) <= 0:
                unused.append(v)
                gaps.append({"kind": "F", "module": "gk_sdk", "symbol": v, "priority": "low",
                             "evidence": "sdk-log 可读但该动词 0 次调用（无运行证据）",
                             "suggestion": "接入消费者（MCP 桥 / 仓内调用）或说明暂不可用；F 判据永不判红"})
    usage["unused"] = unused

    gaps.sort(key=lambda g: ({"high": 0, "medium": 1, "low": 2}.get(g["priority"], 9),
                             g["kind"], g["module"], g["symbol"]))
    seen = set()
    for g in gaps:
        k = gap_key(g)
        seen.add(k)
        g["waived"] = k in waiver_map
        if g["waived"]:
            g["waive_reason"] = waiver_map[k]
    for k in sorted(waiver_map):
        if k not in seen:
            waiver_issues.append("悬空豁免（对应 gap 已消失，请删）: %s" % k)
    summary = {k: sum(1 for g in gaps if g["kind"] == k) for k in "ABCDEF"}
    unwaived_high = [g for g in gaps if g["priority"] == "high" and not g["waived"]]
    return {"schema": SCHEMA, "ok": (not unwaived_high and not waiver_issues),
            "gaps": gaps, "summary": summary,
            "verbs": len(verbs), "commands": len(cmd_reg),
            "contract_modules": sorted(contract_mods),
            "waived": sum(1 for g in gaps if g["waived"]),
            "unwaived_high": len(unwaived_high),
            "suppressed": suppressed,
            "usage": usage,
            "waiver_issues": waiver_issues}


def render_md(res):
    lines = ["# SDK 化差距（%s）" % res["schema"], "",
             "| 判据 | 含义 | 数量 |", "|:--|:--|--:|",
             "| A | 事实公共 API（被 ≥3 模块 import 但未声明） | %d |" % res["summary"]["A"],
             "| B | CLI-only（有命令无 verb） | %d |" % res["summary"]["B"],
             "| C | 有依赖但无 __all__（且无 A 级个体缺口） | %d |" % res["summary"]["C"],
             "| D | 跨仓接口未冻结 | %d |" % res["summary"]["D"],
             "| E | 已冻结（在 __all__）但缺直接测试 | %d |" % res["summary"]["E"],
             "| F | 无运行证据（sdk-log 可读但 verb 0 次；low 不判红） | %d |" % res["summary"].get("F", 0), ""]
    _u = res.get("usage") or {}
    if _u.get("available"):
        lines += ["运行证据（sdk-log）：entries=%d ok=%d fail=%d；已调用动词 %d/%d（unused=%s）"
                  % (_u.get("entries", 0), _u.get("ok", 0), _u.get("fail", 0),
                     len(_u.get("by_verb") or {}), res.get("verbs", 0),
                     ", ".join(_u.get("unused") or []) or "无"), ""]
    else:
        lines += ["运行证据（sdk-log）：不可用（无日志文件 ⟹ 尚无运行证据；不报 F）", ""]
    sup = res.get("suppressed") or {}
    lines += ["已豁免 %d 条；契约落点模块 %s；A/C 收窄抑制 A=%d / C=%d"
              % (res.get("waived", 0),
                 ", ".join(res.get("contract_modules") or []) or "（schema 无 verb ⟹ 未收窄）",
                 sup.get("A", 0), sup.get("C", 0)), ""]
    for wi in (res.get("waiver_issues") or []):
        lines.append("- **[waiver] %s**" % wi)
    for g in res["gaps"]:
        mark = "（已豁免）" if g.get("waived") else ""
        lines.append("- **[%s/%s] %s::%s**%s — %s ⟹ %s"
                     % (g["priority"], g["kind"], g["module"], g["symbol"], mark,
                        g["evidence"], g["suggestion"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gk_sdk_gap.py")
    ap.add_argument("--root", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    try:
        res = analyze(a.root or ROOT)
    except OSError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 2
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(render_md(res))
    return 0 if (res["ok"] or not a.strict) else 1


if __name__ == "__main__":
    raise SystemExit(main())
