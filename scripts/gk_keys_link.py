#!/usr/bin/env python3
"""gk_keys_link.py — worktree `.keys` 单源链接的**跨宿主**唯一实现（2026-11-18）。

病象（P2 实测）：R19 继承只用 `ln -s`（在 gatekeeper-cli.sh 的 PROTECTED_REGION::constants
内，禁改）⟹ WSL 建的 POSIX 软链 **Windows 解析不了**：原生 pytest 一碰 `.keys` 就
`OSError [WinError 1920]`，原生验收被迫退回只读主树。

修法：Windows 可达路径上改建成 **directory junction**（无需管理员）——实测两宿主都可读：
  · Windows：`Get-ChildItem` 正常列出密钥文件；
  · WSL：`os.path.islink()` 为 True、`os.stat()` 与主树 `.keys` **同 inode** ⟹ R19 既有断言
    （`os.path.islink` 判定）一字不改。2026-12-23：原注释引用了本文件并不存在的函数名
    （实为 `os.path.islink`）⟹ `comment_code_mismatch` 悬空引用 WARN，已改正。
绝不复制密钥（单源是安全约束）；已存在但指向不同的链接默认只报 RELINK_REQUIRED，
须显式 `--force` 才替换；真实目录（复制体）任何情况下都拒删。

用法：
  ensure --link <wt>/.keys --target <main>/.keys [--force] [--mode auto|junction|posix]
  check  --link <wt>/.keys [--target <main>/.keys]

退出码：0 OK；2 参数/目标缺失或拒绝；3 需重建（RELINK_REQUIRED）；4 创建/校验失败。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

_MNT_RE = re.compile(r"^/mnt/([a-zA-Z])/(.*)$")
# Windows reparse tag：junction / symlink（Python 3.8+ 在 Windows 上给 st_reparse_tag）
_TAG_MOUNT = 0xA0000003
_TAG_SYMLINK = 0xA000000C


def _win(path):
    """WSL `/mnt/<d>/...` ⟹ `D:\\...`；非 Windows 可达路径返回 ""。"""
    if os.name == "nt":
        return path
    m = _MNT_RE.match(path or "")
    if not m:
        return ""
    return m.group(1).upper() + ":\\" + m.group(2).replace("/", "\\")


def _powershell():
    """PowerShell 可执行文件；env `GK_POWERSHELL` 可覆盖（空串 = 禁用）。"""
    env = os.environ.get("GK_POWERSHELL")
    if env is not None:
        return env.strip()
    return shutil.which("powershell.exe") or ""


def _is_link(path):
    """链接判定（POSIX symlink / Windows symlink / junction 都算）。"""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if os.path.islink(path):
        return True
    return getattr(st, "st_reparse_tag", 0) in (_TAG_MOUNT, _TAG_SYMLINK)


def _same_dir(link, target):
    """stat 同一 ⟺ 同一物理目录（symlink/junction 都会跟随）。"""
    try:
        a, b = os.stat(link), os.stat(target)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _win_readable(link):
    """Windows 侧能否把它当**目录**打开：True/False；不可判定（无 PowerShell/非 /mnt）⟹ None。

    反例（实测 2026-11-18）：`Test-Path` 与 `Get-ChildItem` 对 WSL 建的 POSIX 软链都会"成功"
    （它们走了 WSL reparse 的回退路径），但原生 Python 拿到的是 **文件**：
    `os.listdir()` 报 `NotADirectoryError [WinError 267]` ⟹ 唯一可靠判据 =
    .NET `Directory.Exists`（WSL 软链 False / junction True），与原生消费者的视图一致。
    """
    if os.name == "nt":
        try:
            os.listdir(link)
            return True
        except OSError:
            return False
    ps, wp = _powershell(), _win(link)
    if not ps or not wp:
        return None
    cmd = [ps, "-NoProfile", "-NonInteractive", "-Command",
           "if ([System.IO.Directory]::Exists('%s')) { exit 0 } else { exit 1 }"
           % wp.replace("'", "''")]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode == 0


def _create(link, target, mode="auto"):
    """建单源链接：junction 优先（无需管理员），退回 symlink；**绝不复制**。"""
    use_junction = mode == "junction" or (mode == "auto" and _powershell() and _win(link))
    if use_junction:
        ps, wp, wt = _powershell(), _win(link), _win(target)
        if not ps or not wp or not wt:
            raise RuntimeError("junction 不可用（缺 PowerShell 或非 Windows 可达路径）")
        err = ""
        for kind in ("Junction", "SymbolicLink"):
            cmd = [ps, "-NoProfile", "-NonInteractive", "-Command",
                   "New-Item -ItemType %s -Path '%s' -Target '%s' -ErrorAction Stop | Out-Null"
                   % (kind, wp.replace("'", "''"), wt.replace("'", "''"))]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=120)
            except (OSError, subprocess.SubprocessError) as ex:  # noqa: BLE001 — 边界：统一 fail-loud
                err = str(ex)
                continue
            if r.returncode == 0:
                return kind.lower()
            err = (r.stderr or r.stdout or "").strip()[:300]
        raise RuntimeError("junction/symlink 均创建失败：%s" % err)
    os.symlink(target, link, target_is_directory=True)
    return "symlink"


def check(link, target=None):
    """只读判定：返回 {ok, state, detail?, windows_readable?}。

    state ∈ OK / MISSING / REAL_DIR（复制体）/ TARGET_MISSING / RELINK_REQUIRED。
    """
    res = {"link": link, "target": target}
    if not os.path.lexists(link):
        res.update({"ok": True, "state": "MISSING"})
        return res
    if not _is_link(link):
        res.update({"ok": False, "state": "REAL_DIR",
                    "detail": "不是链接 ⟹ 可能是密钥复制体（破坏单源）"})
        return res
    if target:
        if not os.path.isdir(target):
            res.update({"ok": False, "state": "TARGET_MISSING", "detail": "目标目录不存在"})
            return res
        if not _same_dir(link, target):
            res.update({"ok": False, "state": "RELINK_REQUIRED",
                        "detail": "链接未指向目标目录（stat 不同）"})
            return res
    wr = _win_readable(link)
    if wr is False:
        res.update({"ok": False, "state": "RELINK_REQUIRED",
                    "detail": "Windows 侧不可读（POSIX 软链）⟹ 需改建 junction"})
        return res
    res.update({"ok": True, "state": "OK", "windows_readable": wr})
    return res


def ensure(link, target, force=False, mode="auto"):
    """就地把 `.keys` 建成/修成单源链接；返回 (result, exit_code)。"""
    if not os.path.isdir(target):
        return {"ok": False, "state": "TARGET_MISSING", "link": link, "target": target}, 2
    if not os.path.lexists(link):
        try:
            res = {"link": link, "target": target, "via": _create(link, target, mode)}
        except (OSError, RuntimeError) as ex:  # noqa: BLE001 — 边界：创建失败统一回包
            return {"ok": False, "state": "CREATE_FAILED", "detail": str(ex)}, 4
        res.update(check(link, target))
        res["via"] = res.get("via") or mode
        return res, (0 if res.get("ok") else 4)
    cur = check(link, target)
    if cur.get("ok"):
        return cur, 0
    if cur.get("state") == "REAL_DIR":
        return dict(cur, detail="真实目录（可能是密钥副本）⟹ 拒绝删除"), 2
    if not force:
        return cur, 3
    try:
        try:
            os.unlink(link)
        except OSError:
            os.rmdir(link)          # Windows junction 用 unlink 可能拒；rmdir 只摘链接
        via = _create(link, target, mode)
    except (OSError, RuntimeError) as ex:  # noqa: BLE001 — 边界：替换失败统一回包
        return {"ok": False, "state": "RELINK_FAILED", "detail": str(ex)}, 4
    res = check(link, target)
    res["via"] = via
    return res, (0 if res.get("ok") else 4)


def main(argv=None):
    ap = argparse.ArgumentParser(description="worktree .keys 单源链接（跨宿主可读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure", help="创建/修复单源链接")
    e.add_argument("--link", required=True)
    e.add_argument("--target", required=True)
    e.add_argument("--force", action="store_true", help="替换已存在但不可用的链接（只删链接）")
    e.add_argument("--mode", default=os.environ.get("GK_KEYS_LINK_MODE", "auto"),
                   choices=("auto", "junction", "posix"))
    c = sub.add_parser("check", help="只读校验")
    c.add_argument("--link", required=True)
    c.add_argument("--target", default="")
    ns = ap.parse_args(argv)
    if ns.cmd == "ensure":
        res, rc = ensure(ns.link, ns.target, force=ns.force, mode=ns.mode)
    else:
        res = check(ns.link, ns.target or None)
        rc = 0 if res.get("ok") else (3 if res.get("state") == "RELINK_REQUIRED" else 4)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
