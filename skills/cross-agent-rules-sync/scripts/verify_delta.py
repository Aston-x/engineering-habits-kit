#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立增量校验器（verify_delta.py · v2.1.3）。

定位：
  - 跨宿主纯 CLI / Git 增量校验工具（不绑定特定宿主插件），绝不自动删改用户文件。
  - 仅检查传入文件清单或 Git 工作区/暂存区变更文件，避免无关旧问题阻断本轮修改。
  - 支持会话基线快照（--save-baseline / --baseline，fail-closed）：过滤会话前既有脏改，
    仅校验本轮新增或被改动的文件；基线缺失或损坏一律返回 exit 2 拒绝放行。
  - 支持新增行空壳与敷衍占位门禁（--check-stubs）：仅作用于 git diff 新增行（未跟踪新文件
    视为全新增）；Python AST 仅拦截空壳函数体（仅 pass / ... / raise NotImplementedError
    或仅 docstring），豁免类型注解中的合法 ...、@overload/@abstractmethod、Protocol/ABC 接口
    以及带单号的正常 TODO(#123) / TODO(ISSUE-42)。
  - 三次熔断铁律（fail-closed）：
    1. 连续失败达到 --max-blocks（默认 3）时写入持久 halted: true 锁存状态、
       停止自动重试并转入人工判断（绝不清零计数，绝不返回 0 放行）。
    2. 状态文件存在但损坏/不可读/字段非法时，绝不静默清零放行，一律返回 exit 3 锁存转人工。
    3. 只要状态文件中 halted=true 或 consecutive_blocks >= max_blocks，后续自动调用直接拒跑返回 exit 3。
    4. 人工排查完毕后，须显式传入 --reset-breaker（必须同时提供 --state-file）解除锁存。

退出码：
  0 = 校验通过（或 --save-baseline / --reset-breaker 执行完成）
  1 = 存在阻断问题（未达熔断阈值）
  2 = 参数、Git 读取、基线缺失/损坏或运行异常
  3 = 已触发三次熔断（或状态文件损坏），停止重试并转入人工判断
"""

import argparse
import ast
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tokenize
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_ERROR = 2
EXIT_HALTED = 3

DIFF_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
CODE_STUB_EXTS = {".py", ".js", ".ts", ".mjs", ".sh", ".ps1", ".bat", ".cmd"}
LINE_COMMENT_RE = re.compile(r"^\s*(?:#|//|rem\s+)(.*)$", re.IGNORECASE)
UNTRACKED_TODO_RE = re.compile(r"\b(?:TODO|FIXME|XXX)\b", re.IGNORECASE)
TRACKED_TODO_RE = re.compile(r"\b(?:TODO|FIXME|XXX)\s*\(\s*(?:#\d+|[A-Za-z][A-Za-z0-9_-]*-\d+)\s*\)", re.IGNORECASE)
ZH_LAZY_RE = re.compile(r"此处省略|其余类似|待实现|略去具体实现")
ABSTRACT_DECORATORS = {"overload", "abstractmethod"}
PROTOCOL_BASES = {"Protocol", "ABC", "ABCMeta"}


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _rel_key(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _is_git_repo(repo_root: Path) -> bool:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        )
        return r.returncode == 0 and r.stdout.strip().lower() == "true"
    except Exception:
        return False


def _git_head_sha(repo_root: Path) -> str:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _git_untracked_set(repo_root: Path):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git ls-files 执行失败: {exc}"
    if r.returncode != 0:
        return None, (r.stderr or r.stdout).strip()
    out = set()
    for ln in r.stdout.splitlines():
        s = ln.strip()
        if s:
            out.add(s.replace("\\", "/"))
    return out, None


def _git_changed_files(repo_root: Path, staged_only: bool):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if staged_only:
        try:
            r = subprocess.run(
                ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR", "--cached"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"git diff --cached 执行失败: {exc}"
        if r.returncode != 0:
            return None, (r.stderr or r.stdout).strip()
        return [repo_root / ln.strip() for ln in r.stdout.splitlines() if ln.strip()], None

    has_head = bool(_git_head_sha(repo_root))
    diff_cmd = ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR", "HEAD" if has_head else "--cached"]
    try:
        r1 = subprocess.run(diff_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git diff 执行失败: {exc}"
    if r1.returncode != 0:
        return None, (r1.stderr or r1.stdout).strip()
    try:
        r2 = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git ls-files 执行失败: {exc}"
    if r2.returncode != 0:
        return None, (r2.stderr or r2.stdout).strip()
    seen, out = set(), []
    for ln in (r1.stdout.splitlines() + r2.stdout.splitlines()):
        s = ln.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(repo_root / s)
    return out, None


def _all_file_lines(path: Path):
    try:
        line_count = len(path.read_text(encoding="utf-8-sig", errors="replace").splitlines())
        return set(range(1, line_count + 1)), None
    except OSError as exc:
        return None, f"读取文件行号失败 ({path}): {exc}"


def _git_added_lines(repo_root: Path, path: Path, staged_only: bool, untracked_rel: set):
    """获取文件在当前 git diff 中的新增行号集合（1-based）；未跟踪/仓外显式文件视为全行新增，异常时 fail-closed 返回错误。"""
    if not path.is_file():
        return None, f"目标文件不存在或非普通文件: {path}"
    try:
        rel_posix = path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return _all_file_lines(path)

    if (not staged_only) and (rel_posix in untracked_rel):
        return _all_file_lines(path)

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if staged_only:
        cmd = ["git", "-C", str(repo_root), "diff", "-U0", "--no-color", "--cached", "--", rel_posix]
    else:
        has_head = bool(_git_head_sha(repo_root))
        ref = "HEAD" if has_head else "--cached"
        cmd = ["git", "-C", str(repo_root), "diff", "-U0", "--no-color", ref, "--", rel_posix]

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"读取 git diff 新增行失败 ({rel_posix}): {exc}"
    if r.returncode != 0:
        return None, f"git diff 新增行返回非零退出码 ({rel_posix}): {(r.stderr or r.stdout).strip()}"

    added = set()
    cur_line = 0
    in_hunk = False
    for ln in r.stdout.splitlines():
        m = DIFF_HUNK_RE.match(ln)
        if m:
            cur_line = int(m.group(1))
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if ln.startswith("+++") or ln.startswith("---"):
            continue
        if ln.startswith("+"):
            added.add(cur_line)
            cur_line += 1
        elif ln.startswith(" "):
            cur_line += 1
        elif ln.startswith("\\"):
            continue
    return added, None


def _save_baseline(baseline_path: Path, repo_root: Path, staged_only: bool):
    files, err = _git_changed_files(repo_root, staged_only=staged_only)
    if err is not None:
        return None, f"读取 Git 变更失败: {err}"
    snap_files = {}
    for fp in files:
        if not fp.is_file():
            continue
        try:
            raw = fp.read_bytes()
        except OSError as exc:
            return None, f"读取基线文件失败 ({fp}): {exc}"
        rel = _rel_key(fp, repo_root)
        snap_files[rel] = {"sha256": _sha256_bytes(raw), "size": len(raw)}
    payload = {
        "version": 1,
        "head": _git_head_sha(repo_root),
        "staged_only": bool(staged_only),
        "files": snap_files,
    }
    try:
        _write_state(baseline_path, payload)
    except OSError as exc:
        return None, f"写入基线快照失败 ({baseline_path}): {exc}"
    return payload, None


def _load_baseline(baseline_path: Path):
    """fail-closed 读取会话基线快照：缺失、不可读、非 JSON 对象或字段非法一律报错阻断。"""
    if not baseline_path.is_file():
        return None, f"会话基线快照不存在: {baseline_path}"
    try:
        data = json.loads(baseline_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"会话基线快照 JSON 解析失败 ({baseline_path}: {exc})"
    if not isinstance(data, dict):
        return None, f"会话基线快照顶层非 JSON 对象: {baseline_path}"
    if data.get("version") != 1:
        return None, f"会话基线快照 version 非法: {data.get('version')!r}"
    raw_files = data.get("files")
    if not isinstance(raw_files, dict):
        return None, f"会话基线快照 files 字段非法: {baseline_path}"
    norm_files = {}
    for k, v in raw_files.items():
        if not isinstance(k, str) or not k.strip() or not isinstance(v, dict):
            return None, f"会话基线快照条目格式非法: {k!r}"
        sha = v.get("sha256")
        if not isinstance(sha, str) or not HEX64_RE.match(sha):
            return None, f"会话基线快照条目 sha256 非法: {k!r}"
        norm_files[k.replace("\\", "/")] = sha.lower()
    return norm_files, None


def _filter_by_baseline(files: list, repo_root: Path, baseline_files: dict):
    kept = []
    skipped = 0
    for fp in files:
        if not fp.is_file():
            kept.append(fp)
            continue
        rel = _rel_key(fp, repo_root)
        base_sha = baseline_files.get(rel)
        if base_sha is not None:
            try:
                cur_sha = _sha256_bytes(fp.read_bytes()).lower()
                if cur_sha == base_sha:
                    skipped += 1
                    continue
            except OSError:
                pass
        kept.append(fp)
    return kept, skipped


def _decorator_name(dec: ast.AST) -> str:
    if isinstance(dec, ast.Name):
        return dec.id
    if isinstance(dec, ast.Attribute):
        return dec.attr
    if isinstance(dec, ast.Call):
        return _decorator_name(dec.func)
    return ""


def _class_is_protocol_or_abc(cls_node: ast.ClassDef) -> bool:
    for base in cls_node.bases:
        if isinstance(base, ast.Name) and base.id in PROTOCOL_BASES:
            return True
        if isinstance(base, ast.Attribute) and base.attr in PROTOCOL_BASES:
            return True
        if isinstance(base, ast.Subscript):
            v = base.value
            if (isinstance(v, ast.Name) and v.id in PROTOCOL_BASES) or (
                isinstance(v, ast.Attribute) and v.attr in PROTOCOL_BASES
            ):
                return True
    for kw in cls_node.keywords:
        if kw.arg == "metaclass":
            v = kw.value
            if (isinstance(v, ast.Name) and v.id in PROTOCOL_BASES) or (
                isinstance(v, ast.Attribute) and v.attr in PROTOCOL_BASES
            ):
                return True
    return False


def _is_not_implemented_raise(stmt: ast.AST) -> bool:
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc
    if isinstance(exc, ast.Call):
        exc = exc.func
    if isinstance(exc, ast.Name):
        return exc.id == "NotImplementedError"
    if isinstance(exc, ast.Attribute):
        return exc.attr == "NotImplementedError"
    return False


def _is_stub_stmt(stmt: ast.AST) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
        return True
    if _is_not_implemented_raise(stmt):
        return True
    return False


def _check_python_ast_stubs(path: Path, text: str, added_lines: set):
    issues = []
    if not added_lines:
        return issues
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return issues

    parent_map = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(_decorator_name(d) in ABSTRACT_DECORATORS for d in node.decorator_list):
            continue
        parent = parent_map.get(node)
        if isinstance(parent, ast.ClassDef) and _class_is_protocol_or_abc(parent):
            continue

        body = list(node.body)
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:]

        if body and not all(_is_stub_stmt(st) for st in body):
            continue

        end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
        fn_lines = set(range(node.lineno, end_ln + 1))
        if not (fn_lines & added_lines):
            continue

        issues.append(f"{path}:{node.lineno}: 新增空壳函数 {node.name}（禁止仅 pass / ... / raise NotImplementedError 占位）")
    return issues


def _comment_has_untracked_placeholder(comment_body: str) -> bool:
    if ZH_LAZY_RE.search(comment_body):
        return True
    cleaned = TRACKED_TODO_RE.sub("", comment_body)
    return bool(UNTRACKED_TODO_RE.search(cleaned))


def _check_added_line_placeholders(path: Path, text: str, added_lines: set):
    issues = []
    if not added_lines:
        return issues
    ext = path.suffix.lower()
    if ext not in CODE_STUB_EXTS:
        return issues

    if ext == ".py":
        try:
            tokens = tokenize.generate_tokens(io.StringIO(text).readline)
            for tok in tokens:
                if tok.type != tokenize.COMMENT:
                    continue
                ln_no = tok.start[0]
                if ln_no not in added_lines:
                    continue
                body = tok.string.lstrip("#").strip()
                if _comment_has_untracked_placeholder(body):
                    issues.append(f"{path}:{ln_no}: 新增未追踪占位注释 ({tok.string.strip()[:80]})")
        except (tokenize.TokenError, IndentationError) as exc:
            issues.append(f"{path}: Python 词法解析失败，无法完成占位注释检查 ({exc})")
        return issues

    for ln_no, ln in enumerate(text.splitlines(), 1):
        if ln_no not in added_lines:
            continue
        m = LINE_COMMENT_RE.match(ln)
        if not m:
            continue
        body = m.group(1).strip()
        if _comment_has_untracked_placeholder(body):
            issues.append(f"{path}:{ln_no}: 新增未追踪占位注释 ({ln.strip()[:80]})")
    return issues


def _check_file(path: Path, check_stubs: bool = False, added_lines: set = None):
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

    py_syntax_ok = True
    if ext == ".py":
        try:
            compile(text, str(path), "exec")
        except SyntaxError as exc:
            py_syntax_ok = False
            issues.append(f"{path}:{exc.lineno}: Python 语法错误 ({exc.msg})")
    elif ext == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            issues.append(f"{path}:{exc.lineno}: JSON 解析失败 ({exc.msg})")

    if check_stubs and added_lines:
        if ext == ".py" and py_syntax_ok:
            issues.extend(_check_python_ast_stubs(path, text, added_lines))
        if ext != ".py" or py_syntax_ok:
            issues.extend(_check_added_line_placeholders(path, text, added_lines))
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


def _corrupt_state(msg: str):
    return {
        "consecutive_blocks": 0,
        "total_blocks": 0,
        "halted": True,
        "max_blocks": None,
        "buckets": {},
        "last_issues": [msg],
        "last_sigs": [],
        "corrupt": True,
    }


def _load_state(state_file: Path):
    """读取熔断状态文件（严格 fail-closed：缺失必需字段、字段类型非法或文件损坏一律视为 halted=True）。"""
    if not state_file.exists():
        return {
            "consecutive_blocks": 0,
            "total_blocks": 0,
            "halted": False,
            "max_blocks": None,
            "buckets": {},
            "last_issues": [],
            "last_sigs": [],
            "corrupt": False,
        }
    if not state_file.is_file():
        return _corrupt_state(f"熔断状态路径非普通文件: {state_file}")
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return _corrupt_state(f"熔断状态文件不可读或 JSON 损坏 ({state_file}: {exc})")
    if not isinstance(data, dict):
        return _corrupt_state(f"熔断状态文件顶层非 JSON 对象: {state_file}")
    if "consecutive_blocks" not in data or "halted" not in data:
        return _corrupt_state(f"熔断状态文件缺少必需字段 (consecutive_blocks/halted): {state_file}")
    raw_cnt = data.get("consecutive_blocks")
    if isinstance(raw_cnt, bool) or not isinstance(raw_cnt, int) or raw_cnt < 0:
        return _corrupt_state(f"熔断状态文件 consecutive_blocks 非法: {raw_cnt!r}")
    raw_halted = data.get("halted")
    if not isinstance(raw_halted, bool):
        return _corrupt_state(f"熔断状态文件 halted 字段须为布尔值: {raw_halted!r}")
    raw_max = data.get("max_blocks")
    if raw_max is not None:
        if isinstance(raw_max, bool) or not isinstance(raw_max, int) or raw_max < 1:
            return _corrupt_state(f"熔断状态文件 max_blocks 非法: {raw_max!r}")
    raw_total = data.get("total_blocks", raw_cnt)
    if isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
        return _corrupt_state(f"熔断状态文件 total_blocks 非法: {raw_total!r}")
    raw_issues = data.get("last_issues", [])
    if not isinstance(raw_issues, list):
        return _corrupt_state(f"熔断状态文件 last_issues 非列表: {state_file}")
    raw_sigs = data.get("last_sigs", [])
    if not isinstance(raw_sigs, list) or not all(isinstance(x, str) for x in raw_sigs):
        return _corrupt_state(f"熔断状态文件 last_sigs 非字符串列表: {state_file}")
    raw_buckets = data.get("buckets")
    buckets = {}
    if raw_buckets is not None:
        if not isinstance(raw_buckets, dict):
            return _corrupt_state(f"熔断状态文件 buckets 非 JSON 对象: {state_file}")
        for k, v in raw_buckets.items():
            if not isinstance(k, str) or not k.strip() or isinstance(v, bool) or not isinstance(v, int) or v < 0:
                return _corrupt_state(f"熔断状态文件 buckets 条目非法 ({k!r}: {v!r})")
            buckets[k] = v
    elif raw_cnt > 0 and raw_sigs:
        for s in raw_sigs[:20]:
            buckets[s] = raw_cnt

    effective_halted = raw_halted or (raw_max is not None and raw_cnt >= raw_max)
    if raw_max is not None and buckets and max(buckets.values()) >= raw_max:
        effective_halted = True
    return {
        "consecutive_blocks": raw_cnt,
        "total_blocks": raw_total,
        "halted": effective_halted,
        "max_blocks": raw_max,
        "buckets": buckets,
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
    if st["halted"] or st["corrupt"] or st["consecutive_blocks"] >= max_blocks:
        return st["consecutive_blocks"], True, st["last_issues"]
    if blocked:
        cur_sigs = _issue_signatures(issues)
        effective_sigs = cur_sigs if cur_sigs else ["__global__"]
        buckets = dict(st.get("buckets") or {})
        for s in effective_sigs:
            buckets[s] = buckets.get(s, 0) + 1
        count = max(buckets[s] for s in effective_sigs)
        total_blocks = st.get("total_blocks", st["consecutive_blocks"]) + 1
        effective_limit = min(max_blocks, st["max_blocks"]) if st.get("max_blocks") else max_blocks
        # 单签名桶达到 max_blocks，或跨多文件累计连续阻断达 3*max_blocks 均锁存熔断，防止交替报错永久绕过
        halted = (count >= effective_limit) or (total_blocks >= effective_limit * 3)
        last_issues = list(issues or [])[:20]
        _write_state(state_file, {
            "consecutive_blocks": count,
            "total_blocks": total_blocks,
            "halted": halted,
            "max_blocks": effective_limit,
            "buckets": dict(list(buckets.items())[:50]),
            "last_sigs": cur_sigs[:20],
            "last_issues": last_issues,
        })
        return count, halted, last_issues
    if state_file.is_file():
        state_file.unlink()
    return 0, False, []


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.1.3 增量变更校验器（会话基线快照 + 新增行空壳门禁 + 三次熔断）")
    parser.add_argument("--root", default=".", help="仓库根目录")
    parser.add_argument("--staged", action="store_true", help="仅校验 Git 暂存区变更")
    parser.add_argument("--files", nargs="*", default=None, help="显式指定待检查文件列表")
    parser.add_argument("--save-baseline", default="", help="保存当前 Git 脏文件会话基线快照至指定路径后退出")
    parser.add_argument("--baseline", default="", help="加载会话基线快照，跳过会话前未改动的既有脏文件（缺失/损坏按 fail-closed 报错）")
    parser.add_argument("--check-stubs", action="store_true", help="仅针对 git diff 新增行检查新增空壳函数体与未追踪占位注释")
    parser.add_argument("--state-file", default="", help="熔断计数状态文件路径")
    parser.add_argument("--max-blocks", type=int, default=3, help="连续阻断达到该次数后停止重试并转入人工判断")
    parser.add_argument("--reset-breaker", action="store_true", help="人工排查后显式解除熔断锁存状态")
    args = parser.parse_args()

    if args.max_blocks < 1:
        print("[INCOMPLETE] --max-blocks 必须 >= 1")
        return EXIT_ERROR

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"[INCOMPLETE] 仓库根目录不存在或非目录: {root}")
        return EXIT_ERROR

    if args.save_baseline:
        snap, berr = _save_baseline(Path(args.save_baseline), root, staged_only=args.staged)
        if berr:
            print(f"[INCOMPLETE] {berr}")
            return EXIT_ERROR
        print(f"[已确认] 已保存会话基线快照: {args.save_baseline}（记录 {len(snap['files'])} 个既有变更文件）")
        return EXIT_OK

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
        if args.files is None and not args.staged and not args.baseline and not args.check_stubs:
            return EXIT_OK

    if state_path and not args.reset_breaker:
        cur_state = _load_state(state_path)
        bucket_peak = max(cur_state["buckets"].values()) if cur_state.get("buckets") else 0
        if (
            cur_state["corrupt"]
            or cur_state["halted"]
            or cur_state["consecutive_blocks"] >= args.max_blocks
            or bucket_peak >= args.max_blocks
        ):
            print(f"[熔断停止·转人工] 已处于锁定状态（连续失败 {max(cur_state['consecutive_blocks'], bucket_peak)}/{args.max_blocks} 次，corrupt={cur_state['corrupt']}），禁止继续自动重试。")
            print("请人工排查根因后，显式传入 --reset-breaker 解锁再重新校验。")
            for msg in cur_state["last_issues"][:20]:
                print("  - " + str(msg))
            return EXIT_HALTED

    baseline_files = None
    if args.baseline:
        baseline_files, berr = _load_baseline(Path(args.baseline))
        if berr:
            print(f"[INCOMPLETE] {berr}，按 fail-closed 拒绝放行")
            return EXIT_ERROR

    if args.files is not None:
        if len(args.files) == 0:
            print("[INCOMPLETE] --files 参数不能为空，按 fail-closed 拒绝放行")
            return EXIT_ERROR
        files = []
        for raw_f in args.files:
            if not isinstance(raw_f, str) or not raw_f.strip():
                print("[INCOMPLETE] --files 包含空白路径，按 fail-closed 拒绝放行")
                return EXIT_ERROR
            fp = Path(raw_f) if os.path.isabs(raw_f) else (root / raw_f)
            if not fp.is_file():
                print(f"[INCOMPLETE] 显式指定的校验目标不存在或非普通文件: {fp}，按 fail-closed 拒绝放行")
                return EXIT_ERROR
            files.append(fp)
    else:
        files, err = _git_changed_files(root, staged_only=args.staged)
        if err is not None:
            print(f"[INCOMPLETE] 读取 Git 变更失败: {err}")
            return EXIT_ERROR

    skipped_baseline = 0
    if baseline_files is not None:
        files, skipped_baseline = _filter_by_baseline(files, root, baseline_files)

    in_git = _is_git_repo(root) if args.check_stubs else False
    untracked_rel = set()
    if args.check_stubs and in_git and not args.staged:
        untracked_rel, uerr = _git_untracked_set(root)
        if uerr is not None:
            print(f"[INCOMPLETE] 读取 Git 未跟踪文件失败: {uerr}")
            return EXIT_ERROR

    all_issues = []
    for fp in files:
        added_lines = None
        if args.check_stubs:
            if not fp.is_file():
                print(f"[INCOMPLETE] --check-stubs 目标文件不存在或不可访问: {fp}，按 fail-closed 拒绝放行")
                return EXIT_ERROR
            if in_git:
                added_lines, aerr = _git_added_lines(root, fp, staged_only=args.staged, untracked_rel=untracked_rel)
            else:
                added_lines, aerr = _all_file_lines(fp)
            if aerr is not None:
                print(f"[INCOMPLETE] {aerr}，按 fail-closed 拒绝放行")
                return EXIT_ERROR
        all_issues.extend(_check_file(fp, check_stubs=args.check_stubs, added_lines=added_lines))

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
        extra_note = f"，跳过会话前既有脏改 {skipped_baseline} 个" if skipped_baseline else ""
        print(f"[已确认] 增量校验通过（检查 {len(files)} 个文件{extra_note}，问题 0 条）")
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
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[INCOMPLETE] verify_delta 内部异常 ({type(exc).__name__}: {exc})，按 fail-closed 拒绝放行")
        sys.exit(EXIT_ERROR)
