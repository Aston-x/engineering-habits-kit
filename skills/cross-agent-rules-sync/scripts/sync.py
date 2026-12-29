#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单一源同步器（sync.py）。

特性：
  - 单一受控标记 + foreign_markers 跨体系互斥跳过。
  - 支持 --canary 先推金丝雀入口，支持 backup_root 外置重定向保护系统盘，backup_targets 去重。
  - 自动生成 INDEX-DIGEST.md（替代手维护的第二份速查表）与 ENV-TOOLS.txt（计入 written 统计）。
  - 原子写（tmp + os.replace）、统一 strip_volatile()、前置 audit_refs 审计、一键 --restore。
"""

import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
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
sys.path.insert(0, HERE)
import audit_refs  # noqa: E402
import livefacts  # noqa: E402

MARKER_HEAD = "<!-- CORE-RULES-SYNC-BEGIN -->"
MARKER_TAIL = "<!-- CORE-RULES-SYNC-END -->"
SNAPSHOT_HEAD = "<!-- LIVE-SNAPSHOT-BEGIN -->"
SNAPSHOT_TAIL = "<!-- LIVE-SNAPSHOT-END -->"
GEN_TIME_PREFIX = "生成时间："


def _is_placeholder(val):
    s = str(val).strip()
    return (not s) or s.startswith("<")


def load_config(root):
    cfg_p = os.path.join(root, "config.json")
    if not os.path.isfile(cfg_p):
        return {"_fallback": True, "rules_root": root}
    with open(cfg_p, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if _is_placeholder(cfg.get("rules_root", "")):
        cfg["rules_root"] = root
        cfg["_fallback"] = True
    return cfg


def _read_utf8(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".sync-tmp"
    clean = text.replace("\r\n", "\n")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(clean)
    os.replace(tmp, path)


def _sha16(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def strip_volatile(text):
    """统一剥离时间戳行与实时快照块，供 --check 与跳过写入共用。"""
    out = []
    skip = False
    for line in text.replace("\r\n", "\n").splitlines():
        st = line.strip()
        if st == SNAPSHOT_HEAD:
            skip = True
            continue
        if st == SNAPSHOT_TAIL:
            skip = False
            continue
        if skip or st.startswith(GEN_TIME_PREFIX):
            continue
        out.append(line)
    return "\n".join(out)


def _find_repo_root_from_rules(root):
    """若处于公开仓 skills/cross-agent-rules-sync/resources 内，返回仓库根目录，否则返回空串。"""
    p = os.path.abspath(root)
    if os.path.basename(p) == "resources":
        cand = os.path.dirname(os.path.dirname(os.path.dirname(p)))
        if os.path.isdir(os.path.join(cand, "standalone-rules")) and os.path.isfile(os.path.join(cand, "VERSION")):
            return cand
    return ""


def load_core_rules_manifest(root):
    """加载单一结构化规则源 core_rules.json；不存在返回 (None, None)，非法返回 (None, err)。"""
    mp = os.path.join(root, "core_rules.json")
    if not os.path.isfile(mp):
        return None, None
    try:
        data = json.loads(_read_utf8(mp))
    except Exception as exc:
        return None, f"core_rules.json JSON 解析失败: {exc}"
    if not isinstance(data, dict):
        return None, "core_rules.json 顶层必须为 JSON 对象"
    core_rules = data.get("core_rules")
    review_rules = data.get("review_rules")
    core_skills = data.get("core_skills")
    conflict = data.get("conflict_clause")
    if not isinstance(core_rules, list) or not core_rules:
        return None, "core_rules.json 缺少非空 core_rules 列表"
    if not isinstance(review_rules, list) or not review_rules:
        return None, "core_rules.json 缺少非空 review_rules 列表"
    if not isinstance(core_skills, list) or not core_skills:
        return None, "core_rules.json 缺少非空 core_skills 列表"
    if not isinstance(conflict, dict) or not str(conflict.get("zh", "")).strip() or not str(conflict.get("en", "")).strip():
        return None, "core_rules.json 缺少中英文 conflict_clause"
    seen_ids = set()
    for grp_name, grp in (("core_rules", core_rules), ("review_rules", review_rules)):
        for idx, item in enumerate(grp, 1):
            if not isinstance(item, dict):
                return None, f"core_rules.json {grp_name}[{idx}] 非对象"
            rid = str(item.get("id", "")).strip()
            if not rid or rid in seen_ids:
                return None, f"core_rules.json {grp_name}[{idx}] 规则 ID 缺失或重复: {rid!r}"
            seen_ids.add(rid)
            for k in ("title_zh", "body_zh", "title_en", "body_en"):
                if not str(item.get(k, "")).strip():
                    return None, f"core_rules.json {rid} 缺少字段 {k}"
    for idx, sk in enumerate(core_skills, 1):
        if not isinstance(sk, dict) or not str(sk.get("id", "")).strip():
            return None, f"core_rules.json core_skills[{idx}] 缺少 id"
        for k in ("summary_zh", "summary_en"):
            if not str(sk.get(k, "")).strip():
                return None, f"core_rules.json core_skills[{sk.get('id')}] 缺少字段 {k}"
    return data, None


def render_core_snippet(manifest, lang="zh"):
    """从 core_rules.json 渲染中文或英文受控核心底线片段。"""
    is_en = (lang == "en")
    title = "# Core Engineering Baseline" if is_en else "# 工程底线（常驻）"
    lines = [MARKER_HEAD, title, ""]
    for i, item in enumerate(manifest["core_rules"], 1):
        rid = item["id"]
        if is_en:
            lines.append(f"{i}. `[{rid}]` **{item['title_en']}**: {item['body_en']}")
        else:
            lines.append(f"{i}. `[{rid}]` **{item['title_zh']}**：{item['body_zh']}")
    lines.append(manifest["conflict_clause"]["en" if is_en else "zh"])
    lines.append(MARKER_TAIL)
    return "\n".join(lines) + "\n"


def render_standalone_core(manifest, lang="zh", version=None):
    """从 core_rules.json 渲染 standalone-rules/AGENTS.core(.en).md。"""
    is_en = (lang == "en")
    ver = str(version or manifest.get("version") or "").strip()
    vtag = f"v{ver}" if ver and not ver.startswith("v") else ver
    if is_en:
        lines = [
            f"# Core Engineering Discipline ({vtag} Baseline Rules)",
            "",
            "Global baseline rules for AI coding agents (e.g., `AGENTS.md` / `GEMINI.md`). Retains only reusable engineering baselines without personal preferences, host-specific plugin coupling, or machine-local constraints.",
            "",
        ]
        for i, item in enumerate(manifest["core_rules"], 1):
            lines.append(f"{i}. `[{item['id']}]` **{item['title_en']}**: {item['body_en']}")
        lines.append(f"- {manifest['conflict_clause']['en']}")
        lines.extend(["", "## Minimal Cross-Model Independent Review Rules", ""])
        for i, item in enumerate(manifest["review_rules"], 1):
            lines.append(f"{i}. `[{item['id']}]` **{item['title_en']}**: {item['body_en']}")
        lines.extend(["", f"## Built-in {len(manifest['core_skills'])} Core Skills", ""])
        for sk in manifest["core_skills"]:
            lines.append(f"- `{sk['id']}`: {sk['summary_en']}")
    else:
        lines = [
            f"# 核心工程工作纪律（{vtag} 常驻底线）",
            "",
            "适用于常见 AI 编程 Agent 的全局规则入口（如 `AGENTS.md` / `GEMINI.md`）。仅保留通用工程底线，不包含个人偏好、特定宿主插件绑定或本机私有约束。",
            "",
        ]
        for i, item in enumerate(manifest["core_rules"], 1):
            lines.append(f"{i}. `[{item['id']}]` **{item['title_zh']}**：{item['body_zh']}")
        lines.append(f"- {manifest['conflict_clause']['zh']}")
        lines.extend(["", "## 跨模型独立 Review 最小规范", ""])
        for i, item in enumerate(manifest["review_rules"], 1):
            lines.append(f"{i}. `[{item['id']}]` **{item['title_zh']}**：{item['body_zh']}")
        lines.extend(["", f"## 内置 {len(manifest['core_skills'])} 个骨干 Skill", ""])
        for sk in manifest["core_skills"]:
            lines.append(f"- `{sk['id']}`：{sk['summary_zh']}")
    return "\n".join(lines) + "\n"


def render_core_outputs(root, repo_root=None):
    """由单一源 core_rules.json 生成全部中英文受控片段与独立规则文件。"""
    manifest, err = load_core_rules_manifest(root)
    if err:
        return [], [err]
    if manifest is None:
        return [], [f"缺少单一规则源: {os.path.join(root, 'core_rules.json')}"]
    rr = repo_root or _find_repo_root_from_rules(root)
    ver = manifest.get("version")
    if rr and os.path.isfile(os.path.join(rr, "VERSION")):
        ver = _read_utf8(os.path.join(rr, "VERSION")).strip()
    targets = [
        (os.path.join(root, "core_rules_snippet.md"), render_core_snippet(manifest, "zh")),
        (os.path.join(root, "core_rules_snippet.en.md"), render_core_snippet(manifest, "en")),
    ]
    if rr:
        targets.extend([
            (os.path.join(rr, "standalone-rules", "AGENTS.core.md"), render_standalone_core(manifest, "zh", version=ver)),
            (os.path.join(rr, "standalone-rules", "AGENTS.core.en.md"), render_standalone_core(manifest, "en", version=ver)),
        ])
    written = []
    for path, content in targets:
        _write_atomic(path, content)
        written.append(path)
    return written, []


def verify_core_rule_binding(root, repo_root=None):
    """校验 core_rules.json 与中英文受控片段、standalone-rules 逐字节与 ID 完全一致。"""
    manifest, err = load_core_rules_manifest(root)
    if err:
        return [f"[规则源异常] {err}"], None
    if manifest is None:
        return [], None
    errors = []
    rr = repo_root or _find_repo_root_from_rules(root)
    ver = str(manifest.get("version") or "").strip()
    if rr and os.path.isfile(os.path.join(rr, "VERSION")):
        repo_ver = _read_utf8(os.path.join(rr, "VERSION")).strip()
        if ver != repo_ver:
            errors.append(f"[规则源版本漂移] core_rules.json ({ver}) != VERSION ({repo_ver})")
        ver = repo_ver

    checks = [
        ("core_rules_snippet.md", os.path.join(root, "core_rules_snippet.md"), render_core_snippet(manifest, "zh")),
        ("core_rules_snippet.en.md", os.path.join(root, "core_rules_snippet.en.md"), render_core_snippet(manifest, "en")),
    ]
    if rr:
        checks.extend([
            ("standalone-rules/AGENTS.core.md", os.path.join(rr, "standalone-rules", "AGENTS.core.md"), render_standalone_core(manifest, "zh", version=ver)),
            ("standalone-rules/AGENTS.core.en.md", os.path.join(rr, "standalone-rules", "AGENTS.core.en.md"), render_standalone_core(manifest, "en", version=ver)),
        ])
    for label, fp, expected in checks:
        if not os.path.isfile(fp):
            errors.append(f"[规则源缺失] {label} 不存在（请运行 sync.py --render-rules）")
            continue
        actual = _read_utf8(fp)
        if actual != expected:
            errors.append(f"[规则源漂移] {label} 与 core_rules.json 渲染结果不一致（请运行 sync.py --render-rules）")
    return errors, manifest


def _load_snippet(root, cfg):
    sp = os.path.join(root, "core_rules_snippet.md")
    if not os.path.isfile(sp):
        sys.exit(f"[错误] 缺少核心底线源: {sp}")
    raw = _read_utf8(sp).strip()
    return raw


def _load_rules_docs(root):
    rdir = os.path.join(root, "rules")
    if not os.path.isdir(rdir):
        sys.exit(f"[错误] 缺少 rules 目录: {rdir}")
    docs = []
    for p in sorted(glob.glob(os.path.join(rdir, "*.md"))):
        docs.append((os.path.basename(p), _read_utf8(p)))
    if not docs:
        sys.exit(f"[错误] {rdir} 下无 .md 文件")
    return docs


def _has_foreign_marker(text, foreign_markers):
    for mk in foreign_markers:
        if mk and mk in text:
            return True
    return False


def apply_marker_block(existing, snippet, adopt_markers=None):
    block = snippet.strip()
    if not block.startswith(MARKER_HEAD):
        block = f"{MARKER_HEAD}\n{block}\n{MARKER_TAIL}"
    block = block + "\n"
    norm = existing.replace("\r\n", "\n")
    # 兼容一次性迁移旧版带中文备注的受控块标记头，避免插入双份核心底线
    pat = re.compile(r"<!--\s*CORE-RULES-SYNC-BEGIN(?:（[^）]*）)?\s*-->[\s\S]*?<!--\s*CORE-RULES-SYNC-END\s*-->\n?")
    if pat.search(norm):
        return pat.sub(lambda _m: block, norm, count=1)
    if re.search(r"<!--\s*CORE-RULES-SYNC-BEGIN(?:（[^）]*）)?\s*-->", norm):
        raise ValueError("目标文件存在未闭合的 CORE-RULES-SYNC-BEGIN 标记，拒绝追加重复受控块")
    # 平滑接管自家安装器写入的初始标记块，解除与 foreign_markers 的双向互锁
    adopt_list = adopt_markers if adopt_markers is not None else ["BEGIN: engineering-habits-core"]
    for mk in adopt_list:
        if mk == "BEGIN: engineering-habits-core":
            apat = re.compile(r"<!--\s*BEGIN:\s*engineering-habits-core\s*-->[\s\S]*?<!--\s*END:\s*engineering-habits-core\s*-->\n?")
            if apat.search(norm):
                return apat.sub(lambda _m: block, norm, count=1)
            if "BEGIN: engineering-habits-core" in norm:
                raise ValueError("目标文件存在未闭合的 BEGIN: engineering-habits-core 标记，拒绝追加重复受控块")
    sep = (norm.rstrip() + "\n\n") if norm.strip() else ""
    return sep + block


def build_digest(root, docs, snippet):
    """从权威源标题自动生成 INDEX-DIGEST.md，消灭手工维护的第二份速查表。"""
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 规则速查索引（INDEX-DIGEST，自动生成，勿手改）",
        "",
        f"{GEN_TIME_PREFIX}{ts}",
        f"核心底线哈希：{_sha16(snippet)}",
        "",
        "## 文档与章节清单",
        "",
        "| 文件 | 章节标题 |",
        "| :--- | :--- |",
    ]
    for name, txt in docs:
        heads = [
            re.sub(r"\s*\{#[^}]+\}\s*$", "", ln.lstrip("#").strip())
            for ln in txt.splitlines()
            if ln.startswith("## ")
        ]
        lines.append(f"| `{name}` | {' / '.join(heads) if heads else '-'} |")
    lines.append("")
    return "\n".join(lines)


def build_envtools(root, docs, exclude_prefixes):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    segs = [t.rstrip() for name, t in docs if not name.startswith(tuple(exclude_prefixes))]
    head = (
        "========================================================================\n"
        "参考清单（ENV-TOOLS，由 sync.py 自动拼装，勿手改，不注入宿主）\n"
        f"来源：{os.path.join(root, 'rules')}\n"
        f"{GEN_TIME_PREFIX}{ts}\n"
        "========================================================================\n\n"
    )
    return head + ("\n\n".join(segs) if segs else "（暂无按需拼装模块）") + "\n"


def build_pointer(root, index_path, snippet):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return (
        "<!-- 本文件由 sync.py 自动生成（指针模式），勿手改。 -->\n"
        f"{GEN_TIME_PREFIX}{ts}\n"
        f"入口路由：{index_path}\n"
        f"症状索引：{os.path.join(root, 'SYMPTOM-INDEX.md')}\n\n"
        f"{snippet}\n"
    )


def build_summary(root, src_path, snippet, facts=None, collect_live=True):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    raw_src = _read_utf8(src_path)
    need_facts = collect_live or ("{{" in raw_src and "}}" in raw_src)
    if need_facts and facts is None:
        facts = livefacts.collect(root=root)
    body = (livefacts.render(raw_src, facts=facts, root=root) if facts else raw_src).rstrip()
    f_map = facts or {}
    snap = "\n".join([
        SNAPSHOT_HEAD,
        "## 运行时快照（同步时现采）",
        f"- 磁盘：{f_map.get('磁盘剩余', '未测')}",
        f"- 内存：{f_map.get('内存', '未测')}",
        f"- 默认模型：{f_map.get('默认模型', '未测')}",
        f"- 代理：{f_map.get('代理状态', '未测')}",
        f"- 核对：{f_map.get('核对日期', '未测')}",
        SNAPSHOT_TAIL,
    ])
    return f"<!-- 由 sync.py 生成，勿手改。 -->\n{GEN_TIME_PREFIX}{ts}\n\n{snippet}\n\n{body}\n\n{snap}\n"


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _remove_tree_no_follow(path):
    if os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path)):
        try:
            os.unlink(path)
        except IsADirectoryError:
            os.rmdir(path)
        return
    if not os.path.isdir(path):
        if os.path.exists(path):
            os.unlink(path)
        return
    for name in os.listdir(path):
        _remove_tree_no_follow(os.path.join(path, name))
    os.rmdir(path)


def _prune_backups(backup_dir, keep):
    if not os.path.isdir(backup_dir):
        return 0
    ts_dirs = sorted(
        (n for n in os.listdir(backup_dir) if re.fullmatch(r"\d{8}-\d{6}(?:-\d+)?", n) and os.path.isdir(os.path.join(backup_dir, n))),
        reverse=True,
    )
    removed = 0
    for name in ts_dirs[keep:]:
        p = os.path.join(backup_dir, name)
        try:
            _remove_tree_no_follow(p)
            removed += 1
        except OSError:
            pass
    return removed


def _backup_dir_for(root, cfg):
    br = str(cfg.get("backup_root", "")).strip()
    if br and not _is_placeholder(br):
        return br
    return os.path.join(root, "_backup")


def _filter_targets(cfg, key):
    raw = cfg.get(key, {})
    return {k: v for k, v in raw.items() if not _is_placeholder(k)}


def _filter_list(cfg, key):
    return [x for x in cfg.get(key, []) if isinstance(x, str) and not _is_placeholder(x)]


def cmd_check(root, cfg):
    docs = _load_rules_docs(root)
    snippet = _load_snippet(root, cfg)
    print(f"权威源（{len(docs)} 份）| core_snippet={_sha16(snippet)}")
    idx_p = os.path.join(root, "rules", "00-INDEX.md")
    ok = True
    bind_errs, manifest = verify_core_rule_binding(root)
    if bind_errs:
        for be in bind_errs:
            print(f"  {be}")
        ok = False
    elif manifest is not None:
        print(f"  [已对齐·单源规则] core_rules.json ({len(manifest['core_rules'])} 核心底线 + {len(manifest['review_rules'])} Review 规范)")
    if not os.path.isfile(idx_p):
        print(f"  [缺失] {idx_p}")
        return 1
    idx_txt = _read_utf8(idx_p)
    for name, _ in docs:
        if name in ("00-INDEX.md", "topic.example.md"):
            continue
        if name not in idx_txt:
            print(f"  [警告] {name} 未出现在 00-INDEX.md 路由表")
            ok = False

    if cfg.get("_fallback"):
        print("模式：纯原始骨架本地自检（无有效 config.json，未比对外部宿主入口）")
        print("结论：" + ("骨架结构完好" if ok else "存在路由缺失"))
        return 0 if ok else 1

    pointers = _filter_targets(cfg, "pointer_targets")
    summaries = _filter_targets(cfg, "summary_sources")
    markers = _filter_list(cfg, "marker_targets")
    foreign = cfg.get("foreign_markers", [])
    adopt = cfg.get("adopt_markers", ["BEGIN: engineering-habits-core"])
    exclude = cfg.get("envtools_exclude_prefixes", ["00-", "topic."])

    for target, idx_ref in pointers.items():
        if os.path.isfile(target) and _has_foreign_marker(_read_utf8(target), foreign):
            print(f"  [跳过·外部托管] {target}")
            continue
        want = build_pointer(root, idx_ref, snippet)
        if not os.path.isfile(target) or strip_volatile(_read_utf8(target)) != strip_volatile(want):
            print(f"  [不一致·指针] {target}")
            ok = False
        else:
            print(f"  [已同步·指针] {target}")

    cached_facts = None
    for src, target in summaries.items():
        if not os.path.isfile(src):
            print(f"  [缺失·摘要源] {src}")
            ok = False
            continue
        if os.path.isfile(target) and _has_foreign_marker(_read_utf8(target), foreign):
            print(f"  [跳过·外部托管] {target}")
            continue
        raw_src = _read_utf8(src)
        if "{{" in raw_src and "}}" in raw_src and cached_facts is None:
            cached_facts = livefacts.collect(root=root)
        want = build_summary(root, src, snippet, facts=cached_facts, collect_live=False)
        if not os.path.isfile(target) or strip_volatile(_read_utf8(target)) != strip_volatile(want):
            print(f"  [不一致·摘要] {target}")
            ok = False
        else:
            print(f"  [已同步·摘要] {target}")

    for target in markers:
        if not os.path.isfile(target):
            print(f"  [缺失·受控块] {target}")
            ok = False
            continue
        cur = _read_utf8(target)
        if _has_foreign_marker(cur, foreign):
            print(f"  [跳过·外部托管] {target}")
            continue
        try:
            want = apply_marker_block(cur, snippet, adopt_markers=adopt)
        except ValueError as exc:
            print(f"  [错误·受控块] {target}: {exc}")
            ok = False
            continue
        if cur != want:
            print(f"  [不一致·受控块] {target}")
            ok = False
        else:
            print(f"  [已同步·受控块] {target}")

    for label, path, want in (
        ("INDEX-DIGEST.md", os.path.join(root, "INDEX-DIGEST.md"), build_digest(root, docs, snippet)),
        ("ENV-TOOLS.txt", os.path.join(root, "ENV-TOOLS.txt"), build_envtools(root, docs, exclude)),
    ):
        if not os.path.isfile(path) or strip_volatile(_read_utf8(path)) != strip_volatile(want):
            print(f"  [不一致·生成物] {label}")
            ok = False
        else:
            print(f"  [已同步·生成物] {label}")

    print("结论：" + ("全部已同步" if ok else "存在漂移，请运行 sync.py"))
    return 0 if ok else 1


def cmd_sync(root, cfg, canary=False, skip_audit=False):
    if cfg.get("_fallback"):
        print("[错误] 尚未配置有效 config.json，拒绝同步至外部宿主。请先复制 config.example.json 为 config.json。")
        return 1

    if not skip_audit:
        rc = audit_refs.audit(root=root, quiet=True)
        if rc != 0:
            print(f"[拒绝写入] 引用审计未通过（exit={rc}），请先修复失效引用。")
            return 1

    docs = _load_rules_docs(root)
    snippet = _load_snippet(root, cfg)
    foreign = cfg.get("foreign_markers", [])
    adopt = cfg.get("adopt_markers", ["BEGIN: engineering-habits-core"])
    exclude = cfg.get("envtools_exclude_prefixes", ["00-", "topic."])
    keep = int(cfg.get("max_backups", 4) or 4)
    backup_dir = _backup_dir_for(root, cfg)

    pointers = _filter_targets(cfg, "pointer_targets")
    summaries = _filter_targets(cfg, "summary_sources")
    markers = _filter_list(cfg, "marker_targets")

    if canary:
        ct = str(cfg.get("canary_target", "")).strip()
        if not ct or _is_placeholder(ct):
            print("[错误] --canary 需先在 config.json 设置 canary_target。")
            return 1
        pointers = {k: v for k, v in pointers.items() if os.path.abspath(k) == os.path.abspath(ct)}
        summaries = {k: v for k, v in summaries.items() if os.path.abspath(v) == os.path.abspath(ct)}
        markers = [m for m in markers if os.path.abspath(m) == os.path.abspath(ct)]
        if not pointers and not summaries and not markers:
            print(f"[错误] canary_target ({ct}) 不在任何目标清单中。")
            return 1

    # 去重备份清单
    digest_p = os.path.join(root, "INDEX-DIGEST.md")
    env_p = os.path.join(root, "ENV-TOOLS.txt")
    dedup_backup = []
    seen_p = set()
    for p in list(pointers.keys()) + list(summaries.values()) + markers + [digest_p, env_p]:
        ap = os.path.abspath(p)
        if ap not in seen_p:
            seen_p.add(ap)
            dedup_backup.append(p)

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:19]
    bdir = os.path.join(backup_dir, ts)
    os.makedirs(bdir, exist_ok=True)
    manifest = []
    created_targets = []
    for i, target in enumerate(dedup_backup):
        if os.path.isfile(target):
            flat = f"{i:02d}__{os.path.basename(target)}"
            dst_bak = os.path.join(bdir, flat)
            shutil.copy2(target, dst_bak)
            manifest.append({
                "backup_name": flat,
                "original_path": target,
                "bytes": os.path.getsize(target),
                "sha256": _sha256_file(dst_bak),
            })
        else:
            created_targets.append(target)
    _write_atomic(
        os.path.join(bdir, "manifest.json"),
        json.dumps({"created": ts, "files": manifest, "created_targets": created_targets}, ensure_ascii=False, indent=2) + "\n",
    )

    # 原子切换 last/：先拷至临时目录，再换名保留回滚余地，避免中途失败丢失旧 last
    last_dir = os.path.join(backup_dir, "last")
    last_tmp = os.path.join(backup_dir, "last.tmp")
    last_prev = os.path.join(backup_dir, "last.prev")
    if os.path.exists(last_tmp):
        _remove_tree_no_follow(last_tmp)
    shutil.copytree(bdir, last_tmp)
    if os.path.exists(last_prev):
        _remove_tree_no_follow(last_prev)
    if os.path.exists(last_dir):
        os.rename(last_dir, last_prev)
    try:
        os.rename(last_tmp, last_dir)
    except Exception:
        if os.path.exists(last_prev) and not os.path.exists(last_dir):
            os.rename(last_prev, last_dir)
        raise
    if os.path.exists(last_prev):
        _remove_tree_no_follow(last_prev)
    _prune_backups(backup_dir, keep)

    written = 0
    skipped_foreign = 0

    for target, idx_ref in pointers.items():
        if os.path.isfile(target) and _has_foreign_marker(_read_utf8(target), foreign):
            print(f"  [跳过·外部托管] {target}")
            skipped_foreign += 1
            continue
        want = build_pointer(root, idx_ref, snippet)
        if os.path.isfile(target) and strip_volatile(_read_utf8(target)) == strip_volatile(want):
            continue
        _write_atomic(target, want)
        written += 1

    cached_facts = livefacts.collect(root=root) if summaries else None
    for src, target in summaries.items():
        if not os.path.isfile(src):
            print(f"  [跳过·缺摘要源] {src}")
            continue
        if os.path.isfile(target) and _has_foreign_marker(_read_utf8(target), foreign):
            print(f"  [跳过·外部托管] {target}")
            skipped_foreign += 1
            continue
        want = build_summary(root, src, snippet, facts=cached_facts, collect_live=True)
        if os.path.isfile(target) and strip_volatile(_read_utf8(target)) == strip_volatile(want):
            continue
        _write_atomic(target, want)
        written += 1

    for target in markers:
        cur = _read_utf8(target) if os.path.isfile(target) else ""
        if cur and _has_foreign_marker(cur, foreign):
            print(f"  [跳过·外部托管] {target}")
            skipped_foreign += 1
            continue
        try:
            want = apply_marker_block(cur, snippet, adopt_markers=adopt)
        except ValueError as exc:
            print(f"  [错误·受控块] {target}: {exc}")
            return 1
        if os.path.isfile(target) and cur == want:
            continue
        _write_atomic(target, want)
        written += 1

    # 自动生成派生速查表与参考拼装清单（计入 written）
    for out_p, want in (
        (digest_p, build_digest(root, docs, snippet)),
        (env_p, build_envtools(root, docs, exclude)),
    ):
        if os.path.isfile(out_p) and strip_volatile(_read_utf8(out_p)) == strip_volatile(want):
            continue
        _write_atomic(out_p, want)
        written += 1

    print(f"[已确认] 同步完成（模式={'canary' if canary else 'full'} | 写入={written} | 互斥跳过={skipped_foreign} | 备份={len(manifest)}）")
    return 0


def cmd_restore(root, cfg):
    backup_dir = _backup_dir_for(root, cfg)
    last_dir = os.path.join(backup_dir, "last")
    mf = os.path.join(last_dir, "manifest.json")
    if not os.path.isfile(mf):
        print(f"[错误] 无可用备份清单: {mf}")
        return 1
    man = json.loads(_read_utf8(mf))
    restored = 0
    for item in man.get("files", []):
        bname = str(item.get("backup_name", ""))
        src = os.path.realpath(os.path.join(last_dir, bname))
        last_real = os.path.realpath(last_dir)
        if not bname or os.path.commonpath([last_real, src]) != last_real or src == last_real:
            print(f"  [跳过·非法备份路径] {bname}")
            continue
        dst = item["original_path"]
        if not os.path.isfile(src):
            print(f"  [跳过·备份缺失] {dst}")
            continue
        expected_sha = str(item.get("sha256", "")).strip().lower()
        if expected_sha and _sha256_file(src).lower() != expected_sha:
            print(f"  [跳过·哈希不符] {dst}")
            continue
        _write_atomic(dst, _read_utf8(src))
        restored += 1

    allowed_targets = {
        os.path.abspath(p)
        for p in (
            list(_filter_targets(cfg, "pointer_targets").keys())
            + list(_filter_targets(cfg, "summary_sources").values())
            + _filter_list(cfg, "marker_targets")
            + [os.path.join(root, "INDEX-DIGEST.md"), os.path.join(root, "ENV-TOOLS.txt")]
        )
    }
    removed = 0
    for cpath in man.get("created_targets", []):
        if os.path.abspath(cpath) in allowed_targets and os.path.isfile(cpath):
            os.unlink(cpath)
            removed += 1
    print(f"[已确认] 已从 {man.get('created')} 备份恢复 {restored} 个文件（清理新建 {removed} 个）。")
    return 0


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.3.0 单一源同步器")
    parser.add_argument("--root", default=DEFAULT_ROOT, help="规则根目录")
    parser.add_argument("--check", action="store_true", help="只读检查同步与路由状态")
    parser.add_argument("--render-rules", action="store_true", help="从 core_rules.json 渲染中英文受控片段与独立核心规则文件")
    parser.add_argument("--audit", action="store_true", help="运行引用审计")
    parser.add_argument("--canary", action="store_true", help="仅同步 canary_target")
    parser.add_argument("--restore", action="store_true", help="从 last 备份恢复")
    parser.add_argument("--no-audit", action="store_true", help="应急跳过前置审计")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    if args.render_rules:
        written, errs = render_core_outputs(root)
        if errs:
            for e in errs:
                print(f"[错误] {e}")
            return 1
        print(f"[已确认] 已从 core_rules.json 同步渲染 {len(written)} 份规则文件：")
        for p in written:
            print(f"  - {p}")
        return 0
    cfg = load_config(root)
    if args.check:
        return cmd_check(root, cfg)
    if args.audit:
        return audit_refs.audit(root=root)
    if args.restore:
        return cmd_restore(root, cfg)
    return cmd_sync(root, cfg, canary=args.canary, skip_audit=args.no_audit)


if __name__ == "__main__":
    sys.exit(main())
