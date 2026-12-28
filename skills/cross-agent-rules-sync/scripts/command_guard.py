#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨宿主运行时命令与路径硬门禁守卫（command_guard.py · v2.1.3）。

职责：
  1. 同时解析内置 run_command / write_file / edit_file、通用 Bash/Write/Edit 与 MCP 批量工具
     （mcp_agy-fast_fast_run_checks / mcp_agy-fast_fast_apply_edits / call_mcp_tool）。
  2. 按复合分隔符（; | && || 换行）及 shell -c 嵌套命令拆段，执行三级判定：
     - deny（硬拒线）：根/主目录/系统目录/密钥目录递归删除、默认分支强推、整盘擦除、
       高危系统/密钥路径写入；以及可选开启的 Windows Shell 避坑拦截。
     - force_ask（高危需授权）：非临时目录递归强删、Git 历史改写与提交推送、
       动态执行（iex/-EncodedCommand/拉脚本执行）、受控目录写入（由适配器 policy 传入）。
     - allow：常规安全命令、不含 .. 的临时构建目录清理及常规路径写入。
  3. stdin 模式遵循 fail-closed：空输入、非法 JSON、顶层非对象或内部异常一律返回
     {"decision": "deny", "reason": "..."}（exit 0，满足 PreToolUse 阻断契约）。
     --check-cmd / --check-path 单测退出码保持 allow=0 / force_ask=1 / deny=2。
"""

import argparse
import json
import ntpath
import os
import posixpath
import re
import sys

for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

SAFE_TEMP_DIRS = {"node_modules", "dist", "build", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache"}
_UNIX_USERS = "/" + "Users"
HARD_DENY_PATH_RE = re.compile(
    r"""(?ix)^(?:
        / | /\* | ~ | ~/\* | \$HOME(?:/\*)? | %USERPROFILE%(?:\\\*)? | \$env:USERPROFILE(?:\\\*)? |
        [A-Za-z]:\\? | [A-Za-z]:\\\* |
        [A-Za-z]:[\\/](?:Windows|Program\s*Files(?:\s*\(x86\))?)(?:[\\/].*)? |
        [A-Za-z]:[\\/]Users(?:[\\/]\*|[\\/])? |
        [A-Za-z]:[\\/]Users[\\/][^\\/]+(?:[\\/]\*|[\\/])? |
        /(?:etc|usr|var|bin|sbin|lib|boot|root)(?:/.*)? |
        (?:/home|""" + _UNIX_USERS + r""")(?:/\*|/)? |
        (?:/home|""" + _UNIX_USERS + r""")/[^/]+(?:/\*|/)? |
        .*[\\/](?:\.ssh|\.gnupg|\.aws|\.kube)(?:[\\/].*)?
    )$"""
)
PIPE_EXEC_RE = re.compile(
    r"(?i)\b(?:curl(?:\.exe)?|wget(?:\.exe)?|irm|Invoke-RestMethod|iwr|Invoke-WebRequest)\b[^;\n]*\|\s*(?:sh|bash|zsh|pwsh(?:\.exe)?|powershell(?:\.exe)?|iex|Invoke-Expression)\b"
)
PY_BASENAME_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?(?:\.exe)?$", re.IGNORECASE)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SENSITIVE_PATH_SEGS = {".ssh", ".gnupg", ".aws", ".kube"}
SENSITIVE_FILENAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys"}
POSIX_SYSTEM_ROOTS = ("/etc", "/usr", "/var", "/bin", "/sbin", "/lib", "/boot", "/root")
WIN_SYSTEM_SUBS = ("windows", "program files", "program files (x86)")
WRITE_TOOL_NAMES = {
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "code_action",
    "delete_file",
    "move_file",
    "Write",
    "Edit",
    "MultiEdit",
}
WIN_DEV_UNC_RE = re.compile(r"^(?:\\\\[?.]\\|//[?.]/)UNC[\\/](.+)$", re.IGNORECASE)
WIN_DEV_DRIVE_RE = re.compile(r"^(?:\\\\[?.]\\|//[?.]/)([A-Za-z]:(?:[\\/].*)?)$")
WIN_DEV_RAW_RE = re.compile(r"^(?:\\\\[?.]\\|//[?.]/)")
_SELF_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
PATH_ARG_KEYS = ("Path", "TargetFile", "file_path", "path", "DestinationPath", "SourcePath")
_MAX_SHELL_DEPTH = 3


def _strip_here_strings(cmd: str) -> str:
    cmd = re.sub(r"@'[ \t]*\r?\n[\s\S]*?\r?\n'@", "''", cmd)
    cmd = re.sub(r'@"[ \t]*\r?\n[\s\S]*?\r?\n"@', '""', cmd)
    return cmd


def split_segments(cmd: str):
    s = _strip_here_strings(cmd)
    segs, cur = [], []
    in_sq = in_dq = False
    i = 0
    while i < len(s):
        ch = s[i]
        if in_sq:
            cur.append(ch)
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(s) and s[i + 1] in ('"', "\\"):
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == "'":
            in_sq = True
            cur.append(ch)
            i += 1
            continue
        if ch == '"':
            in_dq = True
            cur.append(ch)
            i += 1
            continue
        if ch in (";", "\n", "\r"):
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            i += 1
            continue
        if ch == "|" or (ch == "&" and i + 1 < len(s) and s[i + 1] == "&"):
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            if i + 1 < len(s) and s[i + 1] == ch:
                i += 1
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        segs.append(tail)
    return segs


def _tokenize(seg: str):
    """保留普通反斜杠，仅在双引号内转义 \\\" 与 \\\\，避免 Windows 路径被 shlex 吞掉。"""
    tokens = []
    i, n = 0, len(seg)
    while i < n:
        while i < n and seg[i].isspace():
            i += 1
        if i >= n:
            break
        if seg[i] in ("'", '"'):
            q = seg[i]
            i += 1
            buf = []
            while i < n:
                ch = seg[i]
                if q == '"' and ch == "\\" and i + 1 < n and seg[i + 1] in ('"', "\\"):
                    buf.append(seg[i + 1])
                    i += 2
                    continue
                if ch == q:
                    i += 1
                    break
                buf.append(ch)
                i += 1
            tokens.append("".join(buf))
        else:
            start = i
            while i < n and (not seg[i].isspace()) and seg[i] not in ("'", '"'):
                i += 1
            buf = [seg[start:i]]
            if i < n and seg[i] in ("'", '"'):
                q = seg[i]
                i += 1
                while i < n:
                    ch = seg[i]
                    if q == '"' and ch == "\\" and i + 1 < n and seg[i + 1] in ('"', "\\"):
                        buf.append(seg[i + 1])
                        i += 2
                        continue
                    if ch == q:
                        i += 1
                        break
                    buf.append(ch)
                    i += 1
            tokens.append("".join(buf))
    return tokens


def _base_name(tok: str) -> str:
    return tok.replace("/", "\\").split("\\")[-1].lower()


def _is_safe_temp_target(target: str) -> bool:
    t = target.strip().strip("\"'").replace("\\", "/").rstrip("/")
    if not t or ".." in t.split("/"):
        return False
    if HARD_DENY_PATH_RE.match(t):
        return False
    base = t.split("/")[-1]
    return base in SAFE_TEMP_DIRS


def check_command(cmd: str, win_shell_rules: bool = True, _depth: int = 0):
    """返回 (decision, reasons)，decision 取值 'allow' | 'force_ask' | 'deny'。"""
    cs = str(cmd or "").strip()
    if not cs:
        return "allow", []

    deny_reasons = []
    ask_reasons = []

    if PIPE_EXEC_RE.search(cs):
        ask_reasons.append("检测到网络拉取脚本直接管道执行，须先静态审查并获用户授权")

    for seg in split_segments(cs):
        toks = _tokenize(seg)
        if not toks:
            continue
        idx = 0
        while idx < len(toks):
            t = toks[idx]
            tl = t.lower()
            if t in ("&", ".") or tl in ("call", "env", "nohup", "time", "sudo") or ENV_ASSIGN_RE.match(t):
                idx += 1
                continue
            break
        if idx >= len(toks):
            continue

        head = toks[idx]
        base = _base_name(head)
        rest = toks[idx + 1:]
        rest_low = [r.lower() for r in rest]

        if base in ("rg", "rg.exe", "grep", "grep.exe", "select-string", "echo", "write-output", "rem") or head.startswith("#"):
            continue

        # 0. 复合 shell -c / -Command / /c 嵌套命令递归检查
        if _depth < _MAX_SHELL_DEPTH:
            nested = None
            nested_win = win_shell_rules
            if base in ("pwsh", "pwsh.exe", "powershell", "powershell.exe"):
                for j, rl in enumerate(rest_low):
                    if rl in ("-c", "-command") and j + 1 < len(rest):
                        nested = rest[j + 1] if j + 2 == len(rest) else " ".join(rest[j + 1:])
                        break
            elif base in ("cmd", "cmd.exe"):
                for j, rl in enumerate(rest_low):
                    if rl in ("/c", "/k") and j + 1 < len(rest):
                        nested = " ".join(rest[j + 1:])
                        break
            elif base in ("bash", "bash.exe", "sh", "sh.exe", "zsh"):
                for j, rl in enumerate(rest_low):
                    if re.match(r"^-[a-z]*c$", rl) and j + 1 < len(rest):
                        nested = rest[j + 1]
                        nested_win = False
                        break
            if nested:
                n_dec, n_reasons = check_command(nested, win_shell_rules=nested_win, _depth=_depth + 1)
                if n_dec == "deny":
                    deny_reasons.extend(n_reasons)
                elif n_dec == "force_ask":
                    ask_reasons.extend(n_reasons)

        # 1. 整盘擦除硬拒线
        if base in ("format", "format.com", "diskpart", "diskpart.exe") or (base in ("cipher", "cipher.exe") and any(r.startswith("/w") for r in rest_low)):
            deny_reasons.append(f"命中整盘/分区擦除硬拒线 ({base})")
            continue

        # 2. 动态执行（iex / -EncodedCommand）
        if base in ("iex", "invoke-expression"):
            ask_reasons.append("检测到 Invoke-Expression (iex) 动态执行，须获用户授权")
        if base in ("pwsh", "pwsh.exe", "powershell", "powershell.exe"):
            if any(r in ("-enc", "-encodedcommand", "-e") for r in rest_low):
                ask_reasons.append("检测到 PowerShell -EncodedCommand 动态执行，须获用户授权")

        # 3. 递归删除检查（rm / Remove-Item / rmdir / del / rd）
        if base in ("rm", "rm.exe", "remove-item", "ri", "rmdir", "rd", "del", "erase"):
            is_rec = (
                (base in ("rm", "rm.exe") and any(re.match(r"^-[A-Za-z]*r", r) or r == "--recursive" for r in rest_low))
                or (base in ("remove-item", "ri") and any(r in ("-r", "-recurse") for r in rest_low))
                or (base in ("rmdir", "rd", "del", "erase") and "/s" in rest_low)
            )
            targets = [r for r in rest if not r.startswith("-") and not (base in ("rmdir", "rd", "del") and r.startswith("/"))]
            if is_rec:
                for tgt in targets:
                    if HARD_DENY_PATH_RE.match(tgt.strip("\"'")):
                        deny_reasons.append(f"命中高危目录递归删除硬拒线: {tgt}")
                    elif not _is_safe_temp_target(tgt):
                        ask_reasons.append(f"非临时目录递归强删 ({tgt})，须说明回退方式并获用户授权")

        # 4. Git 历史改写与推送门禁
        if base in ("git", "git.exe") and rest:
            g_idx = 0
            while g_idx < len(rest):
                if rest[g_idx] in ("-C", "-c") and g_idx + 1 < len(rest):
                    g_idx += 2
                    continue
                if rest[g_idx].startswith("-"):
                    g_idx += 1
                    continue
                break
            if g_idx < len(rest):
                sub = rest[g_idx].lower()
                sub_args = [x.lower() for x in rest[g_idx + 1:]]
                if sub == "push":
                    is_force = any(a in ("-f", "--force", "--force-with-lease") or a.startswith("--force") for a in sub_args)
                    is_default_br = any(a in ("main", "master", "origin/main", "origin/master") or a.endswith(":main") or a.endswith(":master") for a in sub_args)
                    if is_force and (is_default_br or len([a for a in sub_args if not a.startswith("-")]) <= 1):
                        deny_reasons.append("命中默认分支或未限定分支的 git push --force 硬拒线")
                    else:
                        ask_reasons.append("git push 属于远端变更操作，须先获用户授权")
                elif sub == "commit":
                    ask_reasons.append("git commit 须先列出变更清单并获用户授权")
                elif sub == "reset" and "--hard" in sub_args:
                    ask_reasons.append("git reset --hard 会丢弃未提交改动，须获用户授权")
                elif sub == "clean" and any("f" in a for a in sub_args if a.startswith("-")):
                    ask_reasons.append("git clean -f 会永久删除未跟踪文件，须获用户授权")
                elif sub in ("rebase", "filter-branch"):
                    ask_reasons.append(f"git {sub} 改写历史，须获用户授权")
                elif sub == "tag" and any(a in ("-d", "--delete", "-f", "--force") for a in sub_args):
                    ask_reasons.append("git tag 删除/强改标签，须获用户授权")
                elif sub == "stash" and any(a in ("drop", "clear") for a in sub_args):
                    ask_reasons.append("git stash drop/clear 销毁暂存栈，须获用户授权")

        # 5. Windows Shell 避坑确定性拦截
        if win_shell_rules:
            if base in ("powershell", "powershell.exe"):
                deny_reasons.append("禁止调用 powershell/powershell.exe，请改用 pwsh.exe")
                continue
            if base == "curl":
                deny_reasons.append("PowerShell 下禁止裸写 curl，请改用 curl.exe")
                continue
            if PY_BASENAME_RE.match(base):
                is_full = ("\\" in head) or ("/" in head)
                is_ver = bool(rest) and rest[0] in ("-V", "--version")
                if not is_full and not is_ver and rest:
                    deny_reasons.append("禁止裸调用 python/python3，请改用目标解释器全路径")
                for j, arg in enumerate(rest):
                    if arg == "-c" and j + 1 < len(rest):
                        code = rest[j + 1]
                        if len(code) >= 120 or code.count("\n") >= 3:
                            deny_reasons.append("禁止在 -c 中塞入长/多行 Python 代码（>=120 字符或 >=4 行），请写入 .py 文件执行")
                        break
                    if arg == "-m":
                        break

    if deny_reasons:
        return "deny", list(dict.fromkeys(deny_reasons))
    if ask_reasons:
        return "force_ask", list(dict.fromkeys(ask_reasons))
    return "allow", []


def _strip_win_device_prefix(p: str) -> str:
    """剥离 Windows 扩展长路径/设备前缀（\\?\ 与 \\.\），统一盘符与 UNC 形态。"""
    s = str(p or "").strip()
    m_unc = WIN_DEV_UNC_RE.match(s)
    if m_unc:
        return "\\\\" + m_unc.group(1).replace("/", "\\")
    m_drv = WIN_DEV_DRIVE_RE.match(s)
    if m_drv:
        return m_drv.group(1)
    return s


def _strip_ntfs_ads_from_win_path(p: str) -> str:
    """剥离 Windows 路径盘符后各段的 NTFS 备用数据流后缀（::$DATA）与尾部点/空格。"""
    s = _strip_win_device_prefix(p)
    if len(s) >= 2 and s[0].isalpha() and s[1] == ":":
        drv, tail = s[:2], s[2:]
    elif s.startswith("\\\\"):
        drv, tail = "\\\\", s[2:]
    else:
        return s
    parts = []
    for seg in re.split(r"([\\/]+)", tail):
        if not seg or seg[0] in ("\\", "/"):
            parts.append(seg)
        elif seg in (".", ".."):
            parts.append(seg)
        else:
            cleaned = seg.split(":", 1)[0].rstrip(". ")
            parts.append(cleaned if cleaned else seg)
    return drv + "".join(parts)


def _resolve_real_with_missing_tail(expanded: str) -> str:
    """解析 symlink/junction，兼容目标文件及多级父目录尚不存在的场景。"""
    clean = _strip_ntfs_ads_from_win_path(expanded)
    try:
        return _strip_win_device_prefix(os.path.realpath(clean))
    except OSError:
        cur = os.path.normpath(clean)
        tails = []
        while True:
            parent, leaf = os.path.split(cur)
            if not leaf or parent == cur:
                return _strip_win_device_prefix(os.path.normpath(clean))
            tails.append(leaf)
            cur = parent
            if os.path.exists(cur):
                try:
                    base_real = _strip_win_device_prefix(os.path.realpath(cur))
                    return os.path.join(base_real, *reversed(tails))
                except OSError:
                    continue


def _clean_raw_path(val) -> str:
    """校验并清洗路径字符串：非字符串、含空字节或纯空白/纯引号返回空串；正常路径仅剥离外层成对引号。"""
    if not isinstance(val, str) or "\x00" in val:
        return ""
    s = val.strip()
    if not s or not s.strip("\"' \t\r\n"):
        return ""
    while len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1].strip()
    if not s or not s.strip("\"' \t\r\n"):
        return ""
    return s


def _norm_abs_path(target_path: str, cwd: str = "") -> str:
    """归一化路径并尽可能解析 symlink/junction（兼容 \\?\ 长路径前缀与 NTFS ::$DATA 剥离）。"""
    cleaned_target = _clean_raw_path(target_path)
    raw = _strip_ntfs_ads_from_win_path(cleaned_target)
    if not raw:
        return ""
    expanded = _strip_ntfs_ads_from_win_path(os.path.expandvars(os.path.expanduser(raw)))
    if not os.path.isabs(expanded):
        base_cwd = _strip_win_device_prefix(_clean_raw_path(cwd))
        expanded = os.path.join(base_cwd, expanded) if base_cwd else os.path.abspath(expanded)
    resolved = _resolve_real_with_missing_tail(expanded)
    return os.path.normcase(os.path.normpath(resolved))


def _is_under_root(norm_target: str, norm_root: str) -> bool:
    """用 os.path.commonpath 严格判定目录归属，跨盘符 ValueError 返回 False。"""
    if not norm_target or not norm_root:
        return False
    try:
        return os.path.commonpath([norm_target, norm_root]) == norm_root
    except ValueError:
        return False


def _is_posix_abs(raw: str) -> bool:
    return raw.startswith("/") and not (len(raw) >= 3 and raw[0] == "/" and raw[2] == "/")


def _is_under_posix_root(norm_posix_target: str, posix_root: str) -> bool:
    try:
        return posixpath.commonpath([norm_posix_target, posix_root]) == posix_root
    except ValueError:
        return False


def _is_win_abs(raw: str) -> bool:
    s = _strip_win_device_prefix(raw)
    return bool(re.match(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\])", s))


def _norm_win_path(raw: str) -> str:
    s = _strip_ntfs_ads_from_win_path(_clean_raw_path(raw) or str(raw or ""))
    if not s:
        return ""
    return ntpath.normpath(s.replace("/", "\\")).lower()


def _is_under_win_root(norm_win_target: str, norm_win_root: str) -> bool:
    if not norm_win_target or not norm_win_root:
        return False
    try:
        return ntpath.commonpath([norm_win_target, norm_win_root]) == norm_win_root
    except ValueError:
        return False


def _clean_seg_name(seg: str) -> str:
    return seg.split(":", 1)[0].rstrip(". ").lower()


def check_path(target_path: str, cwd: str = "", policy: dict = None):
    """基于 commonpath 的写/编辑路径边界守卫，返回 (decision, reasons)。

    policy 可选键（均由宿主薄适配器注入，保持核心脚本零本机路径）：
      - deny_roots: list[str]  禁止写入的根目录（硬拒）
      - ask_roots:  list[str]  须先获用户授权的根目录（force_ask）
      - allow_roots: list[str] 可选，若非空则要求路径落在其中一个根下，否则 force_ask
      - protect_self: bool     默认 True，开启守卫脚本自身所在目录自保禁写
      - disable_flag_path: str 可选，禁止带内写入 --disable-flag 指定的紧急开关文件
    """
    pol = policy if isinstance(policy, dict) else {}
    reject_empty = bool(pol.get("reject_empty_path", True))
    if not isinstance(target_path, str):
        if reject_empty:
            return "deny", ["目标路径参数类型非法（须为字符串），按 fail-closed 拦截"]
        return "allow", []
    if "\x00" in target_path:
        return "deny", ["目标路径包含非法空字节 (NUL)，按 fail-closed 拦截"]
    raw_orig = _clean_raw_path(target_path)
    if not raw_orig:
        if reject_empty:
            return "deny", ["目标路径为空，按 fail-closed 拦截"]
        return "allow", []
    if '"' in raw_orig:
        return "deny", [f"目标路径包含非法双引号字符: {target_path}"]
    deny_reasons = []
    ask_reasons = []

    # 0. 拦截非标准底层 Win32 设备命名空间路径（如 \\?\Volume{...}、\\.\PhysicalDrive0、GLOBALROOT）
    stripped_raw = _strip_win_device_prefix(raw_orig)
    if WIN_DEV_RAW_RE.match(stripped_raw):
        return "deny", [f"禁止直接访问底层设备命名空间路径: {target_path}"]
    raw = stripped_raw

    # 1. 纯 POSIX 系统路径跨平台校验（避免在 Windows 上被误拼当前盘符）
    posix_like = raw.replace("\\", "/")
    if _is_posix_abs(posix_like):
        pnorm = posixpath.normpath(posix_like)
        for root in POSIX_SYSTEM_ROOTS:
            if _is_under_posix_root(pnorm, root):
                deny_reasons.append(f"禁止写入系统目录: {target_path}")
                break
        p_segs = [_clean_seg_name(s) for s in pnorm.split("/") if s]
    else:
        p_segs = [_clean_seg_name(s) for s in re.split(r"[\\/]+", raw) if s]

    win_cross = (os.name != "nt") and _is_win_abs(raw)
    win_norm = _norm_win_path(raw) if win_cross else ""
    norm_t = "" if win_cross else _norm_abs_path(raw, cwd=cwd)
    if win_cross and win_norm:
        drive_t, tail_t = ntpath.splitdrive(win_norm)
        t_segs = [_clean_seg_name(s) for s in re.split(r"[\\/]+", tail_t if drive_t else win_norm) if s]
    elif norm_t:
        drive_t, tail_t = os.path.splitdrive(norm_t)
        t_segs = [_clean_seg_name(s) for s in re.split(r"[\\/]+", tail_t if drive_t else norm_t) if s]
    else:
        t_segs = p_segs

    # 2. Windows 系统目录校验 + 内置守卫脚本目录与紧急开关自保禁写
    if win_cross and win_norm:
        drive, _ = ntpath.splitdrive(win_norm)
        if drive:
            for sub in WIN_SYSTEM_SUBS:
                sys_root = ntpath.normpath(ntpath.join(drive + "\\", sub)).lower()
                if _is_under_win_root(win_norm, sys_root):
                    deny_reasons.append(f"禁止写入系统目录: {target_path}")
                    break
    else:
        drive, _ = os.path.splitdrive(norm_t)
        if drive:
            for sub in WIN_SYSTEM_SUBS:
                sys_root = os.path.normcase(os.path.normpath(os.path.join(drive + os.sep, sub)))
                if _is_under_root(norm_t, sys_root):
                    deny_reasons.append(f"禁止写入系统目录: {target_path}")
                    break
    if norm_t and pol.get("protect_self", True):
        self_dir_norm = _norm_abs_path(_SELF_SCRIPTS_DIR)
        if self_dir_norm and _is_under_root(norm_t, self_dir_norm):
            deny_reasons.append(f"命中守卫脚本目录内置自保硬拒线: {target_path}")
    dis_flag_raw = str(pol.get("disable_flag_path") or "").strip()
    if dis_flag_raw:
        if win_cross and _is_win_abs(dis_flag_raw):
            if _is_under_win_root(win_norm, _norm_win_path(dis_flag_raw)):
                deny_reasons.append(f"禁止带内写入守卫紧急放行开关: {target_path}")
        elif norm_t:
            dis_norm = _norm_abs_path(dis_flag_raw, cwd=cwd)
            if dis_norm and _is_under_root(norm_t, dis_norm):
                deny_reasons.append(f"禁止带内写入守卫紧急放行开关: {target_path}")

    # 3. 密钥目录段与私钥文件名硬拒（精确匹配剥离 ADS/尾点后的完整段名）
    all_segs = set(p_segs) | set(t_segs)
    hit_sens_dir = sorted(all_segs & SENSITIVE_PATH_SEGS)
    if hit_sens_dir:
        deny_reasons.append(f"禁止写入密钥目录 ({hit_sens_dir[0]}): {target_path}")
    fname = (t_segs[-1] if t_segs else (p_segs[-1] if p_segs else "")).lower()
    if fname in SENSITIVE_FILENAMES:
        deny_reasons.append(f"禁止写入私钥/凭据文件 ({fname}): {target_path}")

    # 4. 适配器注入的 deny_roots / ask_roots / allow_roots（全部走 commonpath）
    def _match_root(root_str: str) -> bool:
        if win_cross:
            return _is_win_abs(root_str) and _is_under_win_root(win_norm, _norm_win_path(root_str))
        nr = _norm_abs_path(root_str)
        return bool(nr and _is_under_root(norm_t, nr))

    for dr in (pol.get("deny_roots") or []):
        if _match_root(str(dr)):
            deny_reasons.append(f"命中受保护禁写目录 ({dr}): {target_path}")

    for ar in (pol.get("ask_roots") or []):
        if _match_root(str(ar)):
            ask_reasons.append(f"写入受控目录须先获用户授权 ({ar}): {target_path}")

    allow_roots = [str(r) for r in (pol.get("allow_roots") or []) if str(r).strip()]
    if allow_roots and (win_norm if win_cross else norm_t):
        if not any(_match_root(r) for r in allow_roots):
            ask_reasons.append(f"写入路径超出允许根目录: {target_path}")

    if deny_reasons:
        return "deny", list(dict.fromkeys(deny_reasons))
    if ask_reasons:
        return "force_ask", list(dict.fromkeys(ask_reasons))
    return "allow", []


def _parse_json_obj(val, label: str):
    if isinstance(val, dict):
        return val, None
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
        except Exception as exc:
            return None, f"{label} JSON 解析失败: {exc}"
        if isinstance(parsed, dict):
            return parsed, None
        return None, f"{label} 非 JSON 对象"
    return None, f"{label} 类型非法"


def _parse_json_list(val, label: str):
    if isinstance(val, list):
        return val, None
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
        except Exception as exc:
            return None, f"{label} JSON 解析失败: {exc}"
        if isinstance(parsed, list):
            return parsed, None
        return None, f"{label} 非 JSON 数组"
    return None, f"{label} 类型非法"


def _unwrap_tool_call(payload: dict):
    """返回 (name, args, cwd, error)。"""
    if not isinstance(payload, dict):
        return "", {}, "", "载荷顶层非 JSON 对象"
    if "cwd" in payload and payload["cwd"] is not None and not isinstance(payload["cwd"], str):
        return "", {}, "", "顶层 cwd 字段非字符串"
    raw_tc = payload.get("toolCall")
    if raw_tc is not None and not isinstance(raw_tc, dict):
        return "", {}, "", "toolCall 字段非 JSON 对象"
    raw_ti = payload.get("tool_input")
    if raw_ti is not None and not isinstance(raw_ti, dict):
        return "", {}, "", "tool_input 字段非 JSON 对象"
    raw_tn = payload.get("tool_name")
    if raw_tn is not None and not isinstance(raw_tn, str):
        return "", {}, "", "tool_name 字段非字符串"
    if isinstance(raw_tc, dict):
        raw_name = raw_tc.get("name")
        if raw_name is not None and not isinstance(raw_name, str):
            return "", {}, "", "toolCall.name 字段非字符串"
        name = str(raw_name or raw_tn or "").strip()
        raw_args = raw_tc.get("args") if "args" in raw_tc else raw_ti
    elif isinstance(raw_ti, dict) or (isinstance(raw_tn, str) and raw_tn.strip()):
        name = str(raw_tn or "").strip()
        raw_args = raw_ti
    else:
        return "", {}, "", None
    if raw_args is None:
        args = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        return name, {}, "", "工具参数非 JSON 对象"
    arg_cwd = args.get("cwd") if isinstance(args.get("cwd"), str) else ""
    cwd = str(payload.get("cwd") or arg_cwd or "")
    return name, args, cwd, None


def extract_commands_from_payload(payload: dict):
    name, args, _, err = _unwrap_tool_call(payload)
    if err or not name:
        return []

    if name in ("run_command", "Bash"):
        cmd = args.get("CommandLine") or args.get("command") or ""
        return [cmd] if isinstance(cmd, str) and cmd.strip() else []

    mcp_tname = str(args.get("ToolName") or "").strip() if name == "call_mcp_tool" else ""
    if name == "mcp_agy-fast_fast_run_checks" or (name == "call_mcp_tool" and mcp_tname == "run_checks"):
        t_args = args.get("ToolArguments") if name == "call_mcp_tool" else args
        if isinstance(t_args, str):
            t_args, _ = _parse_json_obj(t_args, "ToolArguments")
        if not isinstance(t_args, dict):
            return []
        raw_cmds = t_args.get("commands")
        if isinstance(raw_cmds, str):
            raw_cmds, _ = _parse_json_list(raw_cmds, "commands")
        cmds = []
        for item in (raw_cmds or []):
            if isinstance(item, dict) and isinstance(item.get("command"), str):
                cmds.append(item["command"])
        return cmds

    if name == "mcp_agy-fast_fast_apply_edits" or (name == "call_mcp_tool" and mcp_tname == "apply_edits"):
        t_args = args.get("ToolArguments") if name == "call_mcp_tool" else args
        if isinstance(t_args, str):
            t_args, _ = _parse_json_obj(t_args, "ToolArguments")
        if not isinstance(t_args, dict):
            return []
        v = t_args.get("verify")
        return [v] if isinstance(v, str) and v.strip() else []

    return []


def extract_write_paths_from_payload(payload: dict):
    """提取写/编辑文件工具的目标路径列表，返回 (list[(path, cwd)], parse_error)。"""
    name, args, cwd, err = _unwrap_tool_call(payload)
    if err:
        return [], err
    if not name:
        return [], None

    if name in WRITE_TOOL_NAMES:
        if "cwd" in args and args["cwd"] is not None and not isinstance(args["cwd"], str):
            return [], f"{name} 参数 cwd 类型非法"
        out = []
        for key in PATH_ARG_KEYS:
            if key not in args:
                continue
            val = args.get(key)
            if not isinstance(val, str):
                return [], f"{name} 参数 {key} 类型非法（须为非空字符串）"
            if "\x00" in val:
                return [], f"{name} 参数 {key} 含非法空字节"
            cleaned = _clean_raw_path(val)
            if not cleaned:
                return [], f"{name} 参数 {key} 路径为空"
            if '"' in cleaned:
                return [], f"{name} 参数 {key} 含非法双引号字符"
            out.append((cleaned, cwd))
        if not out:
            return [], f"{name} 缺少有效目标路径参数"
        if name == "move_file":
            has_dst = isinstance(args.get("DestinationPath"), str) and bool(_clean_raw_path(args.get("DestinationPath")))
            has_src = any(
                k != "DestinationPath" and isinstance(args.get(k), str) and bool(_clean_raw_path(args.get(k)))
                for k in PATH_ARG_KEYS
            )
            if not (has_src and has_dst):
                return [], "move_file 须同时提供有效的源路径与 DestinationPath 目标路径参数"
        return out, None

    mcp_tname = str(args.get("ToolName") or "").strip() if name == "call_mcp_tool" else ""
    if name == "mcp_agy-fast_fast_apply_edits" or (name == "call_mcp_tool" and mcp_tname == "apply_edits"):
        t_args = args.get("ToolArguments") if name == "call_mcp_tool" else args
        if t_args is None:
            return [], "apply_edits 缺少 ToolArguments"
        t_args, perr = _parse_json_obj(t_args, "ToolArguments")
        if perr:
            return [], perr
        if "cwd" in t_args and t_args["cwd"] is not None and not isinstance(t_args["cwd"], str):
            return [], "apply_edits 参数 cwd 类型非法"
        if "verify" in t_args and t_args["verify"] is not None and not isinstance(t_args["verify"], str):
            return [], "apply_edits 参数 verify 类型非法"
        has_verify = isinstance(t_args.get("verify"), str) and bool(t_args["verify"].strip())
        eff_cwd = str(t_args.get("cwd") or cwd or "")
        if "edits" not in t_args or t_args.get("edits") is None:
            return [], "apply_edits 缺少 edits 参数"
        edits, eerr = _parse_json_list(t_args.get("edits"), "edits")
        if eerr:
            return [], eerr
        if not edits and not has_verify:
            return [], "apply_edits edits 列表为空且无有效 verify 命令"
        out = []
        for idx, item in enumerate(edits):
            if not isinstance(item, dict):
                return [], f"apply_edits edits[{idx}] 非 JSON 对象"
            raw_p = item.get("path")
            if not isinstance(raw_p, str):
                return [], f"apply_edits edits[{idx}].path 缺失或类型非法"
            if "\x00" in raw_p:
                return [], f"apply_edits edits[{idx}].path 含非法空字节"
            cleaned_p = _clean_raw_path(raw_p)
            if not cleaned_p:
                return [], f"apply_edits edits[{idx}].path 路径为空"
            if '"' in cleaned_p:
                return [], f"apply_edits edits[{idx}].path 含非法双引号字符"
            out.append((cleaned_p, eff_cwd))
        return out, None

    return [], None


def evaluate_payload(payload: dict, win_shell_rules: bool = True, ask_mode: str = "force_ask", path_policy: dict = None):
    name, args, _, err = _unwrap_tool_call(payload)
    if err:
        return {"decision": "deny", "reason": f"[command-guard] 载荷异常 ({err})，按 fail-closed 拦截"}

    # 命令类工具参数结构提前校验，防止非字符串 command 静默绕过
    if name in ("run_command", "Bash"):
        for ck in ("CommandLine", "command"):
            if ck in args and args[ck] is not None and not isinstance(args[ck], str):
                return {"decision": "deny", "reason": f"[command-guard] {name} 参数 {ck} 类型非法，按 fail-closed 拦截"}

    # call_mcp_tool 懒加载时提前校验 ToolArguments 结构（仅针对命令/编辑工具）
    mcp_tname = str(args.get("ToolName") or "").strip() if name == "call_mcp_tool" else ""
    if name == "call_mcp_tool" and mcp_tname in ("run_checks", "apply_edits"):
        t_args, perr = _parse_json_obj(args.get("ToolArguments"), "ToolArguments")
        if perr:
            return {"decision": "deny", "reason": f"[command-guard] {perr}，按 fail-closed 拦截"}
        if mcp_tname == "run_checks" and t_args.get("commands") is not None:
            rc_list, cerr = _parse_json_list(t_args.get("commands"), "commands")
            if cerr:
                return {"decision": "deny", "reason": f"[command-guard] {cerr}，按 fail-closed 拦截"}
            for item in rc_list:
                if not isinstance(item, dict) or not isinstance(item.get("command"), str):
                    return {"decision": "deny", "reason": "[command-guard] run_checks commands 包含非法条目，按 fail-closed 拦截"}
    elif name == "mcp_agy-fast_fast_run_checks" and args.get("commands") is not None:
        rc_list, cerr = _parse_json_list(args.get("commands"), "commands")
        if cerr:
            return {"decision": "deny", "reason": f"[command-guard] {cerr}，按 fail-closed 拦截"}
        for item in rc_list:
            if not isinstance(item, dict) or not isinstance(item.get("command"), str):
                return {"decision": "deny", "reason": "[command-guard] run_checks commands 包含非法条目，按 fail-closed 拦截"}

    cmds = extract_commands_from_payload(payload)
    wpaths, werr = extract_write_paths_from_payload(payload)
    if werr:
        return {"decision": "deny", "reason": f"[command-guard] {werr}，按 fail-closed 拦截"}

    if not cmds and not wpaths:
        return {"decision": "allow"}

    all_deny, all_ask = [], []
    for c in cmds:
        dec, reasons = check_command(c, win_shell_rules=win_shell_rules)
        if dec == "deny":
            all_deny.extend(reasons)
        elif dec == "force_ask":
            all_ask.extend(reasons)
    for wp, wcwd in wpaths:
        dec, reasons = check_path(wp, cwd=wcwd, policy=path_policy)
        if dec == "deny":
            all_deny.extend(reasons)
        elif dec == "force_ask":
            all_ask.extend(reasons)

    if all_deny:
        uniq = list(dict.fromkeys(all_deny))
        return {"decision": "deny", "reason": "[command-guard] " + "；".join(uniq)}
    if all_ask:
        uniq = list(dict.fromkeys(all_ask))
        return {"decision": ask_mode, "reason": "[command-guard] " + "；".join(uniq)}
    return {"decision": "allow"}


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.1.3 命令与路径硬门禁守卫")
    parser.add_argument("--no-win-shell", action="store_true", help="关闭 Windows PowerShell 专有别名/全路径拦截")
    parser.add_argument("--ask-mode", choices=("force_ask", "ask", "deny"), default="force_ask", help="需授权操作返回决策")
    parser.add_argument("--check-cmd", default=None, help="命令行直接单测一条命令字符串")
    parser.add_argument("--check-path", default=None, help="命令行直接单测一条写/编辑路径")
    parser.add_argument("--cwd", default="", help="路径单测或相对路径解析基准目录")
    parser.add_argument("--disable-flag", default="", help="紧急开关文件路径（存在即直接放行）")
    args = parser.parse_args()

    if args.disable_flag and os.path.exists(args.disable_flag):
        sys.stdout.write(json.dumps({"decision": "allow"}))
        return 0

    cli_pol = {"disable_flag_path": args.disable_flag} if args.disable_flag else None
    win_rules = (os.name == "nt") and (not args.no_win_shell)
    if args.check_cmd is not None:
        dec, reasons = check_command(args.check_cmd, win_shell_rules=win_rules)
        print(json.dumps({"decision": dec, "reasons": reasons}, ensure_ascii=False))
        return 0 if dec == "allow" else (2 if dec == "deny" else 1)

    if args.check_path is not None:
        dec, reasons = check_path(args.check_path, cwd=args.cwd, policy=cli_pol)
        print(json.dumps({"decision": dec, "reasons": reasons}, ensure_ascii=False))
        return 0 if dec == "allow" else (2 if dec == "deny" else 1)

    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace") if not sys.stdin.isatty() else ""
        if not raw.strip():
            out = {"decision": "deny", "reason": "[command-guard] stdin 为空，按 fail-closed 拦截"}
        else:
            payload = json.loads(raw)
            out = evaluate_payload(payload, win_shell_rules=win_rules, ask_mode=args.ask_mode, path_policy=cli_pol)
    except Exception as exc:
        out = {"decision": "deny", "reason": f"[command-guard] 守卫异常 ({type(exc).__name__}: {exc})，按 fail-closed 拦截"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
