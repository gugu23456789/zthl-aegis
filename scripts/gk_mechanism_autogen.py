#!/usr/bin/env python3
"""gk_mechanism_autogen.py — 机制正本自动吸收/扩展（2026-12-23，3 会话并发）。

病象
====
多会话并发时，新增 `scripts/gk_*.py` 需要手工改 `references/mechanism-registry.json`、
找不到归属还要手工开新正本/新节；合并闸 `_sync_mech_docs` 只会刷新已登记条目的事实块，
遇未登记新脚本直接 `MECH_DOCS_SYNC_FAILED` —— 3 个会话同时跑时全靠手工推进。

职责（**只在合并队列锁内执行**；会话 worktree 不写正本，避免并行覆盖）
====================================================================
1. 检测未登记的 `scripts/gk_*.py`（相对 registry entrypoints / waivers 的差集）。
2. 五级处置（从高置信到自动扩展）：
   a. 脚本头显式声明 `# GK-MECH: id=<id> [doc=references/x.md] [class=<slug>]` → 按声明吸收/建机制；
   b. 唯一 first-token 家族 或 ≥2 token 前缀命中已有机制 → **吸收**为该机制 entrypoint/test/cli；
   c. 命中 `classes[].keywords` → 在最接近类正本末尾**扩展**一节（新机制 origin=auto）；
   d. 无类匹配 → **新建类正本** `references/<slug>.md` 并登记 classes；
   e. 声明冲突/声明文档缺失 → **fail-loud**（不猜、不静默）。
3. 本脚本只改 `mechanism-registry.json` 与类正本（追加节 + 模块索引行 + 文件地图）；
   `GK-MECH` 块填充交给 `gk_mechanism_docs.py --write`，README / FILES / 索引由合并闸
   后续重生成器统一收口。

用法: python3 scripts/gk_mechanism_autogen.py [--repo <skill_dir>] [--json] [--dry-run]
输出: stdout JSON {"ok":true,"absorbed":[...],"expanded":[...],"created_docs":[...],"changed":[...]}
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_REGISTRY = "references/mechanism-registry.json"
_META_RX = re.compile(
    r"GK-MECH:\s*id=([A-Za-z0-9._-]+)"
    r"(?:[^\n]*?doc=([A-Za-z0-9_./-]+\.md))?"
    r"(?:[^\n]*?class=([A-Za-z0-9._-]+))?",
    re.I)
_BLOCK_START = "<!-- GK-MECH:START id=%s（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->"
_BLOCK_END = "<!-- GK-MECH:END id=%s -->"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _load_registry(sd: Path) -> dict:
    d = json.loads(_read(sd / _REGISTRY))
    if not isinstance(d, dict) or not isinstance(d.get("mechanisms"), list):
        raise ValueError("%s 缺 mechanisms 列表" % _REGISTRY)
    return d


def _tokens(stem: str) -> list:
    return [t for t in re.split(r"[_\-]+", stem.lower()) if t]


def _stem_of(rel: str) -> str:
    name = Path(rel).stem
    return name[3:] if name.startswith("gk_") else name


def _covered(reg: dict) -> tuple:
    covered = {str(e) for m in reg.get("mechanisms") or [] for e in (m.get("entrypoints") or [])}
    pats = [str(w.get("pattern") or "") for w in
            ((reg.get("coverage") or {}).get("waivers") or []) if isinstance(w, dict)]
    return covered, pats


def _unregistered(sd: Path, reg: dict) -> list:
    covered, pats = _covered(reg)
    out = []
    for p in sorted((sd / "scripts").glob("gk_*.py")):
        rel = "scripts/" + p.name
        if rel in covered or any(fnmatch.fnmatchcase(rel, pat) for pat in pats):
            continue
        out.append(rel)
    return out


def _git_staged_added(sd: Path) -> list:
    """合并进行中：暂存区相对 HEAD 新增的 `scripts/gk_*.py`（未进 HEAD 的新脚本）。"""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(sd), "diff", "--cached", "--name-only",
                            "--diff-filter=A", "--", "scripts/gk_*.py"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]


def _in_git(sd: Path) -> bool:
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(sd), "rev-parse", "--git-dir"],
                           capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _parse_meta(text: str) -> dict:
    """只认**注释行**（`# GK-MECH: id=... [doc=...] [class=...]`）；不扫 docstring 正文，防误命中。"""
    for line in text.splitlines()[:120]:
        s = line.strip()
        if not s.startswith("#"):
            continue
        m = _META_RX.search(s)
        if not m:
            continue
        doc = (m.group(2) or "").strip()
        if not doc:
            dm = re.search(r"doc=([A-Za-z0-9_./-]+\.md)", s, re.I)
            doc = dm.group(1) if dm else ""
        cls = (m.group(3) or "").strip()
        if not cls:
            cm = re.search(r"class=([A-Za-z0-9._-]+)", s, re.I)
            cls = cm.group(1) if cm else ""
        return {"id": m.group(1), "doc": doc, "class": cls}
    return {}


def _docstring_first_line(text: str) -> str:
    try:
        import ast
        mod = ast.parse(text)
        doc = ast.get_docstring(mod) or ""
    except SyntaxError:
        doc = ""
    if not doc:
        m = re.search(r'"""([\s\S]{0,400})', text)
        doc = m.group(1) if m else ""
    for line in doc.splitlines():
        s = line.strip()
        if s:
            return s
    return ""


def _clean_title(line: str, stem: str) -> str:
    s = re.sub(r"^gk_[A-Za-z0-9_]+\.py\s*[—–-]\s*", "", (line or "").strip())
    s = re.sub(r"\s+", " ", s).replace("|", "｜").replace("<", "＜").replace(">", "＞")
    return (s or stem.replace("_", " "))[:90]


def _summary(text: str, stem: str) -> str:
    line = _docstring_first_line(text)
    s = re.sub(r"\s+", " ", line).replace("|", "｜").replace("<", "＜").replace(">", "＞")
    return (s or ("`scripts/gk_%s.py`（自动登记，待补说明）" % stem))[:300]


def _find_tests(sd: Path, rel: str) -> list:
    stem = _stem_of(rel)
    pats = ["scripts/test_gk_%s.py" % stem, "scripts/test_%s.py" % stem,
            "scripts/test_gk_%s_*.py" % stem, "scripts/test_*_%s.py" % stem]
    out = []
    for pat in pats:
        for p in sorted(sd.glob(pat)):
            r = p.relative_to(sd).as_posix()
            if r not in out:
                out.append(r)
    return out


def _detect_cli(sd: Path, rel: str) -> list:
    p = sd / "gatekeeper-cli.sh"
    if not p.is_file():
        return []
    text = _read(p)
    base = Path(rel).name
    out = []
    for m in re.finditer(r'^_CMD_REG\[([^\]]+)\]="(cmd_[A-Za-z0-9_]+)\|', text, re.M):
        key, fn = m.group(1), m.group(2)
        fm = re.search(r"^%s\(\)\s*\{(.*?)^\}" % re.escape(fn), text, re.M | re.S)
        if fm and base in fm.group(1):
            out.append(key)
    return sorted(set(out))


def _family_hit(stem: str, reg: dict):
    """高置信吸收判据：唯一 first-token 家族 或 ≥2 token 前缀唯一最佳。返回机制 id 或 None。"""
    toks = _tokens(stem)
    if not toks:
        return None
    first_map, prefix_best = {}, {}
    for m in reg.get("mechanisms") or []:
        mid = str(m.get("id") or "")
        for e in m.get("entrypoints") or []:
            et = _tokens(_stem_of(str(e)))
            if not et:
                continue
            first_map.setdefault(et[0], set()).add(mid)
            n = 0
            while n < min(len(toks), len(et)) and toks[n] == et[n]:
                n += 1
            if n >= 2:
                prefix_best[mid] = max(prefix_best.get(mid, 0), n)
    if toks[0] in first_map and len(first_map[toks[0]]) == 1:
        return next(iter(first_map[toks[0]]))
    if prefix_best:
        top = max(prefix_best.values())
        ids = [k for k, v in prefix_best.items() if v == top]
        if len(ids) == 1:
            return ids[0]
    return None


def _pick_class(sd: Path, reg: dict, stem: str, summary: str, text: str) -> tuple:
    """返回 (doc_rel, class_info, is_new_class)。无关键词命中 → 新建类正本（自动扩展）。"""
    classes = [c for c in (reg.get("classes") or []) if isinstance(c, dict)]
    hay = (stem + " " + summary).lower()
    stoks = set(_tokens(stem))
    best, best_score = None, 0
    for c in classes:
        score = 0
        for kw in c.get("keywords") or []:
            k = str(kw).lower()
            if not k:
                continue
            if k in stoks:
                score += 2
            elif k in hay:
                score += 1
        if score > best_score:
            best, best_score = c, score
    if best and best.get("doc") and (sd / best["doc"]).is_file():
        return best["doc"], best, False
    slug = "-".join(_tokens(stem)[:1]) or "misc"
    doc_rel = "references/%s.md" % slug
    if (sd / doc_rel).exists():          # 防撞既有文档：自动建类文档给唯一名（不覆写/不误挂）
        n = 2
        while (sd / ("references/%s-auto%d.md" % (slug, n))).exists():
            n += 1
        doc_rel = "references/%s-auto%d.md" % (slug, n)
    title = _clean_title(_docstring_first_line(text) or slug, stem)
    return doc_rel, {"doc": doc_rel, "title": title, "keywords": _tokens(stem)[:1]}, True


def _unique_id(base: str, reg: dict) -> str:
    ids = {str(m.get("id") or "") for m in reg.get("mechanisms") or []}
    if base not in ids:
        return base
    n = 2
    while "%s-auto%d" % (base, n) in ids:
        n += 1
    return "%s-auto%d" % (base, n)


def _insert_index_row(text: str, row: str) -> str:
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.strip().startswith("## 0."))
    except StopIteration:
        return text
    last_row = None
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            break
        if lines[i].startswith("| §"):
            last_row = i
    if last_row is None:
        return text
    lines.insert(last_row + 1, row)
    return "\n".join(lines)


def _section_markdown(n: int, title: str, summary: str, mid: str) -> str:
    return ("## %d. %s\n\n%s\n\n%s\n%s\n" %
            (n, title, summary, _BLOCK_START % mid, _BLOCK_END % mid))


def _next_section_no(text: str) -> int:
    nums = [int(m.group(1)) for m in re.finditer(r"(?m)^##\s+(\d+)\.", text)]
    return (max(nums) + 1) if nums else 1


def _append_section(sd: Path, doc_rel: str, mech: dict, summary: str) -> bool:
    """在类正本末尾追加机制节 + 模块索引行；已有该 id 标记则不重复。"""
    p = sd / doc_rel
    if not p.is_file():
        return False
    text = _read(p)
    mid = str(mech.get("id") or "")
    if re.search(r"GK-MECH:START id=%s(?:（|\s|$)" % re.escape(mid), text):
        return False
    n = _next_section_no(text)
    title = str(mech.get("title") or mid)
    text = text.rstrip() + "\n\n" + _section_markdown(n, title, summary, mid)
    text = _insert_index_row(text, "| §%d | %s | `%s` |" % (n, title, mid))
    p.write_text(text.rstrip() + "\n", encoding="utf-8")
    return True


def _create_class_doc(sd: Path, doc_rel: str, class_title: str, mech: dict, summary: str) -> bool:
    p = sd / doc_rel
    if p.is_file():
        return _append_section(sd, doc_rel, mech, summary)
    title = _clean_title(class_title, str(mech.get("id") or "misc"))
    mid = str(mech.get("id") or "")
    doc = [
        "# " + title, "",
        "<!-- DOC-META",
        "title: " + title,
        "type: reference",
        "owner: spz-gatekeeper-r-sequence",
        "status: public",
        "updated: " + date.today().isoformat(),
        "-->", "",
        "> 本类正本由 `scripts/gk_mechanism_autogen.py` 自动建立（origin=auto），"
        "请 owner 后续补一段定位综述；每节尾 `GK-MECH` 块由 "
        "`scripts/gk_mechanism_docs.py` 生成。", "",
        "## 0. 模块索引", "",
        "| 章节 | 模块 | 机制 id |", "|:--|:--|:--|",
        "| §1 | %s | `%s` |" % (mech.get("title") or title, mid), "",
        "## 1. %s" % (mech.get("title") or title), "",
        summary, "",
        _BLOCK_START % mid, _BLOCK_END % mid, "",
    ]
    p.write_text("\n".join(doc), encoding="utf-8")
    return True


def _update_file_map(sd: Path, doc_rel: str) -> bool:
    p = sd / "references" / "architecture-overview.md"
    if not p.is_file():
        return False
    text = _read(p)
    base = Path(doc_rel).name
    if base in text:
        return False
    try:
        s = text.index("├── references/")
        e = text.index("├── monitor-schemas/")
    except ValueError:
        return False
    lines = text[s:e].splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("│   └── "):
            lines[i] = "│   ├── " + lines[i][len("│   └── "):]
            break
    lines.append("│   └── %s      # 自动建立的类正本（机制正本）" % base)
    p.write_text(text[:s] + "\n".join(lines) + "\n" + text[e:], encoding="utf-8")
    return True


def _add_to_mech(mech: dict, rel: str, tests: list, cli: list) -> bool:
    changed = False
    eps = mech.setdefault("entrypoints", [])
    if rel not in eps:
        eps.append(rel)
        changed = True
    ts = mech.setdefault("tests", [])
    for t in tests:
        if t not in ts:
            ts.append(t)
            changed = True
    cs = mech.setdefault("cli", [])
    for c in cli:
        if c not in cs:
            cs.append(c)
            changed = True
    return changed


def autogen(skill_dir=None, *, dry_run: bool = False, scope: str = "auto") -> dict:
    sd = Path(skill_dir) if skill_dir else ROOT
    res = {"ok": True, "absorbed": [], "expanded": [], "created_docs": [],
           "changed": [], "issues": []}
    try:
        reg = _load_registry(sd)
    except (OSError, ValueError) as e:
        return {"ok": False, "absorbed": [], "expanded": [], "created_docs": [],
                "changed": [], "issues": ["登记表不可用：%s: %s" % (type(e).__name__, e)]}
    unreg = _unregistered(sd, reg)
    # 范围：auto = git 仓只处理**暂存区新增**（合并态；存量未登记脚本不在自动面，防一次性扩写历史债）；
    #       非 git（单测夹具/导出目录）= 全部未登记；staged/all 显式指定。
    if scope != "all":
        if scope == "staged" or (scope == "auto" and _in_git(sd)):
            staged = set(_git_staged_added(sd))
            unreg = [x for x in unreg if x in staged]
    if not unreg:
        return res
    changed_docs = []
    registry_dirty = False
    snapshots = {}

    def _snap(path: Path):
        """失败回滚快照：首次触及文件时记原文（None = 新建文件，回滚时删）。"""
        key = str(path)
        if key not in snapshots and not dry_run:
            snapshots[key] = path.read_text(encoding="utf-8") if path.is_file() else None

    def _add_changed(rel):
        if rel not in res["changed"]:
            res["changed"].append(rel)

    for rel in unreg:
        p = sd / rel
        text = _read(p)
        stem = _stem_of(rel)
        meta = _parse_meta(text)
        summary = _summary(text, stem)
        title = _clean_title(_docstring_first_line(text), stem)
        tests = _find_tests(sd, rel)
        cli = _detect_cli(sd, rel)
        mechs = reg["mechanisms"]
        mid = None
        expand = False
        doc_rel = ""
        class_info = None
        is_new_class = False

        if meta.get("id"):
            existing = next((m for m in mechs if str(m.get("id")) == meta["id"]), None)
            if existing is not None:
                if meta.get("doc") and meta["doc"] != existing.get("doc"):
                    res["issues"].append("[%s] 显式 doc=%s 与既有机制 %s 的正本 %s 冲突"
                                         % (rel, meta["doc"], meta["id"], existing.get("doc")))
                    continue
                if _add_to_mech(existing, rel, tests, cli):
                    registry_dirty = True
                    res["absorbed"].append({"script": rel, "id": existing["id"], "via": "explicit"})
                continue
            doc_rel = meta.get("doc") or ""
            if doc_rel:
                if not (sd / doc_rel).is_file():
                    res["issues"].append("[%s] 显式 doc 不存在：%s" % (rel, doc_rel))
                    continue
            elif meta.get("class"):
                ref = meta["class"]
                cand_doc = ref if ref.endswith(".md") else "references/%s.md" % ref
                cls = next((c for c in (reg.get("classes") or [])
                            if c.get("doc") == cand_doc
                            or Path(str(c.get("doc") or "")).stem == ref), None)
                if cls:
                    doc_rel = str(cls.get("doc") or cand_doc)
                    class_info = cls
                    is_new_class = not (sd / doc_rel).is_file()
                elif (sd / cand_doc).is_file():
                    doc_rel = cand_doc
                else:
                    doc_rel = cand_doc
                    class_info = {"doc": cand_doc, "title": title, "keywords": []}
                    is_new_class = True
            else:
                doc_rel, class_info, is_new_class = _pick_class(sd, reg, stem, summary, text)
            mid = meta["id"]
            expand = True
        else:
            hit = _family_hit(stem, reg)
            if hit:
                existing = next((m for m in mechs if str(m.get("id")) == hit), None)
                if existing is not None and _add_to_mech(existing, rel, tests, cli):
                    registry_dirty = True
                    res["absorbed"].append({"script": rel, "id": hit, "via": "family"})
                continue
            doc_rel, class_info, is_new_class = _pick_class(sd, reg, stem, summary, text)
            mid = _unique_id("-".join(_tokens(stem)), reg)
            expand = True

        if not expand or not mid:
            continue
        mech = {"id": mid, "title": title, "doc": doc_rel,
                "entrypoints": [rel], "cli": cli, "tests": tests, "origin": "auto"}
        if is_new_class:
            res["created_docs"].append(doc_rel)
            if dry_run:
                pass
            else:
                _snap(sd / doc_rel)
                _snap(sd / "references" / "architecture-overview.md")
                _create_class_doc(sd, doc_rel, (class_info or {}).get("title") or title, mech, summary)
                reg.setdefault("classes", []).append({
                    "doc": doc_rel,
                    "title": (class_info or {}).get("title") or title,
                    "keywords": (class_info or {}).get("keywords") or _tokens(stem)[:1]})
                _update_file_map(sd, doc_rel)
                if doc_rel not in changed_docs:
                    changed_docs.append(doc_rel)
                _add_changed(doc_rel)
        else:
            if dry_run:
                changed_docs.append(doc_rel)
            else:
                _snap(sd / doc_rel)
                if _append_section(sd, doc_rel, mech, summary):
                    changed_docs.append(doc_rel)
                    _add_changed(doc_rel)
        mechs.append(mech)
        registry_dirty = True
        res["expanded"].append({"script": rel, "id": mid, "doc": doc_rel,
                                "new_class": bool(is_new_class)})

    if registry_dirty:
        _add_changed(_REGISTRY)
    for d in changed_docs:
        _add_changed(d)
    if res["issues"]:
        # fail-loud 且**无部分写入**：回滚本轮已触及的文件（新建文件删除），保持 registry 原样
        for key, old in snapshots.items():
            p = Path(key)
            try:
                if old is None:
                    if p.is_file():
                        p.unlink()
                else:
                    p.write_text(old, encoding="utf-8")
            except OSError:
                pass
        res.update({"ok": False, "absorbed": [], "expanded": [],
                    "created_docs": [], "changed": []})
        return res
    if registry_dirty and not dry_run:
        (sd / _REGISTRY).write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_mechanism_autogen.py")
    ap.add_argument("--repo", default="", help="技能仓路径（缺省 = 脚本所在仓）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--staged", action="store_true", help="只处理暂存区新增脚本（合并态）")
    ap.add_argument("--all", action="store_true", help="处理全部未登记脚本（存量清理，显式）")
    ns = ap.parse_args(argv)
    scope = "all" if ns.all else ("staged" if ns.staged else "auto")
    try:
        out = autogen(ns.repo or None, dry_run=ns.dry_run, scope=scope)
    except (OSError, ValueError) as e:
        out = {"ok": False, "absorbed": [], "expanded": [], "created_docs": [],
               "changed": [], "issues": ["%s: %s" % (type(e).__name__, e)]}
    if ns.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for i in out.get("issues") or []:
            print("FAIL " + i)
        print("AUTOGEN %s absorbed=%d expanded=%d created_docs=%d" %
              ("OK" if out.get("ok") else "NOT OK", len(out.get("absorbed") or []),
               len(out.get("expanded") or []), len(out.get("created_docs") or [])))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
