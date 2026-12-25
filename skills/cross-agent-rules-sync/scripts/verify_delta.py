#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立增量校验器（verify_delta.py · v2.1.2）。

定位：
  - 可被主力宿主 Stop 薄 Hook 或 Git pre-commit 调用；绝不自动删改用户文件。
  - 仅检查传入文件清单或 Git 工作区/暂存区变更文件，避免无关旧问题阻断本轮修改。
  - 三次熔断铁律（fail-closed）：
    1. 连续失败达到 --max-blocks（默认 3）时写入持久 halted: true 锁存状态、
       停止自动重试并转入人工判断（绝不清零计数，绝不返回 0 放行）。
    2. 状态文件存在但损坏/不可读/字段非法时，绝不静默清零放行，一律返回 exit 3 锁存转人工。
    3. 只要状态文件中 halted=true 或 consecutive_blocks >= max_blocks，后续自动调用直接拒跑返回 exit 3。
    4. 人工排查完毕后，须显式传入 --reset-breaker（必须同时提供 --state-file）解除锁存。

退出码：
  0 = 校验通过（或仅执行 --reset-breaker 重置完成）
  1 = 存在阻断问题（未达熔断阈值）
  2 = 参数或运行异常
  3 = 已触发三次熔断（或状态文件损坏），停止重试并转入人工判断
"""

import argparse
import json
import os
import re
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
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if staged_only:
        r = subprocess.run(
            ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR", "--cached"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags,
        )
        if r.returncode != 0:
            return None, (r.stderr or r.stdout).strip()
        return [repo_root / ln.strip() for ln in r.stdout.splitlines() if ln.strip()], None

    has_head = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD"],
        capture_output=True, text=True, timeout=5, creationflags=flags,
    ).returncode == 0
    diff_cmd = ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR", "HEAD" if has_head else "--cached"]
    r1 = subprocess.run(diff_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags)
    if r1.returncode != 0:
        return None, (r1.stderr or r1.stdout).strip()
    r2 = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags,
    )
    if r2.returncode != 0:
        return None, (r2.stderr or r2.stdout).strip()
    seen, out = set(), []
    for ln in (r1.stdout.splitlines() + r2.stdout.splitlines()):
        s = ln.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(repo_root / s)
    return out, None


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
        if ext in (".bat", ".cmd"):
            try:
                gbk_text = raw.decode("gbk")
                if "chcp 936" not in gbk_text.lower():
                    issues.append(f"{path}: 非 UTF-8 批处理未声明 chcp 936")
                if bare_lf:
                    issues.append(f"{path}: 批处理存在裸 LF（须纯 CRLF）")
                return issues
            except UnicodeDecodeError:
                pass
        return [f"{path}: UTF-8 解码失败 ({exc})"]
    if "\ufffd" in text:
        issues.append(f"{path}: 含 U+FFFD 替换坏字符")

    if ext in (".bat", ".cmd"):
        if bare_lf:
            issues.append(f"{path}: 批处理存在裸 LF（须纯 CRLF）")
        has_non_ascii = any(ord(c) > 127 for c in text)
        if has_non_ascii and "chcp 65001" not in text.lower() and "chcp 936" not in text.lower():
            issues.append(f"{path}: 含非 ASCII 的批处理未声明 chcp 65001")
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
    elif ext in (".md", ".py", ".json", ".txt", ".mjs", ".js", ".ts", ".yml", ".yaml", ".toml"):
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


def _issue_signatures(issues):
    sigs = set()
    for msg in (issues or []):
        s = str(msg).strip()
        if not s:
            continue
        # 保留 Windows 盘符前缀，在盘符后的首个冒号处提取文件路径签名
        m = re.match(r"^([A-Za-z]:[\\/][^:]+|[^:]+):", s)
        sigs.add(m.group(1).strip() if m else s)
    return sorted(sigs)


def _load_state(state_file: Path):
    """读取熔断状态文件（fail-closed：文件损坏或结构异常一律视为 halted=True）。"""
    if not state_file.exists():
        return {"consecutive_blocks": 0, "halted": False, "last_issues": [], "last_sigs": [], "corrupt": False}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "consecutive_blocks": 0,
            "halted": True,
            "last_issues": [f"熔断状态文件不可读或 JSON 损坏 ({state_file}: {exc})"],
            "last_sigs": [],
            "corrupt": True,
        }
    if not isinstance(data, dict):
        return {
            "consecutive_blocks": 0,
            "halted": True,
            "last_issues": [f"熔断状态文件顶层非 JSON 对象: {state_file}"],
            "last_sigs": [],
            "corrupt": True,
        }
    raw_cnt = data.get("consecutive_blocks", 0)
    if isinstance(raw_cnt, bool) or not isinstance(raw_cnt, int) or raw_cnt < 0:
        return {
            "consecutive_blocks": 0,
            "halted": True,
            "last_issues": [f"熔断状态文件 consecutive_blocks 非法: {raw_cnt!r}"],
            "last_sigs": [],
            "corrupt": True,
        }
    raw_issues = data.get("last_issues", [])
    if not isinstance(raw_issues, list):
        raw_issues = [str(raw_issues)]
    raw_sigs = data.get("last_sigs", [])
    if not isinstance(raw_sigs, list):
        raw_sigs = []
    return {
        "consecutive_blocks": raw_cnt,
        "halted": bool(data.get("halted", False)),
        "last_issues": [str(x) for x in raw_issues[:20]],
        "last_sigs": [str(x) for x in raw_sigs[:20]],
        "corrupt": False,
    }


def _write_state(state_file: Path, payload: dict):
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(state_file.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, state_file)


def _update_breaker(state_file: Path, blocked: bool, max_blocks: int, issues=None):
    st = _load_state(state_file)
    if st["halted"] or st["corrupt"]:
        return st["consecutive_blocks"], True, st["last_issues"]
    if blocked:
        cur_sigs = _issue_signatures(issues)
        prev_sigs = set(st.get("last_sigs", []))
        if prev_sigs and cur_sigs and prev_sigs.isdisjoint(cur_sigs):
            count = 1
        else:
            count = st["consecutive_blocks"] + 1
        halted = count >= max_blocks
        last_issues = list(issues or [])[:20]
        _write_state(state_file, {
            "consecutive_blocks": count,
            "halted": halted,
            "max_blocks": max_blocks,
            "last_sigs": cur_sigs[:20],
            "last_issues": last_issues,
        })
        return count, halted, last_issues
    if state_file.is_file():
        state_file.unlink()
    return 0, False, []


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.1.2 增量变更校验器（三次熔断停止转人工）")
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
    if args.reset_breaker:
        if not state_path:
            print("[INCOMPLETE] --reset-breaker 必须配合 --state-file 使用")
            return EXIT_ERROR
        if state_path.exists():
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
        if cur_state["halted"] or cur_state["consecutive_blocks"] >= args.max_blocks:
            print(f"[熔断停止·转人工] 已处于锁定状态（连续失败 {cur_state['consecutive_blocks']}/{args.max_blocks} 次，corrupt={cur_state['corrupt']}），禁止继续自动重试。")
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
            try:
                _, halted, _ = _update_breaker(state_path, False, args.max_blocks)
                if halted:
                    print("[熔断停止·转人工] 状态文件已锁存，禁止自动清除。")
                    return EXIT_HALTED
            except OSError as exc:
                print(f"[INCOMPLETE] 清理熔断状态文件失败: {exc}")
                return EXIT_ERROR
        print(f"[已确认] 增量校验通过（检查 {len(files)} 个文件，问题 0 条）")
        return EXIT_OK

    if state_path:
        try:
            cnt, halted, lock_issues = _update_breaker(state_path, True, args.max_blocks, issues=all_issues)
        except OSError as exc:
            print(f"[INCOMPLETE] 写入熔断状态文件失败: {exc}")
            return EXIT_ERROR
        if halted:
            print(f"[熔断停止·转人工] 已连续失败 {cnt}/{args.max_blocks} 次，停止自动重试并转入人工判断（绝不自动放行）：")
            for msg in (lock_issues or all_issues)[:20]:
                print("  - " + str(msg))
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
