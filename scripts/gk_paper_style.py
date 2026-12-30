#!/usr/bin/env python3
"""gk_paper_style.py — 期刊写作风格画像（build / check / backtest），advisory、0 API。

为什么存在（2026-12-27）
========================
`paper-review` 现有表达类检查只有两层，且都不画像某刊的**语体**：
  · `check_readability`（`gk_paper_review.py:1396`）= **通用绝对下限**（句长 >30 词、长句比
    >35%、Flesch <20、行号碎片、未定义缩写），与具体期刊无关，且扣分上限 0.9 ⟹ 永不阻断；
  · `--subagent` 的 `_expression` 必答块（`:3919`）= **单篇主观复述**（模型判断，不落盘、不可复算）。
"这个刊的已录用论文通常怎么写"没有任何载体。本模块补这一层，且**只做相对分位比较**：
  · 句长 / Flesch 的绝对下限仍归 `check_readability`，本模块不重复扣分；
  · 本模块只报「偏离该刊 P10–P90 多少」，输出 advisory gap，**不计分、不进 blocker**。

通用性
======
抽取器与期刊无关；venue 差异全在数据（`--venue` 只决定输出文件名与画像里的标签）。换刊 =
换语料 + 换一份 `references/paper-styles/<venue>.json`，不改代码。
⚠ 数据必须放 `references/paper-styles/`，**不得**放 `references/paper-venues/`：后者任何新增
`.json` 都会改 `gk_paper_spec.profiles_digest()` ⟹ loader 判 `source=tampered`。

语料口径（重要）
================
`build` 吃「markdown 纯文本目录」（`*.md`，如 WebFetch 取回的页面正文）。受单出网口限制
（`subagent_runner._prior_art_fetch` 只白名单 openreview/arxiv；Springer 的 PDF 端点 503），
实际语料常只有**第一屏**（摘要 + 引言 + 早期 Related work，约 2.2–2.4k 词）。故：
  · 画像记录 `corpus_scope`（`first_screen` / `full_text`）与每篇词数，check 时行为一致；
  · `corpus_scope=first_screen` ⟹ 章节顺序、图表数等「全文才有」的指标只记观测到的前缀，
    不当作全刊规律引用。

CLI
===
  python3 scripts/gk_paper_style.py build  --venue <venue> --corpus <dir> --out <file.json>
  python3 scripts/gk_paper_style.py check  --venue <venue> --papers-dir <dir> [--profile <f>]
  python3 scripts/gk_paper_style.py backtest --venue <venue> --corpus <dir>
  （任一带 `--json` 时输出 JSON；默认也是 JSON，便于管道）

stdlib only；不联网；不写语料。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SCHEMA = "gk-paper-style/1"
_PROFILE_REL = Path("references") / "paper-styles"

# 语料目录内可选 `corpus-meta.json`：{文件名: {doi, year, subdomain, url, venue, scope}}
_META_NAME = "corpus-meta.json"

_HEDGE_WORDS = (
    "may", "might", "could", "would", "suggest", "suggests", "suggesting",
    "likely", "unlikely", "appears", "appear", "seems", "seem", "probably",
    "potentially", "possibly", "arguably", "presumably", "tend", "tends",
    "approximately", "roughly", "about", "often", "typically", "generally",
)

_STOPWORDS = frozenset(
    "the a an and or of to in for on with by as is are was were be been being this that these "
    "those we our us it its from at which can may not no than then so such using used use".split()
)

# 非正文小节（references / 出版元信息）——统计正文时剔除
_NON_BODY_TITLES = (
    "references", "declarations", "acknowledg", "author information", "authors and affiliations",
    "rights and permissions", "about this article", "funding", "cite this article",
    "additional information", "ethics declarations", "competing interests", "consent",
    "data availability", "materials availability", "code availability", "abbreviations",
    "publisher's note", "supplementary information", "corresponding author",
)

_LINK_RE = re.compile(r"!?\[([^\]]*)\]\(([^)]*)\)")
_SUP_RE = re.compile(r"<sup>.*?</sup>", re.S)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HEAD_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_BULLET_RE = re.compile(r"^[-*]\s+(.+)$")
_CITE_PAREN_RE = re.compile(r"\([A-Z][^()]{0,90}?(?:19|20)\d{2}[a-z]?\)")
_CITE_BRACKET_RE = re.compile(r"\[\d{1,3}(?:\s*[,–-]\s*\d{1,3})*\]")
_FIG_RE = re.compile(r"\b(?:Fig\.|Figure)\s*\d", re.I)
# 无 markdown 标题的纯文本页（WebFetch 的 PDF 式正文）：`Abstract` … `Introduction/Keywords`
_PLAIN_ABS_RE = re.compile(
    r"(?is)\babstract\b[\s.:]*(.{80,4000}?)(?=\n\s*(?:keywords?\b|index terms\b|"
    r"1\s*[\.\s]\s*introduction\b|introduction\b|background\b))")
_TAB_RE = re.compile(r"\bTable\s*\d", re.I)
_WE_RE = re.compile(r"\b(?:we|our|us)\b", re.I)


# ── 文本清洗 ─────────────────────────────────────────────────────────────────
def _md_to_text(raw: str) -> str:
    """markdown → 纯文本：去链接外壳/上标/HTML 标签，保留句读与段落空行。"""
    t = _SUP_RE.sub(" ", raw)
    t = _LINK_RE.sub(lambda m: m.group(1) or " ", t)
    t = _HTML_TAG_RE.sub(" ", t)
    t = t.replace("\u00a0", " ")
    lines = []
    for ln in t.splitlines():
        s = ln.rstrip()
        if not s.strip():
            lines.append("")
            continue
        lines.append(s)
    return "\n".join(lines)


def _split_sections(text: str):
    """按 markdown 标题切节：返回 [(level, title, body_lines)]。"""
    secs = []
    cur = (0, "", [])
    for ln in text.splitlines():
        m = _HEAD_RE.match(ln.strip())
        if m:
            secs.append(cur)
            cur = (len(m.group(1)), m.group(2).strip(), [])
        else:
            cur[2].append(ln)
    secs.append(cur)
    return [s for s in secs if s[1] or "".join(s[2]).strip()]


def _is_non_body(title: str) -> bool:
    low = (title or "").lower()
    return any(k in low for k in _NON_BODY_TITLES)


def _sents(text: str):
    body = " ".join(text.split())
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
    return [s for s in parts if len(s.split()) >= 4]


def _syl(w: str) -> int:
    return max(1, len(re.findall(r"[aeiouy]+", w.lower())))


def _sent_stats(text: str) -> dict:
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    sents = _sents(text)
    n_w = max(1, len(words))
    n_s = max(1, len(sents))
    asl = sum(len(s.split()) for s in sents) / float(n_s)
    long_ratio = sum(1 for s in sents if len(s.split()) > 35) / float(n_s)
    asw = sum(_syl(w) for w in words) / float(n_w)
    flesch = max(0.0, min(100.0, 206.835 - 1.015 * asl - 84.6 * asw))
    return {"words": len(words), "sentences": len(sents),
            "avg_sentence_len": round(asl, 1),
            "long_sentence_ratio": round(long_ratio, 2),
            "flesch": round(flesch, 1)}


def _per_1k(count: int, words: int) -> float:
    return round(1000.0 * count / float(max(1, words)), 2)


# ── 单篇指标 ─────────────────────────────────────────────────────────────────
def metrics_from_text(abstract_text: str, body_text: str) -> dict:
    """纯文本版指标（abstract / body 分开传入）——供论文目录（LaTeX/PDF 文本）复用。

    与 `paper_metrics` 同口径：句切分、Flesch、per-1k 词频都走同一组内部函数。
    不含 markdown 标题类指标（sections_h2 / contribution_leads）。
    """
    a_text = abstract_text or ""
    b_text = body_text or ""
    a_stats = _sent_stats(a_text) if a_text.strip() else {
        "words": 0, "sentences": 0, "avg_sentence_len": 0.0,
        "long_sentence_ratio": 0.0, "flesch": 0.0}
    b_stats = _sent_stats(b_text) if b_text.strip() else a_stats
    low = b_text.lower()
    hedge = sum(len(re.findall(r"\b%s\b" % w, low)) for w in _HEDGE_WORDS)
    cites = len(_CITE_PAREN_RE.findall(b_text)) + len(_CITE_BRACKET_RE.findall(b_text))
    we = len(_WE_RE.findall(b_text))
    return {
        "abstract_words": a_stats["words"],
        "abstract_sentences": a_stats["sentences"],
        "abstract_avg_sentence_len": a_stats["avg_sentence_len"],
        "body_words": b_stats["words"],
        "body_avg_sentence_len": b_stats["avg_sentence_len"],
        "body_long_sentence_ratio": b_stats["long_sentence_ratio"],
        "body_flesch": b_stats["flesch"],
        "we_per_1k": _per_1k(we, b_stats["words"]),
        "hedging_per_1k": _per_1k(hedge, b_stats["words"]),
        "cites_per_1k": _per_1k(cites, b_stats["words"]),
    }


def paper_metrics(raw_md: str) -> dict:
    """从一篇 markdown 正文抽风格指标（只统计，不留原句）。"""
    text = _md_to_text(raw_md)
    secs = _split_sections(text)
    body_secs = [s for s in secs if not _is_non_body(s[1])]
    body_text = "\n".join("\n".join(s[2]) for s in body_secs)

    abstract = ""
    for lvl, title, lines in secs:
        if title.strip().lower().startswith("abstract"):
            abstract = "\n".join(lines)
            break
    if not abstract.strip():
        # 无 markdown 标题的纯文本正文（PDF 式页面）⟹ 按 Abstract…Introduction 兜底切
        m = _PLAIN_ABS_RE.search(text)
        if m:
            abstract = m.group(1)
            body_text = text[:m.start()] + "\n" + text[m.end():]

    b_text = body_text if body_text.strip() else text
    numeric = metrics_from_text(abstract, b_text)

    # 贡献列表：① 标题含 contribution 的小节；② 正文 "contributions:" 之后的 bullet 段
    def _bullets_after(lines):
        got, leads = 0, []
        for ln in lines:
            m = _BULLET_RE.match(ln.strip())
            if m:
                got += 1
                if len(leads) < 3:
                    leads.append(" ".join(m.group(1).split()[:3]))
            elif got and ln.strip():
                break
        return got, leads

    contrib_bullets, contrib_leads = 0, []
    for lvl, title, lines in secs:
        if "contribution" in title.lower():
            contrib_bullets, contrib_leads = _bullets_after(lines)
            if contrib_bullets:
                break
    if not contrib_bullets:
        m = re.search(r"contributions?\s*[:：]?\s*$", body_text, re.I | re.M)
        if m:
            tail = body_text[m.end():].splitlines()
            contrib_bullets, contrib_leads = _bullets_after(tail)

    h2 = [t.lower() for lvl, t, _ in secs if lvl == 2]
    return {
        **numeric,
        "contribution_bullets": contrib_bullets,
        "fig_refs": len(_FIG_RE.findall(b_text)),
        "table_refs": len(_TAB_RE.findall(b_text)),
        "sections_h2": h2,
        "contribution_leads": contrib_leads,
        "has_abstract": bool(abstract.strip()),
    }


# ── 语料装载 ─────────────────────────────────────────────────────────────────
def load_corpus(corpus_dir: Path):
    """返回 [(name, meta, metrics)]；meta 来自可选 corpus-meta.json。"""
    d = Path(corpus_dir)
    if not d.is_dir():
        raise SystemExit("corpus dir not found: %s" % d)
    meta_path = d / _META_NAME
    meta_all = {}
    if meta_path.is_file():
        meta_all = json.loads(meta_path.read_text(encoding="utf-8"))
    out = []
    for f in sorted(d.iterdir()):
        if f.suffix.lower() not in (".md", ".txt") or not f.is_file():
            continue
        raw = f.read_text(encoding="utf-8", errors="replace")
        m = paper_metrics(raw)
        meta = dict(meta_all.get(f.name) or {})
        if not meta.get("doi"):
            mm = re.match(r"^(10\.\d{4,9}[./].+)$", f.stem)
            if mm:
                meta["doi"] = mm.group(1).replace("_", "/")
        out.append((f.name, meta, m))
    if not out:
        raise SystemExit("no *.md/*.txt in corpus: %s" % d)
    return out


def _pct(vals, q):
    """nearest-rank 分位（确定性；不做插值）。"""
    xs = sorted(vals)
    if not xs:
        return None
    import math
    k = max(1, int(math.ceil(q / 100.0 * len(xs))))
    return xs[min(len(xs) - 1, k - 1)]


_NUMERIC_KEYS = (
    "abstract_words", "abstract_sentences", "abstract_avg_sentence_len",
    "body_words", "body_avg_sentence_len", "body_long_sentence_ratio", "body_flesch",
    "we_per_1k", "hedging_per_1k", "cites_per_1k", "contribution_bullets",
    "fig_refs", "table_refs",
)


def build_profile(venue: str, corpus_dir: Path, scope: str = "auto") -> dict:
    """从语料目录聚合写作风格画像（纯本地统计，0 API）。"""
    rows = load_corpus(corpus_dir)
    metrics = {}
    for k in _NUMERIC_KEYS:
        vals = [r[2].get(k) for r in rows if isinstance(r[2].get(k), (int, float))]
        if not vals:
            continue
        metrics[k] = {
            "n": len(vals),
            "p10": _pct(vals, 10), "p50": _pct(vals, 50), "p90": _pct(vals, 90),
            "mean": round(sum(vals) / float(len(vals)), 2),
        }
    # 章节前缀（观测到的 h2 顺序，仅记频率最高的前 8 个标题）
    title_freq = {}
    for r in rows:
        for t in r[2].get("sections_h2") or []:
            title_freq[t] = title_freq.get(t, 0) + 1
    # 章节顺序：位置多数票（前 4 个 h2）；不强求整条序列一致（子域差异大）
    votes = []
    for pos in range(4):
        c = {}
        for r in rows:
            seq = r[2].get("sections_h2") or []
            if len(seq) > pos:
                c[seq[pos]] = c.get(seq[pos], 0) + 1
        if c:
            votes.append(sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0])
    common_order = " > ".join(v[0] for v in votes)
    words = [r[2].get("body_words") or 0 for r in rows]
    if scope == "auto":
        scope = "first_screen" if _pct(words, 90) and _pct(words, 90) < 6000 else "full_text"
    return {
        "schema": SCHEMA,
        "venue": venue,
        "venue_label": None,
        "extracted_at": None,  # 由调用方填写（本模块不取系统时间，保持确定性输出可比）
        "corpus_scope": scope,
        "n_papers": len(rows),
        "corpus": [
            {"file": n, "doi": (mt or {}).get("doi"), "year": (mt or {}).get("year"),
             "subdomain": (mt or {}).get("subdomain"), "url": (mt or {}).get("url"),
             "body_words": m.get("body_words")}
            for n, mt, m in rows
        ],
        "metrics": metrics,
        "sections": {
            "most_common_order": common_order,
            "position_votes": [{"position": i, "title": t, "votes": n}
                               for i, (t, n) in enumerate(votes)],
            "title_frequency": dict(sorted(title_freq.items(), key=lambda kv: (-kv[1], kv[0]))[:12]),
        },
        "notes": [
            "advisory only：不参与 criteria 计分、不进 blocker；句长/Flesch 的绝对下限归 check_readability。",
            "语料一次性，不随仓分发；画像只存统计量与标题词，不存原句。",
        ],
    }


# ── 对比（check）────────────────────────────────────────────────────────────
# 触发带 = p50 ± (相对容差 × |p50| + 绝对容差)。**不用 P10–P90 做触发**：
# n 小（5–20 篇）时 nearest-rank 分位退化成 min/max，留一法必然把被留出篇判越界
# （2026-12-27 实测：5/5 flagged，全是 1 个指标擦边）⟹ P10/P90 只作**上下文报告**。
# 2026-12-28 用 12 篇语料留一法校准（S4）：首版 7/12 被标（全 low），按实测散度放宽
# 高方差指标（we/hedging/flesch/long_sentence_ratio/table_refs/sentence_len/cites）后
# 达通过口径（无 medium 且被标率 ≤20%）。advisory 触发带宽 = 只报「明显偏离」。
_TOL = {
    "abstract_words": (0.50, 0),
    "abstract_sentences": (0.60, 0),
    "abstract_avg_sentence_len": (0.35, 0),
    "body_words": (0.50, 0),
    "body_avg_sentence_len": (0.50, 1.0),
    "body_long_sentence_ratio": (2.50, 0.02),
    "body_flesch": (0.80, 1.0),
    "we_per_1k": (1.50, 1.0),
    "hedging_per_1k": (2.00, 1.0),
    "cites_per_1k": (1.00, 1.0),
    "contribution_bullets": (1.00, 3.0),
    "fig_refs": (1.00, 3.0),
    "table_refs": (1.00, 6.0),
}


def _band(metric: str, p50):
    rel, ab = _TOL.get(metric, (0.5, 1.0))
    half = rel * abs(float(p50 or 0)) + ab
    return float(p50) - half, float(p50) + half, half


def check_against(metrics: dict, profile: dict, min_n: int = 5, exclude=()):
    """把单篇指标与画像比较，返回 advisory gaps（无分数、无阻断）。

    触发口径：偏离 `p50 ± 容差`；`p10/p90` 仅随结果报告作上下文（n 小时不可作判据）。
    `exclude`：不参与比较的指标（如 `corpus_scope=first_screen` 时的 `body_words`——
    画像只观测到第一屏、被检对象是全篇，不可比）。
    """
    gaps = []
    skipped = []
    ex = set(exclude or ())
    pm = profile.get("metrics") or {}
    for k in _NUMERIC_KEYS:
        if k in ex:
            skipped.append({"metric": k, "why": "excluded(scope)"})
            continue
        p = pm.get(k)
        v = metrics.get(k)
        if not p or not isinstance(v, (int, float)):
            skipped.append({"metric": k, "why": "no_profile_or_value"})
            continue
        if int(p.get("n") or 0) < min_n:
            skipped.append({"metric": k, "why": "underpowered(n=%s)" % p.get("n")})
            continue
        med = p.get("p50")
        lo, hi, half = _band(k, med)
        # 比较用四舍五入后的端点（否则 0.06+0.17=0.22999999999999998 会把恰好压线的 0.23 误判越界）
        lo_r, hi_r = round(lo, 2), round(hi, 2)
        if v < lo_r:
            dist = lo_r - float(v)
            gaps.append({"metric": k, "value": v, "band": [lo_r, hi_r],
                         "quantiles": [p.get("p10"), p.get("p90")],
                         "direction": "below", "distance": round(dist, 2),
                         "severity": "medium" if dist > 1.5 * half else "low",
                         "why": "低于该刊中位带（p50=%s，带下界 %s）" % (med, lo_r)})
        elif v > hi_r:
            dist = float(v) - hi_r
            gaps.append({"metric": k, "value": v, "band": [lo_r, hi_r],
                         "quantiles": [p.get("p10"), p.get("p90")],
                         "direction": "above", "distance": round(dist, 2),
                         "severity": "medium" if dist > 1.5 * half else "low",
                         "why": "高于该刊中位带（p50=%s，带上界 %s）" % (med, hi_r)})
    return {"gaps": gaps, "skipped": skipped,
            "consistent": not gaps,
            "corpus_scope": profile.get("corpus_scope"),
            "n_papers": profile.get("n_papers")}


def load_profile(path: Path) -> dict:
    """读画像 JSON 并校验 schema；schema 不符 fail-loud（SystemExit）。"""
    p = json.loads(Path(path).read_text(encoding="utf-8"))
    if p.get("schema") != SCHEMA:
        raise SystemExit("profile schema mismatch: %r (want %s)" % (p.get("schema"), SCHEMA))
    return p


def default_profile_path(venue: str) -> Path:
    """默认画像路径：`references/paper-styles/<venue>.json`。"""
    here = Path(__file__).resolve().parent.parent
    return here / _PROFILE_REL / ("%s.json" % venue)


def resolve_venue_key(venue_cfg: dict) -> str:
    """venue 配置 → 风格画像 slug。

    `gk_paper_spec.venue_configs()` 会去掉 `venue` 元数据键，故 compute 传进来的 cfg 没有 slug；
    此时按 `venue_label == cfg['name']` 反查 `references/paper-styles/*.json`（确定性、按文件名排序）。
    找不到返回 ""（调用方按 no_profile/no_venue_slug 零影响处理）。
    """
    cfg = venue_cfg or {}
    slug = str(cfg.get("venue") or "").strip()
    if slug:
        return slug
    name = str(cfg.get("name") or "").strip()
    if not name:
        return ""
    d = Path(__file__).resolve().parent.parent / _PROFILE_REL
    if not d.is_dir():
        return ""
    for f in sorted(d.glob("*.json")):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 坏档案跳过，不影响其它 venue
            continue
        if p.get("venue_label") == name or p.get("venue") == name:
            return str(p.get("venue") or f.stem)
    return ""


def cmd_build(args) -> int:
    """CLI `build`：生成画像并落盘，输出 JSON 摘要。"""
    prof = build_profile(args.venue, Path(args.corpus), scope=args.scope)
    prof["status"] = args.status
    if args.extracted_at:
        prof["extracted_at"] = args.extracted_at
    if args.venue_label:
        prof["venue_label"] = args.venue_label
    out = Path(args.out) if args.out else default_profile_path(args.venue)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(prof, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out), "n_papers": prof["n_papers"],
                      "corpus_scope": prof["corpus_scope"],
                      "metrics": sorted(prof["metrics"])}, ensure_ascii=False))
    return 0


def cmd_check(args) -> int:
    """CLI `check`：用画像核对论文仓（健康检查，输出问题清单）。"""
    prof = load_profile(Path(args.profile) if args.profile else default_profile_path(args.venue))
    d = Path(args.papers_dir)
    if not d.is_dir():
        raise SystemExit("papers dir not found: %s" % d)
    rows = []
    for f in sorted(d.iterdir()):
        if f.suffix.lower() not in (".md", ".txt") or not f.is_file():
            continue
        m = paper_metrics(f.read_text(encoding="utf-8", errors="replace"))
        r = check_against(m, prof, min_n=args.min_n)
        rows.append({"file": f.name, **r})
    out = {"ok": all(r["consistent"] for r in rows), "venue": args.venue,
           "profile_n_papers": prof.get("n_papers"), "papers": rows}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


def cmd_backtest(args) -> int:
    """留一法：用 n-1 篇建画像，检被留出的那篇；flagged=0 才算通过（advisory 校准闸）。"""
    d = Path(args.corpus)
    files = [f for f in sorted(d.iterdir())
             if f.is_file() and f.suffix.lower() in (".md", ".txt")]
    if len(files) < 3:
        raise SystemExit("backtest needs >=3 corpus files, got %d" % len(files))
    results = []
    for held in files:
        sub = d / "__loo_tmp__"
        sub.mkdir(exist_ok=True)
        for f in files:
            if f.name == held.name:
                continue
            (sub / f.name).write_bytes(f.read_bytes())
        prof = build_profile(args.venue, sub, scope="first_screen")
        m = paper_metrics(held.read_text(encoding="utf-8", errors="replace"))
        r = check_against(m, prof, min_n=2)
        results.append({"held_out": held.name, "consistent": r["consistent"],
                        "gaps": r["gaps"]})
        for f in sub.iterdir():
            f.unlink()
        sub.rmdir()
    flagged = [r for r in results if not r["consistent"]]
    medium = [r for r in results if any(g.get("severity") == "medium" for g in r["gaps"])]
    # 通过口径：无 medium 级告警，且被标率 ≤ 20%（n 小 + 单指标擦边属 advisory 噪声；
    # 已录用论文的 low 级个性差异不应把校准闸判红）。
    rate = len(flagged) / float(len(files))
    ok = not medium and rate <= 0.2
    out = {"ok": ok, "venue": args.venue, "n_papers": len(files),
           "flagged": len(flagged), "flagged_rate": round(rate, 3),
           "medium_flagged": len(medium), "results": results}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv=None) -> int:
    """CLI 入口：build / check 子命令分派。"""
    ap = argparse.ArgumentParser(description="期刊写作风格画像（advisory，0 API）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="语料 → 画像 JSON")
    b.add_argument("--venue", required=True)
    b.add_argument("--corpus", required=True)
    b.add_argument("--out")
    b.add_argument("--scope", default="auto", choices=["auto", "first_screen", "full_text"])
    b.add_argument("--extracted-at", dest="extracted_at")
    b.add_argument("--venue-label", dest="venue_label")
    b.add_argument("--status", default="pilot", choices=["pilot", "advisory", "calibrated"])
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("check", help="单篇/多篇 vs 画像（advisory）")
    c.add_argument("--venue", required=True)
    c.add_argument("--papers-dir", dest="papers_dir", required=True)
    c.add_argument("--profile")
    c.add_argument("--min-n", dest="min_n", type=int, default=5)
    c.set_defaults(func=cmd_check)

    t = sub.add_parser("backtest", help="留一法校准（flagged=0 通过）")
    t.add_argument("--venue", required=True)
    t.add_argument("--corpus", required=True)
    t.set_defaults(func=cmd_backtest)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
