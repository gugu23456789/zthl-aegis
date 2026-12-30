#!/usr/bin/env python3
"""P2 跨平台收敛（2026-11-18）：宿主配置根去硬编码用户 + 可 env 覆盖（红先）。

病象：`HOST_CONFIG_ROOTS` 写死 `<home>/...` ⟹ 换用户/换机器后
宿主配置（hooks.json / mcp.json）不再被识别为独立保护面（保护区判定静默漏）。
判据：① `GK_HOST_CONFIG_ROOTS` 可覆盖；② 缺省由 `user_home()` 派生；
③ 覆盖后 `is_host_config_path` 同步生效。
"""
import importlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gk_host_paths as H  # noqa: E402


def _reload_with(monkeypatch, **env):
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    importlib.reload(H)


def test_host_config_roots_env_override_and_match(monkeypatch, tmp_path):
    root = str(tmp_path / "Trae CN" / "User")
    _reload_with(monkeypatch, GK_HOST_CONFIG_ROOTS=root)
    try:
        # 根统一归一到 WSL 形态（匹配面同形）；Windows 原生 tmp_path 为盘符形态。
        assert H.HOST_CONFIG_ROOTS == (H.win_abs_to_wsl(root).rstrip("/"),), H.HOST_CONFIG_ROOTS
        assert H.is_host_config_path(root + "/hooks.json") is True
        assert H.is_host_config_path(root + "/nested/mcp.json") is True
        assert H.is_host_config_path(str(tmp_path / "other" / "hooks.json")) is False
    finally:
        monkeypatch.delenv("GK_HOST_CONFIG_ROOTS", raising=False)
        importlib.reload(H)


def test_host_config_roots_derive_from_user_home(monkeypatch):
    monkeypatch.delenv("GK_HOST_CONFIG_ROOTS", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    _reload_with(monkeypatch, GK_USER_HOME="<home>")
    try:
        roots = H.HOST_CONFIG_ROOTS
        assert any("Users/Alice/AppData/Roaming/Trae CN/User" in r for r in roots), roots
        assert not any("Users/HP/" in r for r in roots), roots
        assert H.is_host_config_path(
            "<home>/AppData/Roaming/Trae CN/User/hooks.json") is True
    finally:
        monkeypatch.delenv("GK_USER_HOME", raising=False)
        importlib.reload(H)


def test_windows_appdata_form_is_normalized_to_wsl(monkeypatch):
    """Windows 原生：`APPDATA` 为 `C:\\…` 时须归一为 `/mnt/c/…` 与既有匹配面同形。"""
    monkeypatch.delenv("GK_HOST_CONFIG_ROOTS", raising=False)
    _reload_with(monkeypatch, APPDATA="<home>\\AppData\\Roaming")
    try:
        roots = H.HOST_CONFIG_ROOTS
        assert any(r.lower().startswith("/mnt/c/users/alice/appdata/roaming/trae cn/user")
                   for r in roots), roots
    finally:
        monkeypatch.delenv("APPDATA", raising=False)
        importlib.reload(H)


def test_to_wsl_keeps_posix_and_does_not_call_wslpath(monkeypatch):
    """`/` 开头 ⟹ 原样返回，**不得**过 `wslpath -u`（本机 `/tmp/x` 会被误转 `/mnt/c/tmp/x`）。"""
    calls = []
    monkeypatch.setattr(H, "wslpath", lambda flag, p: calls.append((flag, p)) or "/mnt/c/tmp/x")
    assert H.to_wsl("/tmp/x") == "/tmp/x"
    assert calls == [], calls
    assert H.to_wsl("C:/a/b") == "/mnt/c/tmp/x"      # 非 posix ⟹ 交给 wslpath
    assert calls == [("-u", "C:/a/b")], calls


def test_to_wsl_without_wslpath_returns_input(monkeypatch):
    """宿主无 `wslpath`（原生 Windows/Linux）⟹ 原样返回，不伪造 `/mnt` 路径。"""
    monkeypatch.setattr(H, "wslpath", lambda flag, p: "")
    assert H.to_wsl("C:/a/b") == "C:/a/b"


def test_to_win_prefers_wslpath_then_string_fallback(monkeypatch):
    """`wslpath -w` 优先（反斜杠归一）；不可用时按 `/mnt/<d>/` 反解；非 `/mnt` ⟹ ""。"""
    monkeypatch.setattr(H, "wslpath", lambda flag, p: "<home>")
    assert H.to_win("<home>") == "<home>"
    monkeypatch.setattr(H, "wslpath", lambda flag, p: "")
    assert H.to_win("/mnt/d/a/b") == "D:/a/b"
    # "" 是契约：调用方（powershell 车道 / gk_main_repo.resolve）以「空」判定放弃转换。
    assert H.to_win("/tmp/x") == ""

