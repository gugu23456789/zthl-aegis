#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三方物（包/技能包/依赖产物）哈希取证与机检（分层）。

分层纪律：
  L0 内置强制 · 哈希账（离线）：hash / record / check / verify-ledger / check-tree；
      未登记或不符 ⟹ exit 2（fail-loud）。只对「进入仓内或安装」的产物生效，
      临时目录排查不触发。
  L1 内置建议 · 静态体检（离线）：inspect —— 解包清单/可疑模式只读扫描；
      **只 warn，永不返回非零阻断**。
  L2 外部建议 · 信誉查询（可选、默认关闭）：query —— 只按哈希查询，禁 upload；
      必须显式 --external 且配置环境变量，永不参与 L0 pass/fail，token 不入库。

意图：把「安装前先算 sha256、对不上就拦住」从人工习惯变成可复算的机检。

用法：
  python gk_supply_verify.py hash <path>                    # 只算 sha256/size
  python gk_supply_verify.py record <path> --id <id> --source <url> [--note <text>]
  python gk_supply_verify.py check <path> --id <id>         # 未登记/不符 ⟹ exit 2
  python gk_supply_verify.py verify-ledger                  # 账本自检（id 唯一/字段合法）
  python gk_supply_verify.py inspect <path>                 # L1 只读体检（advisory）
  python gk_supply_verify.py check-tree [--repo <path>]     # L0 仓内归档覆盖率门
  python gk_supply_verify.py query <hash> [--external]      # L2 外部建议（默认关闭）
全局：--ledger <path>（默认 references/supply-ledger.json）
退出码：0 通过；2 失败（fail-loud）；1 用法错误。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile

SCHEMA = "gk-supply-ledger/1"
DEFAULT_LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "..", "references", "supply-ledger.json")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HASH_RE = re.compile(r"^(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
# L0 覆盖面：进入仓内的二进制/归档（含 wheel/打包件）；文本源码不在面内
ARCHIVE_EXTS = (".zip", ".tar", ".gz", ".tgz", ".whl", ".7z", ".rar", ".jar",
                ".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".pdf")
# L1 只读体检的告警模式（启发式，永不阻断）
_INSPECT_TEXT_EXT = (".md", ".txt", ".py", ".sh", ".js", ".ps1", ".bat", ".cmd",
                     ".json", ".yaml", ".yml", ".cfg", ".ini", ".toml", ".xml")
_INSPECT_SUS = ("subprocess", "os.system", "os.popen", "eval(", "exec(", "base64",
                "powershell", "invoke-expression", "curl ", "wget ", "chmod",
                "rm -rf", "socket", "__import__", "importlib", "shutil.rmtree",
                "os.remove", "marshal", "pickle.loads")
_INSPECT_EXEC_EXT = (".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1",
                     ".vbs", ".scr", ".lnk", ".msi", ".jar")
_INSPECT_MAX_ENTRIES = 500
_INSPECT_MAX_READ = 200 * 1024
_INSPECT_TOTAL_READ = 2 * 1024 * 1024


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load(ledger_path, create=False):
    if not os.path.exists(ledger_path):
        if not create:
            return {"schema": SCHEMA, "items": []}
        return {"schema": SCHEMA, "items": []}
    with open(ledger_path, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("schema") != SCHEMA:
        raise SystemExit(_fail("账本 schema 非法: %r（应 %s）" % (d.get("schema"), SCHEMA)))
    if not isinstance(d.get("items"), list):
        raise SystemExit(_fail("账本 items 非法（应为数组）"))
    return d


def _save(ledger_path, d):
    d["items"] = sorted(d["items"], key=lambda x: x["id"])
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    tmp = ledger_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")
    os.replace(tmp, ledger_path)


def _out(obj, rc=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    sys.exit(rc)


def _fail(msg, **extra):
    obj = {"ok": False, "error": msg}
    obj.update(extra)
    return json.dumps(obj, ensure_ascii=False, indent=2)


def cmd_hash(a):
    """计算并输出单个文件的 sha256 与大小（离线只读）。"""
    if not os.path.isfile(a.path):
        _out({"ok": False, "error": "文件不存在: %s" % a.path}, 2)
    _out({"ok": True, "path": os.path.abspath(a.path),
          "sha256": _sha256(a.path), "size": os.path.getsize(a.path)})


def cmd_record(a):
    """把一条带来源的物证登记进取证台账（禁无源入账）。"""
    if not os.path.isfile(a.path):
        _out({"ok": False, "error": "文件不存在: %s" % a.path}, 2)
    if not a.id or not a.id.strip():
        _out({"ok": False, "error": "--id 不能为空"}, 2)
    if not (a.source or "").strip():
        _out({"ok": False, "error": "缺 --source：登记必须写明来源（禁无源入账）"}, 2)
    sha, size = _sha256(a.path), os.path.getsize(a.path)
    d = _load(a.ledger)
    for it in d["items"]:
        if it["id"] != a.id:
            continue
        if it["sha256"] == sha:
            _out({"ok": True, "idempotent": True, "id": a.id, "sha256": sha,
                  "ledger": os.path.abspath(a.ledger)})
        _out({"ok": False, "error": "同一 id 已登记不同内容（禁静默覆盖）",
              "id": a.id, "recorded": it["sha256"], "actual": sha}, 2)
    d["items"].append({"id": a.id, "sha256": sha, "size": size,
                       "source": a.source.strip(), "note": (a.note or "").strip(),
                       "recorded_at": a.recorded_at})
    _save(a.ledger, d)
    _out({"ok": True, "idempotent": False, "id": a.id, "sha256": sha,
          "size": size, "ledger": os.path.abspath(a.ledger)})


def cmd_check(a):
    """核对某 id 的文件哈希是否与台账登记一致（未登记即拒）。"""
    if not os.path.isfile(a.path):
        _out({"ok": False, "error": "文件不存在: %s" % a.path}, 2)
    d = _load(a.ledger)
    hit = next((x for x in d["items"] if x["id"] == a.id), None)
    if hit is None:
        _out({"ok": False, "error": "未登记：先 record 再引入", "id": a.id}, 2)
    actual = _sha256(a.path)
    if actual != hit["sha256"]:
        _out({"ok": False, "error": "哈希不符（内容可能被替换）", "id": a.id,
              "expected": hit["sha256"], "actual": actual}, 2)
    _out({"ok": True, "id": a.id, "sha256": actual})


def cmd_verify_ledger(a):
    """校验整本取证台账自身完整性（字段/哈希/重复 id）。"""
    d = _load(a.ledger)
    errs, seen = [], set()
    for i, it in enumerate(d["items"]):
        tag = "items[%d]" % i
        if not isinstance(it, dict):
            errs.append(tag + ": 非对象")
            continue
        for k in ("id", "sha256", "size", "source", "recorded_at"):
            if not str(it.get(k, "")).strip():
                errs.append(tag + ": 缺字段 " + k)
        if it.get("id") in seen:
            errs.append(tag + ": id 重复 " + str(it.get("id")))
        seen.add(it.get("id"))
        if not SHA256_RE.match(str(it.get("sha256", ""))):
            errs.append(tag + ": sha256 非 64 位小写十六进制")
        if not isinstance(it.get("size"), int) or it.get("size", 0) <= 0:
            errs.append(tag + ": size 非正整数")
    if errs:
        _out({"ok": False, "errors": errs, "count": len(d["items"])}, 2)
    _out({"ok": True, "count": len(d["items"]), "ledger": os.path.abspath(a.ledger)})


def _inspect_entry(name, size, compress_size):
    """L1 单条目启发式：返回告警列表（只读，永不阻断）。"""
    ws = []
    nm = name.replace("\\", "/")
    if nm.startswith("/") or re.match(r"^[A-Za-z]:", nm) or ".." in nm.split("/"):
        ws.append("path-traversal: " + name)
    ext = os.path.splitext(nm)[1].lower()
    if ext in _INSPECT_EXEC_EXT:
        ws.append("nested-executable: " + name)
    elif ext in (".zip", ".tar", ".gz", ".tgz", ".whl", ".7z", ".rar"):
        ws.append("nested-archive: " + name)
    if size and compress_size and size > 5 * 1024 * 1024 and size / max(1, compress_size) > 100:
        ws.append("compression-bomb-suspect: %s (ratio=%d)" % (name, size // max(1, compress_size)))
    if size > 100 * 1024 * 1024:
        ws.append("oversized-entry: %s (%d bytes)" % (name, size))
    return ws


def _inspect_text(name, data):
    """L1 文本内容启发式：命中可疑模式仅告警。"""
    ws = []
    txt = data.decode("utf-8", "replace")
    hits = sorted({s.strip() for s in _INSPECT_SUS if s in txt})
    if hits:
        ws.append("suspicious-text-pattern: %s hits=%s" % (name, ",".join(hits)))
    return ws


def inspect_archive(path):
    """L1 内置建议 · 静态体检：只读列清单 + 启发式扫描，返回 warnings（永不抛/永不阻断）。"""
    warnings = []
    entries = []
    kind = "unknown"
    lower = path.lower()
    try:
        if lower.endswith((".zip", ".whl", ".jar")):
            kind = "zip"
            with zipfile.ZipFile(path) as zf:
                infos = zf.infolist()
                total_read = 0
                for info in infos[:_INSPECT_MAX_ENTRIES]:
                    entries.append(info.filename)
                    warnings += _inspect_entry(info.filename, info.file_size, info.compress_size)
                    if info.is_dir() or info.file_size > _INSPECT_MAX_READ or total_read >= _INSPECT_TOTAL_READ:
                        continue
                    ext = os.path.splitext(info.filename)[1].lower()
                    if ext in _INSPECT_TEXT_EXT:
                        data = zf.read(info)
                        total_read += len(data)
                        warnings += _inspect_text(info.filename, data)
                if len(infos) > _INSPECT_MAX_ENTRIES:
                    warnings.append("entries-truncated: total=%d shown=%d"
                                    % (len(infos), _INSPECT_MAX_ENTRIES))
        elif lower.endswith((".tar", ".tar.gz", ".tgz")):
            kind = "tar"
            with tarfile.open(path, "r:*") as tf:
                members = tf.getmembers()
                total_read = 0
                for m in members[:_INSPECT_MAX_ENTRIES]:
                    entries.append(m.name)
                    warnings += _inspect_entry(m.name, m.size, 0)
                    if not m.isfile() or m.size > _INSPECT_MAX_READ or total_read >= _INSPECT_TOTAL_READ:
                        continue
                    ext = os.path.splitext(m.name)[1].lower()
                    if ext in _INSPECT_TEXT_EXT:
                        fh = tf.extractfile(m)
                        if fh is not None:
                            data = fh.read()
                            total_read += len(data)
                            warnings += _inspect_text(m.name, data)
                if len(members) > _INSPECT_MAX_ENTRIES:
                    warnings.append("entries-truncated: total=%d shown=%d"
                                    % (len(members), _INSPECT_MAX_ENTRIES))
        else:
            warnings.append("unparsed-type: 非归档/压缩格式，只记账不做静态体检")
    except Exception as e:  # noqa: BLE001 —— L1 只建议，解析失败也只告警
        warnings.append("parse-error: %s" % e)
    # 去重保序
    seen, uniq = set(), []
    for w in warnings:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    return {"ok": True, "advisory": True, "path": os.path.abspath(path),
            "kind": kind, "entries": len(entries), "warnings": uniq}


def cmd_inspect(a):
    """检查归档文件内部成员清单与哈希。"""
    if not os.path.isfile(a.path):
        _out({"ok": False, "error": "文件不存在: %s" % a.path}, 2)
    _out(inspect_archive(a.path), 0)


def check_tree(repo, ledger_path=DEFAULT_LEDGER):
    """L0 仓内归档覆盖率门：git 跟踪的归档/二进制必须能在账本里按 sha256 找到。"""
    try:
        out = subprocess.run(["git", "-C", repo, "ls-files", "-z"],
                             capture_output=True, text=True, timeout=60)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "git_unavailable": True, "error": "git 不可用: %s" % e}
    if out.returncode != 0:
        return {"ok": False, "git_unavailable": True,
                "error": "git ls-files 失败 rc=%d: %s" % (out.returncode, (out.stderr or "").strip()[:200])}
    d = _load(ledger_path)
    known = {it.get("sha256") for it in d["items"] if isinstance(it, dict)}
    tracked = [p for p in out.stdout.split("\0") if p and p.lower().endswith(ARCHIVE_EXTS)]
    covered, missing = [], []
    for rel in tracked:
        fp = os.path.join(repo, rel)
        if not os.path.isfile(fp):
            continue
        h = _sha256(fp)
        item = {"path": rel, "sha256": h, "size": os.path.getsize(fp)}
        (covered if h in known else missing).append(item)
    return {"ok": not missing, "advisory": False, "scanned": len(covered) + len(missing),
            "covered": len(covered), "missing": missing,
            "ledger": os.path.abspath(ledger_path)}


def cmd_check_tree(a):
    """按台账校验目标仓库树内已登记文件（check_tree 的 CLI 入口）。"""
    r = check_tree(a.repo, a.ledger)
    _out(r, 0 if r.get("ok") else 2)


def cmd_query(a):
    """L2 外部建议 · 信誉查询骨架：默认关闭；只按哈希查询，禁 upload；不参与 L0 判定。"""
    if not HASH_RE.match(a.hash or ""):
        _out({"ok": False, "advisory": True, "error": "hash 格式非法（需 MD5/SHA1/SHA256 十六进制）"}, 2)
    if not a.external:
        _out({"ok": True, "advisory": True, "enabled": False,
              "note": "L2 外部信誉查询默认关闭（仅建议层，不参与任何阻断判定）；"
                      "需要时加 --external 并配置 GK_SUPPLY_EXTERNAL_URL / GK_SUPPLY_EXTERNAL_TOKEN"}, 0)
    url = os.environ.get("GK_SUPPLY_EXTERNAL_URL", "").strip()
    token = os.environ.get("GK_SUPPLY_EXTERNAL_TOKEN", "").strip()
    if not url or not token:
        _out({"ok": False, "advisory": True, "enabled": False,
              "error": "外部查询未配置：需 GK_SUPPLY_EXTERNAL_URL 与 GK_SUPPLY_EXTERNAL_TOKEN"
                       "（token 只从环境读取、不入库）"}, 2)
    body = json.dumps({"hash": a.hash.lower()}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        _out({"ok": False, "advisory": True, "enabled": True,
              "error": "外部查询 HTTP %s" % e.code}, 2)
    except Exception as e:  # noqa: BLE001
        _out({"ok": False, "advisory": True, "enabled": True,
              "error": "外部查询失败: %s" % e}, 2)
    try:
        result = json.loads(raw)
    except ValueError:
        result = {"raw": raw[:500]}
    _out({"ok": True, "advisory": True, "enabled": True, "external": True,
          "hash": a.hash.lower(), "result": result}, 0)


def main():
    """CLI 入口：子命令分派（取证台账 hash/record/check/verify/inspect/check-tree/query）。"""
    ap = argparse.ArgumentParser(description="三方物哈希取证与机检（离线，只本地计算）")
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("hash"); p.add_argument("path"); p.set_defaults(fn=cmd_hash)
    p = sub.add_parser("record"); p.add_argument("path"); p.add_argument("--id", required=True)
    p.add_argument("--source", default=""); p.add_argument("--note", default="")
    p.add_argument("--recorded-at", default="")
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("check"); p.add_argument("path"); p.add_argument("--id", required=True)
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("verify-ledger"); p.set_defaults(fn=cmd_verify_ledger)
    p = sub.add_parser("inspect"); p.add_argument("path"); p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("check-tree"); p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_check_tree)
    p = sub.add_parser("query"); p.add_argument("hash")
    p.add_argument("--external", action="store_true"); p.set_defaults(fn=cmd_query)

    a = ap.parse_args()
    if getattr(a, "recorded_at", None) == "":
        a.recorded_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    a.fn(a)


if __name__ == "__main__":
    main()
