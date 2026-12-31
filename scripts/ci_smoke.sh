#!/usr/bin/env bash
# ci_smoke.sh — CI 快速门（语法 / 计划 linter / 受影响快速子集；不依赖密钥、不联网）。
# 用法：bash scripts/ci_smoke.sh
# Env：PY（缺省走单源 `scripts/gk_accept_py.py`：env ACCEPT_PY → scripts/_accept_py.local → python3）、
#      CI_BASE_REF（PR base sha / push before；缺省 HEAD~1）
set -euo pipefail
BASE="${CI_BASE_REF:-}"
cd "$(dirname "$0")/.."
# 解释器单源（2026-10-31）：原缺省裸 `python3` 在本机 WSL 缺 pytest ⟹ 本地快速门必挂，
#   而 CI（setup-python + pip install）恰好能过 ⟹ 本地与 CI 判据分叉。改走同源解析。
PY="${PY:-$(python3 scripts/gk_accept_py.py 2>/dev/null || echo python3)}"

echo "== 1/5 shell syntax =="
bash -n gatekeeper-cli.sh

echo "== 2/5 python compile (tracked) =="
mapfile -t pyfiles < <(git ls-files 'scripts/*.py')
"$PY" -m py_compile "${pyfiles[@]}"

echo "== 3/5 red keyleak (密钥泄露向量；离线，HIGH 即红) =="
# 2026-11-05（红队常态化）：本地快速门也跑一遍 —— 不等 CI 才发现 argv/xtrace 回归。
"$PY" scripts/gk_red_keyleak.py

echo "== 4/5 plan linter (pw-sn 前置，可选；非仓库级 lint) =="
# 2026-10-31 口径修正：`gk_plan_lint.py` 是**计划质询前置 pw-sn 安全网**
# （对「本轮要质询的那份计划」跑，不是全仓文档 lint）。默认不跑；CI 侧用独立
# `plan-gate` 作业按手填 plan 路径触发。CI_PLAN_LINT=1 仅供本地临时对「变更计划」自检。
if [ "${CI_PLAN_LINT:-0}" = "1" ]; then
  if [ -z "$BASE" ] || [ "$BASE" = "0000000000000000000000000000000000000000" ]; then
    BASE="HEAD~1"
  fi
  plans=""
  if git rev-parse --verify -q "$BASE" >/dev/null 2>&1; then
    plans="$(git diff --name-only "$BASE"...HEAD -- 'docs/plans/*.md' || true)"
  fi
  if [ -n "$plans" ]; then
    while IFS= read -r p; do
      [ -f "$p" ] || continue
      echo "-- lint $p"
      "$PY" scripts/gk_plan_lint.py "$p"
    done <<< "$plans"
  else
    echo "(no changed plan)"
  fi
else
  echo "(skipped: plan_lint 属质询前置 pw-sn，见 CI 的 plan-gate 作业)"
fi

echo "== supply ledger gate (L0) =="
"$PY" scripts/gk_supply_verify.py check-tree

echo "== sdk-contract drift gate =="
# S4（2026-12-22）：`--check` **必须**放在 CI_PLAN_LINT 条件块之外 —— 放进条件块会
# 默认整段跳过，漂移门以「绿」的形态静默失效（R8 同族）。
"$PY" scripts/gk_sdk_schema.py --check

echo "== 5/5 fast pytest =="
# 2026-11-08（v0.9.8.2 实测缺陷，公开 CI smoke 双红）：原为**硬编码全量**列表，其中
#   `test_gk_paper_review_loader.py` 属 paper-review（私仓专属，见
#   `references/oss-export-whitelist.json` 排除面）⟹ 公开树里该文件不存在，pytest 直接
#   `file or directory not found` 退出 4 ⟹ CI `smoke gate` 与 `smoke gate in venv` 恒红，
#   而私仓本地跑永远绿（文件都在）—— 同一个「导出面独有的红」家族。
# 口径：**意图列表保留**（声明快速门该覆盖什么），实际执行面按**存在性**过滤，缺失项显式打印
#   （不静默）；私仓侧行为逐字不变。
smoke_tests=(
  scripts/test_gk_plan_lint.py
  scripts/test_gk_gate_appeal.py
  scripts/test_gk_econ_params.py
  scripts/test_gk_monitor_m1.py
  scripts/test_gk_budget_ledger.py
  scripts/test_gk_credit_floor.py
  scripts/test_gk_main_repo.py
  scripts/test_main_repo_value_sync.py
  scripts/test_gk_advance_transition_table.py
  scripts/test_gk_ecc_sink.py
  scripts/test_gk_finding_open_spillover.py
  scripts/test_gk_state_map.py
  scripts/test_gk_monitor_decision.py
  scripts/test_gk_agent_identity.py
  scripts/test_gk_subagent_model_chain.py
  scripts/test_opcap_evidence_alias.py
  scripts/test_pack_release.py
  scripts/test_gk_bomb_inventory.py
  scripts/test_gk_paper_review_loader.py
  scripts/test_gk_gate_entropy.py
  scripts/test_subagent_role_tools.py
  # S1/S4（2026-12-22）：SDK 契约门（S2/S5 落地后补 client/parity/docs 三项）。
  scripts/test_gk_sdk_schema.py
  scripts/test_gk_sdk_parity.py
  scripts/test_gk_sdk_propose.py
  scripts/test_gk_sdk_docs.py
  scripts/test_gk_sdk_limits.py
  scripts/test_gk_sdk_cli_parity.py
  scripts/test_gk_sdk_quickstart.py
  scripts/test_gk_supply_verify.py
  scripts/test_gk_sdk_isolation.py
  scripts/test_moa_essay_view.py
  scripts/test_gk_sdk_review_aggregate.py
  scripts/test_gk_sdk_hedge_verbs.py
  scripts/test_gk_sdk_review_score.py
  scripts/test_gk_quota_bank_reclaim.py
  scripts/test_gk_opcap_axis.py
  scripts/test_gk_plugin_manifest_scores.py
  scripts/test_gk_paper_spec_facts.py
  scripts/test_gk_branch_guard.py
  scripts/test_gk_paper_spec_signals.py
  scripts/test_gk_paper_spec_hedge.py
  scripts/test_gk_plan_lint_venue.py
  # 2026-12-23（对账 ECC-85CB0095D25E）：主树写面闸 / 池回收链进快跑门
  scripts/test_hook_main_tree_git_gate.py
  scripts/test_pre_tool_hook.py
  scripts/test_hook_worktree_owner_gate.py
  scripts/test_gk_worktree_pool.py
  scripts/test_gk_worktree_reclaim.py
  scripts/test_gk_worktree_reclaim_path_filter.py
  scripts/test_gk_worktree_safety.py
  scripts/test_gk_worktrees_extra.py
  scripts/test_gk_sdk_r33.py
  scripts/test_gk_sdk_gate_align.py
  # 2026-12-23（全量红漂移对账）：这 7 套此前**不在**快跑门 ⟹ 「实现改了、测试没跟」可静默
  #   累积到全量才爆（本轮实测 19 条 NEW 全出自这里）。锁进快跑门，漂移当轮即红。
  scripts/test_gk_closeout_order_branch.py
  scripts/test_gk_doc_claims.py
  scripts/test_gk_tamper_detect.py
  scripts/test_gk_model_shelf.py
  scripts/test_gk_py_argv_inject.py
  scripts/test_oss_scrub.py
  scripts/test_red_runtime_scenarios.py
  # 2026-12-23（测试统一中台）：中台契约 + 「pytest 必须走中台」闸
  scripts/test_gk_test_gate.py
  scripts/test_hook_test_gate.py
  # 2026-12-23（ECC-CB6714E69884）：worktree+branch 原子绑定 + 属主校验
  scripts/test_gk_state_binding.py
)
smoke_run=()
smoke_missing=()
for t in "${smoke_tests[@]}"; do
  if [ -f "$t" ]; then smoke_run+=("$t"); else smoke_missing+=("$t"); fi
done
if [ "${#smoke_missing[@]}" -gt 0 ]; then
  echo "(skip: not in this tree) ${smoke_missing[*]}"
fi
if [ "${#smoke_run[@]}" -eq 0 ]; then
  echo "FAIL  fast pytest 列表在本树**一个都不存在** ⟹ 疑导出面异常（拒红/拒绿）" >&2
  exit 2
fi
"$PY" -m pytest -q "${smoke_run[@]}"

echo "ci_smoke: OK"
