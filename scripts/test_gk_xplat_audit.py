#!/usr/bin/env python3
"""`gk_xplat_audit.py` 机检臂：五条判据各自能红，且真仓保持 0 红。

判据（与脚本 docstring 一一对应）：
  A R1 裸解释器字面量 ⟹ 红；`sys.executable` ⟹ 绿；
  B R2 调 bench 族未显式 cwd ⟹ 红；带 cwd ⟹ 绿；
  C R3 路径型参数用相对字面量 ⟹ 红；绝对 ⟹ 绿；
  D R4 编排层用 sys.executable 且无解析痕迹 ⟹ WARN；
  F R5 在 `gk_host_paths.py` 之外**自行实现**形态归一 ⟹ 红；
  G R5 **纯转发**（含 docstring 里举例写 `/mnt/c/x`）⟹ 绿（判据不得被注释触发）；
  H R5 唯一家 `gk_host_paths.py` 内实现 ⟹ 绿；测试夹具 ⟹ 豁免；
  I 真仓 0 红，且归一符号的**定义**只在唯一家带实现证据（护栏：审计自己不能带病上线）。
"""
import ast
import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gk_xplat_audit as A  # noqa: E402


def _audit(tmp_path, body, name="t.py"):
    p = tmp_path / name
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return A.audit_file(p)


def test_r1_bare_interpreter_is_red(tmp_path):
    vio, _w, _e = _audit(tmp_path, """
        import subprocess
        subprocess.run(["python3", "scripts/x.py"], capture_output=True)
    """)
    assert any(v["rule"] == "R1.bare-interp" for v in vio), vio


def test_r1_sys_executable_passes(tmp_path):
    vio, _w, _e = _audit(tmp_path, """
        import subprocess, sys
        subprocess.run([sys.executable, "scripts/x.py"], capture_output=True, cwd=".")
    """)
    assert not [v for v in vio if v["rule"] == "R1.bare-interp"], vio


def test_r2_cwd_contract_red_then_green(tmp_path):
    bad, _w, _e = _audit(tmp_path, """
        import subprocess
        subprocess.run(["gk_bench_compare.py", "--collect"])
    """)
    assert any(v["rule"] == "R2.cwd-contract" for v in bad), bad
    good, _w2, _e2 = _audit(tmp_path, """
        import subprocess
        subprocess.run(["gk_bench_compare.py", "--collect"], cwd="scripts")
    """, name="t2.py")
    assert not [v for v in good if v["rule"] == "R2.cwd-contract"], good


def test_r3_relative_path_literal_is_red(tmp_path):
    bad, _w, _e = _audit(tmp_path, """
        import subprocess
        subprocess.run(["x.py", "--out-dir", "dist/bench"], cwd=".")
    """)
    assert any(v["rule"] == "R3.path-literal" for v in bad), bad
    good, _w2, _e2 = _audit(tmp_path, """
        import subprocess
        subprocess.run(["x.py", "--out-dir", "/tmp/bench"], cwd=".")
    """, name="t3.py")
    assert not [v for v in good if v["rule"] == "R3.path-literal"], good


def test_r4_warns_when_orchestrating_without_interp_trace(tmp_path):
    _v, warn, _e = _audit(tmp_path, """
        import subprocess, sys
        subprocess.run([sys.executable, "gk_bench_compare.py"], cwd="scripts")
    """)
    assert any(w["rule"] == "R4.interp-source" for w in warn), warn


def test_r5_reimplementation_outside_home_is_red(tmp_path):
    """F：`/mnt/` 字符串手术写在 `gk_host_paths.py` 之外 ⟹ 红（多源漂移）。"""
    bad, _w, _e = _audit(tmp_path, """
        def _to_wsl(p):
            if p.startswith("/"):
                return p
            return "/mnt/c/" + p[3:]
    """)
    assert any(v["rule"] == "R5.dual-source" for v in bad), bad


def test_r5_pure_forwarder_passes(tmp_path):
    """G：纯转发绿 —— 且 docstring 里举例写 `/mnt/c/x`/`wslpath` **不得**触发判据。"""
    good, _w, _e = _audit(tmp_path, '''
        import gk_host_paths as _host_paths

        def _to_wsl(p):
            """转发；说明里写 `/mnt/c/x` 与 `wslpath -u` 只是举例，不是实现。"""
            return _host_paths.win_abs_to_wsl(p)
    ''', name="t_fwd.py")
    assert not [v for v in good if v["rule"] == "R5.dual-source"], good


def test_r5_home_and_test_files_are_exempt(tmp_path):
    """H：唯一家可实现；测试夹具可自带 helper（豁免面写在正本，不散落在代码里）。"""
    body = """
        def _to_wsl(p):
            return "/mnt/c/" + p[3:]
    """
    home, _w, _e = _audit(tmp_path, body, name="gk_host_paths.py")
    assert not [v for v in home if v["rule"] == "R5.dual-source"], home
    tst, _w2, _e2 = _audit(tmp_path, body, name="test_harness_x.py")
    assert not [v for v in tst if v["rule"] == "R5.dual-source"], tst


def test_live_tree_is_clean_and_has_single_normalizer_home():
    """I：真仓 0 红；归一符号的**定义**可见（判据不空转），且只有唯一家带实现证据。"""
    res = A.audit()
    assert res["ok"], res["violations"]
    assert res["stats"]["files"] > 100
    assert not [v for v in res["violations"] if v["rule"] == "R5.dual-source"], res["violations"]
    defs = res["stats"]["normalizer_defs"]
    assert defs.get("wsl") and defs.get("win"), defs
    assert "gk_host_paths.py" in defs["wsl"] and "gk_host_paths.py" in defs["win"], defs


def test_parse_failure_is_reported_not_raised(tmp_path):
    """语法坏文件不得炸审计（前缀树里可能有半成品），必须转成 parse 违规项。"""
    p = tmp_path / "broken.py"
    p.write_text("def f(:\n", encoding="utf-8")
    vio, _w, _e = A.audit_file(p)
    assert vio and vio[0]["rule"] == "parse", vio
    assert ast.parse("x = 1")  # 保持 ast 导入被使用（与实现同源）


# ── 2026-12-27：xplat 接入交叉审查（audit --crossfull 确定性车道 E2）──────────────
def test_crossfull_wires_xplat_deterministic_lane():
    """交叉审查机制能调到它：hook 车道白名单收 `audit --xplat`；crossfull 有 E2 步/早停认 E2。

    2026-12-29（导出面闭包臂）：`gk_crossfull_two_phase` 属导出排除面 ⟹ 公开包用
    importorskip 显式跳过「crossfull 半边」；CLI/hook 接线断言照常执行（不崩收集、不伪装）。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cli = open(os.path.join(root, "gatekeeper-cli.sh"), encoding="utf-8").read()
    assert "--xplat|xplat)" in cli
    assert '"E2", "xplat-audit"' in cli and '["audit", "--xplat"]' in cli
    assert "E1/E2/L1/L3" in cli          # note 串同步（人读面不谎报）
    import pre_tool_hook as H
    lane = H._review_lane_lookup("bash gatekeeper-cli.sh audit --xplat")
    assert lane and lane["lane"] == "deterministic" and lane["form"] == "audit --xplat", lane
    import pytest
    TP = pytest.importorskip("gk_crossfull_two_phase")
    assert "E2" in TP.DETERMINISTIC_IDS, TP.DETERMINISTIC_IDS


def test_cli_audit_xplat_returns_json():
    """CLI 入口行为臂：`audit --xplat` 返回 audit_mode=xplat 的 JSON（只读，不写 state）。"""
    import json
    import subprocess
    import pytest
    if os.name == "nt":
        pytest.skip("Windows 原生无 POSIX bash 语义（本臂在 WSL/CI Linux 跑）")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.run(["bash", os.path.join(root, "gatekeeper-cli.sh"), "audit", "--xplat"],
                       cwd=root, capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, (p.returncode, (p.stderr or "")[-300:])
    dec = json.JSONDecoder()
    out, best, i = (p.stdout or ""), None, 0
    while True:
        j = out.find("{", i)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(out[j:])
            best, i = obj, j + end
        except ValueError:
            i = j + 1
    assert isinstance(best, dict) and best.get("audit_mode") == "xplat", best
    res = best.get("result") or {}
    assert res.get("ok") is True and res.get("violations") == [], res


def test_public_bridge_has_no_hardcoded_user_home_literal():
    r"""2026-12-29（硬编码收口）：运行面模块不得写死具体用户目录（换用户/换机器即坏）。

    `gk_public_bridge.DEFAULT_PUBLIC_DIR` 曾写死 `C:\Users\<name>\zthl-aegis-public`；
    现走 `gk_host_paths.user_home()`（可用 `GK_PUBLIC_DIR` 覆盖）。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "scripts", "gk_public_bridge.py"), encoding="utf-8").read()
    assert "zthl-aegis-public" in src
    assert "user_home" in src, "DEFAULT_PUBLIC_DIR 未走单一事实源 user_home()"
    assert "C:\\Users\\" not in src and "/mnt/c/Users/" not in src, "残留用户目录硬编码"
