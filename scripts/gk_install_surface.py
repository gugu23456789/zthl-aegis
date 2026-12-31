#!/usr/bin/env python3
"""gk_install_surface.py — 安装面清单生成器（导出面 → 安装/卸载单一来源，2026-12-31）。

为什么存在：install.sh 曾手写覆盖范围（scripts/references/monitor-schemas/assets + 根核心），
导出面扩大后（schema/ gk_sdk/ vendor/ zthl/ ...）安装面没有跟着走且无任何机检发现（ECC 跟踪）。
现在：导出面（oss-export-whitelist 过滤后）再减去 install_exclude 分类 = 安装面清单
references/install-surface.json；install.sh 按清单执行，uninstall.sh 按 .spz-manifest 反删，
发版预检做「导出 ↔ 安装 ↔ 卸载」三方回环核对。

用法：
  python3 scripts/gk_install_surface.py --write [--root DIR]
  python3 scripts/gk_install_surface.py --check [--root DIR]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

SCHEMA = "gk-install-surface/1"
MANIFEST_REL = "references/install-surface.json"
WHITELIST_REL = "references/oss-export-whitelist.json"
_SKIP_DIRS = {".git", "dist", "__pycache__", "node_modules", ".pytest_cache"}


def _is_skipped_dir(name):
    """运行/构建/隐藏目录不进安装面（.claude 等本地技能目录不属导出面）。"""
    return name in _SKIP_DIRS or name.startswith(".")


def _install_rules(root):
    """白名单里的 install_exclude（导出面中已导出、但不属于安装面的文档/CI 文件）。"""
    p = Path(root) / WHITELIST_REL
    if not p.is_file():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for r in d.get("install_exclude") or []:
        pat = str(r.get("pattern") or "").strip()
        if not pat:
            continue
        try:
            out.append((re.compile(pat), str(r.get("reason") or "")))
        except re.error:
            pass
    return out


def derive(root="."):
    """由当前树派生安装面文件列表（posix 相对路径，排序）。"""
    root = Path(root)
    try:
        import oss_scrub as _os  # 私仓可用；导出树无该模块 ⟹ 视为已过滤
        excl = lambda rel: bool(_os.is_excluded(rel))  # noqa: E731
    except Exception:  # noqa: BLE001
        excl = lambda rel: False  # noqa: E731
    rules = _install_rules(root)
    files = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not _is_skipped_dir(d))
        for n in sorted(fns):
            p = Path(dp) / n
            rel = p.relative_to(root).as_posix()
            if n == ".git" or n.startswith(".gatekeeper"):
                continue
            if rel == "references/oss-export-manifest.json":
                continue
            if n.endswith((".pyc", ".pyo", ".tmp", ".lock")):
                continue
            if excl(rel):
                continue
            if any(rx.search(rel) for rx, _ in rules):
                continue
            files.append(rel)
    return sorted(set(files))


def write(root="."):
    """写 references/install-surface.json；返回条目数。"""
    items = derive(root)
    meta = {
        "schema": SCHEMA,
        "note": "安装面清单：导出面 minus install_exclude（单一来源）；install.sh 按本单执行，uninstall 按 .spz-manifest 反删。",
        "count": len(items),
        "files": items,
    }
    p = Path(root) / MANIFEST_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(items)


def check(root="."):
    """清单是否与当前导出面一致：返回 (ok, detail)。"""
    p = Path(root) / MANIFEST_REL
    if not p.is_file():
        return False, "缺 %s（跑 --write）" % MANIFEST_REL
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, "清单不可解析：%s" % e
    if d.get("schema") != SCHEMA:
        return False, "清单 schema 异常：%r" % d.get("schema")
    listed = set(d.get("files") or [])
    cur = set(derive(root))
    if listed != cur:
        miss = sorted(cur - listed)
        extra = sorted(listed - cur)
        return False, ("清单与导出面不一致：漏 %d（%s）；多 %d（%s）"
                       % (len(miss), ", ".join(miss[:4]), len(extra), ", ".join(extra[:4])))
    return True, "安装面清单新鲜（%d 文件）" % len(cur)


def main(argv=None):
    """命令行入口：--write 生成安装面清单，--check 校验清单与导出面一致。"""
    ap = argparse.ArgumentParser(prog="gk_install_surface.py")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    if a.write:
        n = write(a.root)
        print("wrote %s: %d entries" % (MANIFEST_REL, n))
        return 0
    if a.check:
        ok, detail = check(a.root)
        print(("OK " if ok else "FAIL ") + detail)
        return 0 if ok else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
