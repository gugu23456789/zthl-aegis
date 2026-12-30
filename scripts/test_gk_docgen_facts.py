#!/usr/bin/env python3
"""文档自动生成 / FIFO 归档红先臂（2026-11-01）。

判据：
  1. README 索引 = **公开面集合**（排除面单源 `oss_scrub.is_excluded`），不漏不多；
  2. 两处事实块 + README 索引块与活文件一致（`gk_docgen_facts.check`）；
  3. 缺标记 ⟹ fail-loud（不静默通过）；
  4. `rejected_edits` 出窗**先归档再截断**：live 20 条、归档 append-only、读面不撑大。
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gk_advance as A  # noqa: E402
import gk_docgen_facts as F  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_readme_index_matches_public_surface():
    names = {r["name"] for r in F.collect_refs(ROOT)}
    assert "runtime-base.md" in names
    assert "standard-maintenance-module.md" in names
    # 导出排除面（whitelist）里的不应出现
    assert "stage-1-code.md" not in names
    assert "predicate-applicability.md" not in names
    block = F.render_refs(ROOT)
    for n in names:
        assert "(%s)" % n in block, n


def test_generator_check_passes_on_repo():
    out = F.check(str(ROOT))
    assert out["status"] == "PASS", out["detail"]


def test_generator_requires_markers(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("no markers\n", encoding="utf-8")
    try:
        F._replace_block(p.read_text(encoding="utf-8"), "block")
    except ValueError as e:
        assert "GK-FACTS" in str(e)
    else:
        raise AssertionError("缺标记应 fail-loud")


def test_rejected_edits_archive_before_truncate(tmp_path):
    sf = str(tmp_path / ".gatekeeper.state")
    gd = {}
    cap = A.REJECTED_CAP
    for i in range(cap + 5):
        A._append_rejected(gd, {"stage": "ECO-EDIT", "source": "gate", "i": i}, sf)
    live = gd["rejected_edits"]
    assert len(live) == cap
    assert live[0]["i"] == 5, "live 应保留最新 cap 条"
    arch = Path(sf + A.REJECTED_JOURNAL_SUFFIX)
    assert arch.is_file()
    lines = arch.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 5 and '"i": 0' in lines[0]


def test_rejected_edits_without_state_file_still_caps():
    gd = {}
    for i in range(A.REJECTED_CAP + 5):
        A._append_rejected(gd, {"i": i})
    assert len(gd["rejected_edits"]) == A.REJECTED_CAP


def test_state_capacity_and_wall_blocks_reflect_constants():
    import gk_json_utils as J
    import gk_satellite as S
    d = F.collect_state(ROOT)
    cap = F.render_state_cap(d)
    wall = F.render_state_wall(d)
    assert "{:,}".format(S.SAT_SHARD_BUDGET_BYTES) in cap
    assert "%d KB" % (S.SAT_ARM_BUDGET_BYTES // 1024) in cap
    assert "{:,}".format(J.STATE_SIZE_WALL) in wall
    for pct in ("50", "80", "90", "95"):
        assert "≥ %s%%" % pct in wall
    # 2026-11-05：原断言钉死「WALL_BLOCK / 512 KB」两个已不存在的字面量（生成块早已改为
    #   `STATE_SIZE_WALL = 2,621,440 B（2.5 MB）` + 运维覆盖口说明）⟹ 判据错位。
    #   改为验证**现存契约**：整墙数值（上行 L78 已断言）+ 覆盖口必须写明。
    assert "运维覆盖口" in wall and "GK_STATE_TRIM_KB" in wall
    assert "ECC_MAX_ENTRIES=256" in wall and "ECC_MAX_OPEN=96" in wall


# ── 测量事实块（2026-12-24，ECC-BF14780B03C8）──────────────────────────────
# 判据：`references/measurements.json`（入库聚合）→ GK-FACTS 四行；缺项打 `—`，不猜数字。

def test_render_includes_measurement_rows():
    facts = {"measurements": {
        "test_gate.full.wall_s.median": {"value": 1522.85, "unit": "s"},
        "test_gate.full.budget_s": {"value": 3000.0, "unit": "s"},
        "test_gate.full.passed": {"value": 8102, "unit": "个"},
        "test_gate.full.failed": {"value": 3, "unit": "个"},
        "test_gate.full.errors": {"value": 7, "unit": "个"},
        "test_gate.subset.wall_s.median": {"value": 202.56, "unit": "s"},
    }}
    block = F.render(facts)
    assert "| 测试门 full 墙钟（中位） | 1522.85 s |" in block
    assert "| 测试门 full 预算 | 3000 s |" in block, "整数浮点不得渲染成 3000.0"
    assert "| 测试门 full 结果（最近） | 8102 passed / 3 failed / 7 errors |" in block
    assert "| 测试门 subset 墙钟（中位） | 202.56 s |" in block
    assert block.count("references/measurements.json") == 9, "4 条 test-gate + 5 条 bench 行共用同一来源"


def test_render_measurement_missing_is_dash_not_guess():
    block = F.render({"measurements": {}})
    assert "| 测试门 full 墙钟（中位） | — |" in block
    assert "| 测试门 full 结果（最近） | — |" in block


def test_collect_reads_committed_measurements():
    facts = F.collect(ROOT)
    assert "test_gate.full.wall_s.median" in (facts.get("measurements") or {})
    assert "references/measurements.json" in F.render(facts)


def test_render_includes_bench_rows():
    """基准测量（bench-baseline 聚合）必须进事实块（2026-12-24）。"""
    facts = {"measurements": {
        "bench.baseline_at": {"value": "2026-12-21", "unit": ""},
        "bench.state.scenarios": {"value": 12, "unit": "个"},
        "bench.state.ops_s.max": {"value": 270.43, "unit": "ops/s"},
        "bench.state.p99_ms.max": {"value": 563.722, "unit": "ms"},
        "bench.state.write_amp.max": {"value": 6.32, "unit": "x"},
    }}
    block = F.render(facts)
    assert "| 基准 state 场景数 | 12 个 |" in block
    assert "| 基准吞吐（最大场景） | 270.43 ops/s |" in block
    assert "| 基准 p99 尾延迟（最大场景） | 563.722 ms |" in block
    assert "| 基准写放大（最大场景） | 6.32 x |" in block
    assert "| 基准基线时间 | 2026-12-21 |" in block


def test_collect_live_has_bench_measurements():
    facts = F.collect(ROOT)
    m = facts.get("measurements") or {}
    assert "bench.state.ops_s.max" in m, sorted(m)
    assert "bench.baseline_at" in m


# ── CI 无依赖回退（2026-11-04）──────────────────────────────────────────────
# preflight 作业不装 openai/agents ⟹ import subagent_runner 失败 ⟹ 角色数从 8 变 0
# ⟹ GK-FACTS 假红（v0.9.6.12 实测）。静态解析必须与同一字典字面量等价。

def test_static_roles_include_known_entries():
    roles = F._static_roles(ROOT)
    assert len(roles) >= 8, roles
    for name in ("default", "scanner", "exploiter", "auditor", "reporter"):
        assert name in roles, (name, roles)


def test_static_roles_matches_live_when_importable():
    try:
        import subagent_runner as SR
    except Exception:  # noqa: BLE001 — CI 未装依赖时跳过对照臂
        return
    assert F._static_roles(ROOT) == sorted(SR.ROLE_TOOLS)


def test_collect_does_not_import_agent_sdk():
    """事实块生成不得为读角色清单拉起 openai/agents —— 否则合并 CLI 的 FACTS 步会卡死。"""
    code = ("import sys; sys.path.insert(0, 'scripts'); import gk_docgen_facts as F;"
            "from pathlib import Path; f = F.collect(Path('.'));"
            "print(len(f.get('roles') or []));"
            "print('agents' in sys.modules or 'openai' in sys.modules)")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    n, imported = r.stdout.split()
    assert int(n) >= 8, r.stdout
    assert imported == "False", "collect() 仍 import 了 openai/agents"


# ── 2026-12-26：一键链 / 门禁表从「两份手写」收敛为「一份 JSON + 三处同源渲染」──────
# 判据来源 = owner 质询「SKILL.md 与自述好像都不完整」：两张表各自手写 ⟹ 单边登记；
# 现在悬空引用（CLI 命令 / 链名 / 脚本）由生成器判红，漏列门禁由覆盖臂判红。

def test_chain_block_matches_rendered_table_in_all_three_docs():
    """三份文档的 GK-CHAINS 块必须与渲染结果逐字一致（zh 两份 / en 一份）。"""
    zh = F.render_chains(F.collect_chains(ROOT), "zh")
    en = F.render_chains(F.collect_chains(ROOT), "en")
    for rel, want in (("SKILL.md", zh), ("README.md", zh), ("README.en.md", en)):
        text = (ROOT / rel).read_text(encoding="utf-8")
        got = F._replace_block(text, want, F._QSTART, F._QEND, "GK-CHAINS")
        assert got == text, "%s 的 GK-CHAINS 块与事实源不一致（跑 --write）" % rel


def test_dangling_cli_command_in_chain_table_is_red(tmp_path):
    """登记表写了不存在的 CLI 命令 ⟹ 必须抛错（不得渲染成空行糊过去）。"""
    import json
    sd = tmp_path
    (sd / "scripts").mkdir()
    (sd / "scripts" / "gk_chain.py").write_text('CHAINS = {\n    "red": Chain(\n',
                                               encoding="utf-8")
    (sd / "gatekeeper-cli.sh").write_text('_CMD_REG[state]="cmd_state|none|any|"\n',
                                          encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "oneclick-chains.json").write_text(json.dumps({"chains": [
        {"slash": "/gk-x", "cmd": "bash gatekeeper-cli.sh no-such-cmd",
         "required_flags": [],
         "source": "gatekeeper-cli.sh", "cli_cmd": "no-such-cmd"}]}), encoding="utf-8")
    try:
        F.collect_chains(sd)
    except ValueError as e:
        assert "no-such-cmd" in str(e), e
    else:
        raise AssertionError("悬空 CLI 命令必须抛 ValueError")


def test_dangling_chain_name_is_red(tmp_path):
    """`gk_chain.py run <未知链>` 同样判红（链名是第二类悬空引用）。"""
    import json
    sd = tmp_path
    (sd / "scripts").mkdir()
    (sd / "scripts" / "gk_chain.py").write_text('CHAINS = {\n    "red": Chain(\n',
                                               encoding="utf-8")
    (sd / "gatekeeper-cli.sh").write_text("", encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "oneclick-chains.json").write_text(json.dumps({"chains": [
        {"slash": "/gk-y", "cmd": "python3 scripts/gk_chain.py run ghost",
         "required_flags": [],
         "source": "scripts/gk_chain.py", "chain_arg": "ghost"}]}), encoding="utf-8")
    try:
        F.collect_chains(sd)
    except ValueError as e:
        assert "ghost" in str(e), e
    else:
        raise AssertionError("未知链必须抛 ValueError")


def test_required_flags_missing_in_cmd_is_red(tmp_path):
    """`required_flags` 声明的必需参数缺一 ⟹ 必须抛错（治「命令能跑但漏相位/链尾参数」）。"""
    import json
    sd = tmp_path
    (sd / "scripts").mkdir()
    (sd / "scripts" / "gk_chain.py").write_text("CHAINS = {\n", encoding="utf-8")
    (sd / "gatekeeper-cli.sh").write_text('_CMD_REG[plan-refinement]="f|none|any|"\n',
                                          encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "oneclick-chains.json").write_text(json.dumps({"chains": [
        {"slash": "/gk-x", "cmd": "bash gatekeeper-cli.sh plan-refinement <plan> --task \"<t>\"",
         "source": "gatekeeper-cli.sh", "cli_cmd": "plan-refinement",
         "required_flags": ["--run", "--chain"]}]}), encoding="utf-8")
    try:
        F.collect_chains(sd)
    except ValueError as e:
        assert "--run" in str(e) and "--chain" in str(e), e
    else:
        raise AssertionError("cmd 缺 required_flags 必须抛 ValueError")


def test_required_flags_present_passes_and_refine_is_complete():
    """反臂：真实登记表通过校验，且 `/gk-refine` 的 cmd 带齐 `--task-from-plan --run --chain`（防回归）。"""
    data = F.collect_chains(ROOT)
    rows = {r.get("slash"): r for r in data["rows"]}
    cmd = str(rows["/gk-refine"].get("cmd") or "")
    assert "--run" in cmd.split() and "--chain" in cmd.split(), cmd
    assert "--task-from-plan" in cmd.split(), (
        "`/gk-refine` 应用确定性入口 --task-from-plan（<task> 占位符无法机检，正是漏参复发面）：%s" % cmd)


def test_required_flags_key_missing_is_red(tmp_path):
    """**缺 `required_flags` 键**判红（红先臂）。

    病史：该键原为**可选** ⟹ 10 条链只有 `/gk-refine` 声明，其余 9 条等于「没被审过」
    （新增链不写该键即自动豁免）⟹ 参数完整性检测形同虚设。现改为**必填键**（无必需参数写 `[]`）。
    """
    import json
    sd = tmp_path
    (sd / "scripts").mkdir()
    (sd / "scripts" / "gk_chain.py").write_text("CHAINS = {\n", encoding="utf-8")
    (sd / "gatekeeper-cli.sh").write_text('_CMD_REG[state]="f|none|any|"\n', encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "oneclick-chains.json").write_text(json.dumps({"chains": [
        {"slash": "/gk-z", "cmd": "bash gatekeeper-cli.sh state",
         "source": "gatekeeper-cli.sh", "cli_cmd": "state"}]}), encoding="utf-8")
    try:
        F.collect_chains(sd)
    except ValueError as e:
        assert "required_flags" in str(e) and "/gk-z" in str(e), e
    else:
        raise AssertionError("缺 required_flags 键必须抛 ValueError（缺键=未审，不得静默豁免）")


def test_forbidden_flags_in_cmd_is_red(tmp_path):
    """`forbidden_flags` 出现在 cmd 里判红（治「用 --adjudicate 绕过 --run --chain」）。"""
    import json
    sd = tmp_path
    (sd / "scripts").mkdir()
    (sd / "scripts" / "gk_chain.py").write_text("CHAINS = {\n", encoding="utf-8")
    (sd / "gatekeeper-cli.sh").write_text('_CMD_REG[plan-refinement]="f|none|any|"\n',
                                          encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "oneclick-chains.json").write_text(json.dumps({"chains": [
        {"slash": "/gk-w", "cmd": "bash gatekeeper-cli.sh plan-refinement <plan> "
                                  "--adjudicate last --decision approve",
         "required_flags": [], "forbidden_flags": ["--adjudicate"],
         "source": "gatekeeper-cli.sh", "cli_cmd": "plan-refinement"}]}), encoding="utf-8")
    try:
        F.collect_chains(sd)
    except ValueError as e:
        assert "--adjudicate" in str(e), e
    else:
        raise AssertionError("cmd 含 forbidden_flags 必须抛 ValueError")


def test_real_chains_all_declare_required_and_refine_forbids_bypass():
    """真实登记表：**每条链**都声明 `required_flags`；`/gk-refine` 禁 `--adjudicate`/`--no-aggregate`。"""
    rows = {r.get("slash"): r for r in F.collect_chains(ROOT)["rows"]}
    missing = [s for s, r in rows.items() if "required_flags" not in r]
    assert not missing, "以下链未声明 required_flags（缺键=未审）：%s" % missing
    fflags = rows["/gk-refine"].get("forbidden_flags") or []
    assert "--adjudicate" in fflags and "--no-aggregate" in fflags, fflags


def test_gate_block_lists_every_gate_number():
    """门禁表必须覆盖 hook 里出现的每个 `Gate R0.N`（漏列 = 假装这道门不存在）。"""
    import re
    text = (ROOT / "scripts" / "pre_tool_hook.py").read_text(encoding="utf-8")
    nums = sorted({int(n) for n in re.findall(r"Gate R0\.(\d+)", text)})
    block = F.render_gates(ROOT)
    missing = [n for n in nums if ("`R0.%d`" % n) not in block]
    assert not missing, missing


# ── 2026-12-29（owner：「自述 7 处错误纳入自动刷新」）────────────────────────────
def test_auto_markers_match_live_values():
    """README/README.en/SKILL 的行内 GK-AUTO 标记必须 == 活代码事实（未知 key 抛错）。"""
    vals = F.auto_values(F.collect(str(ROOT)))
    for rel in F._AUTO_DOCS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert F._apply_auto(text, vals) == text, "%s 的 GK-AUTO 与活文件不一致" % rel
    assert int(vals["selfcheck_checks"]) > 0 and int(vals["cli_commands"]) > 0
    assert "mail" in F.render_selfdoc(F.collect(str(ROOT)), "zh")


def test_auto_rejects_unknown_key():
    try:
        F._apply_auto("<!-- GK-AUTO:nope -->1<!-- /GK-AUTO -->", {"x": "1"})
    except ValueError as e:
        assert "nope" in str(e), e
    else:
        raise AssertionError("未知 GK-AUTO key 必须抛错")


def test_layout_block_covers_public_top_level():
    """目录结构表：两处 README 与 render 一致；缺登记顶层 ⟹ collect_layout 抛错。"""
    layout = F.collect_layout(ROOT)
    zh, en = F.render_layout(layout, "zh"), F.render_layout(layout, "en")
    for rel, want in (("README.md", zh), ("README.en.md", en)):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert F._replace_block(text, want, F._LSTART, F._LEND, "GK-LAYOUT") == text, rel
    paths = " ".join(" ".join(e["paths"]) for e in layout["entries"])
    assert "gk_sdk/" in paths and "schema/" in paths and "examples/" in paths


def test_layout_unregistered_top_level_is_red(tmp_path):
    """新增公开顶层路径而未登记 ⟹ collect_layout 必须抛 ValueError（红先臂）。"""
    import json
    (tmp_path / "references").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "x.py").write_text("", encoding="utf-8")
    (tmp_path / "newdir").mkdir()
    (tmp_path / "newdir" / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "references" / "selfdoc-layout.json").write_text(json.dumps({
        "entries": [{"paths": ["scripts/"], "zh": "s", "en": "s"}], "omitted": []}),
        encoding="utf-8")
    try:
        F.collect_layout(tmp_path)
    except ValueError as e:
        assert "newdir" in str(e), e
    else:
        raise AssertionError("未登记顶层路径必须抛 ValueError")


def test_selfdoc_readme_en_zh_parity_and_test_entry():
    """中英同步 + 测试入口：DAG 章节两份都有；测试节都给出验收门 `_accept_cli.sh`。"""
    zh = (ROOT / "README.md").read_text(encoding="utf-8")
    en = (ROOT / "README.en.md").read_text(encoding="utf-8")
    assert "元数据路由（DAG）" in zh and "mermaid" in zh
    assert "Metadata routing (DAG)" in en and "mermaid" in en
    for text, head in ((zh, "### 测试"), (en, "### Tests")):
        sec = text.split(head, 1)[1].split("\n### ", 1)[0]
        assert "scripts/_accept_cli.sh" in sec, "%s 的测试节未给出验收门入口" % head


def test_selfdoc_no_duplicate_reference_link_on_one_line():
    """同类残留（SKILL 发布行 delivery-pipeline.md 重复）机检：一行内不得重复同一 ref 路径。"""
    import re
    for rel in ("SKILL.md", "README.md", "README.en.md"):
        for i, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            # markdown 链接 `[X](X)` 的 label 与 target 各出现一次 = 正常写法 ⟹ 去掉 target 再数
            probe = re.sub(r"\]\([^)]*\)", "]", line)
            refs = re.findall(r"references/[\w.-]+\.md", probe)
            dup = {r for r in refs if refs.count(r) > 1}
            assert not dup, "%s:%d 重复引用 %s" % (rel, i, sorted(dup))
