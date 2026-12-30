#!/usr/bin/env python3
"""gk_mechanism_docs.py — 机制正本闸（2026-11-16）。

病象
====
v0.10.0 之前的 260 个提交里，工作目录池 / 合并闸 / 发布管线 / 审计生命周期四个机制
**没有任何对外正本文档**；此后补写的四份文档如果只靠人维护，机制一改就会静默滞后——
这正是 `gk_docgen_facts.py` 当初要解决的问题（手写数字必漂移）。

判据（确定性、零网络）
======================
1. **登记即闭环**：`references/mechanism-registry.json` 登记的每个机制，其正本文档必须带
   `<!-- GK-MECH:START id=… -->` 事实块；块内容由本脚本从活代码重新派生：
   入口脚本 / 公开函数数 / CLI 入口 / 测试清单 / 校验命令。漂移即红。
2. **新增即登记**：`--from <tag>..HEAD` 新增的 `scripts/gk_*.py` 必须落在某个机制的
   入口清单里，否则补正本或在 `coverage.waivers` 写明理由（带 reason，禁静默放过）。
   仅私仓生效（判据与 C4 同源：`docs/` 是否随包），公开镜像的单提交历史不参与。
3. **bench 维闭环**（2026-12-25）：机制 → benchmark 场景是登记表的一等字段。
   每个机制必须二选一：`bench: ["suite:scenario"|"suite:*"]`，或 `bench_waiver: {reason}`。
   三条判据：**悬空**（引用的场景不在 `references/bench-baseline.json` ⟹ 红）、
   **孤儿**（基线场景没有任何机制认领 ⟹ 红，`bench_orphans` 可豁免但必须带 reason）、
   **漂移**（机制入口自基线 `git_head` 起有改动 ⟹ WARN「bench 场景需复核」，不阻断）。
   漂移的**收口**（2026-12-27）：`bench.reviews[<id>] = {head, reason}` 声明「人已复核到 head」；
   head 之后入口再有改动 ⟹ WARN 复现（复核锚定提交，不是永久豁免）；head 不在 HEAD 祖先链上
   或 reason 为空 ⟹ 红（禁静默放过）。
   覆盖矩阵由 `--write` 生成到 `references/bench-coverage.md`（禁手改）。

用法
====
  python scripts/gk_mechanism_docs.py --write          # 重写各机制正本的事实块（幂等）
  python scripts/gk_mechanism_docs.py --check --json   # 漂移/缺登记即 rc=1
  python scripts/gk_mechanism_docs.py --check --staged --json  # 合并中：新增面取暂存区
  python scripts/gk_mechanism_docs.py --check --id merge-gate --json
"""
import argparse
import fnmatch
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_REGISTRY = "references/mechanism-registry.json"
_START = "<!-- GK-MECH:START id=%s（由 scripts/gk_mechanism_docs.py 生成，勿手改） -->"
_END = "<!-- GK-MECH:END id=%s -->"
_DEF_RX = re.compile(r"(?m)^def ([A-Za-z][A-Za-z0-9_]*)\s*\(")
_CLI_RX = r"(?m)^_CMD_REG\[%s\]="
_CASE_RX = r"(?m)^\s{2}%s\)"
_BENCH = "references/bench-baseline.json"
_COVERAGE = "references/bench-coverage.md"
# 2026-12-30（ECC-0B2BF0AC8468 F2）：复核口径白名单。原先只有 reason 非空即可收口，写「仅补
#   docstring」而实际改了判定逻辑也照样 PASS（实测：把 reviews.head 钉到含逻辑改动的提交，
#   --check 返回 OK）。现要求声明口径，且口径必须可被机器验证。
_REVIEW_SCOPES = ("comments-only", "scenarios-unchanged")
# 与 check() 内的同名局部正则同口径；此处提为模块级，供证据校验助手共用。
_REV_HEX = re.compile(r"^[0-9a-f]{7,40}$")
# 2026-12-30（ECC-0B2BF0AC8468 F1）：登记表顶层键无白名单 —— setdefault('reviews', {}) 能凭空
#   建出顶层键而 --check 照常 OK（实测 4e409a82 的 registry 顶层只有 8 个键，无 reviews）。
#   白名单 = discipline 已声明的八个块；多出即红（键误建属结构错误，不参与任何豁免）。
#   来历见 docs/ecc/ECC-0B2BF0AC8468-impl.md 第 1 节。
_TOP_KEYS = ("schema", "what", "discipline", "bench", "coverage",
             "mechanisms", "security_invariants", "classes")


def block_start(mech_id: str) -> str:
    return _START % mech_id


def block_end(mech_id: str) -> str:
    return _END % mech_id


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def load_registry(skill_dir=None) -> dict:
    """读登记表；结构错误直接抛 ValueError（fail-closed，不猜默认值）。"""
    sd = Path(skill_dir) if skill_dir else ROOT
    p = sd / _REGISTRY
    d = json.loads(_read(p))
    if not isinstance(d, dict) or not isinstance(d.get("mechanisms"), list):
        raise ValueError("%s 缺 mechanisms 列表" % _REGISTRY)
    return d


def _public_funcs(p: Path) -> list:
    names = _DEF_RX.findall(_read(p))
    return [n for n in names if not n.startswith("_")]


def _stem_label(rel: str) -> str:
    """`scripts/gk_demo_a.py` → `a`（去掉 `gk_` 前缀与扩展名，便于紧凑展示）。"""
    s = Path(rel).stem
    return s[3:] if s.startswith("gk_") else s


def _cli_registered(sd: Path, key: str) -> bool:
    try:
        text = _read(sd / "gatekeeper-cli.sh")
    except OSError:
        return False
    return bool(re.search(_CLI_RX % re.escape(key), text)
                or re.search(_CASE_RX % re.escape(key), text))


def render_block(mech: dict, skill_dir=None) -> str:
    """把一个机制的事实块从**活文件**派生出来（禁手写数字）。"""
    sd = Path(skill_dir) if skill_dir else ROOT
    mid = str(mech.get("id") or "")
    eps = [str(x) for x in (mech.get("entrypoints") or [])]
    counts = [(Path(e).name, len(_public_funcs(sd / e))) for e in eps]
    total = sum(n for _, n in counts)
    eps_txt = " · ".join("`%s`" % Path(e).name for e in eps) or "—"
    # 公开函数数：总数 + 每个入口的细分（细分名取去掉 `gk_` 的短名，便于一行读完）
    detail = " / ".join("%s %d" % (_stem_label(e), n) for e, (_, n) in zip(eps, counts))
    cli = [str(x) for x in (mech.get("cli") or [])]
    tests = [str(x) for x in (mech.get("tests") or [])]
    rows = [
        ("入口脚本", eps_txt, "`%s`" % _REGISTRY),
        ("公开函数", "%d（%s）" % (total, detail) if detail else str(total),
         "`^def <name>` 计数（入口脚本合计）"),
        ("CLI 入口", " · ".join("`%s`" % c for c in cli) or "—",
         "`gatekeeper-cli.sh`（`_CMD_REG` 或早期 case 分派）"),
        ("测试", " · ".join("`%s`" % t for t in tests) or "—", "`scripts/`"),
        ("校验", "`python scripts/gk_mechanism_docs.py --check --id %s`" % mid, "本闸自身"),
    ]
    out = [block_start(mid), "| 事实 | 值 | 来源（可复算） |", "|:--|:--|:--|"]
    out += ["| %s | %s | %s |" % r for r in rows]
    out.append(block_end(mid))
    return "\n".join(out)


def _replace_block(text: str, block: str, mid: str) -> str:
    s, e = block_start(mid), block_end(mid)
    if s not in text or e not in text:
        raise ValueError("缺少 GK-MECH 标记（id=%s）" % mid)
    pre, rest = text.split(s, 1)
    _, post = rest.split(e, 1)
    return pre + block + post


def _git_added(sd: Path, from_ref: str, pattern: str) -> list:
    """`from_ref..HEAD` 新增的脚本（仅私仓；无 git / 无 docs 时返回空）。"""
    if not from_ref or not (sd / "docs").is_dir():
        return []
    try:
        p = subprocess.run(["git", "-C", str(sd), "diff", "--name-only", "--diff-filter=A",
                            "%s..HEAD" % from_ref, "--", pattern],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode != 0:
        return []
    return [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]


def _git_staged_added(sd: Path, pattern: str) -> list:
    """暂存区相对 HEAD **新增**的脚本（合并进行中：新文件尚未进 HEAD 提交，只能看暂存区）。"""
    if not (sd / "docs").is_dir():
        return []
    try:
        p = subprocess.run(["git", "-C", str(sd), "diff", "--cached", "--name-only",
                            "--diff-filter=A", "--", pattern],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode != 0:
        return []
    return [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]


def _git_changes(sd: Path, from_ref: str = "", staged: bool = False) -> list:
    """本批**变更**的仓内相对路径（A/C/M/R，不含删除）—— 正本散文漂移提示的取数面。

    2026-12-24（owner 裁定）：GK-MECH 事实块可从活代码复算，但正本**正文散文**（机制语义
    叙述）不可机检 ⟹ 语义改了没改文档只能靠提示。本函数给出「本批动了哪些文件」：
    `staged` ⟹ 暂存区相对 HEAD（合并进行中只有暂存区反映本批）；否则 `from_ref..HEAD`。
    无 git / 无 docs（导出树）/ 无区间 ⟹ 空表（判据自动静默，零回归、不误报）。
    """
    if not (sd / "docs").is_dir():
        return []
    args = ["git", "-C", str(sd), "diff", "--name-only", "--diff-filter=ACMR"]
    if staged:
        args.append("--cached")
    elif from_ref:
        args.append("%s..HEAD" % from_ref)
    else:
        return []
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode != 0:
        return []
    return [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]


def _waivers(reg: dict) -> tuple:
    """→ `(patterns, issues)`；缺 reason 的豁免必须报错（规则本身也受闸管）。"""
    entries = ((reg.get("coverage") or {}).get("waivers") or [])
    pats, issues = [], []
    for e in entries:
        if not isinstance(e, dict) or not str(e.get("pattern") or "").strip():
            issues.append("coverage.waivers 条目缺 pattern：%r" % (e,))
            continue
        if not str(e.get("reason") or "").strip():
            issues.append("coverage.waivers 条目 %s 缺 reason（禁静默放过）" % e.get("pattern"))
            continue
        pats.append(str(e["pattern"]))
    return pats, issues


def _git_changed_paths(sd: Path, head: str, paths: list) -> list:
    """基线 commit → **工作区**（含暂存/未提交）之间改过的文件（无 git / 不可达 ⟹ 空）。

    为什么必须含未提交改动（2026-12-25 实测）：覆盖矩阵在**提交前**由合并入口生成，
    若只比 `head..HEAD`，同批改了机制入口的合并会生成「待复核：（无）」，提交后立刻
    `--check` FAIL（f2a291df 就是这样红的）。`git diff <head>` 覆盖 committed + index + worktree。
    """
    if not head or not paths:
        return []
    try:
        p = subprocess.run(["git", "-C", str(sd), "diff", "--name-only", head, "--", *paths],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode != 0:
        return []
    return [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]


def _is_ancestor(sd: Path, ref: str):
    """`ref` 是否为 HEAD 祖先 ⟹ True / False / None（不可判定：无 git、浅克隆、ref 不存在）。

    2026-12-29（合并态修正）：合并进行中 HEAD 仍指向**目标分支**，被合并分支的提交（如复核
    锚点 `bench.reviews.head` 指向刚做的分支提交）不是 HEAD 祖先，但合并提交会同时把
    HEAD 与 MERGE_HEAD 作为父提交 ⟹ 应以两者任一为祖先判定，否则分支提交锚点在合并闸里
    恒报「锚点无效」而阻断合并。
    """
    if not ref:
        return None
    try:
        p = subprocess.run(["git", "-C", str(sd), "merge-base", "--is-ancestor", ref, "HEAD"],
                           capture_output=True, text=True, timeout=60)
        if p.returncode == 0:
            return True
        try:
            mh = subprocess.run(["git", "-C", str(sd), "rev-parse", "--verify", "--quiet",
                                 "MERGE_HEAD"], capture_output=True, text=True, timeout=60)
            mref = (mh.stdout or "").strip()
            if mref:
                p2 = subprocess.run(["git", "-C", str(sd), "merge-base", "--is-ancestor",
                                     ref, mref], capture_output=True, text=True, timeout=60)
                if p2.returncode == 0:
                    return True
        except (OSError, subprocess.SubprocessError):
            pass
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode == 0:
        return True
    if p.returncode == 1:
        return False
    return None


def _bench_scenarios(base: dict) -> dict:
    """基线 → `{suite: [scenario, ...]}`（保持文件内顺序，孤儿判据与矩阵共用）。"""
    out = {}
    for suite, payload in (base.get("benchmarks") or {}).items():
        if not isinstance(payload, dict):
            continue
        names = [str(s["scenario"]) for s in (payload.get("scenarios") or [])
                 if isinstance(s, dict) and s.get("scenario")]
        out[str(suite)] = names
    return out


def _bench_expand(decl: list, scen: dict) -> tuple:
    """展开 `suite:scenario` / `suite:*` → `(具体 refs, issues)`。"""
    refs, issues = [], []
    for raw in decl:
        ref = str(raw or "").strip()
        suite, sep, name = ref.partition(":")
        if not sep or not suite or not name:
            issues.append("bench 引用格式非法：%s（应为 suite:scenario 或 suite:*）" % ref)
            continue
        if suite not in scen:
            issues.append("bench 引用未知套件：%s（基线套件：%s）"
                          % (ref, ", ".join(sorted(scen)) or "无"))
            continue
        if name == "*":
            refs.extend("%s:%s" % (suite, n) for n in scen[suite])
            continue
        if name not in scen[suite]:
            issues.append("bench 场景悬空：%s（基线里不存在 ⟹ 套件改名/删场景后未同步）" % ref)
            continue
        refs.append(ref)
    return refs, issues


def _bench_matrix(reg: dict, sd: Path) -> tuple:
    """bench 维三判据 → `(issues, warnings, stats)`；基线缺失 ⟹ 全静默（裁剪包不误报）。

    登记形态（`references/mechanism-registry.json` 顶层 `bench` 块）::

        "bench": {"map": {"<机制 id>": ["suite:scenario", "suite:*"]},
                  "waivers": {"<机制 id>": "<为什么没有性能面>"},
                  "orphans": {"suite:scenario": "<为什么没有机制认领>"},
                  "reviews": {"<机制 id>": {"head": "<commit>", "reason": "<为什么不用重采>"}}}

    第四项 `reviews`（2026-12-27）：漂移 WARN 的**收口**。入口自基线以来有改动、但人已确认
    该改动不需要重采时，登记复核锚点 `head` + `reason`；`head` 之后入口**再有**改动 ⟹ WARN
    复现（复核绑定提交，不是永久的静音开关）。锚点不在 HEAD 祖先链上、或 reason 为空 ⟹ 红。
    """
    p = sd / _BENCH
    if not p.is_file():
        return [], [], {"baseline": False}
    try:
        base = json.loads(_read(p))
    except ValueError as e:
        return ["bench 基线不可解析：%s: %s" % (type(e).__name__, e)], [], {"baseline": False}
    scen = _bench_scenarios(base)
    mechs = [m for m in (reg.get("mechanisms") or []) if isinstance(m, dict)]
    ids = [str(m.get("id") or "") for m in mechs]
    bsec = reg.get("bench") or {}
    bmap = bsec.get("map") or {}
    bwaive = bsec.get("waivers") or {}
    borpha = bsec.get("orphans") or {}
    breviews = bsec.get("reviews") or {}
    issues, warnings = [], []
    claimed, covered, waived = {}, 0, 0
    for mid, waiver in bwaive.items():
        if mid not in ids:
            issues.append("bench.waivers 引用了未登记机制：%s" % mid)
        if not str(waiver or "").strip():
            issues.append("[%s] bench 豁免缺 reason（禁静默放过）" % mid)
        waived += 1
    for mid in ids:
        decl = [str(x) for x in (bmap.get(mid) or [])]
        has_waiver = mid in bwaive
        if decl and has_waiver:
            issues.append("[%s] bench 场景与豁免只能二选一（豁免即不测，别两写）" % mid)
            continue
        if not decl and not has_waiver:
            issues.append("[%s] 未声明 bench 场景，也没写 bench 豁免（机制 → benchmark 必须表态）" % mid)
            continue
        if has_waiver:
            continue
        covered += 1
        refs, iissues = _bench_expand(decl, scen)
        issues.extend("[%s] %s" % (mid, i) for i in iissues)
        for ref in refs:
            claimed.setdefault(ref, []).append(mid)
    for mid in bmap:
        if mid not in ids:
            issues.append("bench.map 引用了未登记机制：%s" % mid)
    unclaimed = []
    for suite, names in scen.items():
        for n in names:
            ref = "%s:%s" % (suite, n)
            if ref in claimed or ref in borpha:
                continue
            unclaimed.append(ref)
            issues.append("基线场景未被任何机制认领（孤儿）：%s（在 registry 的 bench.map 里登记，"
                          "或进 bench.orphans 并写 reason）" % ref)
    for ref, reason in borpha.items():
        if not str(reason or "").strip():
            issues.append("bench.orphans 条目 %s 缺 reason（禁静默放过）" % ref)
        if ref in claimed:
            issues.append("bench.orphans 条目 %s 已被机制认领 ⟹ 两条登记互相矛盾" % ref)
    head = str(base.get("git_head") or "")
    _HEX = re.compile(r"^[0-9a-f]{7,40}$")
    for mid, rv in breviews.items():
        if mid not in ids:
            issues.append("bench.reviews 引用了未登记机制：%s" % mid)
            continue
        if not (bmap.get(mid) or []):
            issues.append("[%s] 有复核记录却没有 bench.map 场景（豁免机制不需要复核）" % mid)
        rv = rv if isinstance(rv, dict) else {}
        if not str(rv.get("reason") or "").strip():
            issues.append("[%s] 复核记录缺 reason（禁静默放过）" % mid)
        rh = str(rv.get("head") or "").strip()
        if not _HEX.match(rh):
            issues.append("[%s] 复核记录 head 非法（须 7–40 位小写十六进制）：%r" % (mid, rh))
        elif _is_ancestor(sd, rh) is False:
            issues.append("[%s] 复核记录 head（%s）不在 HEAD 祖先链上 ⟹ 锚点无效" % (mid, rh[:8]))
    reviewed = []
    for m in mechs:
        mid = str(m.get("id") or "")
        if not (bmap.get(mid) or []):
            continue
        paths = [str(e) for e in (m.get("entrypoints") or [])]
        hit = _git_changed_paths(sd, head, paths)
        if not hit:
            continue
        rv = breviews.get(mid)
        rv = rv if isinstance(rv, dict) else {}
        rh = str(rv.get("head") or "").strip()
        if str(rv.get("reason") or "").strip() and _is_ancestor(sd, rh) is True:
            _everr = _review_evidence_error(sd, mid, rv, paths)
            if _everr:
                issues.append("[%s] %s" % (mid, _everr))
                continue
            later = _git_changed_paths(sd, rh, paths)
            if not later:
                reviewed.append({"id": mid, "head": rh, "changed": hit})
                continue                    # 已复核且锚点之后无新改动 ⟹ 不再 WARN
            warnings.append("[%s] 复核锚点（%s）之后入口又有改动（%s）⟹ 需重新复核/重采"
                            % (mid, rh[:8], "、".join(later[:3])))
            continue
        warnings.append("[%s] 机制入口自基线（%s）以来有改动（%s）⟹ 对应 bench 场景需复核/重采"
                        % (mid, head[:8], "、".join(hit[:3])))
    stats = {"baseline": True, "git_head": head[:12],
             "scenarios": sum(len(v) for v in scen.values()),
             "claimed": len(claimed), "unclaimed": len(unclaimed),
             "covered_mechs": covered, "waived_mechs": waived,
             "reviewed": reviewed}
    return issues, warnings, stats


def render_coverage(reg: dict, sd: Path) -> str:
    """机制 × bench 覆盖矩阵（确定性文本：registry + 基线 + 漂移告警）。"""
    p = sd / _BENCH
    scen = {}
    if p.is_file():
        try:
            scen = _bench_scenarios(json.loads(_read(p)))
        except ValueError:
            scen = {}
    _issues, warnings, _stats = _bench_matrix(reg, sd)
    breviews = (reg.get("bench") or {}).get("reviews") or {}
    reviewed = _stats.get("reviewed") or []
    bsec = reg.get("bench") or {}
    bmap = bsec.get("map") or {}
    bwaive = bsec.get("waivers") or {}
    borpha = bsec.get("orphans") or {}
    rows = []
    for m in (reg.get("mechanisms") or []):
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "")
        decl = [str(x) for x in (bmap.get(mid) or [])]
        if decl:
            cells = []
            for ref in decl:
                suite, _, name = ref.partition(":")
                if name == "*":
                    cells.append("`%s`（%d 场景）" % (ref, len(scen.get(suite) or [])))
                else:
                    cells.append("`%s`" % ref)
            rows.append((mid, "、".join(cells), "实覆盖"))
        elif mid in bwaive:
            rows.append((mid, "—", "waiver：%s" % str(bwaive.get(mid) or "")))
        else:
            rows.append((mid, "—", "未声明（红）"))
    claimed = set()
    for mid, decl in bmap.items():
        for raw in (decl or []):
            suite, _, name = str(raw).partition(":")
            if name == "*":
                claimed.update("%s:%s" % (suite, n) for n in (scen.get(suite) or []))
            else:
                claimed.add(str(raw))
    total = sum(len(v) for v in scen.values())
    real = [r for r in claimed
            if r.split(":", 1)[1] in (scen.get(r.split(":", 1)[0]) or [])]
    orphan = ["%s:%s" % (s, n) for s, names in scen.items() for n in names
              if "%s:%s" % (s, n) not in claimed and "%s:%s" % (s, n) not in borpha]
    lines = [
        "# 机制 × bench 覆盖矩阵（机器生成，勿手改）", "",
        "> 生成：`python scripts/gk_mechanism_docs.py --write`；事实源 = "
        "`references/mechanism-registry.json` + `references/bench-baseline.json`。",
        "> 判据：悬空 / 未声明 / 孤儿 = 红；机制入口自基线以来有改动 = WARN（bench 需复核）；"
        "`bench.reviews` 登记复核锚点后不再 WARN，锚点之后再有改动 WARN 复现。", "",
        "| 机制 | bench 场景 | 状态 |", "|:--|:--|:--|",
    ]
    lines += ["| `%s` | %s | %s |" % r for r in rows]
    lines += ["", "## 基线场景认领（%d / %d）" % (len(real), total), ""]
    lines += ["- `%s`：%d 场景" % (s, len(n)) for s, n in scen.items()]
    lines += ["", "## 未认领", ""]
    lines += (["- `%s`" % o for o in orphan] or ["（无）"])
    lines += ["", "## 待复核（机制入口自基线以来有改动）", ""]
    lines += (["- %s" % w for w in warnings] or ["（无）"])
    lines += ["", "## 已复核（`bench.reviews` 锚点，%d）" % len(reviewed), ""]
    lines += (["- [%s] head=`%s`：%s" % (r["id"], r["head"][:8],
                                        str((breviews.get(r["id"]) or {}).get("reason") or ""))
               for r in reviewed] or ["（无）"])
    return "\n".join(lines).rstrip() + "\n"


def write_coverage(sd: Path, reg: dict) -> str:
    """写 `references/bench-coverage.md`，返回相对路径。"""
    (sd / _COVERAGE).write_text(render_coverage(reg, sd), encoding="utf-8")
    return _COVERAGE


_DOC_OWNERS = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _strip_docstrings(tree):
    """就地去掉模块/函数/类体首条的 docstring 表达式（注释本就不进 AST）。"""
    for node in ast.walk(tree):
        if not isinstance(node, _DOC_OWNERS):
            continue
        body = getattr(node, "body", None) or []
        if body and isinstance(body[0], ast.Expr):
            val = body[0].value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                node.body = body[1:] or [ast.Pass()]
    return tree


def _norm_ast(src: str):
    """源码 → 结构指纹（去 docstring 后 ast.dump）；语法错误返回 None。

    只比 AST 归一结果、不比文本 diff：纯注释差异本就不进 AST，而缩进与换行变化也不该被
    当成「逻辑改动」—— 文本 diff 会把这两类混为一谈。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    return ast.dump(_strip_docstrings(tree))


def _git_file(sd: Path, rev: str, rel: str):
    """取某提交下某文件的内容（rev + 冒号 + rel）；不可读返回 None。"""
    try:
        p = subprocess.run(["git", "-C", str(sd), "show", "%s:%s" % (rev, rel)],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def _review_evidence_error(sd: Path, mid: str, rv: dict, paths: list) -> str:
    """F2：复核记录须带可验证证据（prev + scope）；返回错误串，空串表示通过。

    两条口径都可机器判定：comments-only 比 prev/head 两版入口的 AST 结构指纹；
    scenarios-unchanged 比基线场景集合与 bench.map 里该机制挂的场景是否原封不动。
    """
    rp = str(rv.get("prev") or "").strip()
    scope = str(rv.get("scope") or "").strip()
    rh = str(rv.get("head") or "").strip()
    if not rp:
        return "复核记录缺 prev ⟹ 无法验证「不需要重采」（补 prev，或删锚点重采基线）"
    if not _REV_HEX.match(rp):
        return "复核记录 prev 非法（须 7–40 位小写十六进制）：%r" % rp
    if _is_ancestor(sd, rp) is False:
        return "复核记录 prev（%s）不在 HEAD 祖先链上" % rp[:8]
    if scope not in _REVIEW_SCOPES:
        return "复核记录 scope 非法：%r（须为 %s）" % (scope, " / ".join(_REVIEW_SCOPES))
    if scope == "comments-only":
        for rel in paths:
            a = _git_file(sd, rp, rel)
            b = _git_file(sd, rh, rel)
            if a is None and b is None:
                continue
            if a is None or b is None:
                return "scope=comments-only，但入口 %s 在 prev..head 间被新增/删除" % rel
            if _norm_ast(a) != _norm_ast(b):
                return ("scope=comments-only，但入口 %s 有注释与 docstring 之外的结构改动 ⟹ "
                        "须重采基线，或改口径为 scenarios-unchanged" % rel)
        return ""
    ja, jb = _git_file(sd, rp, _BENCH), _git_file(sd, rh, _BENCH)
    if ja is None or jb is None:
        return "scope=scenarios-unchanged，但 %s 在 prev..head 间不可读" % _BENCH
    try:
        sa, sb = _bench_scenarios(json.loads(ja)), _bench_scenarios(json.loads(jb))
    except ValueError:
        return "scope=scenarios-unchanged，但基线 JSON 不可解析"
    if sa != sb:
        return "scope=scenarios-unchanged，但基线场景集合在 prev..head 间变了 ⟹ 须重采"
    ra, rb = _git_file(sd, rp, _REGISTRY), _git_file(sd, rh, _REGISTRY)
    try:
        ma = ((json.loads(ra).get("bench") or {}).get("map") or {}).get(mid) if ra else None
        mb = ((json.loads(rb).get("bench") or {}).get("map") or {}).get(mid) if rb else None
    except ValueError:
        return "scope=scenarios-unchanged，但登记表 JSON 不可解析"
    if ma != mb:
        return "scope=scenarios-unchanged，但 bench.map 里该机制挂的场景在 prev..head 间变了 ⟹ 须重采"
    return ""


def check(skill_dir=None, from_ref: str = "", added=None, only: str = "",
          staged: bool = False) -> dict:
    sd = Path(skill_dir) if skill_dir else ROOT
    issues, checks, warnings = [], [], []
    bstats = {"baseline": False}
    try:
        reg = load_registry(sd)
    except (OSError, ValueError) as e:
        return {"ok": False, "checks": [], "warnings": [],
                "issues": ["登记表不可用：%s: %s" % (type(e).__name__, e)]}
    # F1（2026-12-30）：顶层键白名单。判据只看键集合，不看值 —— 误建键（如把复核记录写到
    #   顶层 reviews 而非 bench.reviews）会让后续消费者读空而静默通过，属结构性假绿。
    _extra_top = sorted(k for k in reg if k not in _TOP_KEYS)
    if _extra_top:
        issues.append("登记表顶层出现未声明键：%s（白名单 %s；复核记录应写在 bench.reviews）"
                      % (", ".join(_extra_top), ", ".join(_TOP_KEYS)))
    mechs = [m for m in reg["mechanisms"] if isinstance(m, dict)]
    if not only:
        ids = [str(m.get("id") or "") for m in mechs]
        if len(set(ids)) != len(ids):
            issues.append("机制 id 重复：%s" % ids)
        if not ids or any(not i for i in ids):
            issues.append("机制 id 不得为空")
    covered = {str(e) for m in mechs for e in (m.get("entrypoints") or [])}
    export_mode = not (sd / "docs").is_dir()

    def _export_excluded(rel: str) -> bool:
        """导出树缺席且属排除面的文件 = 预期缺席（与 audit-docs C3 同源）。"""
        if not export_mode or not rel:
            return False
        try:
            from oss_export_surface import is_excluded
            return bool(is_excluded(rel, str(sd)))
        except Exception:
            return False

    for m in mechs:
        mid = str(m.get("id") or "")
        if only and mid != only:
            continue
        doc = str(m.get("doc") or "")
        rel = [str(x) for x in (m.get("entrypoints") or [])]
        tst = [str(x) for x in (m.get("tests") or [])]
        missing = [f for f in rel if not (sd / f).is_file()]
        tmissing = [t for t in tst if not (sd / t).is_file()]
        doc_missing = (not doc) or not (sd / doc).is_file()
        if export_mode and (
                any(_export_excluded(f) for f in missing)
                or any(_export_excluded(t) for t in tmissing)
                or (doc_missing and _export_excluded(doc))):
            continue
        for f in missing:
            issues.append("[%s] 入口脚本缺失：%s" % (mid, f))
        for t in tmissing:
            issues.append("[%s] 测试文件缺失：%s" % (mid, t))
        for key in [str(x) for x in (m.get("cli") or [])]:
            if not _cli_registered(sd, key):
                issues.append("[%s] CLI 入口未在 gatekeeper-cli.sh 注册：%s" % (mid, key))
        if doc_missing:
            issues.append("[%s] 正本文档缺失：%s" % (mid, doc or "（未声明）"))
            continue
        text = _read(sd / doc)
        if block_start(mid) not in text or block_end(mid) not in text:
            issues.append("[%s] %s 缺 GK-MECH 标记（运行 --write 生成）" % (mid, doc))
            continue
        try:
            fresh = render_block(m, sd)
        except OSError as e:
            issues.append("[%s] 事实块无法派生：%s" % (mid, e))
            continue
        if _replace_block(text, fresh, mid) != text:
            issues.append("[%s] %s 的 GK-MECH 块与活代码不一致（跑 --write）" % (mid, doc))
        checks.append({"id": mid, "doc": doc, "entrypoints": len(rel)})
    if not only:
        pats, wissues = _waivers(reg)
        issues.extend(wissues)
        pattern = str((reg.get("coverage") or {}).get("glob") or "scripts/gk_*.py")
        if added is None:
            added = _git_added(sd, from_ref, pattern) if from_ref else []
            if staged:
                for f in _git_staged_added(sd, pattern):
                    if f not in added:
                        added.append(f)
        for f in added:
            if f in covered or any(fnmatch.fnmatchcase(f, p) for p in pats):
                continue
            issues.append("新增脚本未登记机制正本：%s（补 registry 入口，或写 waiver + reason）" % f)
        # 2026-12-24（owner 裁定「加非阻断 WARN」）：机制**语义**改动 ⟹ 正本散文应同批更新。
        #   判据：本批触及某机制的入口脚本，而该机制正本文档**未**同批改动 ⟹ 一条 warnings
        #   （**不**进 issues ⟹ 不判红、不阻断合并；脚本小改未必需要改文档，噪声由人裁）。
        chg = set(_git_changes(sd, from_ref=from_ref, staged=staged))
        if chg:
            for m in mechs:
                mid = str(m.get("id") or "")
                doc = str(m.get("doc") or "")
                if not doc or doc in chg:
                    continue
                hit = [str(e) for e in (m.get("entrypoints") or []) if str(e) in chg]
                if hit:
                    warnings.append(
                        "[%s] 入口脚本有改动（%s）但正本 %s 未同批更新 —— 若属机制语义变更请补正本"
                        % (mid, "、".join(hit[:3]), doc))
        # bench 维（2026-12-25）：悬空/未声明/孤儿 = issues；机制入口漂移 = warnings；
        #   覆盖矩阵是生成物 ⟹ 与派生结果不一致即红（跑 --write）。
        bissues, bwarns, bstats = _bench_matrix(reg, sd)
        issues.extend(bissues)
        warnings.extend(bwarns)
        if (sd / _BENCH).is_file():
            want = render_coverage(reg, sd)
            cur = _read(sd / _COVERAGE) if (sd / _COVERAGE).is_file() else ""
            if cur != want:
                issues.append("bench 覆盖矩阵 %s 缺失或与登记表/基线不一致（跑 --write）" % _COVERAGE)
    return {"ok": not issues, "checks": checks, "issues": issues, "warnings": warnings,
            "bench": bstats}


def write(skill_dir=None) -> dict:
    sd = Path(skill_dir) if skill_dir else ROOT
    reg = load_registry(sd)
    changed = []
    export_mode = not (sd / "docs").is_dir()

    def _export_excluded(rel: str) -> bool:
        """导出树里被排除面删掉的文档 = 预期缺席（与 check 的 export_mode 同源）。"""
        if not export_mode or not rel:
            return False
        try:
            from oss_export_surface import is_excluded
            return bool(is_excluded(rel, str(sd)))
        except Exception:
            return False

    for m in reg["mechanisms"]:
        mid = str(m.get("id") or "")
        doc = str(m.get("doc") or "")
        p = sd / doc
        if not doc or not p.is_file():
            # 2026-12-29：导出树内被排除文档缺席属预期 ⟹ 跳过（不阻断覆盖矩阵重算）
            if _export_excluded(doc):
                continue
            raise ValueError("[%s] 正本文档缺失：%s" % (mid, doc or "（未声明）"))
        text = _read(p)
        new = _replace_block(text, render_block(m, sd), mid)
        if new != text:
            p.write_text(new, encoding="utf-8")
            if doc not in changed:
                changed.append(doc)
    # bench 覆盖矩阵是生成物（与 GK-MECH 块同理：禁手改，写后即校验一致）
    cov = sd / _COVERAGE
    before = _read(cov) if cov.is_file() else ""
    ref = write_coverage(sd, reg)
    if _read(sd / ref) != before and ref not in changed:
        changed.append(ref)
    return {"ok": True, "changed": changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_mechanism_docs.py")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--id", default="", help="只校验单个机制（事实块内展示的校验命令用）")
    ap.add_argument("--from", dest="from_ref", default="", help="覆盖度区间起点（私仓生效）")
    ap.add_argument("--staged", action="store_true",
                    help="覆盖度并查暂存区新增（合并进行中：新脚本尚未进 HEAD）")
    ap.add_argument("--skill-dir", default="")
    ap.add_argument("--json", action="store_true")
    # 2026-12-30（ECC-0B2BF0AC8468 F3）：原先 WARN 只打印、不影响 ok ⟹ 发版预检第 16 项照样
    #   PASS，可以带着「bench 待复核/重采」发版。--strict 把 WARN 升级为失败（发版语境用）。
    ap.add_argument("--strict", action="store_true",
                    help="bench 复核 WARN 视同失败（发版语境用）")
    ns = ap.parse_args(argv)
    try:
        if ns.write:
            out = write(ns.skill_dir)
        else:
            out = check(ns.skill_dir, from_ref=ns.from_ref, only=ns.id, staged=ns.staged)
    except (OSError, ValueError) as e:
        out = {"ok": False, "issues": ["%s: %s" % (type(e).__name__, e)], "checks": []}
    if ns.strict and not ns.write and out.get("warnings"):
        out = dict(out)
        out["issues"] = list(out.get("issues") or []) + [
            "--strict 升级 WARN：%s" % w for w in out["warnings"]]
        out["ok"] = False
    if ns.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for i in out.get("issues") or []:
            print("FAIL " + i)
        for w in out.get("warnings") or []:
            print("WARN " + w)
        print("OK" if out.get("ok") else "NOT OK")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
