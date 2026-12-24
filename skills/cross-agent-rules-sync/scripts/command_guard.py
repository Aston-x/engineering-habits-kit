#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨宿主运行时命令硬门禁守卫（command_guard.py · v2.0.2）。

职责：
  1. 同时解析内置 run_command 与 MCP 批量命令工具（mcp_agy-fast_fast_run_checks /
     mcp_agy-fast_fast_apply_edits.verify / call_mcp_tool）。
  2. 按复合分隔符（; | && || 换行）拆段，执行三级判定：
     - deny（硬拒线）：根/主目录/系统目录/密钥目录递归删除、默认分支强推、整盘擦除；
       以及可选开启的 Windows Shell 避坑拦截（powershell.exe / 裸 curl / 裸 python / 长 python -c）。
     - force_ask（高危需授权）：非临时目录递归强删、Git 历史改写与提交推送
       （commit/push/reset --hard/clean -f/rebase/tag -d/stash drop）、动态执行（iex/-EncodedCommand/拉脚本执行）。
     - allow：常规安全命令及不含 .. 的临时构建目录（node_modules/dist/build/.venv/__pycache__）清理。
"""

import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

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


def check_command(cmd: str, win_shell_rules: bool = True):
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
                or (base in ("rmdir", "rd") and "/s" in rest_low)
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


def extract_commands_from_payload(payload: dict):
    tc = (payload or {}).get("toolCall") or (payload or {}).get("tool_input") and payload
    if not isinstance(tc, dict):
        return []
    name = str(tc.get("name") or payload.get("tool_name") or "")
    args = tc.get("args") if isinstance(tc.get("args"), dict) else (payload.get("tool_input") or {})
    if not isinstance(args, dict):
        return []

    if name in ("run_command", "Bash"):
        cmd = args.get("CommandLine") or args.get("command") or ""
        return [cmd] if isinstance(cmd, str) and cmd.strip() else []

    if name == "mcp_agy-fast_fast_run_checks" or (name == "call_mcp_tool" and args.get("ToolName") == "run_checks"):
        t_args = args.get("ToolArguments") if name == "call_mcp_tool" and isinstance(args.get("ToolArguments"), dict) else args
        cmds = []
        for item in (t_args.get("commands") or []):
            if isinstance(item, dict) and isinstance(item.get("command"), str):
                cmds.append(item["command"])
        return cmds

    if name == "mcp_agy-fast_fast_apply_edits" or (name == "call_mcp_tool" and args.get("ToolName") == "apply_edits"):
        t_args = args.get("ToolArguments") if name == "call_mcp_tool" and isinstance(args.get("ToolArguments"), dict) else args
        v = t_args.get("verify")
        return [v] if isinstance(v, str) and v.strip() else []

    return []


def evaluate_payload(payload: dict, win_shell_rules: bool = True, ask_mode: str = "force_ask"):
    cmds = extract_commands_from_payload(payload)
    if not cmds:
        return {"decision": "allow"}
    all_deny, all_ask = [], []
    for c in cmds:
        dec, reasons = check_command(c, win_shell_rules=win_shell_rules)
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
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.0.2 命令硬门禁守卫")
    parser.add_argument("--no-win-shell", action="store_true", help="关闭 Windows PowerShell 专有别名/全路径拦截")
    parser.add_argument("--ask-mode", choices=("force_ask", "ask", "deny"), default="force_ask", help="需授权命令的返回决策")
    parser.add_argument("--check-cmd", default="", help="命令行直接单测一条命令字符串")
    args = parser.parse_args()

    win_rules = (os.name == "nt") and (not args.no_win_shell)
    if args.check_cmd:
        dec, reasons = check_command(args.check_cmd, win_shell_rules=win_rules)
        print(json.dumps({"decision": dec, "reasons": reasons}, ensure_ascii=False))
        return 0 if dec == "allow" else (2 if dec == "deny" else 1)

    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    if not raw.strip():
        sys.stdout.write(json.dumps({"decision": "allow"}))
        return 0
    try:
        payload = json.loads(raw)
        out = evaluate_payload(payload, win_shell_rules=win_rules, ask_mode=args.ask_mode)
    except Exception:
        out = {"decision": "allow"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
