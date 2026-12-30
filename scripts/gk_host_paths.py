"""跨宿主路径形态归一 —— **唯一归一入口**（禁各处再写第二份判断）。

生产宿主 = Windows py311（`scripts/suagent_py311.sh`），而 `gatekeeper-cli.sh` / `rg` 等权威实现
都在 **WSL 侧**。python 侧把 Windows 形态路径（`C:\\...`）直接交给 bash 必然失败（反斜杠被 WSL
启动器吞掉 → 脚本 / `cd` 找不到）；反过来把硬编码 WSL 根（`/mnt/c/...`）与 Windows `normpath`
结果做 `startswith` 也恒 False。

**实装史（教训）**：F-REV-26（2026-09-11）首次在 `subagent_runner` 落这三器，并声明「**唯一归一
入口**」；但 `gk_agent_edit._cli_gate_ok` 仍**自建**了一份 `subprocess.run(["bash", <CLI>, …])`
⟹ 形态转换缺席。后果（`ECC-6C0742C3BC90` 复现实证，Windows py311 宿主）：
`bash C:\\…\\gatekeeper-cli.sh` → `/bin/bash: C:UsersHP…gatekeeper-cli.sh: No such file or directory`
`rc=127` ⟹ **coder 唯一落刀闸（闸① `guard-edit`）恒拒**，且真因只表现为「文件不存在」⟹ 极易被
误读成 worktree 路径问题（流程摩擦 → 诱导放宽闸①）。
2026-09-26 上移为**独立模块**，供 `subagent_runner`（工具层）与 `gk_agent_edit`（落刀闸）**共用**。
刻意**零第三方依赖** —— `gk_agent_edit` 处不得引入 `agents` SDK 依赖。
"""
import os
import re
import subprocess

WIN_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
MNT_ABS_RE = re.compile(r"^/mnt/([a-zA-Z])/(.*)$", re.S)


def user_home() -> str:
    """用户目录（**不写死用户名**）：env `GK_USER_HOME` > 技能目录上溯 `.trae` 的父目录 > `~`。

     技能目录形如 `<home>/.trae/skills/<skill>` 或 `<home>/.trae/worktrees/<repo>/<branch>`
     ⟹ 上溯到名为 `.trae` 的祖先，其父目录即用户目录。本机默认根（`<home>/Downloads/...`、
     `<home>/zthl-*`）一律由此派生 —— 换用户/换机器自洽（OSS 可移植面），且仍是**单一事实源**。
    """
    env = (os.environ.get("GK_USER_HOME") or "").strip()
    if env:
        return env
    roots = []
    sd = (os.environ.get("SKILL_DIR") or "").strip()
    if sd:
        roots.append(sd)
    roots.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for root in roots:
        p = os.path.abspath(root)
        while True:
            parent = os.path.dirname(p)
            if parent == p:
                break
            if os.path.basename(p) == ".trae":
                return parent
            p = parent
    return os.path.expanduser("~")



def win_abs_to_wsl(p: str) -> str:
    """Windows 绝对路径 → WSL `/mnt` 形态（`C:\\x` / `C:/x` → `/mnt/c/x`）；其余原样返回。"""
    p2 = str(p).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p2, re.S)
    return "/mnt/%s/%s" % (m.group(1).lower(), m.group(2)) if m else p2


def dev_worktree_roots() -> tuple:
    """开发 worktree 根（**派生单源**；`gk_state_route` / `gk_route_center` 只消费本函数）。

    P2（2026-11-18）：原两份硬编码 `HP` 字面量（违反「禁第二白名单」）。
    优先级：env `GK_DEV_WORKTREE_ROOTS`（`os.pathsep` 分隔）> 由 `user_home()` 派生三形态：
    ① WSL 视角 `<home>/.trae/worktrees/`；② Windows 视角（小写盘符）；③ WSL 沙箱根。
    """
    env = (os.environ.get("GK_DEV_WORKTREE_ROOTS") or "").strip()
    if env:
        return tuple(_root(x) for x in env.split(os.pathsep) if x.strip())
    roots = []
    home = user_home()
    if home:
        wsl_home = win_abs_to_wsl(home)
        roots.append(_root(wsl_home + "/.trae/worktrees/"))
        # Windows 视角根（小写盘符）：**不得**再经 `_root`（它会把盘符形态转回 /mnt）
        win_home = wsl_to_win(wsl_home).replace("\\", "/").rstrip("/").lower()
        roots.append(win_home + "/.trae/worktrees/")
    roots.append("/root/.config/superpowers/worktrees/")
    return tuple(dict.fromkeys(r for r in roots if r))


def _root(p: str) -> str:
    """根归一：`\\`→`/`、去尾斜杠 + **统一补一个** `/`（仓内既有形态）。"""
    s = win_abs_to_wsl(p).replace("\\", "/").rstrip("/")
    return (s + "/") if s else ""


def _clean_root(p: str) -> str:
    """根归一（**无**尾斜杠）：宿主配置根沿用既有 `startswith(r + "/")` 形态。"""
    return win_abs_to_wsl(p).replace("\\", "/").rstrip("/")


def _host_config_roots() -> tuple:
    """宿主配置根（P2，2026-11-18）：env `GK_HOST_CONFIG_ROOTS` > `APPDATA` > `user_home()` 派生。"""
    env = (os.environ.get("GK_HOST_CONFIG_ROOTS") or "").strip()
    if env:
        return tuple(dict.fromkeys(_clean_root(x) for x in env.split(os.pathsep) if x.strip()))
    out = []
    appdata = (os.environ.get("APPDATA") or "").strip()
    if appdata:
        out.append(_clean_root(win_abs_to_wsl(appdata) + "/Trae CN/User"))
    home = user_home()
    if home:
        out.append(_clean_root(win_abs_to_wsl(home) + "/AppData/Roaming/Trae CN/User"))
    return tuple(dict.fromkeys(x for x in out if x))


def wsl_to_win(p: str) -> str:
    """WSL `/mnt/<d>/x` → Windows `C:/x`（其余原样）—— `win_abs_to_wsl` 的**反向**。

    用途：值将被 **Windows 侧进程**（如 node.exe / gitnexus）消费，而调用方跑在 WSL python 上。
    """
    m = MNT_ABS_RE.match(str(p).replace("\\", "/"))
    return "%s:/%s" % (m.group(1).upper(), m.group(2)) if m else str(p)


def native_root(root: str) -> str:
    """把「可能为 WSL 形态」的根归一到**当前宿主**形态（Windows：`/mnt/c/x` → `C:/x`；Linux 原样）。

    用于 `full.startswith(root)` 前的两侧同形化：`REPO_ROOTS`/`BRIDGE_DIR` 中的值多为硬编码
    WSL 形态，而 Windows `os.path.normpath` 会把 join 结果变反斜杠 ⇒ 原判恒 False（误报 traversal）。
    """
    if os.name != "nt":
        return str(root)
    m = MNT_ABS_RE.match(str(root).replace("\\", "/"))
    return "%s:/%s" % (m.group(1).upper(), m.group(2)) if m else str(root)


def wslpath(flag: str, p: str) -> str:
    """**唯一** `wslpath` spawn 点（`-u` 转 WSL / `-w` 转 Windows）。

    返回 "" = 宿主无 `wslpath`（原生 Windows/Linux 无此程序）、或转换失败 —— 调用方必须
    自己决定回落（禁在此处替调用方猜）。原 `gk_main_repo._wslpath` 与 `gk_gitnexus` 内联
    spawn 各自一份（超时还不同：5s / 10s），R5 多源漂移告警即由此而来。
    """
    try:
        out = subprocess.run(["wslpath", flag, str(p)], capture_output=True, text=True,
                             timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def to_wsl(p: str) -> str:
    """任意形态 → **WSL 形态**（`wslpath -u` 优先，宿主无此程序 ⟹ 原样返回）。

    与 `win_abs_to_wsl`（纯字符串）的分工：本函数**信任宿主自己的映射**（自定义 automount
    根、`\\\\wsl$\\` 等非 `X:` 形态只有 `wslpath` 认得）；`win_abs_to_wsl` 是**零 spawn** 的
    字符串归一，供高频/无子进程约束的调用面。

    已是 `/` 开头 ⟹ 原样：本机 `wslpath -u /tmp/x` 会误返回 `/mnt/c/tmp/x`（2026-10-31 实测）。
    """
    s = str(p)
    if s.startswith("/"):
        return s
    return wslpath("-u", s) or s


def to_win(p: str) -> str:
    """任意形态 → **Windows 形态**（`C:/…` 正斜杠）：`wslpath -w` 优先，失败则按 `/mnt/<d>/`
    纯字符串反解；两者都不成立（非 `/mnt` 形态）⟹ 返回 ""。

    返回 "" 是**契约的一部分**：调用方（`gk_gitnexus` 的 powershell 车道、`gk_main_repo.resolve`）
    用「空 ⟹ 放弃转换/降级」判断，故不得在这里改用原样返回。
    """
    s = str(p)
    w = wslpath("-w", s)
    if w:
        return w.replace("\\", "/")
    return wsl_to_win(s) if MNT_ABS_RE.match(s.replace("\\", "/")) else ""


def bash_script_argv(script: str, *args: str) -> list:
    """构造「用 bash 跑脚本」的 argv（跨宿主）。

    Windows 宿主：`bash` 实为 **WSL 启动器**（`C:\\windows\\system32\\bash.EXE`），只认 POSIX
    形态 ⇒ 脚本路径 + **Windows 形态绝对路径参数**统一转 `/mnt/...`（非路径参数原样，避免污染
    `--repo skill`/`ECO-EDIT` 等值；`guard-edit` 的绝对路径参数必须转，否则 CLI 侧 region 串匹配
    失配 = 保护面假阴性）。Linux 宿主：原样 `["bash", script, *args]`。
    """
    if os.name != "nt":
        return ["bash", script, *args]
    conv = [win_abs_to_wsl(a) if WIN_ABS_RE.match(str(a)) else a for a in args]
    return ["bash", win_abs_to_wsl(script), *conv]


# ── 宿主配置保留集（`R-HOSTCFG`，2026-10-02）────────────────────────────────────
# **为何单独判**：宿主配置（Trae `hooks.json` / `mcp.json` / `settings.json`）在**治理仓之外**，
# 且会话 cwd 常为 `c:\Users\HP` ⟹ `pre_tool_hook` 的 scope 判定落 `SCOPE-OUT` ⟹ Gate 3/4 整链
# **不执行**（实测：宿主 `mcp.json` 写被放行且**零留痕**）。故须在 scope 判定**之前**认出它们，
# 接给既有单源 `guard-edit`（`_protected_region_check`）。
# **名称集与 bash `case` 逐字同源**（`gatekeeper-cli.sh::_protected_region_check`；尾部 `*` = 前缀
# 规则）—— 一致性由 `test_pre_tool_hook.TestHostConfigRoute.test_arm4_*` 机检防漂移。
HOST_CONFIG_BASENAMES = ("hooks.json", "mcp.json", "settings.json", "settings.json.bak*")

# **根**锚定宿主配置目录：刻意**不按 basename 全库认领**（`settings.json` 是极常见文件名，全库
# 认领会把写面开得过宽）。P2（2026-11-18）：去硬编码用户，改由 `APPDATA`/`user_home()` 派生，
# 并留 `GK_HOST_CONFIG_ROOTS`（`os.pathsep` 分隔）换机出口。
HOST_CONFIG_ROOTS = _host_config_roots()


def is_host_config_path(p: str) -> bool:
    """是否为**宿主配置路径**（独立面）：basename 命中保留集 **且** 位于宿主配置根内。

    `p` 可为 Windows（`C:\\...`）或 WSL（`/mnt/c/...`）形态 —— 先经 `win_abs_to_wsl` 同形化。
    """
    s = win_abs_to_wsl(p).rstrip("/")
    name = s.rsplit("/", 1)[-1].lower()
    hit = any(name == pat if not pat.endswith("*") else name.startswith(pat[:-1])
              for pat in HOST_CONFIG_BASENAMES)
    if not hit:
        return False
    return any(s == r.rstrip("/") or s.startswith(r.rstrip("/") + "/")
               for r in HOST_CONFIG_ROOTS)
