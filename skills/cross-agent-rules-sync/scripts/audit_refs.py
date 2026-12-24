#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双平台引用审计器（audit_refs.py）。

功能：
  - 支持 Windows 盘符路径、%ENV% 展开路径、POSIX 绝对路径（非 URL/注释片段）。
  - 按词法窗口跳过示例标记（不整行误跳过）；不截断带点目录名（如 foo.js/bar.txt）。
  - 找不到规则目标或扫描源为空时返回 exit 2（INCOMPLETE），禁止静默报「0 条正常」。

退出码：0=全部有效；1=存在失效引用；2=配置或目标不完整（INCOMPLETE）。
"""

import argparse
import glob
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
_CAND_ROOT = os.path.dirname(HERE)
DEFAULT_ROOT = (
    os.path.join(_CAND_ROOT, "resources")
    if (not os.path.isdir(os.path.join(_CAND_ROOT, "rules")) and os.path.isdir(os.path.join(_CAND_ROOT, "resources", "rules")))
    else _CAND_ROOT
)

WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_\\/])([A-Za-z]:[\\/][^\s`\"'<>|*?，。；：、）)\]]+)")
ENV_PATH_RE = re.compile(r"(%[A-Za-z_][A-Za-z0-9_()]*%[\\/][^\s`\"'<>|*?，。；：、）)\]]+)")
POSIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9_.:/])(/(?:etc|opt|usr|var|home|Users|tmp|mnt)/[^\s`\"'<>|*?，。；：、）)\]]+)")
REL_DOC_RE = re.compile(
    r"(?:`|\()((?:\./|\.\./)?(?:rules|scripts|evals|archive|summaries|references|resources|docs|mcp|standalone-rules)/[A-Za-z0-9._/-]+\.[A-Za-z0-9]+)(?:`|#|\))"
)
LEAD_EXAMPLE_RE = re.compile(r"(?:例：|例如|形如|比如|示例|假设|已不存在|已失效|已停用|已卸载|旧路径)[^\n]{0,12}$")
TAIL_INTENTIONAL_RE = re.compile(r"^[^\n]{0,16}(?:已不存在|已失效|已停用|已卸载|已删)")
DATE_SEG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:\.(?:log|jsonl|txt|md))?$", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"<[^>]*>|YYYY|\*|\.\.\.")


def _load_cfg(root):
    cfg_p = os.path.join(root, "config.json")
    if not os.path.isfile(cfg_p):
        return {}, None
    try:
        with open(cfg_p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        return None, f"读取或解析 config.json 失败 ({cfg_p}: {exc})"
    if not isinstance(data, dict):
        return None, f"config.json 顶层必须为 JSON 对象 ({cfg_p})"
    return data, None


def _expand_env(path_str):
    env_ci = {k.upper(): v for k, v in os.environ.items() if v}

    def _rep(m):
        return env_ci.get(m.group(1).upper(), m.group(0))

    return re.sub(r"%([A-Za-z_][A-Za-z0-9_()]*)%", _rep, path_str)


def _trim_path_keep_dotted_dirs(raw):
    """裁掉末尾标点，保留中间带点目录名（如 foo.js/bar.txt）。"""
    s = raw.strip().rstrip(".,;:!?)）]】》\"'")
    if len(s) < 4:
        return ""
    # 去掉尾部单独的反斜杠/斜杠（保留盘符根）
    while len(s) > 3 and s[-1] in "\\/" and s[-2] != ":":
        s = s[:-1]
    return s


def _is_date_template(path_str):
    last = path_str.replace("/", "\\").rstrip("\\").split("\\")[-1]
    return bool(DATE_SEG_RE.search(last))


def _default_sources(root, cfg):
    srcs = []
    missing_extras = []
    rules_dir = os.path.join(root, "rules")
    if os.path.isdir(rules_dir):
        srcs.extend(sorted(glob.glob(os.path.join(rules_dir, "*.md"))))
    for name in (
        "core_rules_snippet.md", "SYMPTOM-INDEX.md", "INDEX-DIGEST.md",
        "README.md", "preferences.md", "preferences.example.md", "HANDOFF.template.md",
    ):
        p = os.path.join(root, name)
        if os.path.isfile(p):
            srcs.append(p)
    for sub in ("evals", "summaries"):
        sdir = os.path.join(root, sub)
        if os.path.isdir(sdir):
            srcs.extend(sorted(glob.glob(os.path.join(sdir, "*.md"))))
    for extra in cfg.get("audit_extra_sources", []):
        if isinstance(extra, str) and extra.strip() and not extra.strip().startswith("<"):
            ep = extra if os.path.isabs(extra) else os.path.join(root, extra)
            if os.path.isfile(ep):
                srcs.append(ep)
            else:
                missing_extras.append(ep)
    return srcs, missing_extras


def _deepest_existing(path_str):
    norm = path_str.replace("/", os.sep).replace("\\", os.sep)
    if norm.startswith(os.sep):
        parts = [p for p in norm.split(os.sep) if p]
        cur = os.sep
        best = cur if os.path.exists(cur) else None
    else:
        parts = norm.split(os.sep)
        cur = parts[0]
        parts = parts[1:]
        best = cur if os.path.exists(cur) else None
    for seg in parts:
        nxt = os.path.join(cur, seg)
        if os.path.exists(nxt):
            best = cur = nxt
        else:
            break
    return best


def audit(root=DEFAULT_ROOT, sources=None, quiet=False):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        if not quiet:
            print(f"[INCOMPLETE] 规则根目录不存在: {root}")
        return 2

    cfg, cfg_err = _load_cfg(root)
    if cfg_err:
        if not quiet:
            print(f"[INCOMPLETE] {cfg_err}")
        return 2
    ignores = tuple(
        str(x) for x in cfg.get("audit_ignore_prefixes", [])
        if isinstance(x, str) and x and not x.startswith("<")
    )
    if sources is not None:
        srcs, missing_extras = list(sources), []
    else:
        srcs, missing_extras = _default_sources(root, cfg)
    if missing_extras:
        if not quiet:
            print(f"[INCOMPLETE] audit_extra_sources 存在缺失文件: {missing_extras[:5]}")
        return 2
    if not srcs:
        if not quiet:
            print(f"[INCOMPLETE] 未找到任何可审计的规则文件（root={root}）")
        return 2

    missing = {}
    checked = 0
    skipped = 0
    unreadable = []

    for src in srcs:
        if not os.path.isfile(src):
            unreadable.append((src, "文件不存在"))
            continue
        try:
            with open(src, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
        except Exception as exc:
            unreadable.append((src, str(exc)))
            continue

        fname = os.path.basename(src)
        for no, line in enumerate(lines, 1):
            matches = []
            for pat in (WIN_PATH_RE, ENV_PATH_RE, POSIX_PATH_RE):
                for m in pat.finditer(line):
                    matches.append((m.start(), m.end(), m.group(1)))
            for start, end, raw_tok in matches:
                # 仅看紧邻该路径前后的词法窗口，避免整行误跳过
                lead_win = line[max(0, start - 18):start]
                tail_win = line[end:end + 20]
                if LEAD_EXAMPLE_RE.search(lead_win) or TAIL_INTENTIONAL_RE.search(tail_win):
                    skipped += 1
                    continue
                if PLACEHOLDER_RE.search(raw_tok):
                    skipped += 1
                    continue
                cand = _trim_path_keep_dotted_dirs(raw_tok)
                if not cand:
                    skipped += 1
                    continue
                def _is_ignored_path(val):
                    n_val = val.replace("/", "\\").rstrip("\\")
                    if os.name == "nt":
                        n_val = n_val.lower()
                    for raw_ig in ignores:
                        n_ig = raw_ig.replace("/", "\\").rstrip("\\")
                        if os.name == "nt":
                            n_ig = n_ig.lower()
                        if n_val == n_ig or n_val.startswith(n_ig + "\\"):
                            return True
                    return False

                if _is_ignored_path(cand):
                    skipped += 1
                    continue
                if _is_date_template(cand):
                    skipped += 1
                    continue

                if cand.startswith("%"):
                    expanded = _expand_env(cand)
                    if "%" in expanded:
                        skipped += 1
                        continue
                else:
                    expanded = cand

                checked += 1
                # 非 Windows 平台上跳过 Windows 盘符路径的存在性判定
                if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", expanded):
                    checked -= 1
                    skipped += 1
                    continue
                if not os.path.exists(expanded):
                    missing.setdefault(cand, []).append((fname, no))

            for m_rel in REL_DOC_RE.finditer(line):
                rel_tok = m_rel.group(1)
                lead_win = line[max(0, m_rel.start() - 18):m_rel.start()]
                tail_win = line[m_rel.end():m_rel.end() + 20]
                if LEAD_EXAMPLE_RE.search(lead_win) or TAIL_INTENTIONAL_RE.search(tail_win):
                    skipped += 1
                    continue
                if PLACEHOLDER_RE.search(rel_tok):
                    skipped += 1
                    continue
                checked += 1
                p1 = os.path.join(os.path.dirname(src), rel_tok)
                p2 = os.path.join(root, rel_tok)
                p3 = os.path.join(os.path.dirname(root), rel_tok) if os.path.basename(root) == "resources" else ""
                if not os.path.exists(p1) and not os.path.exists(p2) and not (p3 and os.path.exists(p3)):
                    missing.setdefault(rel_tok, []).append((fname, no))

    if unreadable:
        if not quiet:
            print(f"[INCOMPLETE] 有 {len(unreadable)} 个文件不可读: {unreadable[:5]}")
        return 2

    if not quiet:
        print(f"=== 引用审计 (root={root}) ===")
        print(f"来源 {len(srcs)} 份 | 检查 {checked} 条 | 跳过 {skipped} 条 | 失效 {len(missing)} 条")
        if missing:
            for p, refs in sorted(missing.items()):
                ref_s = ", ".join(f"{fn}:{ln}" for fn, ln in refs[:6])
                best = _deepest_existing(_expand_env(p))
                print(f"  [失效] {p}  (引用: {ref_s} | 最长存在前缀: {best or '-'})")
        else:
            print("结论: OK 没有失效引用。")

    return 1 if missing else 0


def main():
    parser = argparse.ArgumentParser(description="双平台规则路径引用审计器")
    parser.add_argument("--root", default=DEFAULT_ROOT, help="规则根目录")
    parser.add_argument("--quiet", action="store_true", help="仅输出错误与状态码")
    args = parser.parse_args()
    return audit(root=args.root, quiet=args.quiet)


if __name__ == "__main__":
    sys.exit(main())
