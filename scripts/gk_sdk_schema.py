#!/usr/bin/env python3
"""gk_sdk_schema.py — `gk-sdk/1` 请求/响应结构校验（S1 契约层，2026-12-22）

契约单源 = `schema/gk-sdk-1.json`：本模块**不复制**字段表，只做解释、自检与锚校验。
用法：
  python3 scripts/gk_sdk_schema.py --check                       # CI 门：结构+锚+自测（改坏键名必红）
  python3 scripts/gk_sdk_schema.py --verb state.get --payload r.json
  python3 scripts/gk_sdk_schema.py --verb state.get --request --payload q.json
退出码：0=通过；1=校验/自检失败；2=用法或 IO 错误。
"""
import argparse
import json
import os
import re
import sys

SCHEMA_ID = "gk-sdk/1"
ERROR_CODES = ("INVALID_REQUEST", "UNKNOWN_VERB", "STATE_UNAVAILABLE", "GATE_REQUIRED",
               "TIMEOUT", "RESOURCE_LIMIT", "INTERNAL")
TIERS = ("read", "evaluate", "propose", "execute")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_PATH = os.path.join(ROOT, "schema", "gk-sdk-1.json")
SAMPLES_PATH = os.path.join(ROOT, "schema", "gk-sdk-samples.json")


_SCHEMA_TEXT = {}          # abspath → 契约原文（进程内快照）


def clear_schema_cache(path=None):
    """显式失效契约快照（改写同一路径的契约后必须调用；不传 path = 全清）。"""
    if path is None:
        _SCHEMA_TEXT.clear()
    else:
        _SCHEMA_TEXT.pop(os.path.abspath(path), None)


def load_schema(path=None):
    """读契约（进程内快照，每次返回**新的**解析对象）。

    为什么缓存（2026-12-29）：`validate()` 默认调本函数，而 SDK 每次**成功**动词调用都要校验
    封套 ⟹ 旧实现每次都「读盘 + 解析」`schema/gk-sdk-1.json`（WSL /mnt/c 实测 p50 9.5ms，
    跨盘 stat 另计 8.1ms），而封套真正的工作只要 0.09ms（见 `runtime:sdk-envelope`）。

    为什么**不**用 (mtime, size) 当键：跨盘（9p/网络盘）`os.stat` 实测 8.1ms，与读盘同级
    ⟹ 每次校验先付一次 stat 等于没省；本仓库的契约文件随代码走，**进程内不会中途改写**
    （改写契约的只有测试，用的是各自临时路径）。因此契约新鲜度采用「显式失效」而不是
    「每次探测」：真的要在同一路径改写契约，改完调 `clear_schema_cache(path)`。

    缓存体只存**原文**、不存解析结果：调用方（含 `--check` 自测、反例单臂改坏键名）拿到的是
    独立对象，禁共享可变契约（实测解析 0.075ms，deepcopy 0.23ms）。
    """
    p = os.path.abspath(path or SCHEMA_PATH)
    text = _SCHEMA_TEXT.get(p)
    if text is None:
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        _SCHEMA_TEXT[p] = text
    return json.loads(text)


def _type_ok(v, t):
    """schema 类型子集：any|string|bool|int|number|object|array|X|null。"""
    if t in (None, "", "any"):
        return True
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "string":
        return isinstance(v, str)
    if t == "bool":
        return isinstance(v, bool)
    if t == "int":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "object|null":
        return v is None or isinstance(v, dict)
    if t == "string|null":
        return v is None or isinstance(v, str)
    return False


def _fail(code, detail):
    return {"ok": False, "error": code, "detail": detail}


def validate(verb, payload, schema=None):
    """校验**响应封套**；返回 {ok, verb} 或 {ok:false, error, detail}。"""
    s = schema or load_schema()
    verbs = s.get("verbs") or {}
    if verb not in verbs:
        return _fail("UNKNOWN_VERB", "未知动词 %r（可用: %s）"
                     % (verb, ", ".join(sorted(verbs))))
    if not isinstance(payload, dict):
        return _fail("INVALID_REQUEST", "payload 须为对象")
    spec = verbs[verb]
    need = tuple(s.get("envelope_required") or ())
    missing = [k for k in need if k not in payload]
    if missing:
        return _fail("INVALID_REQUEST", "缺字段: " + ",".join(missing))
    extra = sorted(k for k in payload if k not in need)
    if extra:
        return _fail("INVALID_REQUEST", "未知字段: " + ",".join(extra))
    for k, t in (s.get("envelope_types") or {}).items():
        if k in payload and not _type_ok(payload[k], t):
            return _fail("INVALID_REQUEST", "%s 类型须为 %s" % (k, t))
    for k, pat in (s.get("envelope_patterns") or {}).items():
        v = payload.get(k)
        if isinstance(v, str) and not re.match(pat, v):
            return _fail("INVALID_REQUEST", "%s 不匹配 %s" % (k, pat))
    if payload.get("verb") != verb:
        return _fail("INVALID_REQUEST", "verb=%r ≠ %r" % (payload.get("verb"), verb))
    if payload.get("tier") != spec.get("tier"):
        return _fail("INVALID_REQUEST", "tier=%r ≠ schema %r"
                     % (payload.get("tier"), spec.get("tier")))
    if not isinstance(payload.get("ok"), bool):
        return _fail("INVALID_REQUEST", "ok 须为布尔")
    err = payload.get("error")
    codes = tuple(s.get("error_codes") or ERROR_CODES)
    if err is not None and err not in codes:
        return _fail("INVALID_REQUEST", "error=%r 不在固定错误码集" % (err,))
    if payload["ok"] and err is not None:
        return _fail("INVALID_REQUEST", "ok=true 时 error 必须为 null")
    if (not payload["ok"]) and err is None:
        return _fail("INVALID_REQUEST", "ok=false 时必须给 error")
    if payload["ok"]:
        data = payload.get("data")
        if not isinstance(data, dict):
            return _fail("INVALID_REQUEST", "ok=true 时 data 须为对象")
        for k in ((spec.get("response") or {}).get("data_required") or []):
            if k not in data:
                return _fail("INVALID_REQUEST", "data 缺字段: " + k)
        for k, t in ((spec.get("response") or {}).get("types") or {}).items():
            if k in data and not _type_ok(data[k], t):
                return _fail("INVALID_REQUEST", "data.%s 类型须为 %s" % (k, t))
    return {"ok": True, "verb": verb}


def validate_request(verb, req, schema=None):
    """校验**请求**：required 必须齐、不得出现未声明参数。"""
    s = schema or load_schema()
    verbs = s.get("verbs") or {}
    if verb not in verbs:
        return _fail("UNKNOWN_VERB", "未知动词 %r" % (verb,))
    if not isinstance(req, dict):
        return _fail("INVALID_REQUEST", "request 须为对象")
    spec = verbs[verb].get("request") or {}
    missing = [k for k in spec.get("required") or [] if k not in req]
    if missing:
        return _fail("INVALID_REQUEST", "request 缺参数: " + ",".join(missing))
    allowed = set(spec.get("required") or []) | set(spec.get("optional") or [])
    extra = sorted(k for k in req if k not in allowed)
    if extra:
        return _fail("INVALID_REQUEST", "request 未声明参数: " + ",".join(extra))
    for k, t in (spec.get("types") or {}).items():
        if k in req and not _type_ok(req[k], t):
            return _fail("INVALID_REQUEST", "request.%s 类型须为 %s" % (k, t))
    return {"ok": True, "verb": verb}


SAMPLE_RESPONSES = {
    "state.get": {"ok": True, "verb": "state.get", "tier": "read",
                  "data": {"value": 1}, "error": None,
                  "evidence_id": "e" * 16, "request_id": "r" * 8},
    "finding.list": {"ok": True, "verb": "finding.list", "tier": "read",
                     "data": {"findings": []}, "error": None,
                     "evidence_id": "e" * 16, "request_id": "r" * 8},
    "plan.lint": {"ok": True, "verb": "plan.lint", "tier": "evaluate",
                  "data": {"findings": []}, "error": None,
                  "evidence_id": "e" * 16, "request_id": "r" * 8},
    "repo_index.check": {"ok": True, "verb": "repo_index.check", "tier": "evaluate",
                         "data": {}, "error": None,
                         "evidence_id": "e" * 16, "request_id": "r" * 8},
}


def _export_tree():
    """是否导出树（公开包）：`docs/` 属导出排除面 ⟹ 无该目录即公开包。

    判据与 `gk_mechanism_docs.check` 的 `export_mode` 同源（禁第二套判定）。
    """
    return not os.path.isdir(os.path.join(ROOT, "docs"))


def _export_excluded_anchor(rel):
    """公开树里被导出白名单排除的锚点文件 = 预期缺席（私仓恒 False，严格照旧）。"""
    if not _export_tree():
        return False
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        from oss_export_surface import is_excluded
        return bool(is_excluded(rel, ROOT))
    except Exception:  # noqa: BLE001 — 判定不可用 ⟹ 不豁免（保守）
        return False


def _anchor_issue(src):
    """`path::symbol` 或 `path:NNN symbol` 的锚校验；返回 None 或错误串。"""
    m = re.match(r"^(?P<path>[^:]+?)(?:::)(?P<sym>[A-Za-z_][\w.]*)$", src or "")
    line_form = None
    if not m:
        m = re.match(r"^(?P<path>[^:]+?):(?P<line>\d+)\s+(?P<sym2>[A-Za-z_][\w.]*)$", src or "")
        if not m:
            return "x-source 形态非法（须 path::symbol 或 path:NNN symbol）: %r" % (src,)
        line_form = int(m.group("line"))
    p = os.path.join(ROOT, m.group("path"))
    if not os.path.isfile(p):
        # 2026-12-29：公开树内私仓锚点缺席属预期（gk_paper_spec.py / gk_paper_review.py
        #   属导出排除面）；私仓（docs/ 在场）仍严格：缺文件即红，不因排除面放宽。
        if _export_excluded_anchor(m.group("path")):
            return None
        return "锚文件不存在: %s" % m.group("path")
    try:
        lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
    except OSError as e:  # noqa: BLE001
        return "锚文件不可读: %s" % e
    sym = m.group("sym") or m.group("sym2")
    if line_form is not None:
        if line_form < 1 or line_form > len(lines):
            return "行号越界: %s" % src
        if sym not in lines[line_form - 1]:
            return "行锚漂移: %s（第 %d 行不含 %s）" % (src, line_form, sym)
        return None
    pat = re.compile(r"(^|[\s.])" + re.escape(sym) + r"\b")
    if not any(pat.search(ln) for ln in lines):
        return "符号不存在: %s" % src
    # 2026-12-22（签名面）：符号必须真的被定义（`def sym(` / `async def sym(`），
    # 防止 x-source 指向同名字面量/变量却蒙混过关。
    defpat = re.compile(r"^\s*(async\s+)?def\s+" + re.escape(sym) + r"\s*\(")
    if not any(defpat.search(ln) for ln in lines):
        return "符号非函数定义（缺 def %s）: %s" % (sym, src)
    return None


def load_samples():
    """规范样例：优先 `schema/gk-sdk-samples.json`（真实调用冻结），否则内置。"""
    if os.path.isfile(SAMPLES_PATH):
        with open(SAMPLES_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    return SAMPLE_RESPONSES


def freeze_samples():
    """用真实 `gk_sdk.Client` 跑四动词，把**成功封套**冻结为样例（失败动词不冻结）。"""
    import tempfile
    import sys as _s
    _s.path.insert(0, ROOT)
    import gk_sdk
    d = tempfile.mkdtemp()
    st = os.path.join(d, ".gatekeeper.state")
    with open(st, "w", encoding="utf-8") as fh:
        fh.write('{"gate_data": {"demo": 1}}')
    plan = os.path.join(d, "p.md")
    with open(plan, "w", encoding="utf-8") as fh:
        fh.write("<!-- META\nphases: P1\ntarget_repo: skill\n"
                 "project_type: governance\nworktree_needed: false\n-->\n# x\n")
    c = gk_sdk.Client(state_file=st, repo=ROOT, request_id="freeze")
    out = {}
    for verb, env in (("state.get", c.state_get("gate_data.demo")),
                      ("finding.list", c.finding_list()),
                      ("plan.lint", c.plan_lint(plan)),
                      ("repo_index.check", c.repo_index_check()),
                      ("release.preflight", c.release_preflight()),
                      ("key.rotate.propose", c.key_rotate_propose()),
                      ("chain.plan", c.chain_plan("demo", [])),
                      ("capabilities", c.capabilities()),
                      ("project.review.score", c.project_review_score(
                          ROOT, os.path.join(ROOT, "references", "project-review-profiles",
                                             "seed-2026.json"))),
                      ("project.review.calibrate", c.project_review_calibrate(
                          os.path.join(ROOT, "references", "project-review-datasets",
                                       "seed-2026-gradient.json"),
                          os.path.join(ROOT, "references", "project-review-profiles",
                                       "seed-2026.json"))),
                      ("paper.review.machine_checks", c.paper_review_machine_checks(
                          "cybersecurity", os.path.join(ROOT, "examples", "fixtures"))),
                      ("paper.venue.signals", c.venue_signals()),
                      ("portfolio.hedge", c.portfolio_hedge({
                          "schema": "gk-direction-portfolio/1",
                          "directions": [
                              {"direction_id": "d1", "thesis": "t", "method_axis": "a",
                               "distinct_claims": ["c1"], "venue_fit": ["www"], "papers": 1},
                              {"direction_id": "d2", "thesis": "t", "method_axis": "b",
                               "distinct_claims": ["c2"], "venue_fit": ["www"], "papers": 1}]})),
                      ("review.aggregate", c.review_aggregate([
                          {"judge": "j1", "group": "G1", "scores": {"novelty": 4},
                           "conclusion": "ok"},
                          {"judge": "j2", "group": "G1", "scores": {"novelty": 4},
                           "conclusion": "ok"}]))):
        if env.get("ok"):
            out[verb] = env
    # 2026-12-27（S2b）：evidence.get 样例 = 先触发一条调用，再用其 evidence_id 回查；
    #   易变字段（ts/pid/host/latency）与 capabilities.log.path 去机器化，禁把本机值冻进仓库。
    probe = c.state_get("gate_data.demo")
    if probe.get("ok"):
        ev = c.evidence_get(evidence_id=probe.get("evidence_id") or "")
        if ev.get("ok"):
            rec = dict(((ev.get("data") or {}).get("record") or {}))
            for k, v in (("ts", "1970-01-01T00:00:00+00:00"), ("ts_epoch", 0.0),
                         ("latency_ms", 0.0), ("caller", "<caller>")):
                if k in rec:
                    rec[k] = v
            ev["data"]["record"] = rec
            out["evidence.get"] = ev
    if ("capabilities" in out
            and isinstance((out["capabilities"].get("data") or {}).get("log"), dict)):
        out["capabilities"]["data"]["log"] = {"enabled": True, "level": "digest",
                                              "path": "<state>.sdk-log.jsonl"}
    with open(SAMPLES_PATH, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    return {"ok": True, "frozen": sorted(out), "path": SAMPLES_PATH}




# ── R33：能力覆盖（capabilities + --check-coverage，2026-12-22）──────────────────
CAPABILITIES_PATH = os.path.join(ROOT, "schema", "gk-sdk-capabilities.json")


def capabilities_payload():
    """能力发现：schema 版本 + 动词 + tiers/错误码（只读、确定性）。"""
    s = load_schema()
    verbs = s.get("verbs") or {}
    return {"schema_version": s.get("schema"),
            "verbs": sorted(verbs),
            "features": {"tiers": sorted({(v or {}).get("tier") for v in verbs.values()} - {None}),
                         "error_codes": list(s.get("error_codes") or [])}}


def _norm_cap(src):
    """`scripts/gk_x.py::fn` → `gk_x::fn`（清单同形归一，禁第二份字面量）。"""
    return str(src or "").replace("scripts/", "", 1).replace(".py::", "::")


def load_capabilities(path=None):
    with open(path or CAPABILITIES_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def check_coverage(schema=None, caps=None):
    """清单 ↔ schema 双向覆盖：sdk 必须被引用、waived 必须带理由、动词必须已登记。"""
    s = schema or load_schema()
    caps = caps or load_capabilities()
    issues = []
    declared = {}
    for e in (caps.get("entries") or []):
        cap = str(e.get("capability") or "")
        st = e.get("status")
        if not cap or st not in ("sdk", "waived", "n/a"):
            issues.append("清单条目非法: %r" % (e,))
            continue
        if st == "waived" and not str(e.get("reason") or "").strip():
            issues.append("waived 缺理由: " + cap)
        if st in ("sdk", "waived"):
            declared[cap] = st
    used = set()
    for name, spec in sorted((s.get("verbs") or {}).items()):
        cap = _norm_cap(spec.get("x-source"))
        used.add(cap)
        if cap not in declared:
            issues.append("%s: x-source 能力未登记清单: %s" % (name, cap))
        elif declared[cap] == "waived":
            issues.append("%s: 引用的是 waived 能力: %s" % (name, cap))
    for cap, st in sorted(declared.items()):
        if st == "sdk" and cap not in used:
            issues.append("能力已声明 sdk 但无动词引用: " + cap)
    return {"ok": not issues, "issues": issues,
            "sdk": sorted(c for c, st in declared.items() if st == "sdk"),
            "waived": sorted(c for c, st in declared.items() if st == "waived")}


def check(schema=None):
    """CI 门：结构 + 锚点 + 自测（含「改坏键名必红」反例）。"""
    s = schema or load_schema()
    issues = []
    if s.get("schema") != SCHEMA_ID:
        issues.append("schema=%r ≠ %r" % (s.get("schema"), SCHEMA_ID))
    if tuple(s.get("error_codes") or ()) != ERROR_CODES:
        issues.append("error_codes 与固定错误码集不一致")
    verbs = s.get("verbs") or {}
    allowed_status = tuple(s.get("x_status_allowed") or ())
    if not verbs:
        issues.append("verbs 为空")
    samples = load_samples()
    for name in sorted(verbs):
        spec = verbs[name]
        if spec.get("tier") not in TIERS:
            issues.append("%s: tier=%r 非法" % (name, spec.get("tier")))
        st = spec.get("x-status")
        if st is not None and st not in allowed_status:
            issues.append("%s: x-status=%r 非法（允许: %s）"
                          % (name, st, ", ".join(allowed_status) or "（无）"))
        for k in ("x-source", "x-audit", "x-side-effects"):
            if not spec.get(k):
                issues.append("%s: 缺 %s" % (name, k))
        ai = _anchor_issue(spec.get("x-source"))
        if ai:
            issues.append("%s: %s" % (name, ai))
        sample = samples.get(name)
        if sample is None:
            if spec.get("x-status") == "unwired":
                # 显式未接线（如 key.rotate.propose）：允许无成功样例，但**必须**给出
                # 合法的 GATE_REQUIRED 错误封套 —— 禁静默占位、禁假绿。
                err = {"ok": False, "verb": name, "tier": spec.get("tier"), "data": None,
                       "error": "GATE_REQUIRED", "evidence_id": "e" * 16,
                       "request_id": "r" * 8}
                r = validate(name, err, s)
                if not r["ok"]:
                    issues.append("%s: 未接线错误封套非法: %s" % (name, r.get("detail")))
                continue
            issues.append("%s: 缺规范样例（SAMPLE_RESPONSES）" % name)
            continue
        r = validate(name, sample, s)
        if not r["ok"]:
            issues.append("%s: 样例与契约不一致（响应键漂移）: %s" % (name, r.get("detail")))
        bad = dict(sample)
        bad["evid"] = bad.pop("evidence_id")
        if validate(name, bad, s)["ok"]:
            issues.append("%s: 自测反例（改坏键名）未红" % name)
    issues.extend(check_coverage(s).get("issues") or [])
    return {"ok": not issues, "schema": SCHEMA_ID, "verbs": len(verbs), "issues": issues}


def main(argv=None):
    p = argparse.ArgumentParser(prog="gk_sdk_schema", description="gk-sdk/1 结构校验")
    p.add_argument("--check", action="store_true")
    p.add_argument("--freeze-samples", action="store_true")
    p.add_argument("--check-coverage", action="store_true")
    p.add_argument("--verb", default="")
    p.add_argument("--payload", default="")
    p.add_argument("--request", action="store_true")
    p.add_argument("--schema", default="")
    ns = p.parse_args(argv)
    try:
        s = load_schema(ns.schema or None)
    except (OSError, json.JSONDecodeError) as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": "INTERNAL", "detail": str(e)[:200]},
                         ensure_ascii=False))
        return 2
    if ns.check_coverage:
        out = check_coverage(s)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out["ok"] else 1
    if ns.freeze_samples:
        out = freeze_samples()
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if ns.check:
        out = check(s)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out["ok"] else 1
    if not ns.verb or not ns.payload:
        print(json.dumps({"ok": False, "error": "INVALID_REQUEST",
                          "detail": "须 --verb 与 --payload（或 --check）"}, ensure_ascii=False))
        return 2
    try:
        with open(ns.payload, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": "INVALID_REQUEST", "detail": str(e)[:200]},
                         ensure_ascii=False))
        return 2
    res = validate_request(ns.verb, data, s) if ns.request else validate(ns.verb, data, s)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
