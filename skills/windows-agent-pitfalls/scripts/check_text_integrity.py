#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_text_integrity.py —— Windows 文本与脚本安全自检工具（零第三方依赖）

校验内容：
  1. .py 文件：使用 utf-8-sig 读取并通过内置 compile() 检查语法完整性（防静默丢字符）。
  2. 文本类文件 (.md/.txt/.json/.toml/.yaml/.yml/.csv/.py)：
     - 检查是否含有异常控制字符（ord(c) < 32 且非 \\r/\\n/\\t，防 \\0 变 NUL 字节）。
     - 检查是否含有损坏替换字符 U+FFFD。
  3. 脚本编码与行尾规范：
     - .bat / .cmd：检查是否全为 CRLF；若含非 ASCII 字节，提示须配 chcp 65001 或 chcp 936。
     - .ps1：若含非 ASCII 字符，检查是否带有 UTF-8 BOM（防 PowerShell 5.1 解析整文件失效）。
     - .sh：检查是否含 CRLF（\\r\\n 会导致 Linux/macOS 下执行报 ^M 错误）。

用法：
  python check_text_integrity.py <目录或文件>
"""

import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TEXT_EXT = (".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".csv", ".py", ".bat", ".cmd", ".ps1", ".sh", ".mjs", ".js", ".ts", ".html", ".css", ".svg")
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "_backup", "release"}


def check_file(path):
    issues = []
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as exc:
        return [f"无法读取文件: {exc}"]

    if b"\x00" in raw and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        issues.append("包含 NUL(\\x00) 字节（可能导致文本被判定为二进制或截断）")

    has_utf8_bom = raw.startswith(b"\xef\xbb\xbf")
    has_crlf = b"\r\n" in raw
    has_lf_only = b"\n" in raw.replace(b"\r\n", b"")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        if ext in (".bat", ".cmd"):
            # 允许刻意使用 GBK (cp936) 且首行配 chcp 936 的批处理
            try:
                gbk_text = raw.decode("gbk")
                if "chcp 936" not in gbk_text.lower():
                    issues.append("非 UTF-8 的批处理未声明 chcp 936，易在不同代码页乱码")
                if has_lf_only:
                    issues.append("批处理文件存在裸 LF 换行（必须全为 CRLF）")
                return issues
            except UnicodeDecodeError:
                pass
        return [f"UTF-8 解码失败: {exc}"]

    if "\ufffd" in text:
        for i, line in enumerate(text.splitlines(), 1):
            if "\ufffd" in line:
                issues.append(f"第 {i} 行包含替换坏字符 U+FFFD")
                break

    for i, line in enumerate(text.splitlines(), 1):
        for ch in line:
            code = ord(ch)
            if code < 32 and ch not in ("\t",):
                issues.append(f"第 {i} 行存在异常控制字符 (0x{code:02X})")
                break

    if ext == ".py":
        try:
            compile(text, path, "exec")
        except SyntaxError as exc:
            issues.append(f"Python 语法编译失败 (第 {exc.lineno} 行): {exc.msg}")

    elif ext in (".bat", ".cmd"):
        if has_lf_only:
            issues.append("批处理存在裸 LF 换行（可能导致 goto/call/括号块异常，应统一为 CRLF）")
        has_non_ascii = any(ord(c) > 127 for c in text)
        if has_non_ascii and "chcp 65001" not in text.lower() and "chcp 936" not in text.lower():
            issues.append("含非 ASCII 字符的批处理未声明 chcp 65001（或改纯 ASCII + CRLF）")

    elif ext == ".ps1":
        has_non_ascii = any(ord(c) > 127 for c in text)
        if has_non_ascii and not has_utf8_bom:
            issues.append("含非 ASCII 字符的 .ps1 缺少 UTF-8 BOM（PowerShell 5.1 下会报语法终止错误）")
        if has_lf_only:
            issues.append(".ps1 脚本存在裸 LF 换行（应统一为 CRLF 保持 Windows 仓库规范一致）")

    elif ext == ".sh":
        if has_crlf:
            issues.append(".sh 脚本包含 CRLF（在 Linux/macOS 下执行会报 ^M 解释器错误，应统一为 LF）")

    return issues


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "."
    if not os.path.exists(target):
        print(f"[错误] 路径不存在: {target}")
        return 2

    files = []
    if os.path.isfile(target):
        files = [target]
    else:
        for root, dirs, fnames in os.walk(target):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in fnames:
                if fn.lower().endswith(TEXT_EXT):
                    files.append(os.path.join(root, fn))

    files.sort()
    failed = 0
    for fp in files:
        issues = check_file(fp)
        if issues:
            failed += 1
            rel = os.path.relpath(fp, target) if os.path.isdir(target) else fp
            print(f"[异常] {rel}")
            for msg in issues:
                print(f"    - {msg}")

    print(f"\n扫描完成: 共检查 {len(files)} 个文件, 发现异常 {failed} 个。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
