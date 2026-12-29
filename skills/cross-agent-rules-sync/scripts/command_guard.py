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
        / | /\* | ~ | ~/ | ~/\* | \$HOME(?:/\*|/)? | \$\{HOME\}(?:/\*|/)? | %USERPROFILE%(?:\\\*|\\)? | \$env:USERPROFILE(?:\\\*|\\)? |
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
    r"(?i)\b(?:curl(?:\.exe)?|wget(?:\.exe)?|irm|Invoke-RestMethod|iwr|Invoke-WebRequest)\b[^;\n]*\|\s*(?:(?:sudo|env)\s+)*(?:[^\s|;&\"'`]+[\\/])?(?:sh(?:\.exe)?|bash(?:\.exe)?|zsh|dash|ash|ksh|pwsh(?:\.exe)?|powershell(?:\.exe)?|iex|Invoke-Expression)\b"
)
PY_BASENAME_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?(?:\.exe)?$", re.IGNORECASE)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SENSITIVE_PATH_SEGS = {".ssh", ".gnupg", ".aws", ".kube"}
SENSITIVE_FILENAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys"}
BREAKER_STATE_FILENAMES = {
    ".verify-delta-state.json",
    ".verify-delta-state.json.tmp",
    "verify-delta-state.json",
    "verify-delta-state.json.tmp",
    "verify_delta_state.json",
    "verify_delta_state.json.tmp",
}
SHELL_EXEC_BASENAMES = {
    "sh", "sh.exe", "bash", "bash.exe", "zsh", "dash", "ash", "ksh",
    "pwsh", "pwsh.exe", "powershell", "powershell.exe", "iex", "invoke-expression",
}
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
        if ch == "|":
            # 保留 POSIX 强制重定向 >|，不按管道拆段
            if i > 0 and s[i - 1] == ">":
                cur.append(ch)
                i += 1
                continue
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            if i + 1 < len(s) and s[i + 1] == "|":
                i += 1
            i += 1
            continue
        if ch == "&":
            if i + 1 < len(s) and s[i + 1] == "&":
                seg = "".join(cur).strip()
                if seg:
                    segs.append(seg)
                cur = []
                i += 2
                continue
            # 保留重定向（2>&1 / >&2 / <&3 / &> / &>>）及段首 PowerShell 调用操作符 &
            prev_ch = s[i - 1] if i > 0 else ""
            next_ch = s[i + 1] if i + 1 < len(s) else ""
            if prev_ch in (">", "<") or next_ch == ">" or not "".join(cur).strip():
                cur.append(ch)
                i += 1
                continue
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        segs.append(tail)
    return segs


def _tokenize(seg: str):
    """保留普通 Windows 反斜杠，支持无空白相邻多段引号拼接（如 'r''m'、'a'\\''b'），并在双引号内转义 \\\" 与 \\\\。"""
    tokens = []
    i, n = 0, len(seg)
    while i < n:
        while i < n and seg[i].isspace():
            i += 1
        if i >= n:
            break
        buf = []
        while i < n and not seg[i].isspace():
            ch = seg[i]
            if ch in ("'", '"'):
                q = ch
                i += 1
                while i < n:
                    c2 = seg[i]
                    if q == '"' and c2 == "\\" and i + 1 < n and seg[i + 1] in ('"', "\\"):
                        buf.append(seg[i + 1])
                        i += 2
                        continue
                    if c2 == q:
                        i += 1
                        break
                    buf.append(c2)
                    i += 1
            elif ch == "\\" and i + 1 < n and seg[i + 1] in ("'", '"'):
                buf.append(seg[i + 1])
                i += 2
            else:
                buf.append(ch)
                i += 1
        tokens.append("".join(buf))
    return tokens


def _base_name(tok: str) -> str:
    return tok.replace("/", "\\").split("\\")[-1].lower()


def _extract_command_substitutions(cmd: str):
    """在非单引号上下文中提取 $(...) 与反引号 `...` 命令替换体（跳过 $((...)) 算术展开）。"""
    s = _strip_here_strings(cmd)
    subs = []
    in_sq = in_dq = False
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if not in_dq and ch == "'":
            in_sq = True
            i += 1
            continue
        if ch == '"':
            in_dq = not in_dq
            i += 1
            continue
        if ch == "$" and i + 1 < n and s[i + 1] == "(":
            # 跳过 POSIX 算术展开 $(( ... ))
            if i + 2 < n and s[i + 2] == "(":
                i += 3
                arith_depth = 2
                while i < n and arith_depth > 0:
                    if s[i] == "(":
                        arith_depth += 1
                    elif s[i] == ")":
                        arith_depth -= 1
                    i += 1
                continue
            start = i + 2
            i = start
            depth = 1
            sub_sq = sub_dq = False
            while i < n and depth > 0:
                c2 = s[i]
                if sub_sq:
                    if c2 == "'":
                        sub_sq = False
                    i += 1
                    continue
                if c2 == "\\" and i + 1 < n:
                    i += 2
                    continue
                if not sub_dq and c2 == "'":
                    sub_sq = True
                    i += 1
                    continue
                if c2 == '"':
                    sub_dq = not sub_dq
                    i += 1
                    continue
                if not sub_dq:
                    if c2 == "(":
                        depth += 1
                    elif c2 == ")":
                        depth -= 1
                        if depth == 0:
                            break
                i += 1
            inner = s[start:i].strip()
            if inner:
                subs.append(inner)
            if i < n and s[i] == ")":
                i += 1
            continue
        if ch == "`":
            start = i + 1
            i = start
            while i < n:
                if s[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if s[i] == "`":
                    break
                i += 1
            inner = s[start:i].strip()
            if inner:
                subs.append(inner)
            if i < n and s[i] == "`":
                i += 1
            continue
        i += 1
    return subs


def _extract_redirection_targets(seg: str):
    """提取命令段中引号外部的输出重定向目标路径（> / >> / >| / &> / &>> / 1> / 2>）。"""
    targets = []
    in_sq = in_dq = False
    i, n = 0, len(seg)
    while i < n:
        ch = seg[i]
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            if ch == "\\" and i + 1 < n and seg[i + 1] in ('"', "\\"):
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == "'":
            in_sq = True
            i += 1
            continue
        if ch == '"':
            in_dq = True
            i += 1
            continue
        if ch == ">" or (ch == "&" and i + 1 < n and seg[i + 1] == ">"):
            if ch == "&":
                i += 2
            else:
                i += 1
            if i < n and seg[i] in (">", "|"):
                i += 1
            # 跳过 fd 复制如 >&1 / >&2 / >&-
            if i < n and seg[i] == "&":
                i += 1
                while i < n and not seg[i].isspace():
                    i += 1
                continue
            while i < n and seg[i].isspace():
                i += 1
            if i >= n:
                break
            if seg[i] in ("'", '"'):
                q = seg[i]
                i += 1
                buf = []
                while i < n:
                    c2 = seg[i]
                    if q == '"' and c2 == "\\" and i + 1 < n and seg[i + 1] in ('"', "\\"):
                        buf.append(seg[i + 1])
                        i += 2
                        continue
                    if c2 == q:
                        i += 1
                        break
                    buf.append(c2)
                    i += 1
                t = "".join(buf).strip()
            else:
                start = i
                while i < n and (not seg[i].isspace()) and seg[i] not in (";", "|", "&", "<", ">"):
                    i += 1
                t = seg[start:i].strip()
            if t:
                targets.append(t)
            continue
        i += 1
    return targets


_POSIX_HOME_PLACEHOLDER = "/" + "home/" + "<用户名>"
_WIN_HOME_PLACEHOLDER = "C:" + chr(92) + "Users" + chr(92) + "<用户名>"


def _expand_home_placeholders_for_guard(raw_target: str) -> str:
    """将命令行常见的 ~ / $HOME / %USERPROFILE% 占位统一映射为可被 check_path 判定的跨平台路径。"""
    t = raw_target.strip().strip("\"'")
    if not t:
        return ""
    if t == "~" or t.startswith("~/") or t.startswith("~\\"):
        return _POSIX_HOME_PLACEHOLDER + t[1:].replace("\\", "/")
    t = re.sub(r"^\$\{HOME\}(?=[\\/]|$)", lambda _m: _POSIX_HOME_PLACEHOLDER, t)
    t = re.sub(r"^\$HOME(?=[\\/]|$)", lambda _m: _POSIX_HOME_PLACEHOLDER, t)
    t = re.sub(r"(?i)^%USERPROFILE%(?=[\\/]|$)", lambda _m: _WIN_HOME_PLACEHOLDER, t)
    t = re.sub(r"(?i)^\$env:USERPROFILE(?=[\\/]|$)", lambda _m: _WIN_HOME_PLACEHOLDER, t)
    return t


def _check_cmd_write_target_deny(target: str, path_policy: dict = None):
    """检查命令写/重定向目标是否命中系统目录、密钥目录、私钥文件、熔断状态文件或自保目录硬拒线。"""
    t = str(target or "").strip().strip("\"'")
    if not t or t.lower() in ("/dev/null", "nul", "null") or t.startswith("&"):
        return []
    mapped = _expand_home_placeholders_for_guard(t)
    pol = {"protect_self": True}
    if isinstance(path_policy, dict):
        if path_policy.get("disable_flag_path"):
            pol["disable_flag_path"] = path_policy["disable_flag_path"]
        if path_policy.get("breaker_state_paths"):
            pol["breaker_state_paths"] = path_policy["breaker_state_paths"]
        if path_policy.get("breaker_state_path"):
            pol["breaker_state_path"] = path_policy["breaker_state_path"]
    dec, reasons = check_path(mapped, policy=pol)
    if dec == "deny":
        return reasons
    return []


def _is_breaker_state_target(target: str, path_policy: dict = None) -> bool:
    """判定目标路径是否指向 verify_delta 熔断器状态文件（内置约定文件名或策略注入路径）。"""
    t = str(target or "").strip().strip("\"'")
    if not t:
        return False
    mapped = _expand_home_placeholders_for_guard(t)
    segs = [_clean_seg_name(s) for s in re.split(r"[\\/]+", mapped) if s]
    if segs and segs[-1] in BREAKER_STATE_FILENAMES:
        return True
    if not isinstance(path_policy, dict):
        return False
    raw_list = []
    if path_policy.get("breaker_state_path"):
        raw_list.append(str(path_policy["breaker_state_path"]))
    for bp in (path_policy.get("breaker_state_paths") or []):
        if str(bp).strip():
            raw_list.append(str(bp))
    if not raw_list:
        return False
    win_cross = (os.name != "nt") and _is_win_abs(mapped)
    win_norm = _norm_win_path(mapped) if win_cross else ""
    norm_t = "" if win_cross else _norm_abs_path(mapped)
    for bp in raw_list:
        if win_cross and _is_win_abs(bp):
            if _is_under_win_root(win_norm, _norm_win_path(bp)):
                return True
        elif norm_t:
            bn = _norm_abs_path(bp)
            if bn and _is_under_root(norm_t, bn):
                return True
    return False


def _is_verify_delta_reset_cmd(toks: list) -> bool:
    """检测是否试图通过命令行调用 verify_delta.py --reset-breaker（含完整路径与 argparse 前缀缩写）。"""
    if not toks:
        return False
    vd_idx = -1
    for i, tok in enumerate(toks):
        bn = _base_name(tok)
        if bn == "verify_delta.py":
            vd_idx = i
            break
        if tok == "-m" and i + 1 < len(toks) and toks[i + 1].lower().rsplit(".", 1)[-1] == "verify_delta":
            vd_idx = i + 1
            break
    if vd_idx < 0:
        return False
    for arg in toks[vd_idx + 1:]:
        al = arg.lower().strip()
        if al == "--reset-breaker" or al.startswith("--reset-breaker="):
            return True
        # Python argparse 默认 allow_abbrev=True，--re / --res / --reset 等前缀均可触发 --reset-breaker
        if al.startswith("--re") and "--reset-breaker".startswith(al):
            return True
    return False


def _split_pipelines(cmd: str):
    """按 ; / && / || / 单& / 换行 拆分为独立管道链，每条管道链再按单 | 拆分为阶段列表。"""
    s = _strip_here_strings(cmd)
    pipelines = []
    cur_pipe = []
    cur = []
    in_sq = in_dq = False
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            cur.append(ch)
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            cur.append(ch)
            if ch == "\\" and i + 1 < n and s[i + 1] in ('"', "\\"):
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
                cur_pipe.append(seg)
            if cur_pipe:
                pipelines.append(cur_pipe)
            cur_pipe, cur = [], []
            i += 1
            continue
        if ch == "|":
            if i > 0 and s[i - 1] == ">":
                cur.append(ch)
                i += 1
                continue
            seg = "".join(cur).strip()
            if seg:
                cur_pipe.append(seg)
            cur = []
            if i + 1 < n and s[i + 1] == "|":
                if cur_pipe:
                    pipelines.append(cur_pipe)
                cur_pipe = []
                i += 2
            else:
                i += 1
            continue
        if ch == "&":
            if i + 1 < n and s[i + 1] == "&":
                seg = "".join(cur).strip()
                if seg:
                    cur_pipe.append(seg)
                if cur_pipe:
                    pipelines.append(cur_pipe)
                cur_pipe, cur = [], []
                i += 2
                continue
            prev_ch = s[i - 1] if i > 0 else ""
            next_ch = s[i + 1] if i + 1 < n else ""
            if prev_ch in (">", "<") or next_ch == ">" or not "".join(cur).strip():
                cur.append(ch)
                i += 1
                continue
            seg = "".join(cur).strip()
            if seg:
                cur_pipe.append(seg)
            if cur_pipe:
                pipelines.append(cur_pipe)
            cur_pipe, cur = [], []
            i += 1
            continue
        cur.append(ch)
        i += 1
    seg = "".join(cur).strip()
    if seg:
        cur_pipe.append(seg)
    if cur_pipe:
        pipelines.append(cur_pipe)
    return pipelines


def _is_decoder_stage(toks: list) -> bool:
    if not toks:
        return False
    base = _base_name(toks[0])
    rest_low = [r.lower() for r in toks[1:]]
    if base in ("base64", "base64.exe"):
        return any(r in ("-d", "--decode") or (r.startswith("-") and not r.startswith("--") and "d" in r[1:]) for r in rest_low)
    if base in ("openssl", "openssl.exe"):
        has_b64 = any(r in ("base64", "-base64", "-a") for r in rest_low)
        has_dec = any(r in ("-d", "-decode") for r in rest_low)
        return has_b64 and has_dec
    if base in ("xxd", "xxd.exe"):
        return any(r == "-r" or (r.startswith("-") and not r.startswith("--") and "r" in r[1:]) for r in rest_low)
    if PY_BASENAME_RE.match(base):
        for idx, r in enumerate(rest_low):
            if r == "-m" and idx + 1 < len(rest_low) and rest_low[idx + 1] == "base64":
                return any(x in ("-d", "--decode") for x in rest_low[idx + 2:])
    return False


def _has_decode_pipe_to_shell(cmd: str) -> bool:
    """检测不透明解码输出通过管道直接喂给壳程序执行（如 base64 -d | sh、openssl base64 -d | bash）。"""
    for stages in _split_pipelines(cmd):
        if len(stages) < 2:
            continue
        saw_decoder = False
        for st in stages:
            toks = _strip_command_wrappers(_tokenize(st))
            if not toks:
                continue
            if saw_decoder and _base_name(toks[0]) in SHELL_EXEC_BASENAMES:
                return True
            if _is_decoder_stage(toks):
                saw_decoder = True
    return False


def _join_tokens_quoted(toks: list) -> str:
    """将已分词的 token 列表安全重组为命令串，保留含空白参数的引号边界。"""
    out = []
    for t in toks:
        if any(c.isspace() for c in t) or '"' in t or "'" in t:
            esc = t.replace("\\", "\\\\").replace('"', '\\"')
            out.append(f'"{esc}"')
        else:
            out.append(t)
    return " ".join(out)


def _extract_xargs_subcmd(rest: list):
    """剥离 xargs 自身选项，返回其包装执行的目标子命令 token 列表。"""
    i = 0
    n = len(rest)
    value_opts = {"-a", "-d", "-e", "-i", "-l", "-n", "-p", "-s", "--arg-file", "--delimiter", "--eof", "--replace", "--max-lines", "--max-args", "--max-procs", "--max-chars"}
    while i < n:
        cur = rest[i]
        cl = cur.lower()
        if cur == "--":
            i += 1
            break
        if not cur.startswith("-"):
            break
        if cl in value_opts and i + 1 < n:
            i += 2
            continue
        if any(cl.startswith(opt + "=") for opt in value_opts if opt.startswith("--")):
            i += 1
            continue
        if len(cl) > 2 and cl[:2] in ("-a", "-d", "-e", "-i", "-l", "-n", "-p", "-s"):
            i += 1
            continue
        i += 1
    return rest[i:]


def _extract_find_actions(rest: list):
    """提取 find 的起始搜索路径、是否存在 -delete，以及所有 -exec/-execdir 子命令列表。"""
    roots = []
    i = 0
    n = len(rest)
    while i < n:
        cur = rest[i]
        if cur in ("-H", "-L", "-P") and not roots:
            i += 1
            continue
        if cur.startswith("-") or cur in ("!", "(", ")"):
            break
        roots.append(cur)
        i += 1
    has_delete = False
    exec_cmds = []
    while i < n:
        cl = rest[i].lower()
        if cl == "-delete":
            has_delete = True
            i += 1
            continue
        if cl in ("-exec", "-execdir", "-ok", "-okdir"):
            i += 1
            sub = []
            while i < n and rest[i] not in (";", "+", r"\;"):
                sub.append(rest[i])
                i += 1
            if sub:
                exec_cmds.append(sub)
            i += 1
            continue
        i += 1
    return roots, has_delete, exec_cmds


def _strip_command_wrappers(toks):
    """剥离命令前导环境赋值及常见包装器（env / sudo / command / nohup / time / exec / call）。"""
    idx = 0
    n = len(toks)
    while idx < n:
        t = toks[idx]
        tl = t.lower()
        base = _base_name(t)
        if t in ("&", ".") or tl in ("call", "nohup", "time", "exec", "builtin", "setsid") or ENV_ASSIGN_RE.match(t):
            idx += 1
            continue
        if base == "command":
            idx += 1
            while idx < n and toks[idx].startswith("-"):
                opt = toks[idx]
                idx += 1
                if opt in ("-v", "-V"):
                    return []
                if opt == "--":
                    break
            continue
        if base == "env":
            idx += 1
            while idx < n:
                cur = toks[idx]
                if cur == "--":
                    idx += 1
                    break
                if cur in ("-u", "-C", "--unset", "--chdir", "-S"):
                    idx += 2 if cur in ("-u", "-C", "--unset", "--chdir") else 1
                    continue
                if cur.startswith("-") or ENV_ASSIGN_RE.match(cur):
                    idx += 1
                    continue
                break
            continue
        if base == "sudo":
            idx += 1
            while idx < n:
                cur = toks[idx]
                if cur == "--":
                    idx += 1
                    break
                if cur in ("-u", "-g", "-C", "-p", "-h", "-r", "-t", "-U", "-D"):
                    idx += 2
                    continue
                if cur.startswith("-"):
                    idx += 1
                    continue
                break
            continue
        break
    return toks[idx:]


def _is_pwsh_encoded_flag(arg_low: str) -> bool:
    if arg_low in ("-e", "-ec", "--encodedcommand"):
        return True
    return arg_low.startswith("-en") and "-encodedcommand".startswith(arg_low)


def _is_pwsh_command_flag(arg_low: str) -> bool:
    if arg_low == "--command":
        return True
    return len(arg_low) >= 2 and arg_low.startswith("-c") and "-command".startswith(arg_low)


def _extract_nested_shell_cmd(base: str, rest: list, rest_low: list, win_shell_rules: bool):
    """提取常见壳层嵌套执行子命令，返回 (nested_cmd, nested_win_rules)。"""
    if base in ("pwsh", "pwsh.exe", "powershell", "powershell.exe"):
        for j, rl in enumerate(rest_low):
            if _is_pwsh_command_flag(rl) and j + 1 < len(rest):
                nested = rest[j + 1] if j + 2 == len(rest) else " ".join(rest[j + 1:])
                return nested, win_shell_rules
    elif base in ("cmd", "cmd.exe"):
        for j, rl in enumerate(rest_low):
            if rl in ("/c", "/k") and j + 1 < len(rest):
                return " ".join(rest[j + 1:]), win_shell_rules
            if (rl.startswith("/c") or rl.startswith("/k")) and len(rl) > 2 and rl[2] != "/":
                head_cmd = rest[j][2:]
                tail_cmd = " ".join([head_cmd] + rest[j + 1:]).strip()
                if tail_cmd:
                    return tail_cmd, win_shell_rules
    elif base in ("bash", "bash.exe", "sh", "sh.exe", "zsh", "dash", "ash", "ksh"):
        for j, rl in enumerate(rest_low):
            if re.match(r"^-[a-z]*c$", rl) and j + 1 < len(rest):
                next_idx = j + 1
                if rest[next_idx] == "--" and next_idx + 1 < len(rest):
                    next_idx += 1
                return rest[next_idx], False
    return None, win_shell_rules


def _is_cmd_recursive_switch(arg_low: str) -> bool:
    if arg_low == "/s":
        return True
    if arg_low.startswith("/") and "/" in arg_low[1:]:
        parts = [p for p in arg_low.split("/") if p]
        return "s" in parts
    return False


def _normalize_rm_candidates(target: str):
    """返回删除目标的原始与规范化候选路径列表，防御 /tmp/../etc 与多余斜杠绕过。"""
    t = target.strip().strip("\"'")
    if not t:
        return []
    cands = [t]
    if t.startswith("${HOME}"):
        cands.append("$HOME" + t[len("${HOME}"):])
    if t.startswith("/") and not _is_win_abs(t):
        norm_p = posixpath.normpath(t)
        cands.append(norm_p)
    elif _is_win_abs(t) or "\\" in t:
        norm_w = ntpath.normpath(t.replace("/", "\\"))
        cands.append(norm_w)
    else:
        norm_rel = posixpath.normpath(t.replace("\\", "/"))
        cands.append(norm_rel)
    return list(dict.fromkeys(cands))


def _ref_targets_default_branch(arg_low: str) -> bool:
    s = arg_low.lstrip("+")
    if ":" in s:
        s = s.rsplit(":", 1)[-1]
    for pref in ("refs/heads/", "refs/remotes/origin/", "origin/", "upstream/"):
        if s.startswith(pref):
            s = s[len(pref):]
    return s in ("main", "master")


def _is_safe_temp_target(target: str) -> bool:
    t = target.strip().strip("\"'").replace("\\", "/").rstrip("/")
    if not t or ".." in t.split("/"):
        return False
    for cand in _normalize_rm_candidates(target):
        if HARD_DENY_PATH_RE.match(cand):
            return False
    base = t.split("/")[-1]
    return base in SAFE_TEMP_DIRS


def check_command(cmd: str, win_shell_rules: bool = True, _depth: int = 0, path_policy: dict = None):
    """返回 (decision, reasons)，decision 取值 'allow' | 'force_ask' | 'deny'。"""
    cs = str(cmd or "").strip()
    if not cs:
        return "allow", []

    deny_reasons = []
    ask_reasons = []

    if PIPE_EXEC_RE.search(cs):
        ask_reasons.append("检测到网络拉取脚本直接管道执行，须先静态审查并获用户授权")

    if _has_decode_pipe_to_shell(cs):
        deny_reasons.append("检测到不透明编码解码后直接管道喂给 Shell 执行（如 base64 -d | sh），按硬拒线拦截")

    # 0A. 非单引号上下文的命令替换 $(...) 与反引号 `...` 递归检查（优先于 echo/变量赋值等白名单）
    cmd_subs = _extract_command_substitutions(cs)
    if cmd_subs:
        if _depth >= _MAX_SHELL_DEPTH:
            deny_reasons.append("嵌套命令替换层级超过安全上限，按 fail-closed 拦截")
        else:
            for sub_cmd in cmd_subs:
                s_dec, s_reasons = check_command(sub_cmd, win_shell_rules=False, _depth=_depth + 1, path_policy=path_policy)
                if s_dec == "deny":
                    deny_reasons.extend(s_reasons)
                elif s_dec == "force_ask":
                    ask_reasons.extend(s_reasons)

    for seg in split_segments(cs):
        # 0B. 任意命令段中的输出重定向覆盖敏感/系统/熔断状态路径检查（必须在 echo/rg 跳过之前执行）
        for r_tgt in _extract_redirection_targets(seg):
            r_deny = _check_cmd_write_target_deny(r_tgt, path_policy=path_policy)
            if r_deny:
                deny_reasons.append(f"检测到重定向覆盖高危/敏感路径 ({r_tgt})")

        toks = _strip_command_wrappers(_tokenize(seg))
        if not toks:
            continue

        # 0B2. 熔断器自保：禁止 Agent 在受控终端中调用 verify_delta.py --reset-breaker（含缩写与完整路径）
        if _is_verify_delta_reset_cmd(toks):
            deny_reasons.append("禁止 Agent 自行调用 verify_delta.py --reset-breaker 解除熔断锁存，须由人工在受控护栏之外显式执行")
            continue

        head = toks[0]
        base = _base_name(head)
        rest = toks[1:]
        rest_low = [r.lower() for r in rest]

        if base in ("rg", "rg.exe", "grep", "grep.exe", "select-string", "echo", "write-output", "rem") or head.startswith("#"):
            continue

        # 0C. 复合 shell -c / -Command / /c / /k 嵌套命令递归检查（超深度 fail-closed）
        nested, nested_win = _extract_nested_shell_cmd(base, rest, rest_low, win_shell_rules)
        if nested:
            if _depth >= _MAX_SHELL_DEPTH:
                deny_reasons.append("嵌套 Shell 执行层级超过安全上限，按 fail-closed 拦截")
            else:
                n_dec, n_reasons = check_command(nested, win_shell_rules=nested_win, _depth=_depth + 1, path_policy=path_policy)
                if n_dec == "deny":
                    deny_reasons.extend(n_reasons)
                elif n_dec == "force_ask":
                    ask_reasons.extend(n_reasons)

        # 0D. 间接批量执行器：find -exec/-delete 与 xargs 明显破坏性命令检查
        if base in ("find", "find.exe"):
            f_roots, f_del, f_execs = _extract_find_actions(rest)
            if f_del:
                hit_root = [rt for rt in f_roots if any(HARD_DENY_PATH_RE.match(c) for c in _normalize_rm_candidates(rt))]
                if hit_root:
                    deny_reasons.append(f"命中高危目录 find -delete 硬拒线: {hit_root[0]}")
                else:
                    ask_reasons.append("检测到 find -delete 批量删除操作，须获用户授权")
            for sub_toks in f_execs:
                sub_base = _base_name(sub_toks[0])
                sub_rest_low = [x.lower() for x in sub_toks[1:]]
                if sub_base in ("rm", "rm.exe") and any(re.match(r"^-[A-Za-z]*r", r) or r == "--recursive" for r in sub_rest_low):
                    hit_root = [rt for rt in f_roots if any(HARD_DENY_PATH_RE.match(c) for c in _normalize_rm_candidates(rt))]
                    if hit_root:
                        deny_reasons.append(f"命中高危目录 find -exec 递归删除硬拒线: {hit_root[0]}")
                        continue
                if _depth >= _MAX_SHELL_DEPTH:
                    deny_reasons.append("find -exec 嵌套层级超过安全上限，按 fail-closed 拦截")
                else:
                    sub_str = _join_tokens_quoted(sub_toks)
                    s_dec, s_reasons = check_command(sub_str, win_shell_rules=False, _depth=_depth + 1, path_policy=path_policy)
                    if s_dec == "deny":
                        deny_reasons.extend(s_reasons)
                    elif s_dec == "force_ask":
                        ask_reasons.extend(s_reasons)
        elif base in ("xargs", "xargs.exe"):
            x_sub = _extract_xargs_subcmd(rest)
            if x_sub:
                x_base = _base_name(x_sub[0])
                x_rest = x_sub[1:]
                x_rest_low = [x.lower() for x in x_rest]
                if x_base in ("rm", "rm.exe") and any(re.match(r"^-[A-Za-z]*r", r) or r == "--recursive" for r in x_rest_low):
                    x_tgts = [r for r in x_rest if not r.startswith("-")]
                    if not x_tgts:
                        ask_reasons.append("检测到 xargs 包装无静态目标的递归强删 (xargs rm -rf)，须获用户授权")
                if _depth >= _MAX_SHELL_DEPTH:
                    deny_reasons.append("xargs 嵌套层级超过安全上限，按 fail-closed 拦截")
                else:
                    x_str = _join_tokens_quoted(x_sub)
                    x_dec, x_reasons = check_command(x_str, win_shell_rules=False, _depth=_depth + 1, path_policy=path_policy)
                    if x_dec == "deny":
                        deny_reasons.extend(x_reasons)
                    elif x_dec == "force_ask":
                        ask_reasons.extend(x_reasons)

        # 1. 整盘/块设备擦除硬拒线
        if (
            base in ("format", "format.com", "diskpart", "diskpart.exe", "wipefs", "fdisk", "parted")
            or base == "mkfs"
            or base.startswith("mkfs.")
            or (base in ("cipher", "cipher.exe") and any(r.startswith("/w") for r in rest_low))
            or (
                base in ("dd", "dd.exe")
                and any(
                    r.startswith("of=/dev/") and not r.startswith(("of=/dev/null", "of=/dev/zero"))
                    for r in rest_low
                )
            )
        ):
            deny_reasons.append(f"命中整盘/分区擦除硬拒线 ({base})")
            continue

        # 1B. tee / PowerShell 写命令 / 复制移动 / 清空截断命令写入或篡改高危/熔断状态路径硬拒线
        if base in ("tee", "tee.exe"):
            for arg in rest:
                if arg.startswith("-"):
                    continue
                if _check_cmd_write_target_deny(arg, path_policy=path_policy):
                    deny_reasons.append(f"检测到 tee 写入高危/敏感路径 ({arg})")
        elif base in ("set-content", "sc", "add-content", "ac", "out-file", "new-item", "clear-content", "clc", "truncate", "shred", "unlink"):
            for j, rl in enumerate(rest_low):
                if rl in ("-path", "-literalpath", "-filepath", "-destination") and j + 1 < len(rest):
                    if _check_cmd_write_target_deny(rest[j + 1], path_policy=path_policy):
                        deny_reasons.append(f"检测到 {base} 修改/破坏高危/敏感路径 ({rest[j + 1]})")
            for a in rest:
                if a.startswith("-"):
                    continue
                if _check_cmd_write_target_deny(a, path_policy=path_policy):
                    deny_reasons.append(f"检测到 {base} 修改/破坏高危/敏感路径 ({a})")
        elif base in ("cp", "mv", "copy", "xcopy", "move", "robocopy", "copy-item", "move-item", "ren", "rename", "rename-item"):
            pos_args = [a for a in rest if not a.startswith("-") and not (base in ("copy", "xcopy", "move", "robocopy", "ren", "rename") and a.startswith("/"))]
            if len(pos_args) >= 2 and _check_cmd_write_target_deny(pos_args[-1], path_policy=path_policy):
                deny_reasons.append(f"检测到 {base} 写入高危/敏感路径 ({pos_args[-1]})")
            # 移动/重命名熔断状态文件（源路径）同样属于破坏自保，直接硬拒
            if base in ("mv", "move", "move-item", "ren", "rename", "rename-item"):
                for a in pos_args:
                    if _is_breaker_state_target(a, path_policy=path_policy):
                        deny_reasons.append(f"禁止通过 {base} 移走或篡改熔断器状态文件 ({a})")
            for j, rl in enumerate(rest_low):
                if rl in ("-destination", "-path", "-literalpath") and j + 1 < len(rest):
                    if _check_cmd_write_target_deny(rest[j + 1], path_policy=path_policy):
                        deny_reasons.append(f"检测到 {base} 写入高危/敏感路径 ({rest[j + 1]})")

        # 2. 动态执行（iex / -EncodedCommand 及缩写）
        if base in ("iex", "invoke-expression"):
            ask_reasons.append("检测到 Invoke-Expression (iex) 动态执行，须获用户授权")
        if base in ("pwsh", "pwsh.exe", "powershell", "powershell.exe"):
            if any(_is_pwsh_encoded_flag(r) for r in rest_low):
                ask_reasons.append("检测到 PowerShell -EncodedCommand 不透明编码执行，须获用户授权")

        # 3. 删除检查（rm / Remove-Item / rmdir / del / rd）：先检查熔断状态文件自保（含非递归单文件删除），再检查递归强删
        if base in ("rm", "rm.exe", "remove-item", "ri", "rmdir", "rd", "del", "erase"):
            is_rec = (
                (base in ("rm", "rm.exe") and any(re.match(r"^-[A-Za-z]*r", r) or r == "--recursive" for r in rest_low))
                or (base in ("remove-item", "ri") and any(r in ("-r", "-rec", "-recurse") or r.startswith("-recurse:") for r in rest_low))
                or (base in ("rmdir", "rd", "del", "erase") and any(_is_cmd_recursive_switch(r) for r in rest_low))
            )
            targets = [
                r for r in rest
                if not r.startswith("-") and not (base in ("rmdir", "rd", "del", "erase") and r.startswith("/"))
            ]
            for tgt in targets:
                if _is_breaker_state_target(tgt, path_policy=path_policy):
                    deny_reasons.append(f"禁止删除熔断器状态文件: {tgt}")
            if is_rec:
                for tgt in targets:
                    cands = _normalize_rm_candidates(tgt)
                    if any(HARD_DENY_PATH_RE.match(c) for c in cands):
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
                    pos_push = [a for a in sub_args if not a.startswith("-")]
                    has_plus_ref = any(a.startswith("+") and len(a) > 1 for a in pos_push)
                    is_force = (
                        any(a in ("-f", "--force", "--force-with-lease", "--mirror") or a.startswith("--force") for a in sub_args)
                        or any(re.match(r"^-[a-z]*f[a-z]*$", a) for a in sub_args)
                        or has_plus_ref
                    )
                    is_delete = any(a in ("-d", "--delete") for a in sub_args) or any(a.startswith(":") and len(a) > 1 for a in pos_push)
                    is_default_br = any(_ref_targets_default_branch(a) for a in pos_push)
                    if (is_force or is_delete) and (is_default_br or len(pos_push) <= 1 or "--mirror" in sub_args):
                        deny_reasons.append("命中默认分支或未限定分支的 git push 强推/删分支硬拒线")
                    else:
                        ask_reasons.append("git push 属于远端变更操作，须先获用户授权")
                elif sub == "commit":
                    ask_reasons.append("git commit 须先列出变更清单并获用户授权")
                elif sub == "reset" and "--hard" in sub_args:
                    ask_reasons.append("git reset --hard 会丢弃未提交改动，须获用户授权")
                elif sub == "clean" and any(a == "--force" or re.match(r"^-[a-z]*f[a-z]*$", a) for a in sub_args):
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

    # 3. 密钥目录段、私钥文件名与熔断器状态文件硬拒（精确匹配剥离 ADS/尾点后的完整段名）
    all_segs = set(p_segs) | set(t_segs)
    hit_sens_dir = sorted(all_segs & SENSITIVE_PATH_SEGS)
    if hit_sens_dir:
        deny_reasons.append(f"禁止写入密钥目录 ({hit_sens_dir[0]}): {target_path}")
    fname = (t_segs[-1] if t_segs else (p_segs[-1] if p_segs else "")).lower()
    if fname in SENSITIVE_FILENAMES:
        deny_reasons.append(f"禁止写入私钥/凭据文件 ({fname}): {target_path}")
    if fname in BREAKER_STATE_FILENAMES:
        deny_reasons.append(f"禁止修改或删除熔断器状态文件 ({fname}): {target_path}")
    breaker_paths = []
    if pol.get("breaker_state_path"):
        breaker_paths.append(str(pol["breaker_state_path"]))
    for bp in (pol.get("breaker_state_paths") or []):
        if str(bp).strip():
            breaker_paths.append(str(bp))
    for bp in breaker_paths:
        if win_cross and _is_win_abs(bp):
            if _is_under_win_root(win_norm, _norm_win_path(bp)):
                deny_reasons.append(f"禁止修改或删除熔断器状态文件 ({bp}): {target_path}")
        elif norm_t:
            bn = _norm_abs_path(bp, cwd=cwd)
            if bn and _is_under_root(norm_t, bn):
                deny_reasons.append(f"禁止修改或删除熔断器状态文件 ({bp}): {target_path}")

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
        dec, reasons = check_command(c, win_shell_rules=win_shell_rules, path_policy=path_policy)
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
    parser.add_argument("--breaker-state-file", default="", help="自定义熔断器状态文件路径（禁止带内修改/删除）")
    args = parser.parse_args()

    if args.disable_flag and os.path.exists(args.disable_flag):
        sys.stdout.write(json.dumps({"decision": "allow"}))
        return 0

    cli_pol = {}
    if args.disable_flag:
        cli_pol["disable_flag_path"] = args.disable_flag
    if args.breaker_state_file:
        cli_pol["breaker_state_path"] = args.breaker_state_file
    cli_pol = cli_pol or None
    win_rules = (os.name == "nt") and (not args.no_win_shell)
    if args.check_cmd is not None:
        dec, reasons = check_command(args.check_cmd, win_shell_rules=win_rules, path_policy=cli_pol)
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
