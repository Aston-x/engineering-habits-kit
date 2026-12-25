#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""健康体检器（health_check.py）。

检查项：
  1. 编码与行尾（UTF-8 无 BOM + 纯 LF、零 NUL、零 U+FFFD）
  2. 体量预算（常驻 <=35 行 / 路由表 <=10 行 / 模块 <=80 行，可由 config.json 覆盖）
  3. 空白归一化核心红线 SHA-256 与各入口漂移
  4. SYMPTOM-INDEX.md 真实 Markdown 标题锚点校验（支持显式 {#anchor} 与标题 slug）
  5. audit_refs 引用审计 + 可选 distill_check 脱敏门禁
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
_CAND_ROOT = HERE.parent
DEFAULT_ROOT = (
    _CAND_ROOT / "resources"
    if (not (_CAND_ROOT / "rules").is_dir() and (_CAND_ROOT / "resources" / "rules").is_dir())
    else _CAND_ROOT
)
sys.path.insert(0, str(HERE))
import audit_refs  # noqa: E402
import distill_check  # noqa: E402
import sync as sync_mod  # noqa: E402


def _norm_ws(text: str) -> str:
    return "\n".join(ln.rstrip() for ln in text.replace("\r\n", "\n").strip().splitlines())


def _sha16(text: str) -> str:
    return hashlib.sha256(_norm_ws(text).encode("utf-8")).hexdigest()[:16]


def _extract_anchors(md_text: str) -> set:
    """提取文档内所有真实 Markdown 标题锚点（显式 {#id} 与标题 slug）。"""
    anchors = set()
    for ln in md_text.splitlines():
        if not ln.startswith("#"):
            continue
        m_exp = re.search(r"\{#([A-Za-z0-9._-]+)\}\s*$", ln)
        if m_exp:
            anchors.add(m_exp.group(1))
        title = re.sub(r"\s*\{#[^}]+\}\s*$", "", ln.lstrip("#").strip()).lower()
        slug = re.sub(r"[^\w\u4e00-\u9fff\- ]+", "", title).strip().replace(" ", "-")
        if slug:
            anchors.add(slug)
    return anchors


def _load_cfg(root: Path) -> dict:
    cfg_p = root / "config.json"
    if cfg_p.is_file():
        return json.loads(cfg_p.read_text(encoding="utf-8"))
    return {}


def check_encoding_and_budgets(root: Path, cfg: dict):
    errors = []
    warnings = []
    budgets = cfg.get("budgets", {})
    snip_max = int(budgets.get("snippet_max_lines", 35))
    route_max = int(budgets.get("index_route_max_rows", 10))
    mod_max = int(budgets.get("module_max_lines", 80))

    targets = sorted((root / "rules").glob("*.md")) if (root / "rules").is_dir() else []
    for name in (
        "core_rules_snippet.md", "SYMPTOM-INDEX.md", "README.md",
        "preferences.md", "preferences.example.md", "HANDOFF.template.md",
    ):
        p = root / name
        if p.is_file():
            targets.append(p)
    for sub in ("evals", "summaries"):
        sdir = root / sub
        if sdir.is_dir():
            targets.extend(sorted(sdir.glob("*.md")))
    if (root / "archive").is_dir():
        targets.extend(sorted((root / "archive").rglob("*.md")))

    for fp in targets:
        raw = fp.read_bytes()
        rel = fp.relative_to(root).as_posix()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"[编码] {rel} 含 UTF-8 BOM")
        if b"\r\n" in raw:
            errors.append(f"[换行] {rel} 含 CRLF")
        if b"\x00" in raw:
            errors.append(f"[损坏] {rel} 含 NUL 字节")
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"[编码] {rel} 非法 UTF-8: {exc}")
            continue
        if "\ufffd" in txt:
            errors.append(f"[损坏] {rel} 含 U+FFFD")
        line_count = len(txt.splitlines())

        if fp.name == "core_rules_snippet.md" and line_count > snip_max:
            warnings.append(f"[预算] {rel} 为 {line_count} 行 > {snip_max} 行")
        elif fp.parent.name == "rules" and fp.name == "00-INDEX.md":
            route_rows = [
                ln for ln in txt.splitlines()
                if ln.startswith("| ") and not ln.startswith("| :---") and not ln.startswith("| ---") and not ln.startswith("| 症状")
            ]
            if len(route_rows) > route_max:
                warnings.append(f"[预算] 00-INDEX 路由表 {len(route_rows)} 行 > {route_max} 行")
        elif fp.parent.name == "rules" and line_count > mod_max:
            warnings.append(f"[预算] {rel} 为 {line_count} 行 > {mod_max} 行")

    if cfg.get("include_preferences") and (root / "core_rules_snippet.md").is_file() and (root / "preferences.md").is_file():
        s_lines = len((root / "core_rules_snippet.md").read_text(encoding="utf-8").strip().splitlines())
        p_lines = len((root / "preferences.md").read_text(encoding="utf-8").strip().splitlines())
        merged_lines = s_lines + (p_lines + 1 if p_lines else 0)
        if merged_lines > snip_max:
            warnings.append(f"[预算] 常驻底线+偏好合并后为 {merged_lines} 行 > {snip_max} 行")
    return errors, warnings, len(targets)


def check_symptom_anchors(root: Path):
    errors = []
    sym_p = root / "SYMPTOM-INDEX.md"
    if not sym_p.is_file():
        return ["[症状索引] 缺少 SYMPTOM-INDEX.md"], 0
    txt = sym_p.read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r"`([A-Za-z0-9._-]+\.md)#([A-Za-z0-9._-]+)`", txt)))
    for fname, anchor in refs:
        doc_p = root / "rules" / fname
        if not doc_p.is_file():
            errors.append(f"[症状死链] {fname}#{anchor}（文件不存在）")
            continue
        anchors = _extract_anchors(doc_p.read_text(encoding="utf-8"))
        if anchor not in anchors:
            errors.append(f"[症状死锚点] {fname}#{anchor}（无匹配 Markdown 标题锚点）")
    return errors, len(refs)


def check_entrypoints(root: Path, cfg: dict):
    errors = []
    snip_p = root / "core_rules_snippet.md"
    if not snip_p.is_file():
        return ["[缺失] core_rules_snippet.md"], ""
    raw_snip = snip_p.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    if cfg.get("include_preferences"):
        pref_p = root / "preferences.md"
        if pref_p.is_file():
            pref_body = pref_p.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
            tail = "<!-- CORE-RULES-SYNC-END -->"
            if pref_body and tail in raw_snip:
                raw_snip = raw_snip.replace(tail, "\n" + pref_body + "\n" + tail, 1)
            elif pref_body:
                raw_snip = raw_snip + "\n\n" + pref_body
    snip_norm = _norm_ws(raw_snip)
    snip_sha = _sha16(snip_norm)

    targets = []
    for k in cfg.get("pointer_targets", {}):
        if isinstance(k, str) and not k.startswith("<"):
            targets.append(Path(k))
    for v in cfg.get("summary_sources", {}).values():
        if isinstance(v, str) and not v.startswith("<"):
            targets.append(Path(v))
    for p in cfg.get("marker_targets", []):
        if isinstance(p, str) and not p.startswith("<"):
            targets.append(Path(p))

    foreign = cfg.get("foreign_markers", [])
    for ep in targets:
        if not ep.is_file():
            errors.append(f"[入口缺失] {ep}")
            continue
        ep_norm = _norm_ws(ep.read_text(encoding="utf-8"))
        if any(mk and mk in ep_norm for mk in foreign):
            continue
        if "<!-- CORE-RULES-SYNC-BEGIN" in ep_norm and "<!-- CORE-RULES-SYNC-END -->" not in ep_norm:
            errors.append(f"[受控块未闭合] {ep} 存在 BEGIN 但缺少 END")
            continue
        if snip_norm not in ep_norm:
            errors.append(f"[红线漂移] {ep} 未匹配最新红线（{snip_sha}）")

    # 联动校验指针路由、摘要正文与派生生成物是否漂移（免重型采集）
    if cfg and not str(cfg.get("rules_root", "")).startswith("<") and (root / "config.json").is_file():
        s_cfg = sync_mod.load_config(str(root))
        if not s_cfg.get("_fallback"):
            full_snip = sync_mod._load_snippet(str(root), s_cfg)
            docs = sync_mod._load_rules_docs(str(root))
            exclude = s_cfg.get("envtools_exclude_prefixes", ["00-", "topic."])
            for target, idx_ref in sync_mod._filter_targets(s_cfg, "pointer_targets").items():
                tp = Path(target)
                if not tp.is_file():
                    continue
                cur = sync_mod._read_utf8(str(tp))
                if sync_mod._has_foreign_marker(cur, foreign):
                    continue
                want = sync_mod.build_pointer(str(root), idx_ref, full_snip)
                if sync_mod.strip_volatile(cur) != sync_mod.strip_volatile(want):
                    errors.append(f"[指针漂移] {tp} 入口路由或内容未同步")
            cached_facts = None
            for src, target in sync_mod._filter_targets(s_cfg, "summary_sources").items():
                sp, tp = Path(src), Path(target)
                if not sp.is_file() or not tp.is_file():
                    continue
                cur = sync_mod._read_utf8(str(tp))
                if sync_mod._has_foreign_marker(cur, foreign):
                    continue
                raw_src = sync_mod._read_utf8(str(sp))
                if "{{" in raw_src and "}}" in raw_src and cached_facts is None:
                    cached_facts = sync_mod.livefacts.collect(root=str(root))
                want = sync_mod.build_summary(str(root), str(sp), full_snip, facts=cached_facts, collect_live=False)
                if sync_mod.strip_volatile(cur) != sync_mod.strip_volatile(want):
                    errors.append(f"[摘要漂移] {tp} 正文与摘要源 {sp.name} 不一致")
            for label, out_p, want in (
                ("INDEX-DIGEST.md", root / "INDEX-DIGEST.md", sync_mod.build_digest(str(root), docs, full_snip)),
                ("ENV-TOOLS.txt", root / "ENV-TOOLS.txt", sync_mod.build_envtools(str(root), docs, exclude)),
            ):
                if not out_p.is_file() or sync_mod.strip_volatile(sync_mod._read_utf8(str(out_p))) != sync_mod.strip_volatile(want):
                    errors.append(f"[生成物漂移] {label} 未同步")
    return errors, snip_sha


def check_dsh_guard(root: Path, cfg: dict):
    """检查 config.json 可选配置的宿主守卫接线是否仍存在（纯配置驱动）。"""
    dg = cfg.get("dsh_guard")
    if not isinstance(dg, dict) or not dg:
        return []
    pkg_raw = str(dg.get("profile_package_json") or "").strip()
    plugin_name = str(dg.get("plugin_name") or "").strip()
    entry_raw = str(dg.get("plugin_entry") or "").strip()
    adapter_raw = str(dg.get("adapter_script") or "").strip()
    if not pkg_raw or pkg_raw.startswith("<"):
        return []
    errors = []
    pkg_p = Path(pkg_raw)
    if not pkg_p.is_file():
        errors.append(f"[宿主守卫漂移] profile package.json 缺失: {pkg_p}")
        return errors
    try:
        pkg_data = json.loads(pkg_p.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"[宿主守卫漂移] profile package.json 解析失败: {exc}")
        return errors
    deps = pkg_data.get("dependencies") if isinstance(pkg_data.get("dependencies"), dict) else {}
    bundles = (pkg_data.get("dsh") or {}).get("profile", {}).get("bundles") or []
    if plugin_name and plugin_name not in deps:
        errors.append(f"[宿主守卫漂移] dependencies 缺少 {plugin_name}")
    if plugin_name and plugin_name not in bundles:
        errors.append(f"[宿主守卫漂移] dsh.profile.bundles 缺少 {plugin_name}")
    if entry_raw and not Path(entry_raw).is_file():
        errors.append(f"[宿主守卫漂移] 插件入口缺失: {entry_raw}")
    if adapter_raw and not Path(adapter_raw).is_file():
        errors.append(f"[宿主守卫漂移] 适配器脚本缺失: {adapter_raw}")
    return errors


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit v2.1.1 健康体检器")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="规则根目录")
    parser.add_argument("--distill", action="store_true", help="同时执行 fail-closed 脱敏门禁（仅扫外发产物目录）")
    parser.add_argument("--distill-target", default="", help="外发脱敏产物目录/压缩包（覆盖 config.json distill_target；留空则查 <root>/distilled）")
    parser.add_argument("--words", default="", help="可选脱敏敏感词表路径")
    parser.add_argument("--strict", action="store_true", help="建议项也视为失败")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    cfg = _load_cfg(root)

    e_enc, w_bud, enc_cnt = check_encoding_and_budgets(root, cfg)
    e_sym, sym_cnt = check_symptom_anchors(root)
    e_ep, snip_sha = check_entrypoints(root, cfg)
    e_host = check_dsh_guard(root, cfg)
    rc_ref = audit_refs.audit(root=str(root), quiet=True)
    e_ref = [] if rc_ref == 0 else [f"[引用审计] exit={rc_ref}"]

    e_distill = []
    distill_status = "SKIPPED"
    if args.distill:
        # 路线 A：本机权威源可含本机路径，不参与自扫；仅扫外发产物目标。
        explicit_dt = args.distill_target.strip() or str(cfg.get("distill_target", "")).strip()
        default_dt = root / "distilled"
        if explicit_dt:
            dt_path = Path(explicit_dt)
            if not dt_path.is_absolute():
                dt_path = root / dt_path
            distill_status, info = distill_check.scan_target(str(dt_path), words_path=args.words)
            if distill_status != "CLEAN":
                e_distill.append(f"[脱敏门禁] {distill_status}: {info['reason']} ({dt_path})")
        elif default_dt.exists():
            distill_status, info = distill_check.scan_target(str(default_dt), words_path=args.words)
            if distill_status != "CLEAN":
                e_distill.append(f"[脱敏门禁] {distill_status}: {info['reason']} ({default_dt})")
        else:
            distill_status = "SKIPPED(无外发目录 distilled/)"

    errors = e_enc + e_sym + e_ep + e_host + e_ref + e_distill
    report = {
        "root": str(root),
        "checked_files": enc_cnt,
        "core_sha16": snip_sha,
        "symptom_anchors": sym_cnt,
        "distill_status": distill_status,
        "errors": errors,
        "warnings": w_bud,
        "status": "FAIL" if errors else ("ADVISORY" if w_bud else "HEALTHY"),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"=== 健康体检 ({report['status']}) ===")
        print(f"规则根: {root} | 检查文件: {enc_cnt} | 红线哈希: {snip_sha} | 症状锚点: {sym_cnt} | 脱敏: {distill_status}")
        for x in errors:
            print("  [硬故障] " + x)
        for x in w_bud:
            print("  [预算提示] " + x)
        if not errors and not w_bud:
            print("结论: 完全健康。")

    if errors or (args.strict and w_bud):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
