#!/usr/bin/env python3
"""gk_paper_review_variance.py — 审稿方差小样本探测（C2 数据筛选，2026-12-17）。

为什么要有这个脚本
==================
论文线 C2 想回答：同一篇稿子的多次评审分歧有多大？AC 决策与均分是什么关系？
本脚本只做**小样本可行性探测**：从 OpenReview 公开检索端点拉少量评审，按稿聚合，
给出同稿评分方差 / 标准差 / 极差，以及均分对录用决策的区分度（AUC）。

数据通道边界（必须随结果一起报）
================================
- OpenReview 的 `/notes`、`/forum` 等完整接口现在被 Cloudflare Turnstile 拦住
  （返回 403 ChallengeRequiredError）；未登录时只有 `/notes/search` 与 `/groups` 可读。
- 因此样本来自 `notes/search?term=<常用词>&group=<venue>&source=reply` 的分页结果，
  是**按检索相关度排序的便利样本**，不是会场的概率抽样；只包含被检索命中并返回的
  reply，且一个稿子只有在样本里出现 >=2 条 Official_Review 时才进入方差统计。
- 结论只能当 C2 的可行性筛查 / 量级参考，不能当最终流行率或因果结论；决策字段来自
  `forumContent.venueid`（`Rejected_Submission` / `Withdrawn_Submission` / `Desk_Rejected_Submission`）
  与 venue track 字符串（oral/spotlight/poster/notable 等）快照，随会场更新可能变化。
- 出网复用受治出网口 `subagent_runner._prior_art_fetch`（域名白名单 + 禁重定向 + egress 留痕）；
  测试通过注入 `fetch_json`，不触网。

用法
====
  python scripts/gk_paper_review_variance.py \
      --venue ICLR.cc/2024/Conference --venue NeurIPS.cc/2024/Conference \
      --term the --limit 200 --max-pages 5 [--out <dir>] [--cache-dir <dir>] [--json]
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))

_API_BASE = "https://api2.openreview.net/notes/search"
_SCHEMA = "gk.paper.review_variance.v1"

_ACCEPT_TOKENS = (
    "oral", "spotlight", "poster", "notable", "accept", "highlight",
    "top-", "top ", "distinguished",
)
_REJECT_TOKENS = ("reject", "desk reject", "withdraw")


def _val(content: dict, key: str):
    """OpenReview note content 取值（v2 形如 {"value": ...}）。"""
    v = (content or {}).get(key)
    if isinstance(v, dict) and "value" in v:
        return v.get("value")
    return v


def parse_number(value):
    """评分/置信度 → float；兼容 '6: marginally above...' 与纯数字 6/6.0。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", value)
    return float(m.group(1)) if m else None


def classify_decision(venue, venue_id="") -> str:
    """判录用/拒稿/撤稿/未知。优先用 forumContent.venueid（OpenReview 显式标
    `.../Rejected_Submission` / `.../Withdrawn_Submission` / `.../Desk_Rejected_Submission`），
    再用 venue track 字符串（oral/spotlight/poster/notable 等）兜底。"""
    vid = str(venue_id or "").strip().lower()
    if vid:
        if "reject" in vid:
            return "reject"
        if "withdraw" in vid:
            return "withdrawn"
    v = str(venue or "").strip().lower()
    if not v:
        return "unknown"
    if "withdraw" in v:
        return "withdrawn"
    if "reject" in v:
        return "reject"
    if any(tok in v for tok in _ACCEPT_TOKENS):
        return "accept"
    return "unknown"


def is_official_review(note: dict) -> bool:
    """是否 Official_Review（v2 note.invitations 形如 .../SubmissionN/-/Official_Review）。"""
    invs = note.get("invitations") or []
    if isinstance(invs, str):
        invs = [invs]
    return any("/-/Official_Review" in str(i) for i in invs)


def review_from_note(note: dict):
    """Official_Review note → 评审记录；非 Official_Review 返回 None。"""
    if not is_official_review(note):
        return None
    content = note.get("content") or {}
    raw_rating = _val(content, "rating")
    raw_conf = _val(content, "confidence")
    rating = parse_number(raw_rating)
    confidence = parse_number(raw_conf)
    forum_content = note.get("forumContent") or {}
    venue = _val(forum_content, "venue") or ""
    venue_id = _val(forum_content, "venueid") or ""
    title = _val(forum_content, "title") or ""
    sigs = note.get("signatures") or []
    signature = str(sigs[0]) if isinstance(sigs, list) and sigs else str(sigs or "")
    chars = 0
    for k in content:
        v = _val(content, k)
        if isinstance(v, str):
            chars += len(v)
        elif isinstance(v, list):
            chars += sum(len(str(x)) for x in v)
    return {
        "note_id": note.get("id") or "",
        "forum": note.get("forum") or note.get("id") or "",
        "domain": note.get("domain") or "",
        "signature": signature,
        "title": title,
        "venue": str(venue),
        "venue_id": str(venue_id),
        "decision": classify_decision(venue, venue_id),
        "rating_raw": raw_rating,
        "rating": rating,
        "confidence_raw": raw_conf,
        "confidence": confidence,
        "review_chars": chars,
        "cdate": note.get("cdate"),
        "tmdate": note.get("tmdate"),
    }


def _fetch_json_default(url: str) -> dict:
    """受治出网口：复用 subagent_runner._prior_art_fetch（白名单 + 留痕）。"""
    import subagent_runner  # 延迟导入：模块较重，纯函数测试不触发
    fetched = subagent_runner._prior_art_fetch(url)  # noqa: SLF001 — 单出网口
    return json.loads(fetched["body"])


def collect_venue(group: str, *, term: str = "the", limit: int = 200, max_pages: int = 5,
                  fetch_json=None) -> dict:
    """分页拉取某 venue 的 reply 检索结果；按 note id 去重。"""
    fetch_json = fetch_json or _fetch_json_default
    replies = {}
    pages = 0
    count_field = None
    last_returned = 0
    for page in range(max(1, int(max_pages))):
        offset = page * limit
        if offset + limit > 10000:  # 搜索端点 offset 上限实测 10000（越界 SearchError）
            break
        params = {"term": term, "group": group, "source": "reply",
                  "limit": limit, "offset": offset}
        data = fetch_json(_API_BASE + "?" + urlencode(params))
        notes = data.get("notes") or []
        if "count" in data:
            count_field = data.get("count")
        pages += 1
        last_returned = len(notes)
        for n in notes:
            nid = n.get("id")
            if nid and nid not in replies:
                replies[nid] = n
        if len(notes) < limit:
            break
    return {
        "group": group, "term": term, "limit": int(limit), "max_pages": int(max_pages),
        "pages_fetched": pages, "last_page_returned": last_returned,
        "count_field": count_field, "notes": list(replies.values()),
    }


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _var(xs):
    if len(xs) < 2:
        return None
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def _pct(sorted_xs, q):
    """线性插值分位数（q∈[0,1]）；空表返回 None。"""
    if not sorted_xs:
        return None
    if len(sorted_xs) == 1:
        return sorted_xs[0]
    pos = (len(sorted_xs) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_xs[lo]
    frac = pos - lo
    return sorted_xs[lo] * (1 - frac) + sorted_xs[hi] * frac


def _auc(pos, neg):
    """Mann-Whitney AUC：pos 组（如 accept）均分高于 neg 组的概率（ties 计 0.5）。"""
    if not pos or not neg:
        return None
    wins = 0.0
    for a in pos:
        for b in neg:
            if a > b:
                wins += 1.0
            elif a == b:
                wins += 0.5
    return round(wins / (len(pos) * len(neg)), 4)


def build_papers(reviews: list) -> list:
    """按 forum 聚合评审记录 → 每稿均分/样本方差/标准差/极差/决策。"""
    groups = {}
    for r in reviews:
        groups.setdefault(r.get("forum") or r.get("note_id") or "?", []).append(r)
    papers = []
    for forum, rs in groups.items():
        ratings = [r["rating"] for r in rs if isinstance(r.get("rating"), (int, float))]
        n = len(ratings)
        mean = _mean(ratings)
        var = _var(ratings)
        sd = math.sqrt(var) if var is not None else None
        rng = (max(ratings) - min(ratings)) if n >= 2 else None
        confs = [r["confidence"] for r in rs if isinstance(r.get("confidence"), (int, float))]
        venue = next((r.get("venue") for r in rs if r.get("venue")), "")
        venue_id = next((r.get("venue_id") for r in rs if r.get("venue_id")), "")
        title = next((r.get("title") for r in rs if r.get("title")), "")
        sigs = {r.get("signature") for r in rs if r.get("signature")}
        papers.append({
            "forum": forum,
            "title": title,
            "venue": venue,
            "venue_id": venue_id,
            "decision": classify_decision(venue, venue_id),
            "n_reviews": n,
            "n_notes": len(rs),
            "n_distinct_signatures": len(sigs),
            "ratings": ratings,
            "mean": round(mean, 4) if mean is not None else None,
            "var": round(var, 4) if var is not None else None,
            "sd": round(sd, 4) if sd is not None else None,
            "range": round(rng, 4) if rng is not None else None,
            "mean_confidence": (round(_mean(confs), 3) if confs else None),
            "mean_review_chars": (round(_mean([r.get("review_chars") or 0 for r in rs]), 1)
                                  if rs else None),
        })
    papers.sort(key=lambda p: (p["forum"] or ""))
    return papers


def _within_stats(multi: list) -> dict:
    vars_ = [p["var"] for p in multi]
    sds = sorted(p["sd"] for p in multi)
    rngs = [p["range"] for p in multi]
    denom = sum(p["n_reviews"] - 1 for p in multi)
    pooled_var = (sum((p["n_reviews"] - 1) * p["var"] for p in multi) / denom
                  if denom else None)
    return {
        "n_papers": len(multi),
        "mean_var": round(_mean(vars_), 4) if vars_ else None,
        "median_var": round(_pct(sorted(vars_), 0.5), 4) if vars_ else None,
        "pooled_var": round(pooled_var, 4) if pooled_var is not None else None,
        "pooled_sd": round(math.sqrt(pooled_var), 4) if pooled_var is not None else None,
        "mean_sd": round(_mean(sds), 4) if sds else None,
        "median_sd": round(_pct(sds, 0.5), 4) if sds else None,
        "p25_sd": round(_pct(sds, 0.25), 4) if sds else None,
        "p75_sd": round(_pct(sds, 0.75), 4) if sds else None,
        "p90_sd": round(_pct(sds, 0.9), 4) if sds else None,
        "max_sd": round(max(sds), 4) if sds else None,
        "mean_range": round(_mean(rngs), 4) if rngs else None,
        "median_range": round(_pct(sorted(rngs), 0.5), 4) if rngs else None,
        "sd_ge_1": sum(1 for s in sds if s >= 1.0),
        "sd_ge_2": sum(1 for s in sds if s >= 2.0),
        "sd_ge_3": sum(1 for s in sds if s >= 3.0),
        "frac_sd_ge_1": round(sum(1 for s in sds if s >= 1.0) / len(sds), 4) if sds else None,
        "frac_sd_ge_2": round(sum(1 for s in sds if s >= 2.0) / len(sds), 4) if sds else None,
    }


def _decision_scope(papers: list) -> dict:
    subset = [p for p in papers if p["decision"] in ("accept", "reject")
              and isinstance(p.get("mean"), (int, float))]
    acc = [p for p in subset if p["decision"] == "accept"]
    rej = [p for p in subset if p["decision"] == "reject"]
    a_means = [p["mean"] for p in acc]
    r_means = [p["mean"] for p in rej]
    gap = (round(_mean(a_means) - _mean(r_means), 4)
           if a_means and r_means else None)
    out = {
        "n_papers": len(subset),
        "n_accept": len(acc),
        "n_reject": len(rej),
        "accept_rate": round(len(acc) / len(subset), 4) if subset else None,
        "mean_rating_accept": round(_mean(a_means), 4) if a_means else None,
        "mean_rating_reject": round(_mean(r_means), 4) if r_means else None,
        "mean_gap": gap,
        "auc_mean_rating": _auc(a_means, r_means),
    }
    return out


def summarize_venue(group: str, collected: dict, reviews: list, papers: list) -> dict:
    """聚合一个 venue：规模、同稿方差、分决策口径。"""
    multi = [p for p in papers if p["n_reviews"] >= 2 and p["sd"] is not None]
    triples = [p for p in papers if p["n_reviews"] >= 3 and p["sd"] is not None]
    dist = {}
    for p in papers:
        key = str(min(p["n_reviews"], 5))
        dist[key] = dist.get(key, 0) + 1
    rating_parsed = sum(1 for r in reviews if isinstance(r.get("rating"), (int, float)))
    decisions = {}
    for p in papers:
        decisions[p["decision"]] = decisions.get(p["decision"], 0) + 1
    venue_values = {}
    for r in reviews:
        key = r.get("venue") or ""
        venue_values[key] = venue_values.get(key, 0) + 1
    return {
        "group": group,
        "term": collected["term"],
        "limit": collected["limit"],
        "max_pages": collected["max_pages"],
        "pages_fetched": collected["pages_fetched"],
        "count_field": collected["count_field"],
        "replies_unique": len(collected.get("notes") or []),
        "reviews_official": len(reviews),
        "other_replies": len(collected.get("notes") or []) - len(reviews),
        "papers": len(papers),
        "decision_counts": decisions,
        "venue_values": venue_values,
        "rating_parsed": rating_parsed,
        "rating_missing": len(reviews) - rating_parsed,
        "papers_with_rating": sum(1 for p in papers if p["n_reviews"] >= 1),
        "papers_ge2": len(multi),
        "papers_ge3": len(triples),
        "papers_ge4": sum(1 for p in papers if p["n_reviews"] >= 4),
        "reviews_per_paper_dist": dist,
        "within": _within_stats(multi),
        "within_ge3": _within_stats(triples),
        "decision_all_papers": _decision_scope(papers),
        "decision_multi": _decision_scope(multi),
        "multi_accept": len([p for p in multi if p["decision"] == "accept"]),
        "multi_reject": len([p for p in multi if p["decision"] == "reject"]),
        "median_review_chars": (
            round(_pct(sorted(r["review_chars"] for r in reviews), 0.5), 1)
            if reviews else None),
    }


def _fmt(x, nd=2):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def render_md(result: dict) -> str:
    """结果 → 可读 Markdown（含样本边界与不可推断声明）。"""
    lines = [
        "# OpenReview 审稿方差小样本探测（C2 数据筛选）",
        "",
        "> 口径：可用端点仅为 `api2.openreview.net/notes/search`（`/notes`、`/forum` 现被 "
        "Cloudflare Turnstile 拦截，返回 403）。样本是按检索相关度排序的**便利样本**，"
        "不是会场概率抽样；只用于 C2 可行性筛查与量级参考，不能当最终方差/录用率估计。",
        "",
    ]
    for v in result.get("venues", []):
        w = v["within"]
        w3 = v["within_ge3"]
        lines += [
            f"## {v['group']}",
            "",
            f"- 检索词 `{v['term']}`；每页 {v['limit']} × {v['pages_fetched']} 页 → "
            f"去重 reply {v['replies_unique']} 条（其中 Official_Review {v['reviews_official']}，"
            f"其他 reply {v['other_replies']}）",
            f"- 涉及稿件 {v['papers']} 篇；评分可解析 {v['rating_parsed']} 条、"
            f"缺失 {v['rating_missing']} 条；每稿评审数分布 {v['reviews_per_paper_dist']}",
            f"- 至少 2 条评审的稿 {v['papers_ge2']} 篇；至少 3 条 {v['papers_ge3']} 篇；"
            f"至少 4 条 {v['papers_ge4']} 篇；评审字符数中位数 {_fmt(v['median_review_chars'], 0)}",
            f"- 决策粗分类（按稿件）：{v.get('decision_counts', {})}",
            "",
            "**同稿评审分歧（仅 ≥2 条有效评分的稿）**",
            "",
            "| 指标 | ≥2 条评审 | ≥3 条评审 |",
            "|:--|--:|--:|",
            f"| 稿件数 | {w['n_papers']} | {w3['n_papers']} |",
            f"| 合并组内方差 pooled var | {_fmt(w['pooled_var'], 3)} | {_fmt(w3['pooled_var'], 3)} |",
            f"| 合并组内标准差 pooled SD | {_fmt(w['pooled_sd'], 3)} | {_fmt(w3['pooled_sd'], 3)} |",
            f"| 每稿 SD 均值 | {_fmt(w['mean_sd'], 3)} | {_fmt(w3['mean_sd'], 3)} |",
            f"| 每稿 SD 中位数 | {_fmt(w['median_sd'], 3)} | {_fmt(w3['median_sd'], 3)} |",
            f"| 每稿 SD P25–P75 | {_fmt(w['p25_sd'], 2)}–{_fmt(w['p75_sd'], 2)} | "
            f"{_fmt(w3['p25_sd'], 2)}–{_fmt(w3['p75_sd'], 2)} |",
            f"| 每稿 SD 最大 | {_fmt(w['max_sd'], 3)} | {_fmt(w3['max_sd'], 3)} |",
            f"| 每稿极差（max−min）均值 | {_fmt(w['mean_range'], 3)} | {_fmt(w3['mean_range'], 3)} |",
            f"| SD ≥ 1 的稿 | {w['sd_ge_1']}（{_fmt(w['frac_sd_ge_1'], 3)}） | "
            f"{w3['sd_ge_1']}（{_fmt(w3['frac_sd_ge_1'], 3)}） |",
            f"| SD ≥ 2 的稿 | {w['sd_ge_2']}（{_fmt(w['frac_sd_ge_2'], 3)}） | "
            f"{w3['sd_ge_2']}（{_fmt(w3['frac_sd_ge_2'], 3)}） |",
            "",
            "**均分与录用决策（`venueid`/venue track 粗分类，排除 withdrawn/unknown）**",
            "",
            "| 口径 | 稿件数 | 录用/拒稿 | 录用均分 | 拒稿均分 | 均分差 | AUC |",
            "|:--|--:|--:|--:|--:|--:|--:|",
        ]
        for label, d in (("全部有评分稿", v["decision_all_papers"]),
                         ("仅 ≥2 条评审稿", v["decision_multi"])):
            lines.append(
                f"| {label} | {d['n_papers']} | {d['n_accept']}/{d['n_reject']} | "
                f"{_fmt(d['mean_rating_accept'], 2)} | {_fmt(d['mean_rating_reject'], 2)} | "
                f"{_fmt(d['mean_gap'], 2)} | {_fmt(d['auc_mean_rating'], 3)} |")
        lines.append("")
    lines += [
        "## 边界与不可推断",
        "",
        "- 本结果是**检索端点便利样本**，不代表会场的随机样本；同稿多评审的稿子更可能被"
        "检索同时命中，可能存在长度/题材偏置（`review_chars` 中位数列出供核查）。",
        "- 只纳入 `source=reply` 且 `invitations` 含 `/-/Official_Review` 的 note；"
        "无字段解析失败时不得把缺失评分当 0。",
        "- 均分与决策只做粗分类（优先 `forumContent.venueid` 的 reject/withdraw 显式标记，"
        "再按 venue track 词 oral/spotlight/poster/notable 判 accept），"
        "不替代 AC 的完整判断；AUC 来自小样本，仅供下一步是否扩样的判断。",
        "- 样本内 accept/reject 数量可能严重失衡（例如 NeurIPS 2024 样本 reject 仅 34 篇），"
        "此时 AUC 只能作方向参考，不能外推会场整体判别力；样本录用率也不可当会场录用率。",
        "- 复算命令见同目录 JSON 的 `provenance` 字段；原始 note 可用 `--cache-dir` 留存。",
    ]
    return "\n".join(lines)


def analyze(groups: list, *, term: str = "the", limit: int = 200, max_pages: int = 5,
            fetch_json=None) -> dict:
    """拉取并聚合多个 venue（供 CLI 与测试调用）。"""
    venues = []
    raw_cache = {}
    for group in groups:
        collected = collect_venue(group, term=term, limit=limit, max_pages=max_pages,
                                  fetch_json=fetch_json)
        raw_cache[group] = collected["notes"]
        reviews = []
        for n in collected["notes"]:
            rec = review_from_note(n)
            if rec is not None:
                reviews.append(rec)
        papers = build_papers(reviews)
        venues.append(summarize_venue(group, collected, reviews, papers))
    return {
        "schema": _SCHEMA,
        "provenance": {
            "api_base": _API_BASE,
            "venues": list(groups),
            "term": term,
            "limit": int(limit),
            "max_pages": int(max_pages),
            "note": ("OpenReview /notes 完整接口受 Cloudflare Turnstile 拦截；"
                     "本样本来自 /notes/search 便利抽样，非概率样本。"),
        },
        "venues": venues,
        "_raw_cache": raw_cache,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_paper_review_variance.py")
    ap.add_argument("--venue", action="append", default=None,
                    help="OpenReview domain/group（可多次；默认 ICLR 2024 + NeurIPS 2024）")
    ap.add_argument("--term", default="the", help="搜索词（常用词，便于覆盖更多 reply）")
    ap.add_argument("--limit", type=int, default=200, help="每页条数（search 端点最大 1000）")
    ap.add_argument("--max-pages", type=int, default=5,
                    help="每 venue 最多拉几页（小样本默认 5 页 = 1000 reply）")
    ap.add_argument("--out", default="", help="写出 review_variance.json / review_variance.md 的目录")
    ap.add_argument("--cache-dir", default="", help="可选：按 venue 缓存原始 reply JSON（审计用）")
    ap.add_argument("--json", action="store_true", help="向 stdout 输出 JSON 摘要")
    a = ap.parse_args(argv)
    groups = a.venue or ["ICLR.cc/2024/Conference", "NeurIPS.cc/2024/Conference"]
    if a.limit < 1 or a.limit > 1000:
        print(json.dumps({"ok": False, "error": "limit 必须在 1..1000"}, ensure_ascii=False),
              file=sys.stderr)
        return 2
    try:
        result = analyze(groups, term=a.term, limit=a.limit, max_pages=a.max_pages)
    except Exception as e:  # noqa: BLE001 — 外部边界：显式失败，不输出零值假表
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    raw_cache = result.pop("_raw_cache", {})
    if a.cache_dir:
        cache = Path(a.cache_dir)
        cache.mkdir(parents=True, exist_ok=True)
        for group, notes in raw_cache.items():
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", group)
            (cache / f"{safe}.json").write_text(
                json.dumps(notes, ensure_ascii=False), encoding="utf-8")
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "review_variance.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "review_variance.md").write_text(render_md(result), encoding="utf-8")
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_md(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
