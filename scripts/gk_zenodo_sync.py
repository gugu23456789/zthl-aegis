#!/usr/bin/env python3
"""gk_zenodo_sync.py — 每个 GitHub Release 自动归档为一个新的 Zenodo 版本。

动机（2026-11-04，owner 裁定「能不能不每次都重新上传附件」）
==========================================================
Concept DOI 只指向 **Zenodo 上的最新版本**，不会随 GitHub Release 自动前进；
每版手动上传 5 个附件不可持续，而 Zenodo–GitHub 集成只能抓 tag tarball，
不含 CI 产出的 `PROVENANCE.json` / `SBOM.cdx.json` / 确定性 zip。

流程（Zenodo legacy deposit API，纯标准库，无第三方依赖）
--------------------------------------------------------
1. 由 Concept DOI 的 recid 解析**最新已发布版本**的 record id；
2. `POST /deposit/depositions/<id>/actions/newversion` 建新草稿；
3. 删掉草稿继承的旧文件，上传本版 `dist/` 的 5 个附件；
4. `PUT` 元数据（version / publication_date）；
5. `POST /deposit/depositions/<draft>/actions/publish` —— Concept DOI 自动指向本版。

无 `ZENODO_TOKEN` 时**跳过**（exit 0 / status=skipped）：存档失败不应让发版变红。

用法：
  python3 scripts/gk_zenodo_sync.py --concept 23934594 --version v0.9.6.3 --dist dist
  python3 scripts/gk_zenodo_sync.py ... --dry-run      # 只打印计划，不发任何写请求
退出码：0 = 已发布 / 已跳过；1 = 存档失败；2 = 参数或附件缺失。
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import urllib.error
import time
import urllib.request
import uuid

API = "https://zenodo.org/api"
BASE_FILES = ("SHA256SUMS", "PROVENANCE.json", "SBOM.cdx.json", "release-manifest.json")


# 2026-12-30（v1.0.0 发布事故）：上传 zip 时 Zenodo 前置 nginx 回 504 Gateway Time-out
#   （134s），_req 无重试 ⟹ 一次瞬时网关超时把整个发布判死，连 sync-main 都被跳过。
#   网关超时/限流是**瞬时**故障，必须退避重试；上传还要单独给长超时（默认 120s 不够）。
_RETRY_STATUSES = (429, 502, 503, 504)
_RETRIES = 3                       # 幂等请求：首次 + 3 次重试
_BACKOFF_S = (15, 45, 90)
_UPLOAD_TIMEOUT = 600               # 上传 zip 的长超时（秒）
_UPLOAD_RETRIES = 3                 # 单个附件失败后的查重重试轮数
_REQUEST_TIMEOUT = 120


def _req(method, url, token=None, body=None, headers=None, timeout=None, retries=None):
    """单点 HTTP：返回 (status, 解析后的 JSON 或原文)。非 2xx 不抛，交给调用方判定。

    对 429/502/503/504 与连接层异常做退避重试（幂等方法安全；上传由调用点先查重）。
    """
    h = {"Accept": "application/json"}
    h.update(headers or {})
    if token:
        h["Authorization"] = "Bearer %s" % token
    tmo = _REQUEST_TIMEOUT if timeout is None else timeout
    tries = max(1, (_RETRIES + 1) if retries is None else retries)
    last = (0, "")
    for i in range(tries):
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=tmo) as r:
                raw = r.read().decode("utf-8", "replace")
                try:
                    return r.status, json.loads(raw)
                except ValueError:
                    return r.status, raw
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                obj = json.loads(raw)
            except ValueError:
                obj = raw
            last = (e.code, obj)
            if e.code not in _RETRY_STATUSES or i == tries - 1:
                return last
        except (urllib.error.URLError, TimeoutError, OSError) as e:  # noqa: BLE001
            last = (0, str(e))
            if i == tries - 1:
                return last
        time.sleep(_BACKOFF_S[min(i, len(_BACKOFF_S) - 1)])
    return last


def _multipart(name, data):
    """构造 `name` + `file` 两字段的 multipart 体（Zenodo legacy 上传要求）。"""
    b = uuid.uuid4().hex
    head = ('--%s\r\nContent-Disposition: form-data; name="name"\r\n\r\n%s\r\n'
            '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n' % (b, name, b, name))
    tail = "\r\n--%s--\r\n" % b
    return (head.encode("utf-8") + data + tail.encode("utf-8"),
            "multipart/form-data; boundary=%s" % b)


def latest_record_id(concept, token):
    """Concept recid → 最新已发布版本 record id（找不到返回 None）。"""
    url = "%s/records?q=conceptrecid:%s&sort=mostrecent&size=1&all_versions=true" % (API, concept)
    st, obj = _req("GET", url, token)
    if st != 200 or not isinstance(obj, dict):
        return None
    hits = (obj.get("hits") or {}).get("hits") or []
    if not hits:
        return None
    return hits[0].get("id")


def plan_files(dist, version):
    """本版要归档的 5 个附件（缺任何一个都算失败，不静默少传）。"""
    from pathlib import Path
    d = Path(dist)
    names = ["zthl-aegis-%s.zip" % version] + list(BASE_FILES)
    return [(n, d / n) for n in names]


def _clean_meta(meta):
    """去掉只读/由服务端生成的键，并清掉会让 Zenodo 校验 400 的空值项。

    2026-11-04 实测：旧记录携带 `dates: [{"type": "issued", "date": ""}]`，
    整体回写时 Zenodo 报 `metadata.dates: Invalid date provided.`（v0.9.6.4 归档失败根因）。
    故 dates 逐项过滤：`date` 为空的条目直接丢弃，全空则删掉该键。
    """
    drop = {"doi", "prereserve_doi", "relations", "_deposit", "owners", "created",
            "modified", "recid", "conceptrecid", "resource_type", "id", "conceptdoi"}
    out = {k: v for k, v in (meta or {}).items() if k not in drop and v not in (None, "", [], {})}
    dates = out.get("dates")
    if isinstance(dates, list):
        kept = [d for d in dates
                if isinstance(d, dict) and str(d.get("date") or "").strip()]
        if kept:
            out["dates"] = kept
        else:
            out.pop("dates", None)
    return out


def _is_draft(h, rec):
    """草稿判据（**保守**）：必须显式是未发布态，且不得是已发布记录本身。

    2026-11-04 实测坑：`conceptrecid` 检索返回的条目**不含 `state`**，
    用「state != done」会把**已发布记录**当成草稿 ⟹ 上传撞 `403 Bucket is locked`。
    优先看 `submitted` 布尔；缺省再看 `state`，两者都没有 ⟹ 不当草稿。
    """
    if not isinstance(h, dict):
        return False
    hid = str(h.get("id") or "")
    if not hid.isdigit() or hid == str(rec):
        return False
    if "submitted" in h:
        return not bool(h.get("submitted"))
    return str(h.get("state") or "").lower() in ("unsubmitted", "inprogress")


def find_draft(rec, concept, token):
    """找**已存在的草稿**（上次失败留下的），避免 `newversion` 撞上「Please remove all files first」。

    两条路（2026-11-04 实测：只靠 (a) 不够 —— legacy API 的 `links.latest_draft`
    在草稿已带文件时不返回，导致重复 `newversion` 被 400 拒绝）：
      (a) 记录自身的 `links.latest_draft`；
      (b) 按 `conceptrecid` 检索全部 deposit，用 `_is_draft` 判据取最大 id。
    """
    st, obj = _req("GET", "%s/deposit/depositions/%s" % (API, rec), token)
    if st == 200 and isinstance(obj, dict):
        ld = ((obj.get("links") or {}).get("latest_draft") or "").rstrip("/")
        did = ld.rsplit("/", 1)[-1]
        if did.isdigit() and did != str(rec):
            return did
    url = "%s/deposit/depositions?q=conceptrecid:%s&size=20&all_versions=true" % (API, concept)
    st, obj = _req("GET", url, token)
    hits = obj if isinstance(obj, list) else ((obj or {}).get("hits") or {}).get("hits") or []
    drafts = [h for h in hits if _is_draft(h, rec)]
    if drafts:
        return str(max(drafts, key=lambda h: int(h["id"]))["id"])
    return None


def check_archive(path):
    """**离线**校验 `references/archive.json`（CI / 发包预检用，不联网、不需 token）。

    判据（任一不满足 ⟹ exit 2）：
      · `schema == "gk-archive-meta/1"`；
      · `concept_doi` 形如 `10.5281/zenodo.<digits>`；
      · `zenodo_record` 为空或纯数字；
      · `swhid` 为空或字符串。
    """
    import re as _re
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "error": "archive.json 不可读：%s" % e},
                         ensure_ascii=False))
        return 2
    errs = []
    if meta.get("schema") != "gk-archive-meta/1":
        errs.append("schema 必须为 gk-archive-meta/1")
    doi = str(meta.get("concept_doi") or "")
    if not _re.match(r"^10\.5281/zenodo\.\d+$", doi):
        errs.append("concept_doi 必须形如 10.5281/zenodo.<digits>")
    rec = str(meta.get("zenodo_record") or "")
    if rec and not rec.isdigit():
        errs.append("zenodo_record 必须为空或纯数字")
    if not isinstance(meta.get("swhid", ""), str):
        errs.append("swhid 必须为字符串")
    if errs:
        print(json.dumps({"ok": False, "errors": errs, "path": str(path)},
                         ensure_ascii=False))
        return 2
    print(json.dumps({"ok": True, "path": str(path), "concept_doi": doi,
                      "zenodo_record": rec}, ensure_ascii=False))
    return 0


def _read_provenance(dist):
    """读 `dist/PROVENANCE.json` 的 `source`（commit/tag）；缺失或坏读 ⟹ {}。"""
    try:
        with open(os.path.join(str(dist), "PROVENANCE.json"), encoding="utf-8") as f:
            return (json.load(f) or {}).get("source") or {}
    except (OSError, ValueError):
        return {}


def build_description(version, source):
    """**确定性生成**归档描述。

    2026-11-04 实测坑：描述此前从首个 deposit 继承，v0.9.6.7 的正文仍写着
    「GitHub Release v0.9.6.2 … commit 0229405」与 `zthl-aegis-v0.9.6.2.zip`。
    """
    commit = str((source or {}).get("commit") or "")
    tag = str((source or {}).get("tag") or version)
    src = "（tag %s → commit %s）" % (tag, commit[:7]) if commit else "（tag %s）" % tag
    return (
        "<p>ZTHL Aegis：面向 AI 编码代理的治理与审计框架（gatekeeper），提供命令/工具面门禁、"
        "状态持久化（WAL + checkpoint）、基准套件与发布可核验链。</p>"
        "<p>本归档对应 GitHub Release %s%s，包含确定性打包的源码 zip、SHA256SUMS、"
        "PROVENANCE.json（来源仓/commit/tag 与排除面）、CycloneDX 1.5 SBOM 及逐文件清单。</p>"
        "<p>核验方式：<br>1) sha256sum -c SHA256SUMS<br>"
        "2) 读取 PROVENANCE.json 核对 source_commit / source_tag / policy sha256<br>"
        "3) GitHub 侧：gh attestation verify zthl-aegis-%s.zip --repo gugu23456789/zthl-aegis</p>"
        "<p>许可：Mulan Permissive Software License v2"
        "（https://license.coscl.org.cn/MulanPSL2）</p>"
    ) % (version, src, version)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gk_zenodo_sync.py")
    ap.add_argument("--concept", help="Concept recid（如 23934594）")
    ap.add_argument("--version", help="发布版本号，如 v0.9.6.3")
    ap.add_argument("--dist", default="dist", help="发布产物目录")
    ap.add_argument("--title", default="", help="标题（默认 `ZTHL Aegis <version>`）")
    ap.add_argument("--license-id", default="other-open",
                    help="Zenodo 许可证 id；Mulan PSL v2 不在内置列表 ⟹ other-open，正文里写明")
    ap.add_argument("--keep-license", action="store_true",
                    help="沿用草稿自带 license（默认覆盖，避免继承成 cc-by-4.0）")
    ap.add_argument("--check-archive", metavar="PATH", default="",
                    help="离线校验 archive.json（CI / 发包预检；不需要 token）")
    ap.add_argument("--dry-run", action="store_true")
    # 2026-12-30（ECC-0B2BF0AC8468 F4）：归档成功时把 record 与 zip sha256 写回 archive.json，
    #   供发版预检 release_triangulation 离线核对 Zenodo 面。
    ap.add_argument("--write-archive", metavar="PATH", default="",
                    help="发布成功后把 zenodo_record/zenodo_zip_sha256 写回该 archive.json")
    a = ap.parse_args(argv)
    if a.check_archive:
        return check_archive(a.check_archive)
    if not a.concept or not a.version:
        print(json.dumps({"ok": False, "error": "缺 --concept / --version"},
                         ensure_ascii=False))
        return 2
    if not str(a.concept).isdigit():
        print(json.dumps({"ok": False,
                          "error": "--concept 必须是纯数字 recid（取自 archive.json 的 Concept DOI 尾段）",
                          "concept": a.concept}, ensure_ascii=False))
        return 2

    token = os.environ.get("ZENODO_TOKEN", "").strip()
    files = plan_files(a.dist, a.version)
    missing = [str(p) for _, p in files if not p.is_file()]
    if not token:
        print(json.dumps({"ok": True, "status": "skipped",
                          "reason": "ZENODO_TOKEN 未配置（跳过存档，不影响发版）",
                          "files": [n for n, _ in files], "missing": missing},
                         ensure_ascii=False))
        return 0
    # 真跑必须附件齐全；`--dry-run` 用于 CI / 发包预检（此时 dist 可能尚未产出）
    if missing and not a.dry_run:
        print(json.dumps({"ok": False, "error": "附件缺失", "missing": missing},
                         ensure_ascii=False))
        return 2

    rec = latest_record_id(a.concept, token)
    if not rec:
        print(json.dumps({"ok": False, "error": "无法解析最新版本记录",
                          "concept": a.concept}, ensure_ascii=False))
        return 1
    if a.dry_run:
        print(json.dumps({"ok": True, "status": "dry-run", "latest_record": rec,
                          "version": a.version, "files": [n for n, _ in files],
                          "missing": missing}, ensure_ascii=False))
        return 0

    # 复用上次失败留下的草稿；没有才 newversion（否则 Zenodo 会因草稿占用拒绝建新版本）
    draft = find_draft(rec, a.concept, token)
    if draft and str(draft) == str(rec):
        draft = None   # 硬保护：已发布记录的 bucket 是锁定的，绝不当草稿写
    if draft:
        # 提示走 stderr：stdout 只留**单条**最终 JSON（调用方按单条解析）
        print("复用已有草稿 %s" % draft, file=sys.stderr)
    else:
        st, obj = _req("POST", "%s/deposit/depositions/%s/actions/newversion" % (API, rec), token,
                       body=b"")
        if st not in (200, 201) or not isinstance(obj, dict):
            print(json.dumps({"ok": False, "error": "newversion 失败", "status": st,
                              "detail": obj}, ensure_ascii=False))
            return 1
        draft_url = ((obj.get("links") or {}).get("latest_draft") or "").rstrip("/")
        draft = draft_url.rsplit("/", 1)[-1]
        if not draft.isdigit():
            print(json.dumps({"ok": False, "error": "newversion 未返回 draft id",
                              "links": obj.get("links")}, ensure_ascii=False))
            return 1

    st, obj = _req("GET", "%s/deposit/depositions/%s" % (API, draft), token)
    if st != 200 or not isinstance(obj, dict):
        print(json.dumps({"ok": False, "error": "读取草稿失败", "status": st}, ensure_ascii=False))
        return 1
    for f in obj.get("files") or []:
        link = ((f.get("links") or {}).get("self") or "").rstrip("/")
        if link:
            _req("DELETE", link, token)

    uploaded = []
    up_url = "%s/deposit/depositions/%s/files" % (API, draft)
    for name, path in files:
        data = path.read_bytes()
        body, ctype = _multipart(name, data)
        # 上传本身非幂等 ⟹ 不在 _req 里自动重试，而在这里做「先查重、再重传」：
        #   504 之后文件很可能已经落盘，盲目重传会产生重复附件。
        st, res = _req("POST", up_url, token, body=body,
                       headers={"Content-Type": ctype}, timeout=_UPLOAD_TIMEOUT, retries=1)
        for attempt in range(1, _UPLOAD_RETRIES + 1):
            if st in (200, 201):
                break
            time.sleep(_BACKOFF_S[min(attempt - 1, len(_BACKOFF_S) - 1)])
            st2, cur = _req("GET", "%s/deposit/depositions/%s" % (API, draft), token)
            have = set()
            if isinstance(cur, dict):
                have = {str((f.get("filename") or "")) for f in (cur.get("files") or [])}
            if name in have:
                st, res = 200, {"reused": True, "after_attempt": attempt}
                break
            body, ctype = _multipart(name, data)
            st, res = _req("POST", up_url, token, body=body,
                           headers={"Content-Type": ctype}, timeout=_UPLOAD_TIMEOUT, retries=1)
        if st not in (200, 201):
            print(json.dumps({"ok": False, "error": "上传失败（已查重重试 %d 轮）" % _UPLOAD_RETRIES,
                              "file": name, "status": st, "detail": res}, ensure_ascii=False))
            return 1
        uploaded.append(name)

    meta = _clean_meta(obj.get("metadata"))
    # 标题/版本/许可必须由本脚本**确定性写入**：草稿继承自上一版，
    #   2026-11-04 实测新版本标题仍是 `ZTHL Aegis v0.9.6.2`、license 被落成 cc-by-4.0。
    meta["title"] = a.title or ("ZTHL Aegis %s" % a.version)
    if not a.keep_license:
        # Mulan PSL v2 不在 Zenodo 内置列表 ⟹ other-open + 正文写明（否则默认 CC BY 是**错误声明**）
        meta["license"] = {"id": a.license_id}
    # 描述**整体重写**：继承来的旧正文会写着上一版的 tag/commit 与旧 zip 名
    meta["description"] = build_description(a.version, _read_provenance(a.dist))
    meta["version"] = a.version
    meta["publication_date"] = datetime.date.today().isoformat()
    body = json.dumps({"metadata": meta}).encode("utf-8")
    st, res = _req("PUT", "%s/deposit/depositions/%s" % (API, draft), token,
                   body=body, headers={"Content-Type": "application/json"})
    if st not in (200, 201):
        print(json.dumps({"ok": False, "error": "元数据更新失败", "status": st,
                          "detail": res}, ensure_ascii=False))
        return 1

    st, res = _req("POST", "%s/deposit/depositions/%s/actions/publish" % (API, draft),
                   token, body=b"")
    if st not in (200, 201, 202):
        print(json.dumps({"ok": False, "error": "发布失败", "status": st,
                          "detail": res}, ensure_ascii=False))
        return 1
    # 2026-12-30（ECC-0B2BF0AC8468 F4）：归档成功即算出主 zip 的 sha256 并（可选）写回 archive.json，
    #   让发版预检能以离线方式核对 Zenodo 面（record + zip sha256 三元对账）。
    zip_sha = ""
    zp = None
    for name, path in files:
        if name == "zthl-aegis-%s.zip" % a.version:
            zp = path
            break
    if zp is not None and zp.is_file():
        zip_sha = hashlib.sha256(zp.read_bytes()).hexdigest()
    if a.write_archive and zip_sha and str(draft).isdigit():
        try:
            from pathlib import Path
            p = Path(a.write_archive)
            meta_a = json.loads(p.read_text(encoding="utf-8"))
            meta_a["zenodo_record"] = str(draft)
            meta_a["zenodo_zip_sha256"] = zip_sha
            p.write_text(json.dumps(meta_a, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        except (OSError, ValueError) as e:
            print("archive.json 写回失败：%s" % e, file=sys.stderr)
    print(json.dumps({"ok": True, "status": "published", "record": draft,
                      "doi": (res or {}).get("doi") if isinstance(res, dict) else None,
                      "conceptdoi": (res or {}).get("conceptdoi") if isinstance(res, dict) else None,
                      "version": a.version, "files": uploaded,
                      "zip_sha256": zip_sha}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
