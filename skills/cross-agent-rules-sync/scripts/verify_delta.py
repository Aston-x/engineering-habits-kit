#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立增量校验器（verify_delta.py）。

定位：
  - 可被主力宿主 Stop 薄 Hook 或 Git pre-commit 调用；绝不自动删改用户文件。
  - 仅检查传入文件清单或 Git 工作区/暂存区变更文件，避免无关旧问题阻断本轮修改。
  - 支持 --state-file 与 --max-blocks（默认 3）熔断机制：连续阻断达到阈值后放行并打印诊断。

退出码：0=通过或已熔断放行；1=存在阻断问题；2=参数或运行异常。
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _git_changed_files(repo_root: Path, staged_only: bool):
    args = ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR"]
    if staged_only:
        args.append("--cached")
    else:
        args.append("HEAD")
    r = subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode != 0:
        return None, (r.stderr or r.stdout).strip()
    return [repo_root / ln.strip() for ln in r.stdout.splitlines() if ln.strip()], None


def _check_file(path: Path):
    issues = []
    if not path.is_file():
        return issues
    ext = path.suffix.lower()
    if ext not in (".md", ".py", ".json", ".txt", ".sh", ".bat", ".cmd", ".ps1", ".mjs", ".js", ".ts", ".yml", ".yaml", ".toml"):
        return issues

    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [f"{path.name}: 不可读 ({exc})"]

    if b"\x00" in raw:
        issues.append(f"{path}: 含 NUL 字节")
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    has_crlf = b"\r\n" in raw
    bare_lf = b"\n" in raw.replace(b"\r\n", b"")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return [f"{path}: UTF-8 解码失败 ({exc})"]
    if "\ufffd" in text:
        issues.append(f"{path}: 含 U+FFFD 替换坏字符")

    if ext in (".bat", ".cmd"):
        if has_bom:
            issues.append(f"{path}: 批处理不应带 UTF-8 BOM")
        if bare_lf:
            issues.append(f"{path}: 批处理存在裸 LF（须纯 CRLF）")
    elif ext == ".ps1":
        has_non_ascii = any(ord(c) > 127 for c in text)
        if has_non_ascii and not has_bom:
            issues.append(f"{path}: 含非 ASCII 的 .ps1 缺少 UTF-8 BOM")
        if bare_lf:
            issues.append(f"{path}: .ps1 存在裸 LF（须纯 CRLF）")
    elif ext == ".sh":
        if has_bom:
            issues.append(f"{path}: .sh 不应带 UTF-8 BOM")
        if has_crlf:
            issues.append(f"{path}: .sh 含 CRLF（须纯 LF）")
    elif ext in (".md", ".py", ".json", ".mjs", ".js", ".ts", ".yml", ".yaml", ".toml"):
        if has_bom:
            issues.append(f"{path}: 不应带 UTF-8 BOM")
        if has_crlf:
            issues.append(f"{path}: 含 CRLF（须纯 LF）")

    if ext == ".py":
        try:
            compile(text, str(path), "exec")
        except SyntaxError as exc:
            issues.append(f"{path}:{exc.lineno}: Python 语法错误 ({exc.msg})")
    elif ext == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            issues.append(f"{path}:{exc.lineno}: JSON 解析失败 ({exc.msg})")
    return issues


def _update_breaker(state_file: Path, blocked: bool, max_blocks: int):
    count = 0
    if state_file.is_file():
        try:
            count = int(json.loads(state_file.read_text(encoding="utf-8")).get("consecutive_blocks", 0))
        except Exception:
            count = 0
    if blocked:
        count += 1
        tripped = count >= max_blocks
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"consecutive_blocks": 0 if tripped else count}), encoding="utf-8")
        return count, tripped
    if state_file.is_file():
        try:
            state_file.unlink()
        except OSError:
            pass
    return 0, False


def main():
    parser = argparse.ArgumentParser(description="增量变更校验器（带连续阻断熔断）")
    parser.add_argument("--root", default=".", help="仓库根目录")
    parser.add_argument("--staged", action="store_true", help="仅校验 Git 暂存区变更")
    parser.add_argument("--files", nargs="*", default=None, help="显式指定待检查文件列表")
    parser.add_argument("--state-file", default="", help="熔断计数状态文件路径")
    parser.add_argument("--max-blocks", type=int, default=3, help="连续阻断达到该次数后熔断放行")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if args.files is not None:
        files = [Path(f) if os.path.isabs(f) else (root / f) for f in args.files]
    else:
        files, err = _git_changed_files(root, staged_only=args.staged)
        if err is not None:
            print(f"[INCOMPLETE] 读取 Git 变更失败: {err}")
            return 2

    all_issues = []
    for fp in files:
        all_issues.extend(_check_file(fp))

    if not all_issues:
        if args.state_file:
            _update_breaker(Path(args.state_file), False, args.max_blocks)
        print(f"[已确认] 增量校验通过（检查 {len(files)} 个文件，问题 0 条）")
        return 0

    if args.state_file:
        cnt, tripped = _update_breaker(Path(args.state_file), True, args.max_blocks)
        if tripped:
            print(f"[熔断放行] 已连续阻断 {cnt} 次（阈值 {args.max_blocks}），转为诊断报告并放行：")
            for msg in all_issues[:20]:
                print("  - " + msg)
            return 0
        print(f"[阻断 {cnt}/{args.max_blocks}] 增量校验发现 {len(all_issues)} 项问题：")
    else:
        print(f"[已失败] 增量校验发现 {len(all_issues)} 项问题：")

    for msg in all_issues[:20]:
        print("  - " + msg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
