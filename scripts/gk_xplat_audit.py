#!/usr/bin/env python3
"""gk_xplat_audit.py — 跨平台一致性审计（解释器来源 / cwd 契约 / 路径形态 / 双源）。

为什么存在（2026-12-27，owner）
==============================
「一键链总会有些奇怪的路径归一化漏洞」——本轮实测三处（报告写错目录、基线读不到、形态不匹配
静默 skip），共同点是**不报错**。而跨平台优化（`py_resolve` / `_gk_fwd` / `wslpath` 抽象）
是 2026-11 前后做的，此后合并了大量机制 ⟹ 新代码很容易**绕过既有防护**重新裸奔，
且没有任何机检会因此变红（`doc_align` 查文档、`protocol_model` 查协议、`sdk_gap` 查契约，
都不看「子进程怎么被拉起、cwd 是谁、路径从哪来」）。

本审计只查**可判定、低假阳性**的五类，作为「新增编排代码即红」的前置闸：

  R1 bare-interp    argv 首元素是 `python`/`python3` 字面量 ⟹ 绕过 `py_resolve`/`gk_accept_py`
                    （继承系统解释器 = 裸奔）。正确写法 = `sys.executable` 或解析器返回值。
  R2 cwd-contract   调「依赖 cwd 的仓内脚本」却没显式 `cwd=` ⟹ 行为随调用方目录漂移。
  R3 path-literal   给子进程传路径型参数（`--out-dir` 等）时用**相对字面量** ⟹ 只在某个 cwd 成立。
  R4 interp-source  编排层用 `sys.executable` 且文件内无任何解释器解析痕迹 ⟹ **WARN**：
                    它能工作只因为「启动它的人是对的」，不是自己钉住的。
  R5 dual-source    同一归一层（WSL↔Windows 形态）在 `gk_host_paths.py` 之外**重新实现** ⟹
                    函数体自带 `/mnt/` 字符串手术或 spawn `wslpath` 即红。纯转发 / 同名导入
                    不算（那是消费，不是第二份真相）。

判据来源：`references/xplat-audit.md`（正本）。豁免只写在那份正本里，禁在代码中静默放过。

用法：
  python3 scripts/gk_xplat_audit.py            # 摘要
  python3 scripts/gk_xplat_audit.py --json     # 机器可读（CI/--sync 消费）
退出码：0 无红；1 有红（WARN 不影响）。
"""
import argparse
import ast
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

# **真的**依赖 cwd 的仓内脚本（内部用相对 out/相对 git 调用）：调它们必须显式 cwd=。
#   只收这一类 —— 用绝对 SKILL_DIR 的生成器（docgen_facts/repo_index/doc_align）不在此列，
#   否则会把「cwd 无关」的调用也判红（假阳性比漏报更毁门）。
_CWD_SENSITIVE = {
    "gk_bench_state.py", "gk_bench_satellite.py", "gk_bench_gate.py",
    "gk_bench_runtime.py", "gk_bench_chain.py", "gk_bench_release.py",
    "gk_bench_compare.py", "gk_measure_collect.py",
}
# 路径型参数：值必须是绝对路径（或变量/占位符），不得是相对字面量。
_PATH_ARGS = {
    "--out-dir", "--init-baseline", "--from-log", "--log", "--skill-dir",
    "--paper-dir", "--baseline", "--out",
}
# 归一层（R5）：只认**函数定义**，不认提及 —— `import gk_host_paths` / 单测夹具 / 文档串里
# 出现符号名是「消费」，不是第二份真相（旧实现按子串计数，`win_abs_to_wsl` 也被当成 `_to_wsl`
# 命中 ⟹ 21 文件恒红、永远无法收敛，等于没有判据）。
_NORM_FAMILIES = (
    # 方向 A：Windows → WSL（`C:\x` ⇒ `/mnt/c/x`）
    ("wsl", {"win_abs_to_wsl", "win_to_wsl", "to_wsl", "_to_wsl", "_to_wsl_path",
             "_win_to_wsl"}),
    # 方向 B：WSL → Windows（`/mnt/c/x` ⇒ `C:/x`）
    ("win", {"wsl_to_win", "win_from_wsl", "to_win", "_to_win", "_wsl_to_win"}),
)
_NORM_HOME = "gk_host_paths.py"        # 唯一允许多方向实现的家
_NORM_EVIDENCE = ("/mnt/", "wslpath")  # 定义体内（**不含 docstring**）出现 ⟹ 它自己动过手
_INTERP_LITERALS = {"python", "python3"}
_INTERP_TRACE = ("gk_accept_py", "py_resolve", "GK_PY", "ACCEPT_PY")


def _is_abs_literal(v: str) -> bool:
    """绝对路径判定（两侧形态都认）：`/…` 或 `X:/…` / `X:\\…`。"""
    return v.startswith("/") or (len(v) > 2 and v[1] == ":" and v[2] in "/\\")


def _argv_literals(node: ast.Call):
    """若第一个位置参数是列表字面量 → 返回其中的字符串常量（其余为 None 占位）。"""
    if not node.args:
        return None
    a0 = node.args[0]
    if not isinstance(a0, ast.List):
        return None
    out = []
    for e in a0.elts:
        out.append(e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None)
    return out


def _module_funcs(tree):
    """模块级函数定义（归一 helper 一律顶格定义，故不递归类/嵌套函数）。"""
    return [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _norm_family(name: str) -> str:
    for fam, names in _NORM_FAMILIES:
        if name in names:
            return fam
    return ""


def _has_norm_evidence(fn) -> bool:
    """定义体是否**自己**做形态手术（`/mnt/` 字面量）或 spawn `wslpath`。

    刻意跳过 docstring：转发器/调用方的说明里常把「`/mnt/c/x` ⇒ `C:/x`」当例子写，
    那是注释不是实现（实测按全文件子串判，会把 `gk_main_repo._to_wsl` 的 docstring 判红）。
    """
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    for stmt in body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if any(e in sub.value for e in _NORM_EVIDENCE):
                    return True
    return False


def audit_file(path: Path, defs: dict = None):
    """单文件 → (violations, warnings, edges)；edges = 编排边数（统计用）。

    `defs` 传入 dict 时顺带登记本文件的归一符号定义（`{方向: [文件名]}`），供 `audit()`
    出「唯一家」自证；不传则纯只读判定（单测臂按三元组解包）。
    """
    try:
        src = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src)
    except (OSError, SyntaxError) as e:
        return [{"rule": "parse", "file": path.name, "detail": str(e)}], [], 0
    vio, warn, edges = [], [], 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = getattr(node.func, "attr", "")
        owner = getattr(getattr(node.func, "value", None), "id", "")
        if owner != "subprocess" or fn not in ("run", "check_output", "check_call", "call", "Popen"):
            continue
        lits = _argv_literals(node)
        if lits is None:
            continue
        # R1：裸解释器字面量
        if lits and lits[0] in _INTERP_LITERALS:
            vio.append({"rule": "R1.bare-interp", "file": path.name, "line": node.lineno,
                        "detail": "argv 首元素是 %r ⟹ 绕过 py_resolve/gk_accept_py" % lits[0]})
        # R2：本调用在跑「依赖 cwd 的 bench 族」？判据 = **argv/关键字表达式内**出现其基名。
        #   文件别处的同名文本不算（实测：docstring/来源说明里的 `gk_measure_collect.py` 会假阳性）。
        names = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                b = os.path.basename(sub.value)
                if b in _CWD_SENSITIVE and b != path.name:
                    names.add(b)
        if names:
            edges += 1
            if not any(k.arg == "cwd" for k in node.keywords):
                vio.append({"rule": "R2.cwd-contract", "file": path.name, "line": node.lineno,
                            "detail": "调 %s 未显式 cwd=（行为随调用方目录漂移）"
                                      % ", ".join(sorted(names)[:2])})
        # R3：路径型参数用相对字面量
        for i, tok in enumerate(lits):
            if tok in _PATH_ARGS and i + 1 < len(lits):
                v = lits[i + 1]
                if v and not _is_abs_literal(v) and "<" not in v and v not in (".",):
                    vio.append({"rule": "R3.path-literal", "file": path.name,
                                "line": node.lineno,
                                "detail": "%s 传相对字面量 %r（只在某个 cwd 成立）" % (tok, v)})
    # R5：归一层被**再次实现**（本文件既不是唯一家 `gk_host_paths.py`，也不是测试夹具）。
    #   测试文件豁免 = 夹具自带 helper 属正当（`test_eco_integration._to_wsl_path`）；
    #   生产模块零豁免 —— 要改形态语义只准改 `gk_host_paths.py`，其余一律转发/同名导入。
    identifying = (path.name != _NORM_HOME and not path.name.startswith("test_"))
    for fdef in _module_funcs(tree):
        fam = _norm_family(fdef.name)
        if not fam:
            continue
        if defs is not None:
            defs.setdefault(fam, []).append(path.name)
        if identifying and _has_norm_evidence(fdef):
            vio.append({"rule": "R5.dual-source", "file": path.name, "line": fdef.lineno,
                        "detail": "%s 自行实现 %s 方向形态归一 ⟹ 改为转发 %s"
                                  % (fdef.name, fam, _NORM_HOME)})
    # R4：编排层用 sys.executable 但无解析痕迹（WARN）
    if edges and "sys.executable" in src and not any(t in src for t in _INTERP_TRACE):
        warn.append({"rule": "R4.interp-source", "file": path.name,
                     "detail": "用 sys.executable 但文件内无解释器解析痕迹 ⟹ 只靠启动者正确"})
    return vio, warn, edges


def audit(skill_dir: str = "") -> dict:
    """全仓审计 → {ok, violations, warnings, stats}（只读）。"""
    root = Path(skill_dir) if skill_dir else ROOT
    sd = root / "scripts"
    vio, warn, edges, files = [], [], 0, 0
    defs = {}
    for p in sorted(sd.glob("*.py")):
        files += 1
        v, w, e = audit_file(p, defs)
        vio += v
        warn += w
        edges += e
    return {"ok": not vio, "violations": vio, "warnings": warn,
            "stats": {"files": files, "orchestration_edges": edges,
                      "normalizer_defs": {k: sorted(set(v)) for k, v in defs.items()}}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_xplat_audit.py")
    ap.add_argument("--skill-dir", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = audit(a.skill_dir)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("xplat-audit: %s（violations=%d warnings=%d edges=%d）"
              % ("OK" if res["ok"] else "FAIL", len(res["violations"]),
                 len(res["warnings"]), res["stats"]["orchestration_edges"]))
        for v in res["violations"]:
            print("  FAIL %s %s:%s %s" % (v["rule"], v["file"], v.get("line", "-"),
                                          v["detail"]))
        for w in res["warnings"]:
            print("  WARN %s %s %s" % (w["rule"], w.get("file", "-"), w["detail"][:120]))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
