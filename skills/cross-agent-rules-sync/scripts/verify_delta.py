#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立增量校验器（verify_delta.py · v2.0.1）。

定位：
  - 可被主力宿主 Stop 薄 Hook 或 Git pre-commit 调用；绝不自动删改用户文件。
  - 仅检查传入文件清单或 Git 工作区/暂存区变更文件，避免无关旧问题阻断本轮修改。
  - 三次熔断铁律：连续失败达到 --max-blocks（默认 3）时立即写入持久 halted 锁存状态、
    停止自动重试并转入人工判断（绝不清零计数，绝不返回 0 放行）。
    人工排查完毕后，需显式传入 --reset-breaker 解除锁存。

退出码：
  0 = 校验通过（或仅执行 --reset-breaker 重置完成）
  1 = 存在阻断问题（未达熔断阈值）
  2 = 参数或运行异常
  3 = 已触发三次熔断，停止重试并转入人工判断
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_ERROR = 2
EXIT_HALTED = 3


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


def _load_state(state_file: Path):
    if not state_file.is_file():
        return {"consecutive_blocks": 0, "halted": False, "last_issues": []}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "consecutive_blocks": int(data.get("consecutive_blocks", 0) or 0),
                "halted": bool(data.get("halted", False)),
                "last_issues": list(data.get("last_issues", []))[:20],
            }
    except Exception:
        pass
    return {"consecutive_blocks": 0, "halted": False, "last_issues": []}


def _write_state(state_file: Path, payload: dict):
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(state_file.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, state_file)


def _update_breaker(state_file: Path, blocked: bool, max_blocks: int, issues=None):
    st = _load_state(state_file)
    if blocked:
        count = st["consecutive_blocks"] + 1
        halted = count >= max_blocks
        _write_state(state_file, {
            "consecutive_blocks": count,
            "halted": halted,
            "max_blocks": max_blocks,
            "last_issues": list(issues or [])[:20],
        })
        return count, halted
    if state_file.is_file():
        try:
            state_file.unlink()
        except OSError:
            pass
    return 0, False


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.0.1 增量变更校验器（三次熔断停止转人工）")
    parser.add_argument("--root", default=".", help="仓库根目录")
    parser.add_argument("--staged", action="store_true", help="仅校验 Git 暂存区变更")
    parser.add_argument("--files", nargs="*", default=None, help="显式指定待检查文件列表")
    parser.add_argument("--state-file", default="", help="熔断计数状态文件路径")
    parser.add_argument("--max-blocks", type=int, default=3, help="连续阻断达到该次数后停止重试并转入人工判断")
    parser.add_argument("--reset-breaker", action="store_true", help="人工排查后显式解除熔断锁存状态")
    args = parser.parse_args()

    if args.max_blocks < 1:
        print("[INCOMPLETE] --max-blocks 必须 >= 1")
        return EXIT_ERROR

    state_path = Path(args.state_file) if args.state_file else None
    if args.reset_breaker and state_path:
        if state_path.is_file():
            try:
                state_path.unlink()
            except OSError as exc:
                print(f"[INCOMPLETE] 无法删除熔断状态文件: {exc}")
                return EXIT_ERROR
        print("[已确认] 已解除熔断锁存状态。")
        if args.files is None and not args.staged:
            return EXIT_OK

    if state_path and not args.reset_breaker:
        cur_state = _load_state(state_path)
        if cur_state["halted"]:
            print(f"[熔断停止·转人工] 已处于锁定状态（连续失败 {cur_state['consecutive_blocks']} 次），禁止继续自动重试。")
            print("请人工排查根因后，显式传入 --reset-breaker 解锁再重新校验。")
            for msg in cur_state["last_issues"][:20]:
                print("  - " + str(msg))
            return EXIT_HALTED

    root = Path(args.root).resolve()
    if args.files is not None:
        files = [Path(f) if os.path.isabs(f) else (root / f) for f in args.files]
    else:
        files, err = _git_changed_files(root, staged_only=args.staged)
        if err is not None:
            print(f"[INCOMPLETE] 读取 Git 变更失败: {err}")
            return EXIT_ERROR

    all_issues = []
    for fp in files:
        all_issues.extend(_check_file(fp))

    if not all_issues:
        if state_path:
            _update_breaker(state_path, False, args.max_blocks)
        print(f"[已确认] 增量校验通过（检查 {len(files)} 个文件，问题 0 条）")
        return EXIT_OK

    if state_path:
        cnt, halted = _update_breaker(state_path, True, args.max_blocks, issues=all_issues)
        if halted:
            print(f"[熔断停止·转人工] 已连续失败 {cnt}/{args.max_blocks} 次，停止自动重试并转入人工判断（绝不自动放行）：")
            for msg in all_issues[:20]:
                print("  - " + msg)
            print("人工确认处理后，请使用 --reset-breaker 解锁并重新校验。")
            return EXIT_HALTED
        print(f"[阻断 {cnt}/{args.max_blocks}] 增量校验发现 {len(all_issues)} 项问题：")
    else:
        print(f"[已失败] 增量校验发现 {len(all_issues)} 项问题：")

    for msg in all_issues[:20]:
        print("  - " + msg)
    return EXIT_BLOCKED


if __name__ == "__main__":
    sys.exit(main())
