#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fail-closed 三态脱敏发布门禁（distill_check.py）。

状态与退出码：
  CLEAN      = 0（完整扫描且 0 命中）
  FINDINGS   = 1（检出个人路径、凭据、UUID 或敏感词）
  INCOMPLETE = 2（目标不存在、匹配 0 文件、参数错误、任一文件不可读/解码失败或 ZIP 触发安全限制）

核心加固：
  - 路径白名单采用规范分隔符边界判定（禁止裸 startswith）。
  - 严格精确占位符匹配：禁止子串含 EXAMPLE/PLACEHOLDER 或夹带 <>/* 整段豁免。
  - 不跳过注释行、不整文件豁免 README.md；覆盖常见源码/配置/无后缀点文件（.env*、.npmrc 等）。
  - ZIP 安全限制：防路径遍历、压缩炸弹（体积/数量/压缩比）、加密条目、符号链接与嵌套 ZIP。
"""

import argparse
import os
import re
import subprocess
import sys
import zipfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCAN_EXT = (
    ".md", ".py", ".json", ".txt", ".sh", ".cmd", ".bat", ".ps1", ".psm1", ".psd1",
    ".mjs", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".css", ".scss", ".svg",
    ".toml", ".yaml", ".yml", ".env", ".ini", ".cfg", ".conf", ".properties", ".xml", ".html",
    ".csv", ".tsv", ".sql", ".go", ".rs", ".java", ".cs", ".c", ".h", ".cpp", ".gradle",
    ".pem", ".key", ".crt", ".cer", ".pub", ".asc", ".log", ".bak", ".old", ".orig", ".rdp", ".ovpn", ".kubeconfig",
)
SPECIAL_SCAN_FILES = {
    ".env", ".npmrc", ".pypirc", ".gitignore", ".gitattributes", ".editorconfig",
    "dockerfile", "makefile", "procfile",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys", "known_hosts",
    "credentials", "config", ".git-credentials", ".netrc", ".bash_history", ".zsh_history", ".python_history",
}
FORBIDDEN_BINARY_EXT = (".pfx", ".p12", ".kdbx", ".jks", ".keystore", ".sqlite", ".sqlite3", ".db")
SKIP_DIRS = {".git", "__pycache__", "node_modules", "_backup"}

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ZIP_MEMBERS = 1000
MAX_ZIP_MEMBER_BYTES = 10 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ZIP_RATIO = 100

RE_WIN_USER_HOME = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:[\\/]Users[\\/][^\\/\s\"'`]+)", re.IGNORECASE)
RE_UNIX_HOME = re.compile(r"(?<![A-Za-z0-9_.:/])(/(?:Users|home)/[^/\s\"'`,;)]+)")
RE_MINGW_WSL_HOME = re.compile(r"(?<![A-Za-z0-9_.:/-])(/(?:mnt/[a-zA-Z]|[a-zA-Z])/" + "Users" + r"/[^/\s\"'`,;)]+)", re.IGNORECASE)
RE_DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:[\\/][^\s\"'`,;)}>]+)")
RE_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
RE_SECRET_PATTERNS = (
    ("OpenAI/通用密钥", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("GitHub Token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS AccessKey", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google/Gemini API Key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Telegram Bot Token", re.compile(r"\b\d{8,10}:AA[0-9A-Za-z_-]{33}\b")),
    ("HF/npm/Slack Token", re.compile(r"\b(?:hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{36}|xox[baprs]-[A-Za-z0-9-]{10,})\b")),
    ("URL 内嵌凭据", re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@\"'`<>]+:[^/\s@\"'`<>]{4,}@[A-Za-z0-9.-]+")),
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
# 仅精确豁免已知纯占位符路径/分段与 RFC 9562 哨兵 UUID，禁止子串包含豁免
_FS = chr(47)
_USER_SEG = "<用户名>"
EXACT_PLACEHOLDER_SEGS = {_USER_SEG, "<规则根目录>", "<用户主目录>", "<UUID>", "<路径>"}
EXACT_PLACEHOLDER_PATHS = {
    ("c:" + _BS + "users" + _BS + _USER_SEG).lower(),
    ("c:" + _FS + "users" + _FS + _USER_SEG).lower(),
    (_FS + "users" + _FS + _USER_SEG).lower(),
    (_FS + "home" + _FS + _USER_SEG).lower(),
}
KNOWN_DOC_FAKE_SECRETS = {
    "AKIAIOSFODNN7EXAMPLE",
}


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


def _is_exact_placeholder_path(seg):
    """仅当整段精确为已登记占位符模板时返回 True；禁止含真实名称/子串绕过。"""
    s = seg.strip().rstrip("\\/")
    if s.lower() in EXACT_PLACEHOLDER_PATHS:
        return True
    if s in EXACT_PLACEHOLDER_SEGS:
        return True
    return False


def _is_exact_placeholder_home(seg):
    """检查 Users/<...> 或 home/<...> 末段是否严格为精确占位符。"""
    norm = seg.replace("\\", "/").rstrip("/")
    parts = norm.split("/")
    if not parts:
        return False
    return parts[-1] in EXACT_PLACEHOLDER_SEGS


def _is_scannable_name(filename):
    low = os.path.basename(filename).lower()
    if low in SPECIAL_SCAN_FILES or low.startswith(".env."):
        return True
    return low.endswith(SCAN_EXT)


def _is_safe_zip_member_name(name):
    if not name or "\\" in name or name.startswith("/") or "\x00" in name:
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    segs = name.split("/")
    if any(seg == ".." for seg in segs):
        return False
    return True


def _scan_text(text, words, label):
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        line_low = line.lower()
        for w in words:
            if w and w.lower() in line_low:
                hits.append((no, f"敏感词[{w}]", w))

        for m in RE_WIN_USER_HOME.finditer(line):
            seg = m.group(1)
            if not _is_exact_placeholder_home(seg):
                hits.append((no, "个人主目录路径(Windows)", seg))

        for m in RE_UNIX_HOME.finditer(line):
            seg = m.group(1)
            if not _is_exact_placeholder_home(seg):
                hits.append((no, "个人主目录路径(Unix)", seg))

        for m in RE_MINGW_WSL_HOME.finditer(line):
            seg = m.group(1)
            if not _is_exact_placeholder_home(seg):
                hits.append((no, "个人主目录路径(GitBash/WSL)", seg))

        for m in RE_DRIVE_PATH.finditer(line):
            seg = m.group(1)
            # 若原行紧跟 '>' 且末尾为 '<xxx' 未闭合占位符，补齐 '>' 后做精确占位符比对
            end_pos = m.end()
            if end_pos < len(line) and line[end_pos] == ">" and "<" in seg:
                seg_full = seg + ">"
            else:
                seg_full = seg
            if _is_exact_placeholder_path(seg_full) or _is_exact_placeholder_home(seg_full):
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
                if seg in KNOWN_DOC_FAKE_SECRETS:
                    continue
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


def scan_target(target, words_path="", scan_zips=True, git_commits=0, skip_gitignored=False):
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
    ignored_rel = set()
    if skip_gitignored and os.path.isdir(target) and os.path.isdir(os.path.join(target, ".git")):
        try:
            r_ig = subprocess.run(
                ["git", "-C", target, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"],
                capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r_ig.returncode != 0:
                err_txt = r_ig.stderr.decode("utf-8", errors="replace").strip()
                errors.append(f"GIT_IGNORE: git ls-files 失败 (rc={r_ig.returncode}): {err_txt}")
            else:
                for raw_p in r_ig.stdout.split(b"\x00"):
                    if raw_p:
                        rel_p = raw_p.decode("utf-8", errors="replace")
                        ignored_rel.add(os.path.normcase(os.path.normpath(rel_p)))
        except Exception as exc:
            errors.append(f"GIT_IGNORE: 执行异常 ({exc})")

    def handle_forbidden_binary(rel_name):
        nonlocal scanned
        scanned += 1
        findings.append((rel_name, [(1, "禁止外发的密钥容器或本地数据库文件", os.path.basename(rel_name))]))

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

    def handle_zip(fp, rel_name):
        try:
            with zipfile.ZipFile(fp, "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_ZIP_MEMBERS:
                    errors.append(f"{rel_name}: zip 条目数 ({len(infos)}) 超过上限 {MAX_ZIP_MEMBERS}")
                    return
                total_uncomp = 0
                matched_scannable = 0
                for info in sorted(infos, key=lambda i: i.filename):
                    name = info.filename
                    if not _is_safe_zip_member_name(name):
                        errors.append(f"{rel_name}: zip 含非法/越界路径条目: {name}")
                        continue
                    if (info.external_attr >> 16) & 0o170000 == 0o120000:
                        errors.append(f"{rel_name}: zip 含符号链接条目（拒绝放行）: {name}")
                        continue
                    if name.endswith("/"):
                        continue
                    if info.flag_bits & 0x1:
                        errors.append(f"{rel_name}: zip 含加密条目无法扫描: {name}")
                        continue
                    if name.lower().endswith(".zip"):
                        errors.append(f"{rel_name}: zip 含嵌套压缩包未展开: {name}")
                        continue
                    if info.file_size > MAX_ZIP_MEMBER_BYTES:
                        errors.append(f"{rel_name}: zip 条目过大 ({info.file_size} B): {name}")
                        continue
                    if info.compress_size > 0 and info.file_size > 1024 * 1024 and (info.file_size / info.compress_size) > MAX_ZIP_RATIO:
                        errors.append(f"{rel_name}: zip 条目压缩比异常（疑似炸弹）: {name}")
                        continue
                    total_uncomp += info.file_size
                    if total_uncomp > MAX_ZIP_TOTAL_BYTES:
                        errors.append(f"{rel_name}: zip 解压总大小超过上限 {MAX_ZIP_TOTAL_BYTES} B")
                        return
                    if name.lower().endswith(FORBIDDEN_BINARY_EXT):
                        matched_scannable += 1
                        handle_forbidden_binary(f"{rel_name}::{name}")
                        continue
                    if not _is_scannable_name(name):
                        continue
                    matched_scannable += 1
                    with zf.open(info, "r") as zfh:
                        data = zfh.read(MAX_ZIP_MEMBER_BYTES + 1)
                    if len(data) > MAX_ZIP_MEMBER_BYTES:
                        errors.append(f"{rel_name}: zip 实际解压内容超限: {name}")
                        continue
                    handle_bytes(data, f"{rel_name}::{name}")
                if matched_scannable == 0 and not errors:
                    errors.append(f"{rel_name}: zip 内无匹配文本文件")
        except Exception as exc:
            errors.append(f"{rel_name}: 读取 zip 失败 ({exc})")

    def handle_file(fp, rel_name):
        if fp.lower().endswith(FORBIDDEN_BINARY_EXT):
            handle_forbidden_binary(rel_name)
            return
        if scan_zips and fp.lower().endswith(".zip"):
            handle_zip(fp, rel_name)
            return
        try:
            fsize = os.path.getsize(fp)
            if fsize > MAX_FILE_BYTES:
                errors.append(f"{rel_name}: 文件过大 ({fsize} B > {MAX_FILE_BYTES} B)")
                return
            with open(fp, "rb") as f:
                raw = f.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                errors.append(f"{rel_name}: 文件读取超限")
                return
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
                if (
                    _is_scannable_name(fn)
                    or fn.lower().endswith(FORBIDDEN_BINARY_EXT)
                    or (scan_zips and fn.lower().endswith(".zip"))
                ):
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, target)
                    if ignored_rel and os.path.normcase(os.path.normpath(rel)) in ignored_rel:
                        continue
                    handle_file(fp, rel)

    if git_commits > 0 and os.path.isdir(os.path.join(target, ".git")):
        try:
            r = subprocess.run(
                ["git", "-C", target, "log", "-p", "-n", str(git_commits)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode != 0:
                errors.append(f"GIT_HISTORY: git log 失败 (rc={r.returncode}): {(r.stderr or r.stdout).strip()}")
            else:
                scanned += 1
                label, hits = _scan_text(r.stdout or "", words, "GIT_HISTORY")
                if hits:
                    findings.append((label, hits))
        except Exception as exc:
            errors.append(f"GIT_HISTORY: 执行异常 ({exc})")

    if errors or scanned == 0:
        reason = "存在不可读/解码失败/超限或危险条目" if errors else "未匹配到任何可扫描文件"
        return "INCOMPLETE", {"reason": reason, "scanned": scanned, "findings": findings, "errors": errors}
    if findings:
        return "FINDINGS", {"reason": f"命中 {sum(len(h) for _, h in findings)} 处", "scanned": scanned, "findings": findings, "errors": []}
    return "CLEAN", {"reason": "0 命中", "scanned": scanned, "findings": [], "errors": []}


def main():
    parser = argparse.ArgumentParser(description="fail-closed 三态脱敏门禁")
    parser.add_argument("target", help="待扫描目录、文件或 .zip 压缩包")
    parser.add_argument("--words", default="", help="可选外部敏感词表路径")
    parser.add_argument("--no-zip", action="store_true", help="跳过 .zip 包内扫描")
    parser.add_argument("--git-commits", type=int, default=0, help="附加扫描最近 N 个 Git 提交补丁历史")
    parser.add_argument("--skip-gitignored", action="store_true", help="扫描 Git 工作树目录时跳过被 ignore/exclude 的未跟踪私有文件（zip 包内保持零豁免）")
    args = parser.parse_args()

    status, info = scan_target(
        args.target,
        words_path=args.words,
        scan_zips=not args.no_zip,
        git_commits=args.git_commits,
        skip_gitignored=args.skip_gitignored,
    )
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
