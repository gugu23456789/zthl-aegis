#!/usr/bin/env python3
"""gk_release_preflight.py — 发版预检安全网（2026-11-04）。

为什么存在
==========
release.yml 与发布脚本是**两个独立事实源**，二者漂移只在 tag 推上去后才暴露：
v0.9.6.8–v0.9.6.10 连续三版在 `pack` 步 argparse 退出 2（workflow 传 `--source-*`、
`pack_release.py` 不认），且 publish 步要求的 `dist/PROVENANCE.json` 从未产出。
本脚本把这些契约在**打包前**变成可执行判据（fail-loud），而不是等 CI 红。

二十七项检查（全部确定性、零网络）
================================
1. `pack_contract`   workflow 中 `pack_release.py` 用到的 flag ⊆ 脚本 parser 支持的 flag；
2. `pack_fixture`    用最小夹具真跑一次 `pack(... --source-*)`，断言 zip / manifest /
                     PROVENANCE 三件套产出且来源字段可核；
3. `docgen`          `gk_docgen_facts.py check` 必须 PASS（事实块未漂移）；
4. `doc_features`    常驻功能覆盖门（`--skip-facts`，避免与 3 重复）；
5. `doc_align`       `gk_doc_align.py --summary` 的 FAIL 级检查器（WARN 放行）；
6. `list_registry`   `references/list-registry.json` 与源码一致（`--check` 漂移即红）；
7. `package_integrity` 命令 / 插件 / 钩子注册面必须有载体；
8. `ci_security_lint` CI 最小权限 / SHA pin / run 注入；
9. `release_assets`  publish 步必须挂 7 个资产（5 核心 + 2 基准），否则发版资产静默缺项；
10. `workflow_paths` workflow `run:` 引用的仓库内路径必须**存在**，或登记在
                     `references/ci-external-paths.json`（带 reason）。
11. `repo_index`      `FILES.md` / `llms.txt` 必须与当前公开面一致（`gk_repo_index.py --check`）；
12. `vendor_artifact` 随包 wheel 三件套自洽：`PROVENANCE.json` ↔ `SHA256SUMS` ↔ 实际文件哈希；
13. `release_notes`   `--version` 给定时要求 `RELEASE-NOTES-v<ver>.md` 存在，并跑
                     `gk_release_notes.py check` 的 C1/C2（防静默退回 `--generate-notes`）；
14. `bench_baseline`  基线不得过期（`stale_after_commits`）且必须含 `amp_per_state` 口径；
15. `bench_regression` 发布前性能门：state / gate / satellite 三套 quick 与基线比对，
                     **仅真回归判红**；口径不匹配 / 机制变化只提示。`GK_PREFLIGHT_BENCH=0` 可跳过。
16. `mechanism_docs`  机制正本闸（2026-11-16）：登记机制的 GK-MECH 事实块必须与活代码一致；
                     `上一版..HEAD` 新增的机制脚本必须登记（或带 reason 豁免）；
17. `comment_integrity` 注释/docstring 完整性 + 正确性（2026-12-29）：最近 20 提交触及的
                     Python 文件必须有模块 docstring；新增行公开 def/class 必须有 docstring；
                     新增行无 TODO/FIXME/XXX/TBD/WIP 占位符与冲突标记；注释点名路径必须存在；
18. `commit_message`   commit 注释完整性/正确性（2026-12-29）：最近 20 提交必须符合
                     Conventional Commits（支持 `a+b` 复合类型/scope）、非空摘要、无占位符、≤140 字符；
19. `paper_facts`    论文可用事实块刷新 + 增量扩展完整性（2026-12-29）：`measurements.json`
                     必须与基线一致且覆盖全部套件（`--expect-suites`）；论文仓可达时跑论文框架漂移检查。

20. public_history    公开副本的未发布增量不得出现导出排除面路径（排除面 = oss_scrub 白名单）；
21. public_head_match 公开 HEAD 树与导出树逐文件一致（以 git 索引为准，运行期产物不在内）；
22. public_tag_registry 公开 tag 必须落在 release-line 登记版本或冻结基线内（未登记 tag = 可能指向未发布快照）；
23. zenodo_contract   Zenodo 归档面离线契约（archive.json 标识 / 重试与长超时在位 / 补档入口在位）；
24. release_triangulation 发布三面对账（2026-12-30）：私仓 tag / 公开 tag（导出清单 source_commit +
                     tree_sha256）/ Zenodo（archive.json 的 record 与 zip sha256）；任一面缺失 =
                     SKIP 并写明缺哪一面（不假绿）。不得写成两棵 git 树直接相等（导出有匿名化）。
25. bench_workflow_artifacts bench 工作流产物名一致性（2026-12-31）：compare 的 --<suite> 输入
                     basename 必须由前序步骤实际产出（gk_bench_<suite>-<mode>.json 或重定向目标）。
26. install_surface    安装/卸载 ↔ 导出面 回环核对（2026-12-31）：安装面清单新鲜 / dry-run 安装
                     结果与清单一致 / dry-run 卸载无残留。
27. claim_facts       对外声明数字单一事实源（V2-T3，2027-01-01）：references/claim-facts.json 与活
                     文件复算逐键一致，且 README/SKILL 中「N 项」的 N 均已登记（旧数字标 retired 禁引用）。
用法：`python scripts/gk_release_preflight.py [--json] [--version vX.Y.Z]`；
退出码 0 = 全绿，1 = 有失败。
`oss_scrub.py export` 会在**导出树**内自动再跑一次（`--skip-preflight` 可显式跳过）。
"""
import argparse
import ast
import fnmatch
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
_WORKFLOW_DIR = ROOT / ".github" / "workflows"
_CI_EXTERNAL = ROOT / "references" / "ci-external-paths.json"
_VENDOR = ROOT / "vendor" / "bashpy"
_SCRIPTS = str(ROOT / "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

# publish 步必须出现的 7 个资产（前 5 核心 + 后 2 基准）
_REQUIRED_ASSETS = (
    "zthl-aegis-$VERSION.zip",
    "dist/SHA256SUMS",
    "dist/PROVENANCE.json",
    "dist/SBOM.cdx.json",
    "dist/release-manifest.json",
    "dist/bench/release.json",
    "dist/bench/release-compare.json",
)


def _shell_block(text: str, needle: str) -> str:
    """取出含 `needle` 的那条命令及其 `\\` 续行（YAML `run: |` 块内的 shell 文本）。"""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if needle not in ln:
            continue
        out = [ln]
        j = i
        while lines[j].rstrip().endswith("\\") and j + 1 < len(lines):
            j += 1
            out.append(lines[j])
        return "\n".join(out)
    return ""


def _window(text: str, needle: str, before: int = 30, after: int = 15) -> str:
    """取 `needle` 前后窗口（用于 publish 步：资产列表可能写在 `gh release create` **之前**）。"""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if needle in ln:
            return "\n".join(lines[max(0, i - before): i + after + 1])
    return ""


def _flags(block: str) -> set:
    return set(re.findall(r"--[a-z][a-z0-9-]*", block))


def pack_contract(workflow: str, parser=None) -> dict:
    """workflow 用的 pack 参数必须都在脚本 parser 里（反之不要求）。"""
    import pack_release as P
    ap = parser or P.build_parser()
    supported = {o for a in ap._actions for o in a.option_strings if o.startswith("--")}
    block = _shell_block(workflow, "pack_release.py")
    if not block:
        return {"id": "pack_contract", "status": "FAIL", "detail": "workflow 未找到 pack_release.py 调用"}
    used = _flags(block)
    missing = sorted(used - supported)
    if missing:
        return {"id": "pack_contract", "status": "FAIL",
                "detail": "workflow 传了脚本不认的参数: %s" % ", ".join(missing)}
    return {"id": "pack_contract", "status": "PASS",
            "detail": "flags ⊆ parser（%d 个）" % len(used)}


def pack_fixture() -> dict:
    """最小夹具真跑一次打包：三件套 + 来源绑定。"""
    import pack_release as P
    tmp = Path(tempfile.mkdtemp(prefix="gk-preflight-"))
    tree = tmp / "tree"
    (tree / "scripts").mkdir(parents=True)
    (tree / "LICENSE").write_text("Mulan PSL v2\n", encoding="utf-8")
    (tree / "README.md").write_text("preflight\n", encoding="utf-8")
    (tree / "scripts" / "a.py").write_text("print(1)\n", encoding="utf-8")
    out = tmp / "dist"
    try:
        r = P.pack(str(tree), str(out), "v0.0.0-preflight",
                   source_repo="org/repo", source_commit="deadbeef", source_tag="v0.0.0")
    except SystemExit as e:
        return {"id": "pack_fixture", "status": "FAIL", "detail": "pack SystemExit: %s" % e}
    prov_p = out / "PROVENANCE.json"
    need = [out / "zthl-aegis-v0.0.0-preflight.zip", out / "SHA256SUMS",
            out / "release-manifest.json", prov_p]
    miss = [p.name for p in need if not p.is_file()]
    if not r.get("ok") or miss:
        return {"id": "pack_fixture", "status": "FAIL",
                "detail": "产出缺失: %s" % (", ".join(miss) or "pack ok=false")}
    prov = json.loads(prov_p.read_text(encoding="utf-8"))
    if prov.get("source") != {"repo": "org/repo", "commit": "deadbeef", "tag": "v0.0.0"}:
        return {"id": "pack_fixture", "status": "FAIL",
                "detail": "PROVENANCE.source 不符: %r" % (prov.get("source"),)}
    return {"id": "pack_fixture", "status": "PASS",
            "detail": "zip + SHA256SUMS + manifest + PROVENANCE 四件套"}


def _run_json(args: list) -> dict:
    p = subprocess.run([sys.executable] + args, cwd=str(ROOT),
                       capture_output=True, text=True, timeout=180)
    try:
        return json.loads(p.stdout or "{}")
    except ValueError:
        return {"ok": False, "error": (p.stderr or p.stdout or "")[-300:], "rc": p.returncode}


def docgen_check() -> dict:
    r = _run_json([str(ROOT / "scripts" / "gk_docgen_facts.py"), "check"])
    ok = r.get("status") == "PASS"
    return {"id": "docgen", "status": "PASS" if ok else "FAIL",
            "detail": r.get("detail") or r.get("error") or "status=%r" % r.get("status")}


def doc_features_check() -> dict:
    r = _run_json([str(ROOT / "scripts" / "gk_doc_features.py"), "--skip-facts", "--json"])
    ok = bool(r.get("ok"))
    return {"id": "doc_features", "status": "PASS" if ok else "FAIL",
            "detail": ("checked=%s missing=%d" % (r.get("checked"), len(r.get("missing") or [])))
                      if ok else json.dumps(r.get("missing") or r, ensure_ascii=False)[:300]}


def release_assets(workflow: str) -> dict:
    block = _window(workflow, "gh release create", before=40, after=15)
    if not block:
        return {"id": "release_assets", "status": "FAIL",
                "detail": "workflow 未找到 gh release create"}
    missing = [a for a in _REQUIRED_ASSETS if a not in block]
    if missing:
        return {"id": "release_assets", "status": "FAIL",
                "detail": "发布资产缺项: %s" % ", ".join(missing)}
    return {"id": "release_assets", "status": "PASS",
            "detail": "7 个上传件已挂载（网页另显示 2 个自动源码包 zip/tar.gz ⟹ 共见 9 项）"}


# ── workflow 引用的仓库路径（导出面一致性）────────────────────────────────────
# 只扫 `run:` 块（注释/说明里的路径不算依赖）；`$VERSION` 之类的动态片段因 `$` 不在字符类里
# 自然截断 ⟹ 不会误判。
_PATH_RX = re.compile(
    r"(?<![\w./-])((?:docs|references|scripts|monitor-schemas|assets|RELEASE-NOTES)"
    r"/[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+)")
_RUN_RX = re.compile(r"^(\s*)(?:-\s*)?run:\s*(\|[-+]?)?\s*(.*)$")


def _run_blocks(text: str) -> list:
    """取出 workflow 里所有 `run:` 的 shell 文本（块标量按缩进收尾）。"""
    lines = text.splitlines()
    out, i = [], 0
    while i < len(lines):
        m = _RUN_RX.match(lines[i])
        if not m:
            i += 1
            continue
        indent, body = len(m.group(1)), []
        if m.group(2):                                # run: |
            i += 1
            while i < len(lines):
                ln = lines[i]
                if ln.strip() and (len(ln) - len(ln.lstrip())) <= indent:
                    break
                body.append(ln)
                i += 1
        else:                                          # run: <inline>
            body.append(m.group(3))
            i += 1
        out.append("\n".join(body))
    return out


def load_ci_external() -> tuple:
    """→ `(entries, error)`；文件缺失视为空表（不阻断），格式错 fail-closed。"""
    if not _CI_EXTERNAL.is_file():
        return [], ""
    try:
        data = json.loads(_CI_EXTERNAL.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [], "references/ci-external-paths.json 不可解析: %s" % e
    entries = data.get("paths") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], "references/ci-external-paths.json 缺 paths 列表"
    for e in entries:
        if not isinstance(e, dict) or not str(e.get("glob") or "").strip():
            return [], "ci-external-paths 条目缺 glob: %r" % (e,)
        if not str(e.get("reason") or "").strip():
            return [], "ci-external-paths 条目 %r 缺 reason" % e.get("glob")
    return entries, ""


def workflow_paths() -> dict:
    """workflow `run:` 引用的仓库路径：存在 或 在允许清单（带 reason）。"""
    files = sorted(list(_WORKFLOW_DIR.glob("*.yml")) + list(_WORKFLOW_DIR.glob("*.yaml")))
    if not files:
        return {"id": "workflow_paths", "status": "FAIL",
                "detail": "未找到任何 workflow（%s）" % _WORKFLOW_DIR}
    refs = {}
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError as e:
            return {"id": "workflow_paths", "status": "FAIL",
                    "detail": "读不到 %s: %s" % (f.name, e)}
        for block in _run_blocks(text):
            for m in _PATH_RX.finditer(block):
                refs.setdefault(m.group(1), set()).add(f.name)
    entries, err = load_ci_external()
    if err:
        return {"id": "workflow_paths", "status": "FAIL", "detail": err}
    globs = {str(e["glob"]): str(e["reason"]) for e in entries}

    def _allow(p: str) -> bool:
        return any(fnmatch.fnmatchcase(p, g) for g in globs)

    missing = sorted(p for p in refs if not (ROOT / p).exists() and not _allow(p))
    stale = sorted(g for g in globs if not any(fnmatch.fnmatchcase(p, g) for p in refs))
    if missing or stale:
        bits = []
        if missing:
            bits.append("缺失未登记: %s" % ", ".join(missing[:6]))
        if stale:
            bits.append("允许清单过期（无引用）: %s" % ", ".join(stale[:6]))
        return {"id": "workflow_paths", "status": "FAIL", "detail": "；".join(bits)}
    return {"id": "workflow_paths", "status": "PASS",
            "detail": "%d 个引用路径 / 允许清单 %d 条" % (len(refs), len(globs))}


def repo_index_check() -> dict:
    """`FILES.md` / `llms.txt` 与公开面一致（移动端/抓取入口不漂移）。"""
    r = _run_json([str(ROOT / "scripts" / "gk_repo_index.py"), "--check", "--json"])
    ok = bool(r.get("ok"))
    return {"id": "repo_index", "status": "PASS" if ok else "FAIL",
            "detail": ("files=%s" % r.get("files")) if ok
                      else "；".join(r.get("issues") or ["check 失败"])[:300]}


def vendor_artifact() -> dict:
    """随包 wheel 三件套自洽：PROVENANCE ↔ SHA256SUMS ↔ 实际文件（版本/文件名/哈希）。"""
    import hashlib
    if not _VENDOR.is_dir():
        return {"id": "vendor_artifact", "status": "FAIL",
                "detail": "vendor/bashpy 不存在（本体随包后不该缺）"}
    whls = sorted(_VENDOR.glob("zthl_bashpy_migrate-*.whl"))
    if len(whls) != 1:
        return {"id": "vendor_artifact", "status": "FAIL",
                "detail": "wheel 数量应为 1（实际 %d）" % len(whls)}
    w = whls[0]
    actual = hashlib.sha256(w.read_bytes()).hexdigest()
    try:
        prov = json.loads((_VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))
        sums = (_VENDOR / "SHA256SUMS").read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        return {"id": "vendor_artifact", "status": "FAIL",
                "detail": "读不到 PROVENANCE.json / SHA256SUMS: %s" % e}
    problems = []
    if str(prov.get("artifact") or "") != w.name:
        problems.append("PROVENANCE.artifact≠%s" % w.name)
    if str(prov.get("sha256") or "").lower() != actual:
        problems.append("PROVENANCE.sha256≠实际哈希")
    ver = str(prov.get("version") or "")
    if ver and not w.name.startswith("zthl_bashpy_migrate-%s-" % ver):
        problems.append("PROVENANCE.version=%s 与文件名不符" % ver)
    want = ""
    for ln in sums.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == w.name:
            want = parts[0].strip().lower()
    if want != actual:
        problems.append("SHA256SUMS 未登记或与文件不符")
    if problems:
        return {"id": "vendor_artifact", "status": "FAIL", "detail": "；".join(problems)}
    return {"id": "vendor_artifact", "status": "PASS",
            "detail": "%s / %s…" % (ver or w.name, actual[:12])}


def _run_text(args, timeout=300):
    """跑子进程并保留文本输出（用于只打印表格/文本的门）。"""
    return subprocess.run([sys.executable] + args, cwd=str(ROOT),
                          capture_output=True, text=True, timeout=timeout)


def doc_align_check() -> dict:
    """`gk_doc_align.py --summary`：只把 FAIL 级（issues>0）判红；WARN 放行。

    导出树（无 `docs/`）追加 `--release`：导出排除面文档缺席属预期，检查器降级 SKIP；
    否则公开树预检会因 `docs/` 不在包内而恒红。

    ⚠ 判据是 **`docs/` 是否随包**，不是有没有 `.git`：公开工作副本本身是 git 仓
    （有 `.git`、无 `docs/`），按 `.git` 判会退回全量模式 ⟹ 恒红 4 项（2026-11-16 实测 CI）。
    """
    args = [str(ROOT / "scripts" / "gk_doc_align.py"), "--summary"]
    if not (ROOT / "docs").is_dir():
        args.append("--release")
    try:
        p = _run_text(args, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return {"id": "doc_align", "status": "FAIL", "detail": "执行失败：%s" % e}
    head = next((ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()), "")
    ok = p.returncode == 0
    return {"id": "doc_align", "status": "PASS" if ok else "FAIL",
            "detail": head or (p.stderr or "")[-200:] or "rc=%s" % p.returncode}


def list_registry_check() -> dict:
    """`gk_list_registry.py --check`：裁决面清单与源码漂移即红。"""
    try:
        p = _run_text([str(ROOT / "scripts" / "gk_list_registry.py"), "--check"], timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return {"id": "list_registry", "status": "FAIL", "detail": "执行失败：%s" % e}
    if p.returncode == 0:
        return {"id": "list_registry", "status": "PASS", "detail": "list-registry 无漂移"}
    lines = [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]
    return {"id": "list_registry", "status": "FAIL",
            "detail": "；".join(lines[:4]) or (p.stderr or "")[-200:]}


def package_integrity_check() -> dict:
    """命令 / 插件 / 钩子注册面必须有载体（release.yml verify 已跑，这里前移）。"""
    r = _run_json([str(ROOT / "scripts" / "gk_package_integrity.py"), "--json"])
    ok = bool(r.get("ok"))
    return {"id": "package_integrity", "status": "PASS" if ok else "FAIL",
            "detail": ("errors=%s warnings=%s" % (r.get("errors"), r.get("warnings")))
                      if ok else json.dumps(r.get("issues") or r, ensure_ascii=False)[:300]}


def ci_security_lint_check() -> dict:
    """CI 最小权限 / SHA pin / run 注入（release.yml verify 已跑，这里前移）。

    **依赖缺失 ≠ 契约违规**：`gk_ci_security_lint.py` 无 PyYAML 时返回的 issues 只有
    `{"error": ...}`、没有 `workflow` 键（见该脚本 172 行），属环境能力不足 ⟹ 记 WARN
    跳过；真实违规一定带 `workflow` 键，仍判 FAIL（不掩盖）。
    """
    r = _run_json([str(ROOT / "scripts" / "gk_ci_security_lint.py"), "--json"])
    ok = bool(r.get("ok"))
    issues = r.get("issues") or []
    dep_only = bool(issues) and all(
        isinstance(i, dict) and "error" in i and "workflow" not in i for i in issues)
    if not ok and dep_only:
        return {"id": "ci_security_lint", "status": "WARN",
                "detail": "依赖缺失，跳过：" + json.dumps(issues, ensure_ascii=False)[:240]}
    return {"id": "ci_security_lint", "status": "PASS" if ok else "FAIL",
            "detail": ("checks=%s workflows=%s" % (r.get("checks"), len(r.get("workflows") or [])))
                      if ok else json.dumps(issues or r, ensure_ascii=False)[:300]}


def _prev_tag(version: str = "") -> str:
    """上一版本 tag（按版本排序取第一个非当前版本）。"""
    try:
        out = subprocess.check_output(["git", "-C", str(ROOT), "tag", "--sort=-v:refname"],
                                      text=True, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 — 非 git 环境
        return ""
    for t in out.split():
        if t != version:
            return t
    return ""


# 研究/投稿面词表（与 oss_scrub.RESEARCH_LINE_RX 同口径；预检在导出树里自持一份，
#   因为 oss_scrub 属私仓专属、公开树没有该模块）。
_RELEASE_RESEARCH_RX = re.compile(
    r"(venue|openreview|rebuttal|投稿|期刊|审稿|论文|抽奖|票仓|paper|ccf"
    r"|dissemination|opcap|post36|atc\s*20)", re.I)


def release_notes_check(version: str) -> dict:
    """`--version` 给定时：说明文件必须存在，且 C1/C2 机检通过。"""
    v = str(version or "").strip()
    if not v:
        return {"id": "release_notes", "status": "SKIP",
                "detail": "未传 --version ⟹ 不校验发布说明"}
    if not v.startswith("v"):
        v = "v" + v
    notes = ROOT / "RELEASE-NOTES" / ("RELEASE-NOTES-%s.md" % v)
    if not notes.is_file():
        return {"id": "release_notes", "status": "FAIL",
                "detail": "缺 %s（禁止退回 --generate-notes 静默发版）"
                          % notes.relative_to(ROOT).as_posix()}
    # 只在**导出树**里判：私仓的 notes 是「发布账本」，本就允许列内部面；导出后才必须干净。
    if not (ROOT / "docs").is_dir():
        _t = notes.read_text(encoding="utf-8", errors="replace")
        _hit = sorted({m.group(0).lower() for m in _RELEASE_RESEARCH_RX.finditer(_t)})
        if _hit:
            return {"id": "release_notes", "status": "FAIL",
                    "detail": "公开 Release Notes 含研究/投稿面 %d 处（%s）⟹ 导出时须过滤"
                              % (len(_hit), ", ".join(_hit[:5]))}
    prev = _prev_tag(v)
    args = [str(ROOT / "scripts" / "gk_release_notes.py"), "check", "--notes", str(notes)]
    if prev:
        args += ["--from", prev]
    # 2026-11-16 实测：worktree 落在 drvfs（/mnt/c）时，`git log`/`diff` 逐提交往返
    #   会让本项 >120s ⟹ 预检误红。给足 300s（本项仍是本地只读，无网络）。
    try:
        p = _run_text(args, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return {"id": "release_notes", "status": "FAIL", "detail": "检查执行失败：%s" % e}
    if p.returncode == 0:
        return {"id": "release_notes", "status": "PASS",
                "detail": "%s + C1/C2（from %s）" % (notes.name, prev or "无")}
    bad = [x.strip() for x in (p.stdout or "").splitlines() if x.strip().startswith("FAIL")]
    return {"id": "release_notes", "status": "FAIL",
            "detail": "；".join(bad[:4]) or (p.stderr or "")[-200:]}


def _commits_since(base_head: str) -> int:
    """基线 commit → HEAD 的提交数（无基线/非 git ⟹ 0）。"""
    if not base_head:
        return 0
    try:
        out = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-list", "--count", "%s..HEAD" % base_head],
            text=True, stderr=subprocess.DEVNULL)
        return int(out.strip() or 0)
    except Exception:  # noqa: BLE001 — 非 git / 基线不可达
        return 0


def bench_baseline_check() -> dict:
    """基线不得过期，且 state 场景必须带 `amp_per_state` 口径。"""
    p = ROOT / "references" / "bench-baseline.json"
    if not p.is_file():
        return {"id": "bench_baseline", "status": "FAIL",
                "detail": "缺 references/bench-baseline.json"}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"id": "bench_baseline", "status": "FAIL", "detail": "基线不可解析：%s" % e}
    problems = []
    head = str(d.get("git_head") or "")
    if not head:
        problems.append("缺 git_head")
    else:
        limit = int(d.get("stale_after_commits", 150) or 150)
        age = _commits_since(head)
        if age > limit:
            problems.append("落后 %d 提交（阈值 %d）" % (age, limit))
    st = (((d.get("benchmarks") or {}).get("state") or {}).get("scenarios") or [])
    if not st:
        problems.append("state 场景为空")
    elif not any(s.get("amp_per_state") is not None for s in st):
        problems.append("state 场景缺 amp_per_state（口径过旧）")
    if problems:
        return {"id": "bench_baseline", "status": "FAIL", "detail": "；".join(problems)}
    return {"id": "bench_baseline", "status": "PASS",
            "detail": "head=%s / 场景 %d / amp_per_state 在" % (head[:8], len(st))}


_BENCH_QUICK = (("state", "gk_bench_state.py"),
                ("gate", "gk_bench_gate.py"),
                ("satellite", "gk_bench_satellite.py"))


def bench_regression() -> dict:
    """发布前性能门（2026-11-14 扩面）：state / gate / satellite 三套 quick 与基线比对 + 归因。

    判红**仅限**：硬失败（失败写 / 崩溃 checksum / tmp 残留 / 场景 ok=false）与
    `diagnose` 归类为 `regression`（机制模块未变 + 口径一致 + 超阈）。
    口径不匹配 / 机制变化 / 基线过时 ⟹ **PASS + 提示**。
    跳过条件：`GK_PREFLIGHT_BENCH=0`、无 `.git`（导出树）、无基线、无 bench 脚本。
    """
    if os.environ.get("GK_PREFLIGHT_BENCH", "1") == "0":
        return {"id": "bench_regression", "status": "SKIP",
                "detail": "GK_PREFLIGHT_BENCH=0（显式跳过）"}
    if not (ROOT / ".git").exists():
        return {"id": "bench_regression", "status": "SKIP",
                "detail": "无 .git（导出树）⟹ 基线不可定位，跳过性能门"}
    baseline_p = ROOT / "references" / "bench-baseline.json"
    if not baseline_p.is_file():
        return {"id": "bench_regression", "status": "SKIP", "detail": "缺 bench-baseline.json"}
    cur = {}
    try:
        for key, script in _BENCH_QUICK:
            path = ROOT / "scripts" / script
            if not path.is_file():
                return {"id": "bench_regression", "status": "SKIP",
                        "detail": "缺 scripts/%s" % script}
            p = subprocess.run([sys.executable, str(path), "--quick", "--json"],
                               cwd=str(ROOT), capture_output=True, text=True, timeout=600)
            cur[key] = json.loads(p.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"id": "bench_regression", "status": "FAIL",
                "detail": "quick bench 执行失败：%s" % e}
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import gk_bench_compare as BC
        baseline = json.loads(baseline_p.read_text(encoding="utf-8"))
        # 只比**当前档位存在的场景**；quick 已是 full 的同名子集，裁剪只为防旧基线缺段。
        trimmed = {}
        for key, doc in cur.items():
            names = {s.get("scenario") for s in (doc.get("scenarios") or [])}
            sec = ((baseline.get("benchmarks") or {}).get(key) or {})
            trimmed[key] = dict(sec, scenarios=[s for s in (sec.get("scenarios") or [])
                                                if s.get("scenario") in names])
        baseline = dict(baseline, benchmarks=trimmed)
        # 跨环境（基线 Windows vs 当前 Linux）ratio 不可直接比：降级为 WARN，只留硬失败。
        env_same = str((baseline.get("environment") or {}).get("os") or "") == platform.platform()
        res = BC.compare(baseline, cur, tolerance=1.25, only=list(cur), no_ratio=not env_same)
        dg = BC.diagnose(res, baseline, cur, repo=str(ROOT))
    except Exception as e:  # noqa: BLE001 — 边界：对比器自身异常按红（不静默放行）
        return {"id": "bench_regression", "status": "FAIL",
                "detail": "对比/归因失败：%s: %s" % (type(e).__name__, e)}

    # 2026-12-30（CI 事故）：绝对不变量 inv.* 建立在 p99/p50 的**稳定估计**上；共享 runner（Linux）
    #   与基线采集机（Windows）跨环境时这两个量本身不可比 ⟹ 与 ratio 同口径降级 WARN，
    #   但必须显式露头（写进 detail + 附指标名），不得静默丢弃；同环境仍判红。
    inv_downgraded = []
    if not env_same:
        inv_downgraded = [v for v in res.get("violations", [])
                          if str(v.get("metric", "")).startswith("inv.")]
        inv_downgraded += [it for it in dg.get("items", [])
                           if it.get("kind") == "regression"
                           and str(it.get("metric", "")).startswith("inv.")]
        if inv_downgraded:
            drop = {id(x) for x in inv_downgraded}
            res["violations"] = [v for v in res.get("violations", []) if id(v) not in drop]
            dg["items"] = [it for it in dg.get("items", []) if id(it) not in drop]

    hard = [v for v in res.get("violations", [])
            if str(v.get("metric", "")).startswith(
                ("state.failed", "state.crash", "state.ok", "gate.ok", "satellite.ok"))]
    regress = [it for it in dg.get("items", []) if it.get("kind") == "regression"]
    if hard or regress:
        bits = ["硬失败 %d" % len(hard) if hard else "",
                "真回归 %d" % len(regress) if regress else ""]
        detail = "；".join(x for x in bits if x)
        sample = []
        for it in (hard + regress)[:3]:
            v = it.get("value")
            sample.append(str(it.get("metric")) + (("=%.4g" % v) if isinstance(v, (int, float)) else ""))
        return {"id": "bench_regression", "status": "FAIL",
                "detail": "%s（%s）" % (detail, ", ".join(str(s) for s in sample))}
    notes = []
    if not env_same:
        notes.append("跨环境（基线 %s ≠ 当前 %s）⟹ ratio 降级 WARN"
                     % ((baseline.get("environment") or {}).get("os"), platform.platform()))
        if inv_downgraded:
            notes.append("跨环境 inv 降级 WARN：%s"
                         % ", ".join(str(x.get("metric")) for x in inv_downgraded[:3]))
    if dg.get("probe_mismatch"):
        notes.append("口径不匹配（amp_per_state 仅一侧）⟹ 建议重采基线")
    if dg.get("changed_modules"):
        notes.append("机制模块有改动（%s）⟹ 确认有意后重采基线"
                     % ",".join(os.path.basename(x) for x in dg["changed_modules"]))
    stale = [w for w in res.get("warnings", []) if w.get("metric") == "baseline.stale"]
    if stale:
        notes.append(stale[0].get("detail", "")[:120])
    n_scen = sum(len(v.get("scenarios") or []) for v in cur.values())
    ops = [s.get("ops_s") for s in ((cur.get("state") or {}).get("scenarios") or [])
           if s.get("ops_s")]
    base = ("%d 场景（state/gate/satellite）%s" % (
        n_scen, " / 吞吐 %.1f–%.1f ops/s" % (min(ops), max(ops)) if ops else ""))
    return {"id": "bench_regression", "status": "PASS",
            "detail": base + (("；" + "；".join(notes)) if notes else "")}


def mechanism_docs_check(version: str = "") -> dict:
    """机制正本闸（2026-11-16）：登记机制的 GK-MECH 块必须与活代码一致；新增机制脚本必须登记。

    覆盖度区间取**上一版 tag..HEAD**，且只在私仓生效（判据 = `docs/` 是否随包）——
    公开镜像是单提交快照，`prev..HEAD` 会把整棵树都当新增 ⟹ 恒红（与 C4 同源教训）。
    """
    args = [str(ROOT / "scripts" / "gk_mechanism_docs.py"), "--check", "--json"]
    # 2026-12-30（ECC-0B2BF0AC8468 F3）：给了 --version 即发版语境，bench 复核 WARN 升级为失败。
    #   原先 WARN 只进 detail 不进判定 ⟹ 可带「待复核/重采」发布；只读诊断（无 --version）不升级。
    if version:
        args += ["--strict"]
    prev = _prev_tag(version)
    if prev and (ROOT / "docs").is_dir():
        args += ["--from", prev]
    r = _run_json(args)
    ok = bool(r.get("ok"))
    if ok:
        return {"id": "mechanism_docs", "status": "PASS",
                "detail": "机制 %d 个；%s" % (len(r.get("checks") or []),
                                             ("覆盖区间 %s..HEAD" % prev) if prev else "未给区间")}
    return {"id": "mechanism_docs", "status": "FAIL",
            "detail": "；".join(r.get("issues") or ["check 失败"])[:300]}


# ── 2026-12-29：预检扩面（注释完整性/正确性 · commit 注释 · 论文事实块）──────────────
_COMMENT_WINDOW = 20
_COMMIT_WINDOW = 20
# 注释完整性棘轮基线（2026-12-30）：公开仓是**孤儿快照/整体导入**形态 ⟹ 「最近 20 提交」会把
#   v0.10–v1.0 期间的全部既有文件判成"新增"（一次性 200+ 条误报，判据与发布形态不匹配）。
#   按仓内既有棘轮口径（同 gk_bomb_inventory --assert-baseline）：冻结存量、只对**新增**缺口判红。
#   基线随包导出（可审计）；命中基线外的缺口照常 FAIL ⟹ 不放松判据。
_COMMENT_BASELINE_REL = "references/comment-integrity-baseline.json"
_PLACEHOLDER_RX = re.compile(r"\b(TODO|FIXME|XXX|TBD|WIP)\b|fixup!|squash!")
# 注释占位符只在「真正以占位标记开头的注释行」判红（文档串里提到这些词不算残留）
_COMMENT_TODO_RX = re.compile(r"^\s*#\s*(TODO|FIXME|XXX|TBD|WIP)\b")
_CONFLICT_RX = re.compile(r"^(<{7}|>{7})", re.M)  # '=======' 常见于文档装饰线，不单独算冲突
_REF_PATH_RX = re.compile(r"(?:scripts|gk_sdk|schema|references)/[A-Za-z0-9_./-]+\.(?:py|sh|json|md)")
_COMMIT_TYPES = ("feat", "fix", "docs", "test", "refactor", "perf", "chore",
                 "style", "build", "ci", "bench", "merge", "release", "revert")
_COMMIT_SEG = r"(?:%s)(?:\([^)]+\))?" % "|".join(_COMMIT_TYPES)
_COMMIT_RX = re.compile(r"^(?:%s)(?:\+%s)*: \S" % (_COMMIT_SEG, _COMMIT_SEG))


def _git_out(args, timeout=60):
    """只读 git 输出；非 git / 失败 ⟹ 空串（调用方按 SKIP 处理，不假装通过）。"""
    try:
        p = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True,
                           text=True, timeout=timeout)
        return p.stdout if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _diff_added_ranges(rel: str, window: int):
    """最近 window 个提交里该文件**新增行**行号集合（解析 diff -U0 的 +hunk）。"""
    base = _git_out(["rev-parse", "--verify", "--quiet", "HEAD~%d" % window]).strip()
    if not base:
        base = _git_out(["rev-parse", "--verify", "--quiet", "HEAD~1"]).strip()
    if not base:
        return None
    # 省略 HEAD ⟹ base 与**工作树**比较（未提交改动也纳入注释检查）
    diff = _git_out(["diff", "-U0", base, "--", rel])
    added = set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start = int(m.group(1))
        cnt = int(m.group(2) or 1)
        added.update(range(start, start + cnt))
    return added


def _comment_baseline() -> set:
    """已冻结的注释缺口键集合（<rel>:<name> / <rel>:<module>）。

    基线缺失 / 不可读 ⟹ **空集**（等价于零豁免，判据不放松）；占位符 / 冲突标记 / 路径引用
    不参与冻结（key 为 None）⟹ 任何时候命中都判红。
    """
    try:
        data = json.loads((ROOT / _COMMENT_BASELINE_REL).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    rows = data.get("frozen") if isinstance(data, dict) else None
    return {str(r).strip() for r in (rows or []) if str(r).strip()}


def comment_integrity_check() -> dict:
    """注释 / docstring 完整性 + 正确性（最近 20 个提交触及的 Python 文件）。

    判据（全部确定性）：
      ① 触及文件必须有模块 docstring；
      ② 新增行里的公开 def/class 必须有 docstring（防「只写代码不写接口说明」）；
      ③ 新增行不得出现占位符（TODO/FIXME/XXX/TBD/WIP）或冲突标记；
      ④ 新增注释/文档串里点名的仓库路径必须存在（防复制粘贴的旧路径）；
      ⑤ 存量缺口走**棘轮基线**（references/comment-integrity-baseline.json）冻结，只对新增判红。
    非 git 树 / 无 HEAD ⟹ WARN（不假装通过，也不阻断导出树）。
    """
    if not (ROOT / ".git").exists() and not _git_out(["rev-parse", "--is-inside-work-tree"]).strip():
        return {"id": "comment_integrity", "status": "WARN", "detail": "非 git 树 ⟹ 无法定位最近改动"}
    names = _git_out(["log", "-%d" % _COMMENT_WINDOW, "--name-only", "--pretty=format:"])
    files = [s.strip() for s in names.splitlines() if s.strip()]
    py_files = []
    for rel in files:
        if rel.endswith(".py") and rel.startswith(("scripts/", "gk_sdk/")) and rel not in py_files:
            py_files.append(rel)
    if not py_files:
        return {"id": "comment_integrity", "status": "PASS", "detail": "最近提交无 Python 改动"}
    issues = []          # [(key|None, msg)]：key 可冻结进棘轮基线；None ⟹ 永不豁免
    for rel in py_files:
        p = ROOT / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            issues.append((None, "%s: 语法错误 %s" % (rel, e)))
            continue
        if not (ast.get_docstring(tree) or "").strip():
            issues.append(("%s:<module>" % rel, "%s: 缺模块 docstring" % rel))
        added = _diff_added_ranges(rel, _COMMENT_WINDOW)
        if added is None:
            continue
        # 已存在的公开函数改签名/挪行不算「新增」：先取 base 版本的同名集合再比
        base_ref = _git_out(["rev-parse", "--verify", "--quiet",
                             "HEAD~%d" % _COMMENT_WINDOW]).strip()
        old_names = set()
        if base_ref:
            old_src = _git_out(["show", "%s:%s" % (base_ref, rel)])
            if old_src:
                try:
                    old_names = {n.name for n in ast.parse(old_src).body
                                 if hasattr(n, "name")}
                except SyntaxError:
                    old_names = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith(("_", "test_")) or node.name in old_names:
                    continue
                if node.lineno in added and not (ast.get_docstring(node) or "").strip():
                    issues.append(("%s:%s" % (rel, node.name),
                                   "%s:%d 新增公开 %s 缺 docstring"
                                   % (rel, node.lineno, node.name)))
        lines = text.splitlines()
        for ln in sorted(added):
            if not (1 <= ln <= len(lines)):
                continue
            s = lines[ln - 1]
            if _CONFLICT_RX.search(s):
                issues.append((None, "%s:%d 冲突标记残留" % (rel, ln)))
            if _COMMENT_TODO_RX.match(s):
                issues.append((None, "%s:%d 占位符残留: %s" % (rel, ln, s.strip()[:60])))
            if (s.lstrip().startswith("#") or '"""' in s or "'''" in s):
                for ref in _REF_PATH_RX.findall(s):
                    if not (ROOT / ref).exists():
                        # 键含路径 ⟹ 存量「示例/虚构对照名」（gk_demo_a / gk_credit_old 等）可冻结；
                        #   新增的真实缺失引用仍判红（棘轮只减不增）
                        issues.append(("%s:path:%s" % (rel, ref),
                                       "%s:%d 注释点名不存在路径 %s" % (rel, ln, ref)))
    frozen_set = _comment_baseline()
    fresh = [m for k, m in issues if k is None or k not in frozen_set]
    if fresh:
        more = "" if len(fresh) <= 5 else "（另有 %d 条未列出）" % (len(fresh) - 5)
        return {"id": "comment_integrity", "status": "FAIL",
                "detail": "；".join(fresh[:5])[:400] + more}
    frozen_n = len(issues) - len(fresh)
    if frozen_n:
        return {"id": "comment_integrity", "status": "PASS",
                "detail": "新增缺口 0（棘轮已冻结历史存量 %d 条；检查 %d 个触及文件）"
                          % (frozen_n, len(py_files))}
    return {"id": "comment_integrity", "status": "PASS",
            "detail": "检查 %d 个触及文件（最近 %d 提交）：docstring/占位符/路径引用 无问题"
                      % (len(py_files), _COMMENT_WINDOW)}


def commit_subject_issues(subject: str, body: str = "") -> list:
    """单条 commit message 的完整性/正确性判据（纯函数，便于单测）。

    规则：Conventional Commits 前缀（允许 `a+b` 复合类型与 scope）＋非空摘要；
    不得含占位符（WIP / fixup! / squash! / XXX/TODO）；标题 ≤ 140 字符。
    """
    out = []
    s = str(subject or "").strip()
    if not s:
        return ["空标题"]
    if not _COMMIT_RX.match(s):
        out.append("标题不合 Conventional Commits：%s" % s[:70])
    if _PLACEHOLDER_RX.search(s) or _PLACEHOLDER_RX.search(str(body or "")):
        out.append("含占位符（WIP/fixup/squash/XXX/TODO）")
    if len(s) > 140:
        out.append("标题过长（%d > 140）" % len(s))
    return out


# ── 公开面（2026-12-30）──────────────────────────────────────────────────────
# 事故：公开仓 main 被推入未发版的 v0.12.0 快照（ef4700f），历史里带着 18 个已撤回的排除面
#   文件（会议/投稿事实面）。根因不是代码 bug，而是**校验面只覆盖「HEAD 树」**：
#   导出比对的是当前树，历史可达对象没人看；转 private 止损后也没有「必须转回」的闸。
#   ⟹ 这里补两项离线可判的：public_history（历史洁净度）、public_head_match（树一致性）。
#   可见性（private/public）不进本表 —— 止损期判红会阻断自救；它由发布桥在 release 时断言。
_PUBLIC_DIR_ENV = "GK_PUBLIC_DIR"


def _public_dir() -> str:
    """公开工作副本路径：env GK_PUBLIC_DIR > 目标旁同级 zthl-aegis-public > 空（空 ⟹ 调用方 SKIP）。"""
    cand = (os.environ.get(_PUBLIC_DIR_ENV) or "").strip()
    if cand == "-":            # 测试/离线哨兵：显式「没有公开副本」，不回落猜测路径
        return ""
    if cand:
        return cand if os.path.isdir(os.path.join(cand, ".git")) else ""

    guess = os.path.join(os.path.dirname(str(ROOT)), "zthl-aegis-public")
    return guess if os.path.isdir(os.path.join(guess, ".git")) else ""


def public_history_check() -> dict:
    """公开仓**历史**里不得出现导出排除面路径（防「已删除但仍在 git 历史」的泄露）。

    事故复盘：ef4700f 的树里那 18 个文件确实被后续提交删掉了，但 --all 仍可达 ⟹
    只看 HEAD 的校验永远发现不了。判据 = git log --all --diff-filter=A --name-only
    的历史新增路径 ∩ 排除面（单源：gk_oss_scrub.is_excluded）。
    """
    pub = _public_dir()
    if not pub:
        return {"id": "public_history", "status": "SKIP",
                "detail": "无公开工作副本（设 GK_PUBLIC_DIR 或放在目标旁同级 zthl-aegis-public）⟹ 无从检查历史"}
    try:
        import oss_scrub as _os  # 私仓专属（公开树缺 ⟹ 转 SKIP，不误判）
    except Exception:  # noqa: BLE001
        return {"id": "public_history", "status": "SKIP",
                "detail": "排除面清单不可用（oss_scrub 属私仓专属，导出树无该模块）⟹ 无从判定"}
    try:
        # 只走**分支**（origin/main > main）。已发布 tag 是不可变基线（Zenodo 已归档，不能重写），
        #   拿当前排除面去判它们 = 把历史合法发布内容全判红（实测 15 条旧文件）⟹ 弃用 --all（含 tag）。
        ref = ""
        for cand in ("refs/remotes/origin/main", "refs/heads/main"):
            q = subprocess.run(["git", "-C", pub, "rev-parse", "--verify", "-q", cand],
                               capture_output=True, text=True, timeout=60)
            if q.returncode == 0 and q.stdout.strip():
                ref = cand
                break
        if not ref:
            return {"id": "public_history", "status": "SKIP",
                    "detail": "公开副本无 main 分支 ⟹ 无从按分支判历史（tag 不判：已发布不可变）"}
        # 判据收紧到**未发布增量**：上个已发布 tag（ref^ 的最近 tag）之后的路径。
        #   理由：旧版本发布时那些文件尚未进排除面，属于「已合法公开且不可变」的历史
        #   （重写 tag 会打碎 Zenodo DOI 对应）。真正要防的是「还没发布就混进了排除面」。
        base_ref = ""
        d = subprocess.run(["git", "-C", pub, "describe", "--tags", "--abbrev=0", ref + "^"],
                           capture_output=True, text=True, timeout=60)
        if d.returncode == 0 and d.stdout.strip():
            base_ref = d.stdout.strip()
        rng = ["%s..%s" % (base_ref, ref)] if base_ref else [ref]
        out = subprocess.run(["git", "-C", pub, "log"] + rng + ["--diff-filter=A",
                              "--name-only", "--pretty=format:"],
                             capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
        return {"id": "public_history", "status": "SKIP", "detail": "git 不可用：%s" % e}
    if out.returncode != 0:
        return {"id": "public_history", "status": "SKIP",
                "detail": "公开副本不是可用 git 仓（rc=%d）⟹ 跳过" % out.returncode}
    paths = sorted({x.strip() for x in out.stdout.splitlines() if x.strip()})
    bad = [p for p in paths if _os.is_excluded(p)]
    if bad:
        return {"id": "public_history", "status": "FAIL",
                "detail": "自 %s 以来新增 %d 个排除面路径（未发布增量即泄露）：%s"
                          % (base_ref or "仓库起点", len(bad), ", ".join(bad[:6]))}
    return {"id": "public_history", "status": "PASS",
            "detail": "自 %s 以来新增 %d 个路径 / 排除面命中 0" % (base_ref or "仓库起点", len(paths))}


def public_head_match_check() -> dict:
    """公开副本 HEAD 树须与当前树逐文件一致（防「忘记发布 / 发错版本 / 少推一批」）。

    只在**导出树**内生效：私仓含 docs/ 等排除面，与公开树天然不同，比了必红。
    """
    if (ROOT / "docs").is_dir():
        return {"id": "public_head_match", "status": "SKIP",
                "detail": "当前为私仓（含 docs/ 排除面）⟹ 树比对只在导出树内进行"}
    pub = _public_dir()
    if not pub:
        return {"id": "public_head_match", "status": "SKIP",
                "detail": "无公开工作副本（设 GK_PUBLIC_DIR）⟹ 无从比对"}

    def _tree(base):
        """入库内容清单：以 git 索引（ls-files）为准 ⟹ 运行期产物/缓存/日志天然不在清单里。

        事故：首版用 os.walk 全量比 ⟹ 公开副本跑过测试留下的 gk_dbg.log / *.sdk-log.jsonl /
        .zthl/amp/access.log 全成了「内容不同」假红。判据只该管**入库内容**。
        """
        rows = {}
        files = None
        try:
            g = subprocess.run(["git", "-C", base, "ls-files", "-z"],
                               capture_output=True, text=True, timeout=180)
            if g.returncode == 0:
                files = [x for x in g.stdout.split("\0") if x]
        except (OSError, subprocess.SubprocessError):  # noqa: BLE001
            files = None
        if files is None:  # 非 git 树（罕见）⟹ 遍历兜底，排除已知缓存面
            skip_dirs = {".git", "__pycache__", ".pytest_cache", ".mypy_cache"}
            files = []
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs]
                for fn in filenames:
                    if fn.endswith((".pyc", ".pyo")):
                        continue
                    files.append(os.path.relpath(os.path.join(dirpath, fn), base).replace(os.sep, "/"))
        for rel in files:
            try:
                with open(os.path.join(base, rel), "rb") as fh:
                    rows[rel] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                rows[rel] = ""
        return rows

    mine, theirs = _tree(str(ROOT)), _tree(pub)
    only_mine = sorted(set(mine) - set(theirs))
    only_pub = sorted(set(theirs) - set(mine))
    diff = sorted(k for k in (set(mine) & set(theirs)) if mine[k] != theirs[k])
    if only_mine or only_pub or diff:
        return {"id": "public_head_match", "status": "FAIL",
                "detail": "树不一致（导出独有 %d / 公开独有 %d / 内容不同 %d）：%s"
                          % (len(only_mine), len(only_pub), len(diff),
                             ", ".join((only_mine + only_pub + diff)[:6]))}
    return {"id": "public_head_match", "status": "PASS",
            "detail": "入库 %d 个文件逐字节一致" % len(mine)}


def public_tag_registry_check() -> dict:
    """公开仓 tag 必须 ⊆ release-line.json 的登记版本（未登记 tag = 未发布快照可能被挂上去）。

    事故复盘补刀：ef4700f（v0.12.0 未发布快照）之所以在重写 main 后**仍可达**，就是因为它挂着
    tag v0.12.0 —— tag 让泄露对象永久可达，而按 tag 求 range 的 public_history 正好把它排除在外。
    故单列一臂：tag 集合与登记版本求差，多一个就红。
    """
    pub = _public_dir()
    if not pub:
        return {"id": "public_tag_registry", "status": "SKIP",
                "detail": "无公开工作副本（设 GK_PUBLIC_DIR）⟹ 无从检查 tag"}
    reg = ROOT / "docs" / "oss" / "release-line.json"
    if not reg.is_file():
        return {"id": "public_tag_registry", "status": "SKIP",
                "detail": "读不到 docs/oss/release-line.json（导出树无该文件）⟹ 无从判定登记版本"}
    try:
        rels = json.loads(reg.read_text(encoding="utf-8")).get("releases") or []
    except (OSError, ValueError) as e:  # noqa: BLE001
        return {"id": "public_tag_registry", "status": "SKIP", "detail": "release-line 解析失败：%s" % e}
    allowed = {str(x.get("version")) for x in rels if x.get("version")}
    # 棘轮：release-line 上线前的早期 tag（v0.9.0–v0.9.8.1 等）已合法发布但未登记 ⟹ 冻结，
    #   只对**基线外**的新 tag 判红（新增 tag 必须先在 release-line 登记，或显式写进基线）。
    bl = ROOT / "references" / "public-tag-baseline.json"
    if bl.is_file():
        try:
            allowed |= {str(t) for t in (json.loads(bl.read_text(encoding="utf-8")).get("frozen") or [])}
        except (OSError, ValueError):
            pass  # 基线坏 ⟹ 零额外豁免（fail-closed，与 comment 基线同口径）
    try:
        out = subprocess.run(["git", "-C", pub, "tag", "--list", "v*"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
        return {"id": "public_tag_registry", "status": "SKIP", "detail": "git 不可用：%s" % e}
    if out.returncode != 0:
        return {"id": "public_tag_registry", "status": "SKIP", "detail": "公开副本不是可用 git 仓 ⟹ 跳过"}
    tags = sorted({x.strip() for x in out.stdout.splitlines() if x.strip()})
    bad = [t for t in tags if t not in allowed]
    if bad:
        return {"id": "public_tag_registry", "status": "FAIL",
                "detail": "未登记 tag %d 个（可能指向未发布快照，且让泄露对象永久可达）：%s"
                          % (len(bad), ", ".join(bad[:6]))}
    return {"id": "public_tag_registry", "status": "PASS",
            "detail": "%d 个 tag 全部在 release-line 登记内" % len(tags)}


_ZENODO_MAX_BYTES = 100 * 1024 * 1024   # Zenodo 单文件建议上限（超限 WARN 级提醒）


def zenodo_contract_check() -> dict:
    """Zenodo 归档面的**离线**契约（2026-12-30 事故：上传 zip 遇 504 直接把发布判死）。

    断言四件事，全部零网络零凭据：
      ① archive.json 标识完整（concept DOI 前缀 / record 数字）；
      ② 同步脚本仍保留**退避重试**与**上传长超时**（防有人把它们删掉 ⟹ 静默回退成一次判死）；
      ③ 存在补档入口 zenodo-archive.yml 且带 tag 输入（失败后能重跑）；
      ④ dist 单文件不超上限（超限只提示，不判红 —— 大小由发布内容决定）。
    """
    arch = ROOT / "references" / "archive.json"
    if not arch.is_file():
        return {"id": "zenodo_contract", "status": "SKIP",
                "detail": "无 references/archive.json（未启用第三方存档）⟹ 不适用"}
    issues = []
    try:
        a = json.loads(arch.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"id": "zenodo_contract", "status": "FAIL", "detail": "archive.json 解析失败：%s" % e}
    if not str(a.get("concept_doi") or "").startswith("10.5281/zenodo."):
        issues.append("concept_doi 缺失或前缀异常")
    if not str(a.get("zenodo_record") or "").isdigit():
        issues.append("zenodo_record 非数字")

    sync = ROOT / "scripts" / "gk_zenodo_sync.py"
    if not sync.is_file():
        issues.append("缺 scripts/gk_zenodo_sync.py")
    else:
        src = sync.read_text(encoding="utf-8", errors="replace")
        if "_RETRY_STATUSES" not in src or "time.sleep" not in src:
            issues.append("同步脚本缺退避重试（504/限流会一次判死发布）")
        m = re.search(r"_UPLOAD_TIMEOUT\s*=\s*(\d+)", src)
        if not m or int(m.group(1)) < 300:
            issues.append("上传超时 <300s（网关回包慢必 504）")

    wf = ROOT / ".github" / "workflows" / "zenodo-archive.yml"
    if not wf.is_file():
        issues.append("缺 zenodo-archive.yml（归档失败无补档入口）")
    else:
        wtxt = wf.read_text(encoding="utf-8", errors="replace")
        if "workflow_dispatch" not in wtxt or "tag" not in wtxt:
            issues.append("zenodo-archive.yml 缺 workflow_dispatch.tag 输入")

    big = []
    dist = ROOT / "dist"
    if dist.is_dir():
        for p in sorted(dist.iterdir()):
            if p.is_file() and p.stat().st_size > _ZENODO_MAX_BYTES:
                big.append("%s(%.0fMB)" % (p.name, p.stat().st_size / 1048576.0))
    if issues:
        return {"id": "zenodo_contract", "status": "FAIL", "detail": "；".join(issues[:4])}
    detail = "标识完整 / 重试+长超时在位 / 补档入口在位"
    if big:
        return {"id": "zenodo_contract", "status": "WARN",
                "detail": "契约 OK；dist 单文件超 %dMB：%s（Zenodo 可能 504）"
                          % (_ZENODO_MAX_BYTES // 1048576, ", ".join(big[:3]))}
    return {"id": "zenodo_contract", "status": "PASS", "detail": detail}


_OSS_MANIFEST_REL = "references/oss-export-manifest.json"


def _priv_tag_commit(tag):
    """私仓内该 tag 指向的提交（无该 tag 或非 git ⟹ 空串）。"""
    return _git_out(["rev-parse", "--verify", "--quiet",
                     "refs/tags/%s^{commit}" % tag]).strip()


def _pub_git(pub, *args, timeout=120):
    """公开副本上的只读 git 调用：返回 (rc, stdout)；不可用返回 (None, 错误串)。"""
    try:
        p = subprocess.run(["git", "-C", pub, *args], capture_output=True,
                           text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "%s: %s" % (type(e).__name__, e)
    return p.returncode, p.stdout


def _public_tree_digest(pub, rev):
    """公开副本某 revision 的树指纹；返回 (hex 或 None, 错误说明)。

    以 git blob 目录为准（与工作树脏净无关）；排除导出清单自身（清单含不了自己的哈希）。
    指纹 = 每个文件 path + NUL + sha256（按路径排序）再取 sha256，与导出端同口径。
    """
    try:
        ls = subprocess.run(["git", "-C", pub, "ls-tree", "-r", "-z", rev],
                            capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "ls-tree 不可用：%s" % e
    if ls.returncode != 0:
        return None, "ls-tree 失败（无该 revision）"
    rows = []
    for chunk in ls.stdout.split(b"\x00"):
        if not chunk.strip():
            continue
        meta, _, path = chunk.partition(b"\t")
        parts = meta.split()
        if len(parts) < 3 or parts[1] != b"blob":
            continue
        rows.append((parts[2], path.decode("utf-8", "replace")))
    if not rows:
        return None, "该 revision 无文件"
    batch = b"".join(sha + b"\n" for sha, _ in rows)
    try:
        cf = subprocess.run(["git", "-C", pub, "cat-file", "--batch"],
                            input=batch, capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "cat-file 不可用：%s" % e
    if cf.returncode != 0:
        return None, "cat-file --batch 失败"
    buf, pos, items = cf.stdout, 0, []
    for sha, path in rows:
        nl = buf.find(b"\n", pos)
        if nl < 0:
            return None, "cat-file 输出截断"
        header = buf[pos:nl].decode("ascii", "replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob":
            return None, "cat-file 记录异常"
        size = int(header[2])
        content = buf[pos:pos + size]
        pos += size + 1
        if path == _OSS_MANIFEST_REL:
            continue
        items.append((path, hashlib.sha256(content).hexdigest()))
    items.sort()
    h = hashlib.sha256()
    for path, dig in items:
        h.update(("%s\x00%s\n" % (path, dig)).encode("utf-8"))
    return h.hexdigest(), ""


_BENCH_SUITES = ("state", "satellite", "gate", "runtime", "chain", "release")


def bench_workflow_artifacts_check() -> dict:
    """bench 工作流产物名一致性（2026-12-31 nightly 事故机检）。

    事故：gk_bench_release.py 产物改为 gk_bench_release-<mode>.json（8b5a8522），而
    bench-nightly.yml 仍引用旧名 gk_bench_release.json 且缺 --full ⟹ 未产出该文件，
    compare 直接 FileNotFoundError，nightly 恒红。
    判据（纯静态、零执行）：每个含 gk_bench_compare.py 的 workflow：
      a) gk_bench_<suite>.py 调用的产物名：有 --out-dir 时按 mode（--full -> full，否则 quick）
         推出 gk_bench_<suite>-<mode>.json；有 stdout 重定向 > x.json 时也收 basename；
      b) compare 的 --<suite> 路径 basename 必须 ∈ a) 集合；
      c) 不在 ⟹ FAIL 并点名文件与 workflow。
    """
    files = sorted(list(_WORKFLOW_DIR.glob("*.yml")) + list(_WORKFLOW_DIR.glob("*.yaml")))
    if not files:
        return {"id": "bench_workflow_artifacts", "status": "SKIP",
                "detail": "未找到任何 workflow（%s）" % _WORKFLOW_DIR}
    issues = []
    checked = 0
    for fp in files:
        try:
            txt = fp.read_text(encoding="utf-8")
        except OSError:
            continue
        if "gk_bench_compare.py" not in txt:
            continue
        checked += 1
        joined = txt.replace(chr(92) + chr(10), " ")
        produced = set()
        for ln in joined.splitlines():
            m = re.search(r"scripts/gk_bench_([a-z]+)\.py\b", ln)
            if not m or m.group(1) == "compare":
                continue
            suite = m.group(1)
            if "--out-dir" in ln:
                mode = "full" if "--full" in ln else "quick"
                produced.add("gk_bench_%s-%s.json" % (suite, mode))
            for rm in re.finditer(r">\s*([^\s|&;]+\.json)", ln):
                produced.add(os.path.basename(rm.group(1)))
        for ln in joined.splitlines():
            if "gk_bench_compare.py" not in ln:
                continue
            for am in re.finditer(
                    r"--(state|satellite|gate|runtime|chain|release)\s+([^\s|&;]+\.json)", ln):
                suite, path = am.group(1), am.group(2)
                base = os.path.basename(path)
                if base not in produced:
                    issues.append("%s: --%s 引用 %s，但前序步骤未产出（已产出：%s）"
                                  % (fp.name, suite, base,
                                     ", ".join(sorted(produced)) or "无"))
    if not checked:
        return {"id": "bench_workflow_artifacts", "status": "SKIP",
                "detail": "无 workflow 调用 gk_bench_compare.py ⟹ 不适用"}
    if issues:
        return {"id": "bench_workflow_artifacts", "status": "FAIL",
                "detail": "；".join(issues)[:400]}
    return {"id": "bench_workflow_artifacts", "status": "PASS",
            "detail": "checked=%d 个 workflow；compare 输入名均与前序产出同名" % checked}


def release_triangulation_check(version=""):
    """发布三面对账（F4，2026-12-30，ECC-0B2BF0AC8468）：私仓 tag / 公开 tag / Zenodo 归档。

    判据（不得写成两棵 git 树直接相等 —— 导出有匿名化与排除面，内容本就不同）：
      1) 私仓 tag 与公开副本 tag 都在；
      2) 公开 tag 树内导出清单的 source_commit == 私仓 tag 提交（清单自证来源）；
      3) 公开 tag 全部 blob 重算的 tree_sha256 == 清单 tree_sha256（防改树不改单）；
      4) Zenodo 面：archive.json 的 zenodo_record / zenodo_zip_sha256 在位，且本地 dist 的
         zthl-aegis-<ver>.zip 的 sha256 与之相同（归档时写入）。
    任一面缺失 ⟹ SKIP 并写明缺哪一面（不假绿）。
    """
    v = str(version or "").strip()
    if not v:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "未传 --version ⟹ 不适用"}
    if not v.startswith("v"):
        v = "v" + v
    if not (ROOT / "docs").is_dir():
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "公开导出树内不做三方对账（无私仓 tag 与归档面）"}
    priv = _priv_tag_commit(v)
    if not priv:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "私仓无 tag %s ⟹ 无从对账（尚未打 tag）" % v}
    pub = _public_dir()
    if not pub:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "无公开工作副本（设 GK_PUBLIC_DIR）⟹ 无从对账公开 tag"}
    rc, out = _pub_git(pub, "rev-parse", "--verify", "--quiet",
                       "refs/tags/%s^{commit}" % v)
    if rc is None:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "公开副本 git 不可用：%s" % out}
    if rc != 0:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "公开副本无 tag %s ⟹ 尚未发布或未打 tag" % v}
    rc, man_txt = _pub_git(pub, "show", "%s:%s" % (v, _OSS_MANIFEST_REL))
    if rc is None:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": "读导出清单失败：%s" % man_txt}
    if rc != 0 or not man_txt.strip():
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": ("公开 tag %s 缺导出清单（oss-export-manifest.json）⟹ "
                           "导出面无从核对（该 tag 早于清单机制）" % v)}
    try:
        man = json.loads(man_txt)
    except ValueError as e:
        return {"id": "release_triangulation", "status": "FAIL",
                "detail": "导出清单不可解析：%s" % e}
    if man.get("schema") != "gk-oss-export-manifest/1":
        return {"id": "release_triangulation", "status": "FAIL",
                "detail": "导出清单 schema 异常：%r" % man.get("schema")}
    src = str(man.get("source_commit") or "").strip()
    if src != priv:
        return {"id": "release_triangulation", "status": "FAIL",
                "detail": ("私仓 tag %s（%s）≠ 导出清单 source_commit（%s）⟹ "
                           "公开 tag 不是该私仓 tag 的导出" % (v, priv[:8], src[:8] or "空"))}
    want = str(man.get("tree_sha256") or "")
    got, err = _public_tree_digest(pub, v)
    if got is None:
        return {"id": "release_triangulation", "status": "FAIL",
                "detail": "公开 tag %s 树不可读：%s" % (v, err)}
    if got != want:
        return {"id": "release_triangulation", "status": "FAIL",
                "detail": ("公开 tag %s 树指纹与导出清单不符（清单 %s… / 实测 %s…）⟹ "
                           "公开 tag 被改写或未按清单发布" % (v, want[:12], got[:12]))}
    missing = []
    rec = zsha = ""
    arch = ROOT / "references" / "archive.json"
    if not arch.is_file():
        missing.append("无 archive.json（未启用第三方存档）")
    else:
        try:
            a = json.loads(arch.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return {"id": "release_triangulation", "status": "FAIL",
                    "detail": "archive.json 解析失败：%s" % e}
        rec = str(a.get("zenodo_record") or "").strip()
        zsha = str(a.get("zenodo_zip_sha256") or "").strip()
        if not rec.isdigit():
            missing.append("archive.json 缺 zenodo_record")
        elif not re.fullmatch(r"[0-9a-f]{64}", zsha):
            missing.append("archive.json 缺 zenodo_zip_sha256（归档时写入）")
        else:
            zp = ROOT / "dist" / ("zthl-aegis-%s.zip" % v)
            if not zp.is_file():
                missing.append("dist 无 zthl-aegis-%s.zip（打包在预检之后）" % v)
            else:
                digest = hashlib.sha256(zp.read_bytes()).hexdigest()
                if digest != zsha:
                    return {"id": "release_triangulation", "status": "FAIL",
                            "detail": ("dist zip sha256（%s…）≠ archive.json 的 "
                                       "zenodo_zip_sha256（%s…）" % (digest[:12], zsha[:12]))}
    if missing:
        return {"id": "release_triangulation", "status": "SKIP",
                "detail": ("导出面对账已通过（私仓 tag %s=%s → 公开 tag %s 指纹 %s…）；缺面：%s"
                           % (v, priv[:8], v, want[:12], "；".join(missing)))}
    return {"id": "release_triangulation", "status": "PASS",
            "detail": ("三面一致：私仓 tag %s=%s → 公开 tag %s 指纹 %s…；Zenodo record %s + zip %s…"
                       % (v, priv[:8], v, want[:12], rec, zsha[:12]))}


def install_surface_check() -> dict:
    """安装/卸载 ↔ 导出面 回环核对（2026-12-31）。

    事故：install.sh 手写覆盖范围（scripts/references/monitor-schemas/assets + 根核心），
    导出面扩到 schema/ gk_sdk/ vendor/ zthl/ 后漏装，且无任何机检发现。
    判据三项：① references/install-surface.json 与当前导出面派生一致（新鲜）；
    ② dry-run 安装到临时目录后文件集 == 清单；③ dry-run 卸载后临时目录无文件残留。
    """
    try:
        import gk_install_surface as IS
    except Exception as e:  # noqa: BLE001
        return {"id": "install_surface", "status": "FAIL",
                "detail": "导入 gk_install_surface 失败：%s" % e}
    ok, detail = IS.check(str(ROOT))
    if not ok:
        return {"id": "install_surface", "status": "FAIL", "detail": detail}
    man = json.loads((ROOT / IS.MANIFEST_REL).read_text(encoding="utf-8"))
    want = sorted(man.get("files") or [])
    bash = shutil.which("bash") or ""
    if not bash:
        return {"id": "install_surface", "status": "SKIP", "detail": detail + "；无 bash ⟹ 跳过安装回环"}
    inst = ROOT / "install.sh"
    uninst = ROOT / "uninstall.sh"
    if not inst.is_file() or not uninst.is_file():
        return {"id": "install_surface", "status": "SKIP",
                "detail": detail + "；缺 install/uninstall 脚本 ⟹ 跳过回环"}
    tmp = tempfile.mkdtemp(prefix="gk-install-rt-")
    try:
        env = os.environ.copy()
        env["HOME"] = tmp
        env["GK_HOOKS_JSON"] = os.path.join(tmp, "hooks.json")
        dest = os.path.join(tmp, "dest")
        p = subprocess.run([bash, str(inst), "--dest", dest, "--no-hooks"], cwd=str(ROOT), env=env,
                           capture_output=True, text=True, timeout=900)
        if p.returncode != 0:
            return {"id": "install_surface", "status": "FAIL",
                    "detail": "dry-run install rc=%d：%s" % (p.returncode, (p.stderr or p.stdout)[-300:])}
        got = []
        for dp, _dn, fns in os.walk(dest):
            for n in fns:
                rel = os.path.relpath(os.path.join(dp, n), dest).replace(os.sep, "/")
                if rel == ".spz-manifest":
                    continue
                got.append(rel)
        got.sort()
        if got != want:
            miss = sorted(set(want) - set(got))
            extra = sorted(set(got) - set(want))
            return {"id": "install_surface", "status": "FAIL",
                    "detail": "安装结果与清单不符：漏 %d（%s）；多 %d（%s）"
                              % (len(miss), ", ".join(miss[:4]), len(extra), ", ".join(extra[:4]))}
        q = subprocess.run([bash, str(uninst), "--dest", dest, "--yes"], cwd=str(ROOT), env=env,
                           capture_output=True, text=True, timeout=900)
        if q.returncode != 0:
            return {"id": "install_surface", "status": "FAIL",
                    "detail": "dry-run uninstall rc=%d：%s" % (q.returncode, (q.stderr or q.stdout)[-300:])}
        left = []
        for dp, _dn, fns in os.walk(dest):
            for n in fns:
                left.append(os.path.relpath(os.path.join(dp, n), dest).replace(os.sep, "/"))
        if left:
            return {"id": "install_surface", "status": "FAIL",
                    "detail": "卸载后残留 %d 个文件：%s" % (len(left), ", ".join(sorted(left)[:6]))}
        return {"id": "install_surface", "status": "PASS",
                "detail": "导出↔安装↔卸载回环一致（%d 文件）：清单新鲜 / 安装到位 / 卸载无残留" % len(want)}
    except subprocess.TimeoutExpired:
        return {"id": "install_surface", "status": "FAIL", "detail": "dry-run install/uninstall 超时"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_facts_check() -> dict:
    """claim_facts（第 27 项）：对外声明数字单源 ↔ 活文件一致，且对外文档「N 项」已登记。"""
    sys.path.insert(0, _SCRIPTS)
    import gk_claim_facts
    ok, detail = gk_claim_facts.check(ROOT)
    return {"id": "claim_facts", "status": "PASS" if ok else "FAIL", "detail": detail}


def commit_message_check() -> dict:
    """commit 注释完整性/正确性（最近 20 个提交，禁用改动窗口外历史误伤）。"""
    if not _git_out(["rev-parse", "--is-inside-work-tree"]).strip():
        return {"id": "commit_message", "status": "WARN", "detail": "非 git 树 ⟹ 跳过"}
    out = _git_out(["log", "-%d" % _COMMIT_WINDOW, "--format=%h%x00%s%x00%b%x01"])
    bad, n = [], 0
    for rec in out.split("\x01"):
        rec = rec.strip("\n")
        if not rec.strip():
            continue
        parts = rec.split("\x00")
        if len(parts) < 3:
            continue
        n += 1
        h, subj, body = parts[0].strip(), parts[1], parts[2]
        iss = commit_subject_issues(subj, body)
        if iss:
            bad.append("%s: %s" % (h, "，".join(iss)))
    if bad:
        return {"id": "commit_message", "status": "FAIL",
                "detail": "；".join(bad[:4])[:400]}
    return {"id": "commit_message", "status": "PASS",
            "detail": "最近 %d 个提交的 message 均合规（前缀/摘要/占位符/长度）" % n}


def paper_facts_check() -> dict:
    """论文可用事实块刷新 + 增量扩展完整性（2026-12-29）。

    ① `references/measurements.json` 必须与 `bench-baseline.json` 同步、且覆盖基线的**全部套件**
       （`--expect-suites` = 基线 benchmarks 键集）—— 防「新增套件/场景未进事实块」；
    ② 论文框架事实（私有面 `gk_paper_facts`）随 `GK_PAPERS_DIR` / `_papers.local` 可达时跑
       框架漂移检查；不可达（公开树 / 无论文仓）⟹ 显式 SKIP，不假绿。
    """
    baseline_p = ROOT / "references" / "bench-baseline.json"
    suites = []
    try:
        b = json.loads(baseline_p.read_text(encoding="utf-8"))
        suites = sorted((b.get("benchmarks") or {}).keys())
    except (OSError, ValueError):
        return {"id": "paper_facts", "status": "FAIL", "detail": "读不到 bench-baseline.json"}
    r = _run_json([str(ROOT / "scripts" / "gk_measure_collect.py"), "--check",
                   "--max-age-days", "90", "--expect-suites", ",".join(suites)])
    issues = []
    if not r.get("ok"):
        issues.append("measurements 未刷新/不完整：%s" % json.dumps(
            {k: r.get(k) for k in ("stale", "no_ts", "drift", "suites", "error") if r.get(k)},
            ensure_ascii=False)[:220])
    # ② 论文框架事实漂移（可达才跑；显式记录原因）
    papers_dir = (os.environ.get("GK_PAPERS_DIR") or "").strip()
    if not papers_dir:
        repo = (os.environ.get("GK_PAPERS_REPO") or "").strip()
        if repo:
            cand = os.path.join(str(Path.home()), "Downloads", repo, "papers")
            if os.path.isdir(cand):
                papers_dir = cand
    if not papers_dir:
        local = ROOT / "scripts" / "_papers.local"
        if local.is_file():
            papers_dir = local.read_text(encoding="utf-8").strip()
    note = ""
    if papers_dir and os.path.isdir(papers_dir):
        try:
            sys.path.insert(0, _SCRIPTS)
            import gk_paper_facts
            pf = gk_paper_facts.check_papers_framework_drift(papers_dir)
            st = str(pf.get("status") or "")
            if st == "FAIL":
                issues.append("论文框架事实漂移：%s" % (pf.get("detail") or pf))
            elif st == "WARN":
                note = "；论文框架检查 WARN：%s" % (pf.get("detail") or "")[:120]
            else:
                note = "；论文框架检查 PASS"
        except Exception as e:  # noqa: BLE001
            issues.append("论文框架检查异常：%s: %s" % (type(e).__name__, e))
    else:
        note = "；论文仓不可达（设 GK_PAPERS_DIR / scripts/_papers.local 启用框架漂移检查）⟹ 该项 SKIP"
    if issues:
        return {"id": "paper_facts", "status": "FAIL", "detail": "；".join(issues)[:400]}
    return {"id": "paper_facts", "status": "PASS",
            "detail": "measurements 与基线一致（套件 %d）；%s" % (len(suites), note.lstrip("；"))}


def run_all(version: str = "") -> dict:
    try:
        wf = WORKFLOW.read_text(encoding="utf-8")
    except OSError as e:
        return {"ok": False, "checks": [{"id": "workflow", "status": "FAIL",
                                         "detail": "读不到 %s: %s" % (WORKFLOW, e)}]}
    checks = [pack_contract(wf), pack_fixture(), docgen_check(),
              doc_features_check(), doc_align_check(), list_registry_check(),
              package_integrity_check(), ci_security_lint_check(),
              release_assets(wf), workflow_paths(), repo_index_check(),
              vendor_artifact(), release_notes_check(version),
              bench_baseline_check(), bench_regression(), mechanism_docs_check(version),
              comment_integrity_check(), public_history_check(),
              public_head_match_check(), public_tag_registry_check(),
              zenodo_contract_check(), release_triangulation_check(version),
              bench_workflow_artifacts_check(), install_surface_check(),
              claim_facts_check(), commit_message_check(), paper_facts_check()]
    # 2026-11-08：允许 SKIP（性能门在导出树/显式关闭时跳过）。FAIL 仍判红（fail-closed 不变）。
    # 2026-11-16：WARN 也放行 —— WARN 的语义就是「已确认可接受/环境能力不足」，若判红
    #   则依赖缺失（如 CI 无 PyYAML）会让整条预检恒红，WARN 与 PASS 的区分失去意义。
    return {"ok": all(c["status"] in ("PASS", "SKIP", "WARN") for c in checks),
            "checks": checks}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gk_release_preflight.py")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--version", default="",
                    help="待发版本（如 v0.10.0）：校验 RELEASE-NOTES 与 C1/C2")
    ns = ap.parse_args(argv)
    out = run_all(ns.version)
    if ns.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for c in out["checks"]:
            print("%-4s %-16s %s" % (c["status"], c["id"], c.get("detail", "")))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
