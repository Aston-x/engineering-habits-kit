#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_refs.py（参数化版）—— 规则文件「引用有效性」校验器

这是 ai-habits 规则体系的脱敏参数化版，属通用模板版。
被校验的源文件清单从同目录 config.json 读，不写死本机路径。
已同步修复「目录级引用被错误截断到父目录」的盲区。

用法：
  python audit_refs.py
  python audit_refs.py --quiet
"""

import glob
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")


def _config_rules_root():
    """从 config.json 读 rules_root；未配置时回退到同目录。"""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        r = cfg.get("rules_root")
        if r and not str(r).startswith("<"):
            return r
    except Exception:
        pass
    return HERE


_BASE = _config_rules_root()

DEFAULT_SOURCES = sorted(
    glob.glob(os.path.join(_BASE, "rules", "*.md"))
) + [
    os.path.join(_BASE, "RULES.md"),
    os.path.join(_BASE, "ENV-TOOLS.txt"),
]

_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_OK |= set("\\/:-._~%()+")
for _c in range(0x4E00, 0xA000):
    _OK.add(chr(_c))

_PLACEHOLDER = re.compile(r"YYYY|<[^>]*>|\*")
_DATE_SEG = re.compile(r"\d{4}-\d{2}-\d{2}")
_INTENTIONAL = re.compile(r"已不存在|已失效|已停用|已卸载|已删|旧盘符|旧路径|旧本体")
_EXAMPLE = re.compile(r"例：|例如|形如|比如|示例|假设")
_IGNORE = tuple()
try:
    with open(CONFIG_PATH, "r", encoding="utf-8") as _cf:
        _cfg_ign = json.load(_cf).get("audit_ignore_prefixes", [])
        if isinstance(_cfg_ign, list):
            _IGNORE = tuple(str(x) for x in _cfg_ign if not str(x).startswith("<"))
except Exception:
    pass
_CONDITIONAL = ("%LOCALAPPDATA%\\Temp\\.net",)

_ENV_VARS = (
    "%APPDATA%", "%LOCALAPPDATA%", "%USERPROFILE%", "%TEMP%", "%TMP%",
    "%ProgramFiles%", "%ProgramData%", "%SystemRoot%", "%CD%", "%OLD_CP%",
)

_ASCII_ONLY = re.compile(r"[A-Za-z0-9 _.\-\\/:]*")
_SPACE_RUN = re.compile(r"\s{2,}|\t")
_CJK_AFTER_SPACE = re.compile(r"\s+(?=[^\x00-\x7F])")
_PROSE_SEP = re.compile(r"\s/\s|\s-{1,2}[A-Za-z]")

_EXT_RE = re.compile(
    r"\.(py|cmd|bat|ps1|exe|md|toml|json|yaml|yml|ini|cfg|txt|lnk|asar|whl|"
    r"dll|so|sh|mjs|js|ts|html|pdf|png|jpe?g|gif|webp|mp4|mp3|wav|flac|"
    r"csv|db|sqlite|zip|7z|log|psd|srt|ass|pyc|sys)\b",
    re.IGNORECASE,
)


def _expand(path):
    for v in _ENV_VARS:
        path = path.replace(v, os.environ.get(v.strip("%"), v))
    return path


def _scan_tokens(line):
    """从一行里切出所有像盘符绝对路径或 %ENV% 路径的片段。"""
    tokens = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if (
            ch.isalpha()
            and i + 2 < n
            and line[i + 1] == ":"
            and line[i + 2] == "\\"
            and (i == 0 or not (line[i - 1].isalpha() or line[i - 1] == "\\"))
        ):
            j = i + 3
            while j < n and line[j] in _OK:
                j += 1
            tok = line[i:j].rstrip()
            if len(tok) >= 4:
                tokens.append((i, tok))
            i = j
            continue
        if ch == "%":
            m = re.match(r"%[A-Za-z_]+%", line[i:])
            if m:
                j = i + m.end()
                while j < n and line[j] in _OK:
                    j += 1
                tok = line[i:j].rstrip()
                if len(tok) >= 4:
                    tokens.append((i, tok))
                i = j
                continue
        i += 1
    return tokens


def _trim_path(raw):
    """把「路径 + 说明文字」切成真正的路径（目录级路径不截断到父目录）。"""
    s = raw.rstrip()
    m = _PROSE_SEP.search(s)
    if m:
        s = s[:m.start()]
    m = _SPACE_RUN.search(s)
    if m:
        s = s[:m.start()]
    m = _CJK_AFTER_SPACE.search(s)
    if m:
        s = s[:m.start()]
    s = s.rstrip().rstrip("，。、；：!？)）]】》\"'")
    if len(s) < 4:
        return ""
    for m in _EXT_RE.finditer(s):
        if m.end() < len(s) and s[m.end()] in " \t":
            s = s[:m.end()]
            break
    s = re.split(r"\s\.\.\.", s)[0]
    exts = list(_EXT_RE.finditer(s))
    if exts:
        s = s[:exts[-1].end()]
    while len(s) > 3 and s[-1] in "\\/" and s[-2] not in ":\\":
        s = s[:-1]
    return s


def _is_name_template(path):
    last = path.replace("/", "\\").rstrip("\\").split("\\")[-1]
    return bool(_DATE_SEG.search(last))


def _extend_ascii(line, start, tok):
    rest = line[start + len(tok):]
    m = _ASCII_ONLY.match(rest)
    if not m:
        return tok
    tail = m.group(0)
    if not tail or tail[0] != " ":
        return tok
    return (tok + tail).rstrip()


def _deepest_existing(path):
    parts = path.replace("/", "\\").split("\\")
    cur = parts[0]
    best = cur if os.path.exists(cur) else None
    for seg in parts[1:]:
        if not seg:
            continue
        nxt = cur + "\\" + seg
        if os.path.exists(nxt):
            best = cur = nxt
        else:
            break
    return best


def audit(sources=None, quiet=False):
    """校验规则文件里引用的路径是否还存在。返回 1 表示有失效引用。"""
    sources = sources or DEFAULT_SOURCES
    missing = {}
    checked = 0
    skipped = 0

    for src in sources:
        if not os.path.exists(src):
            continue
        with open(src, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        fname = os.path.basename(src)
        for no, line in enumerate(lines, 1):
            for start, tok in _scan_tokens(line):
                lead = line[:start]
                if _INTENTIONAL.search(lead) or _EXAMPLE.search(lead):
                    skipped += 1
                    continue
                if _PLACEHOLDER.search(tok):
                    skipped += 1
                    continue
                full = _extend_ascii(line, start, tok)
                tail = line[start:start + len(full) + 40]
                if _INTENTIONAL.search(tail):
                    skipped += 1
                    continue
                nxt = line[start + len(full):start + len(full) + 1]
                if nxt == "<":
                    skipped += 1
                    continue
                cand = _trim_path(full) or _trim_path(tok)
                if len(cand) < 4:
                    skipped += 1
                    continue
                if re.match(r"^%[A-Za-z_]+%", cand):
                    expanded_cand = _expand(cand)
                    if "%" in expanded_cand or "..." in cand:
                        skipped += 1
                        continue
                if any(cand.startswith(x) for x in _IGNORE):
                    skipped += 1
                    continue
                if any(cand.startswith(x) for x in _CONDITIONAL):
                    skipped += 1
                    continue
                if _is_name_template(cand):
                    skipped += 1
                    continue
                if os.path.exists(_expand(cand)):
                    checked += 1
                    continue
                if cand != full and os.path.exists(_expand(full)):
                    checked += 1
                    continue
                checked += 1
                missing.setdefault(cand, []).append((fname, no))

    if not quiet:
        print("=== 引用有效性校验 ===")
        print(
            "来源 %d 份，检查引用 %d 条，跳过（占位符/示例/有意引用）%d 条"
            % (len(sources), checked, skipped)
        )
        if not missing:
            print("")
            print("结论：OK 没有失效引用。")
        else:
            print("")
            print("结论：有失效引用 %d 条" % len(missing))
            print("（按 O4b：引用的东西不存在 -> 直接删掉那一条）")
            print("")
            for p, refs in sorted(missing.items()):
                real = _expand(p)
                base = _deepest_existing(real)
                tail = real[len(base):] if base else "（根都不存在）"
                print("  %s" % p)
                print("      引用位置: %s" % ", ".join("%s:%d" % r for r in refs[:6]))
                print("      最长存在前缀: %s" % (base if base else "-"))
                print("      缺失尾巴: %s" % tail)

    print("")
    print("摘要: 检查 %d 条 / 失效 %d 条" % (checked, len(missing)))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(audit(quiet="--quiet" in sys.argv[1:]))
