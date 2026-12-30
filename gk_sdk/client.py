"""gk_sdk.client — 最小 Client（in-process；subprocess 仅用于对拍）。"""
import functools
import hashlib
import json
import os
import sys
import time
import uuid

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, os.path.join(_ROOT, "scripts"))

REVIEW_GROUPS = ("G1", "G2", "G3")


def review_rows_to_refs(rows):
    """评分行 → MoA reference 形状（**只做字段映射**，零算法）。

    行形状：{"judge": str, "group": "G1|G2|G3", "scores": {criterion: number},
             "verdicts": {F1..F7}?, "conclusion": str?}
    """
    refs = []
    for i, r in enumerate(rows or []):
        r = r or {}
        scores = r.get("scores") or {}
        try:
            mean = sum(float(v) for v in scores.values()) / len(scores) if scores else 0.0
        except (TypeError, ValueError):
            mean = 0.0
        refs.append({"task": r.get("task") or "review",
                     "judge": r.get("judge") or ("judge-%d" % i),
                     "arm_group": r.get("group") if r.get("group") in REVIEW_GROUPS else "G1",
                     "verdicts": r.get("verdicts") or {},
                     "conclusion": r.get("conclusion") or "",
                     "score": round(mean, 6)})
    return refs


TIERS = {"state.get": "read", "finding.list": "read",
         "plan.lint": "evaluate", "repo_index.check": "evaluate",
         "release.preflight": "propose", "key.rotate.propose": "propose",
         "chain.plan": "propose", "review.aggregate": "evaluate",
         "paper.venue.signals": "read", "portfolio.hedge": "evaluate",
         "capabilities": "read", "project.review.score": "evaluate",
         "project.review.calibrate": "evaluate", "paper.review.machine_checks": "evaluate",
         # 2026-12-23（测试统一中台）：run=evaluate（只编排既有执行器，不起 execute 级门禁面）
         "test.gate.run": "evaluate", "test.gate.status": "read",
         "test.gate.budget": "read",
         # 2026-12-27：跨平台一致性审计（AST 只读；与 crossfull E2 / sync check:xplat 同源）
         "xplat.audit": "evaluate",
         # 2026-12-27（S2b）：证据回查（只读 `<state>.sdk-log.jsonl`，不返回 payload）
         "evidence.get": "read"}


def _hash16(obj):
    b = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(b).hexdigest()[:16]


class Client:
    """`Client(state_file=None, repo=None, request_id=None)`。

    只包 read/evaluate 四动词；execute 级一律走 CLI（门禁/计费/审计在内）。
    """

    def __init__(self, state_file=None, repo=None, request_id=None,
                 timeout=None, max_items=5000):
        self.state_file = state_file or os.environ.get("STATE_FILE") or ""
        self.repo = repo or _ROOT
        self.request_id = request_id or uuid.uuid4().hex[:12]
        self.timeout = timeout
        self.max_items = max_items

    # ── 信封 ────────────────────────────────────────────────────────────────
    def _finish(self, verb, data, error=None, request=None, t0=None):
        # 超时是**协作式**判定（in-process 不可中断）：调用返回后按 elapsed 判；
        # 超限即降级为 TIMEOUT 封套（data 置空），不吞掉已完成的工作。
        if error is None and self.timeout is not None and t0 is not None:
            import time as _t
            if _t.monotonic() - t0 > float(self.timeout):
                error = "TIMEOUT"
                data = None
        payload = {"ok": error is None, "verb": verb, "tier": TIERS[verb],
                   "data": data if error is None else None,
                   "error": error,
                   "evidence_id": _hash16({"verb": verb, "request": request or {},
                                           "data": data if error is None else None,
                                           "error": error}),
                   "request_id": self.request_id}
        import gk_sdk_schema as _S
        r = _S.validate(verb, payload)
        if not r.get("ok"):
            raise RuntimeError("sdk envelope invalid(%s): %s" % (verb, r.get("detail")))
        self._log_call(verb, payload, request=request, t0=t0)
        return payload

    def _err(self, verb, code):
        payload = {"ok": False, "verb": verb, "tier": TIERS.get(verb, ""),
                   "data": None, "error": code, "evidence_id": _hash16({"verb": verb, "error": code}),
                   "request_id": self.request_id}
        self._log_call(verb, payload)
        return payload

    def _log_call(self, verb, payload, request=None, t0=None):
        """SDK 调用审计（P7 / S2c，2026-12-27）：委托 `gk_sdk_log.record` 写脱敏 sidecar。

        纪律：**永不抛出**（日志失败不得影响调用结果）；无 `state_file` ⟹ 不落盘（无状态场景）。
        """
        try:
            if not self.state_file:
                return
            import gk_sdk_log as _L
            start = t0 if t0 is not None else getattr(self, "_call_t0", None)
            ms = round((time.monotonic() - start) * 1000.0, 3) if start is not None else None
            _L.record(self.state_file, verb=verb,
                      tier=payload.get("tier") or TIERS.get(verb, ""),
                      ok=bool(payload.get("ok")),
                      error=payload.get("error"),
                      evidence_id=payload.get("evidence_id") or "",
                      request_id=payload.get("request_id") or "",
                      latency_ms=ms, request=request)
        except Exception:  # noqa: BLE001 — 日志永不阻断调用
            pass

    # ── 四动词 ──────────────────────────────────────────────────────────────
    def state_get(self, path):
        import time as _t
        _t0 = _t.monotonic()
        if not isinstance(path, str) or not path.strip():
            return self._err("state.get", "INVALID_REQUEST")
        if not self.state_file or not os.path.isfile(self.state_file):
            return self._err("state.get", "STATE_UNAVAILABLE")
        try:
            import gk_state
            from gk_state_query import _get_path
            st = gk_state._read_state(self.state_file)
            if not isinstance(st, dict) or "error" in st:
                return self._err("state.get", "STATE_UNAVAILABLE")
            return self._finish("state.get", {"value": _get_path(st, path)},
                                request={"path": path}, t0=_t0)
        except Exception:  # noqa: BLE001
            return self._err("state.get", "INTERNAL")

    def finding_list(self, status=""):
        try:
            import gk_finding
            rows = gk_finding.load_findings_union(self.state_file)
            if status:
                rows = [r for r in rows if (r or {}).get("status") == status]
            if not isinstance(self.max_items, int) or isinstance(self.max_items, bool) \
                    or self.max_items < 0:
                return self._err("finding.list", "INVALID_REQUEST")
            if len(rows) > self.max_items:
                return self._err("finding.list", "RESOURCE_LIMIT")
            return self._finish("finding.list", {"findings": rows},
                                request={"status": status})
        except FileNotFoundError:
            return self._err("finding.list", "STATE_UNAVAILABLE")
        except Exception:  # noqa: BLE001
            return self._err("finding.list", "INTERNAL")

    def plan_lint(self, plan):
        try:
            import gk_plan_lint
            rows = gk_plan_lint.lint(plan, self.repo)
            data = {"findings": [{"check": c, "level": l, "detail": d} for c, l, d in rows]}
            return self._finish("plan.lint", data, request={"plan": plan})
        except FileNotFoundError:
            return self._err("plan.lint", "INVALID_REQUEST")
        except Exception:  # noqa: BLE001
            return self._err("plan.lint", "INTERNAL")

    def repo_index_check(self):
        try:
            import gk_release_preflight as rp
            return self._finish("repo_index.check", {"result": rp.repo_index_check()})
        except Exception:  # noqa: BLE001
            return self._err("repo_index.check", "INTERNAL")

    # ── propose 级（只读；R12：P0 收敛前不接 execute）──────────────────────
    def release_preflight(self):
        try:
            import gk_release_preflight as rp
            return self._finish("release.preflight", {"result": rp.run_all()})
        except Exception:  # noqa: BLE001
            return self._err("release.preflight", "INTERNAL")

    def key_rotate_propose(self):
        """显式未接线（禁静默占位）：key-meta 只读 propose 面待 S3-b。"""
        return self._err("key.rotate.propose", "GATE_REQUIRED")

    def chain_plan(self, name, steps=None):
        try:
            import gk_chain
            res = gk_chain.run_chain(name, list(steps or []), dry_run=True, skill_dir=self.repo)
            return self._finish("chain.plan", {"result": res}, request={"name": name})
        except Exception:  # noqa: BLE001
            return self._err("chain.plan", "INTERNAL")

    def project_review_score(self, repo, profile, manifest=None):
        """项目评审打分（薄壳：gk_project_review.review）。"""
        try:
            import gk_project_review as pr
            with open(profile, encoding="utf-8") as fh:
                prof = json.load(fh)
            res = pr.review(__import__("pathlib").Path(repo), prof, manifest or {})
            return self._finish("project.review.score", {"result": res},
                                request={"repo": repo, "profile": profile})
        except Exception:  # noqa: BLE001
            return self._err("project.review.score", "INTERNAL")

    def project_review_calibrate(self, dataset, profile):
        """校准回归（薄壳：gk_project_review_calibrate.run，write_dir=None 只读）。"""
        try:
            import gk_project_review_calibrate as cal
            with open(dataset, encoding="utf-8") as fh:
                ds = json.load(fh)
            with open(profile, encoding="utf-8") as fh:
                prof = json.load(fh)
            return self._finish("project.review.calibrate", {"result": cal.run(ds, prof)},
                                request={"dataset": dataset, "profile": profile})
        except Exception:  # noqa: BLE001
            return self._err("project.review.calibrate", "INTERNAL")

    def paper_review_machine_checks(self, venue, papers_dir):
        """论文机检（薄壳：gk_paper_review.run_machine_checks；不跑角色卡）。"""
        try:
            import gk_paper_review as gr
            import gk_paper_spec as ps
        except ImportError:
            # 2026-12-29：私仓后端缺席（公开包）⟹ 显式 STATE_UNAVAILABLE，不伪装 INTERNAL
            return self._err("paper.review.machine_checks", "STATE_UNAVAILABLE")
        try:
            cfg = ps.venue_configs(ps.load_profiles())[venue]
            checks = gr.run_machine_checks(__import__("pathlib").Path(papers_dir), cfg)
            return self._finish("paper.review.machine_checks", {"checks": checks},
                                request={"venue": venue, "papers_dir": papers_dir})
        except Exception:  # noqa: BLE001
            return self._err("paper.review.machine_checks", "INTERNAL")

    def capabilities(self):
        """能力发现（只读）：schema 版本 + 动词 + features + log 态（P7 禁静默关闭）。"""
        import gk_sdk_schema as _S
        try:
            data = _S.capabilities_payload()
            try:
                import gk_sdk_log as _L
                data = dict(data)
                data["log"] = _L.status(self.state_file)
            except Exception:  # noqa: BLE001 — 旧裁剪包无 gk_sdk_log ⟹ 不塞 log 键
                pass
            return self._finish("capabilities", data)
        except Exception:  # noqa: BLE001
            return self._err("capabilities", "INTERNAL")

    def evidence_get(self, request_id="", evidence_id=""):
        """证据回查（S2b，2026-12-27）：按 `request_id` / `evidence_id` 读 sdk-log 脱敏记录。

        封套无 `detail` 位：未命中 / 日志关闭 / 无 state_file 一律 `STATE_UNAVAILABLE`
        （不是 `INTERNAL`）；日志是否开启由 `capabilities.log.enabled` 自曝。
        """
        if not isinstance(request_id, str) or not isinstance(evidence_id, str):
            return self._err("evidence.get", "INVALID_REQUEST")
        if not request_id.strip() and not evidence_id.strip():
            return self._err("evidence.get", "INVALID_REQUEST")
        if not self.state_file:
            return self._err("evidence.get", "STATE_UNAVAILABLE")
        try:
            import gk_sdk_log as _L
            res = _L.find_evidence(self.state_file, request_id=request_id, evidence_id=evidence_id)
            if res.get("disabled") or not res.get("found"):
                return self._err("evidence.get", "STATE_UNAVAILABLE")
            data = {"record": res.get("record") or {}, "matches": int(res.get("matches") or 0)}
            return self._finish("evidence.get", data,
                                request={"request_id": request_id, "evidence_id": evidence_id})
        except Exception:  # noqa: BLE001
            return self._err("evidence.get", "INTERNAL")

    def venue_signals(self):
        """venue 偏好信号 + TTL 状态（薄壳：load_profiles + signals_digest）。

        2026-12-29（导出面）：后端 gk_paper_spec 属私仓模块 ⟹ 公开包缺后端时显式返回
        STATE_UNAVAILABLE（不伪装成功、不新增错误码）。
        """
        try:
            import gk_paper_spec as ps
        except ImportError:
            return self._err("paper.venue.signals", "STATE_UNAVAILABLE")
        try:
            return self._finish("paper.venue.signals",
                                {"venues": ps.signals_digest(ps.load_profiles())})
        except Exception:  # noqa: BLE001
            return self._err("paper.venue.signals", "INTERNAL")

    def portfolio_hedge(self, portfolio):
        """方向组合对冲（薄壳：hedge + signals_digest，纯函数）。"""
        if not isinstance(portfolio, dict):
            return self._err("portfolio.hedge", "INVALID_REQUEST")
        try:
            import gk_paper_spec as ps
        except ImportError:
            # 2026-12-29：私仓后端缺席（公开包）⟹ 显式 STATE_UNAVAILABLE，不伪装 INTERNAL
            return self._err("portfolio.hedge", "STATE_UNAVAILABLE")
        try:
            rep = ps.hedge(portfolio, ps.signals_digest(ps.load_profiles()))
            return self._finish("portfolio.hedge", rep,
                                request={"directions": len(portfolio.get("directions") or [])})
        except Exception:  # noqa: BLE001
            return self._err("portfolio.hedge", "INTERNAL")

    def review_aggregate(self, rows):
        """多评审官聚合：形状适配后**委托** MoA（cluster_references + arm_dispersion）。"""
        try:
            if not isinstance(rows, list) or not rows:
                return self._err("review.aggregate", "INVALID_REQUEST")
            import gk_moa_aggregate as moa
            import gk_moa_integrity as mi
            refs = review_rows_to_refs(rows)
            agg = moa.cluster_references(refs)
            by_group = {}
            for r in refs:
                by_group.setdefault(r["arm_group"], []).append(r["score"])
            disp = mi.arm_dispersion(by_group)
            data = {"clusters": agg.get("clusters") or [],
                    "consensus": agg.get("consensus") or {},
                    "dispersion": disp,
                    "judges": len(refs)}
            return self._finish("review.aggregate", data,
                                request={"rows": len(refs)})
        except Exception:  # noqa: BLE001
            return self._err("review.aggregate", "INTERNAL")

    def xplat_audit(self, skill_dir=None):
        """跨平台一致性审计（薄壳：gk_xplat_audit.audit；AST 只读静态扫描，不写盘）。"""
        try:
            import gk_xplat_audit as xa
            data = xa.audit(skill_dir or self.repo)
            return self._finish("xplat.audit", data,
                                request={"skill_dir": bool(skill_dir)})
        except Exception:  # noqa: BLE001
            return self._err("xplat.audit", "INTERNAL")

    # ── 测试统一中台（2026-12-23；执行器 = _accept_cli.sh，本层只编排）──────────
    def test_gate_status(self):
        """读最近一次中台报告（零写盘）。"""
        try:
            import gk_test_gate as G
            rep = G._latest()
            if not rep:
                return self._err("test.gate.status", "STATE_UNAVAILABLE")
            return self._finish("test.gate.status", rep)
        except Exception:  # noqa: BLE001
            return self._err("test.gate.status", "INTERNAL")

    def test_gate_budget(self):
        """总时长红线的默认值 / 上次墙钟 / 余量（零写盘）。"""
        try:
            import gk_test_gate as G
            rep = G._latest() or {}
            data = {"default_budget_s": G._budget_from_env(),
                    "last_budget_s": rep.get("budget_s"),
                    "last_wall_s": rep.get("wall_s"),
                    "last_verdict": rep.get("verdict"),
                    "headroom_s": (rep.get("budget_s") - rep.get("wall_s")
                                   if rep.get("budget_s") and rep.get("wall_s") is not None
                                   else None)}
            return self._finish("test.gate.budget", data)
        except Exception:  # noqa: BLE001
            return self._err("test.gate.budget", "INTERNAL")

    def test_gate_run(self, mode="changed", files=None, budget_s=0, refresh="auto"):
        """跑一次中台（内部委托 `_accept_cli.sh`）；返回该次报告（含 verdict/exit）。"""
        import io
        import time as _t
        from contextlib import redirect_stdout
        _t0 = _t.monotonic()
        if mode not in ("full", "changed", "subset"):
            return self._err("test.gate.run", "INVALID_REQUEST")
        if mode == "subset" and not files:
            return self._err("test.gate.run", "INVALID_REQUEST")
        try:
            import gk_test_gate as G
            argv = ["run"]
            if mode == "full":
                argv.append("--full")
            elif mode == "changed":
                argv.append("--changed")
            else:
                argv.extend(["--files"] + [str(f) for f in files])
            if budget_s:
                argv.extend(["--budget-s", str(int(budget_s))])
            argv.extend(["--refresh", str(refresh), "--json"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = G.main(argv)
            rep = G._latest() or {}
            rep["exit"] = rc
            return self._finish("test.gate.run", rep,
                                request={"mode": mode, "files": len(files or []),
                                         "budget_s": budget_s}, t0=_t0)
        except Exception:  # noqa: BLE001
            return self._err("test.gate.run", "INTERNAL")

    def call(self, verb, **kw):
        if verb == "test.gate.run":
            return self.test_gate_run(kw.get("mode", "changed"), kw.get("files"),
                                      kw.get("budget_s", 0), kw.get("refresh", "auto"))
        if verb == "test.gate.status":
            return self.test_gate_status()
        if verb == "test.gate.budget":
            return self.test_gate_budget()
        if verb == "state.get":
            return self.state_get(kw.get("path", ""))
        if verb == "finding.list":
            return self.finding_list(kw.get("status", ""))
        if verb == "plan.lint":
            return self.plan_lint(kw.get("plan", ""))
        if verb == "repo_index.check":
            return self.repo_index_check()
        if verb == "release.preflight":
            return self.release_preflight()
        if verb == "key.rotate.propose":
            return self.key_rotate_propose()
        if verb == "chain.plan":
            return self.chain_plan(kw.get("name", ""), kw.get("steps"))
        if verb == "review.aggregate":
            return self.review_aggregate(kw.get("rows"))
        if verb == "capabilities":
            return self.capabilities()
        if verb == "project.review.score":
            return self.project_review_score(kw.get("repo", ""), kw.get("profile", ""),
                                             kw.get("manifest"))
        if verb == "project.review.calibrate":
            return self.project_review_calibrate(kw.get("dataset", ""), kw.get("profile", ""))
        if verb == "paper.review.machine_checks":
            return self.paper_review_machine_checks(kw.get("venue", ""),
                                                    kw.get("papers_dir", ""))
        if verb == "paper.venue.signals":
            return self.venue_signals()
        if verb == "portfolio.hedge":
            return self.portfolio_hedge(kw.get("portfolio"))
        if verb == "xplat.audit":
            return self.xplat_audit(kw.get("skill_dir"))
        if verb == "evidence.get":
            return self.evidence_get(kw.get("request_id", ""), kw.get("evidence_id", ""))
        return self._err(verb, "UNKNOWN_VERB")


# ── 调用计时包装（P7，2026-12-27）────────────────────────────────────────────
# 在 `_finish` / `_err` 统一落日志时拿不到各方法入口的 t0；装饰器把 `_call_t0` 钉在
# 每次调用上（不逐个方法改签名，`functools.wraps` 保留签名供签名面检查）。
_VERB_METHODS = (
    "state_get", "finding_list", "plan_lint", "repo_index_check",
    "release_preflight", "key_rotate_propose", "chain_plan",
    "project_review_score", "project_review_calibrate",
    "paper_review_machine_checks", "capabilities", "venue_signals",
    "portfolio_hedge", "review_aggregate", "xplat_audit", "evidence_get",
    "test_gate_status", "test_gate_budget", "test_gate_run",
)


def _timed(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        prev = getattr(self, "_call_t0", None)
        self._call_t0 = time.monotonic()
        try:
            return fn(self, *a, **kw)
        finally:
            self._call_t0 = prev
    return wrapper


for _m in _VERB_METHODS:
    setattr(Client, _m, _timed(getattr(Client, _m)))
