#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fail-closed 三态脱敏发布门禁（distill_check.py）。

状态与退出码：
  CLEAN      = 0（完整扫描且 0 命中）
  FINDINGS   = 1（检出个人路径、凭据、UUID 或敏感词）
  INCOMPLETE = 2（目标不存在、匹配 0 文件、参数错误、任一文件不可读/解码失败）

核心加固：
  - 路径白名单采用规范分隔符边界判定（禁止裸 startswith）。
  - 不跳过注释行、不整文件豁免 README.md、不因同行出现 <> 而跳过整段。
  - 仅精确豁免已知占位符 token。
  - 支持直接扫描 .zip 发布产物内部条目。
"""

import argparse
import os
import re
import sys
import zipfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCAN_EXT = (
    ".md", ".py", ".json", ".txt", ".sh", ".cmd", ".bat", ".ps1",
    ".mjs", ".js", ".ts", ".toml", ".yaml", ".yml", ".env", ".ini", ".cfg", ".xml", ".html",
)
SKIP_DIRS = {".git", "__pycache__", "node_modules", "_backup"}

RE_WIN_USER_HOME = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:[\\/]Users[\\/][^<>\\/\s\"'`]+)", re.IGNORECASE)
RE_UNIX_HOME = re.compile(r"(?<![A-Za-z0-9_.:/])(/(?:Users|home)/[^<>/\s\"'`,;)]+)")
RE_DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:[\\/][^\s\"'`,;)}>]+)")
RE_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
RE_SECRET_PATTERNS = (
    ("OpenAI/通用密钥", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("GitHub Token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS AccessKey", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("私钥块", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Bearer Token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}")),
    ("显式凭据赋值", re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}")),
)

_BS = chr(92)
ALLOWED_DRIVE_PREFIXES = (
    "C:" + _BS + "Windows",
    "C:" + _BS + "Program Files",
    "C:" + _BS + "ProgramData",
    "C:" + _BS + "path",
    "D:" + _BS + "path",
)
PLACEHOLDER_TOKENS = ("<用户名>", "<规则根目录>", "<用户主目录>", "<UUID>", "EXAMPLE", "PLACEHOLDER")


def _norm_win(path_str):
    return path_str.replace("/", "\\").replace("\\\\", "\\").rstrip("\\").lower()


def _is_under_allowed_prefix(path_str):
    """按分隔符边界判断路径是否落在允许的通用前缀下（严禁裸 startswith）。"""
    p = _norm_win(path_str)
    for raw_pref in ALLOWED_DRIVE_PREFIXES:
        pref = _norm_win(raw_pref)
        if p == pref or p.startswith(pref + "\\"):
            return True
    return False


def _is_placeholder_seg(seg):
    if seg.startswith("<") and seg.endswith(">"):
        return True
    return any(tok in seg for tok in PLACEHOLDER_TOKENS)


def _scan_text(text, words, label):
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        for w in words:
            if w and w in line:
                hits.append((no, f"敏感词[{w}]", w))

        for m in RE_WIN_USER_HOME.finditer(line):
            seg = m.group(1)
            if not _is_placeholder_seg(seg):
                hits.append((no, "个人主目录路径(Windows)", seg))

        for m in RE_UNIX_HOME.finditer(line):
            seg = m.group(1)
            if not _is_placeholder_seg(seg):
                hits.append((no, "个人主目录路径(Unix)", seg))

        for m in RE_DRIVE_PATH.finditer(line):
            seg = m.group(1)
            if _is_placeholder_seg(seg) or "<" in seg or ">" in seg or "*" in seg:
                continue
            if _is_under_allowed_prefix(seg):
                continue
            hits.append((no, "硬编码盘符路径", seg))

        for m in RE_UUID.finditer(line):
            if m.group(0).lower() in ("00000000-0000-0000-0000-000000000000", "ffffffff-ffff-ffff-ffff-ffffffffffff"):
                continue
            hits.append((no, "UUID", m.group(0)))

        for cat, pat in RE_SECRET_PATTERNS:
            for m in pat.finditer(line):
                seg = m.group(0)
                if not any(mk in seg.upper() for mk in ("EXAMPLE", "PLACEHOLDER", "XXXXXX")):
                    hits.append((no, cat, seg[:32]))
    return label, hits


def _load_words(path):
    if not path:
        return [], None
    if not os.path.isfile(path):
        return [], f"敏感词表文件不存在: {path}"
    try:
        with open(path, "r", encoding="utf-8") as f:
            words = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
        return words, None
    except Exception as exc:
        return [], f"读取敏感词表失败: {exc}"


def scan_target(target, words_path="", scan_zips=True):
    """执行扫描并返回 (status, details_dict)。"""
    words, werr = _load_words(words_path)
    if werr:
        return "INCOMPLETE", {"reason": werr, "scanned": 0, "findings": [], "errors": [werr]}

    if not os.path.exists(target):
        msg = f"目标不存在: {target}"
        return "INCOMPLETE", {"reason": msg, "scanned": 0, "findings": [], "errors": [msg]}

    scanned = 0
    findings = []
    errors = []

    def handle_bytes(raw_bytes, rel_name):
        nonlocal scanned
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            errors.append(f"{rel_name}: UTF-8 解码失败 ({exc})")
            return
        scanned += 1
        label, hits = _scan_text(text, words, rel_name)
        if hits:
            findings.append((label, hits))

    def handle_file(fp, rel_name):
        if scan_zips and fp.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(fp, "r") as zf:
                    members = [n for n in zf.namelist() if not n.endswith("/") and n.lower().endswith(SCAN_EXT)]
                    if not members:
                        errors.append(f"{rel_name}: zip 内无匹配文本文件")
                        return
                    for member in sorted(members):
                        handle_bytes(zf.read(member), f"{rel_name}::{member}")
            except Exception as exc:
                errors.append(f"{rel_name}: 读取 zip 失败 ({exc})")
            return
        try:
            with open(fp, "rb") as f:
                raw = f.read()
        except Exception as exc:
            errors.append(f"{rel_name}: 读取失败 ({exc})")
            return
        handle_bytes(raw, rel_name)

    if os.path.isfile(target):
        handle_file(target, os.path.basename(target))
    else:
        for root, dirs, fnames in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for fn in sorted(fnames):
                low = fn.lower()
                if low.endswith(SCAN_EXT) or (scan_zips and low.endswith(".zip")):
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, target)
                    handle_file(fp, rel)

    if errors or scanned == 0:
        reason = "存在不可读/解码失败文件" if errors else "未匹配到任何可扫描文件"
        return "INCOMPLETE", {"reason": reason, "scanned": scanned, "findings": findings, "errors": errors}
    if findings:
        return "FINDINGS", {"reason": f"命中 {sum(len(h) for _, h in findings)} 处", "scanned": scanned, "findings": findings, "errors": []}
    return "CLEAN", {"reason": "0 命中", "scanned": scanned, "findings": [], "errors": []}


def main():
    parser = argparse.ArgumentParser(description="fail-closed 三态脱敏门禁")
    parser.add_argument("target", help="待扫描目录、文件或 .zip 压缩包")
    parser.add_argument("--words", default="", help="可选外部敏感词表路径")
    parser.add_argument("--no-zip", action="store_true", help="跳过 .zip 包内扫描")
    args = parser.parse_args()

    status, info = scan_target(args.target, words_path=args.words, scan_zips=not args.no_zip)
    print(f"=== 脱敏门禁 ({status}) ===")
    print(f"目标: {args.target} | 已扫描: {info['scanned']} 项 | 原因: {info['reason']}")
    for err in info["errors"][:15]:
        print(f"  [INCOMPLETE] {err}")
    for label, hits in info["findings"][:20]:
        print(f"  [FINDINGS] {label}")
        for no, cat, seg in hits[:10]:
            print(f"    L{no}: {cat} -> {seg}")
    if status == "CLEAN":
        return 0
    if status == "FINDINGS":
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
