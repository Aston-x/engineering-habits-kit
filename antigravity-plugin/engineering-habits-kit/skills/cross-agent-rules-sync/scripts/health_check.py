#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""health_check.py（参数化骨干版）—— 规则体系综合健康体检工具。

检查维度：
  1. 文本编码与换行（UTF-8 无 BOM + 纯 LF、零 NUL、零 U+FFFD）
  2. 核心常驻文档体积预算（01 + 02 字节上限，可在 config.json 配置）
  3. core_rules_snippet.md SHA-256 与各同步入口漂移检测
  4. SYMPTOM-INDEX.md 锚点有效性校验（XX#anchor）
  5. 可编辑源路径引用审计（调用 audit_refs.py）
  6. 备份轮转数量与 Git 仓库状态（建议项）
  7. 支持 --save-baseline / --compare 基线快照趋势对比与 --json 输出

用法：
  python health_check.py
  python health_check.py --root <规则根目录>
  python health_check.py --save-baseline
  python health_check.py --compare
  python health_check.py --json
  python health_check.py --strict
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit_refs  # noqa: E402


def _default_rules_root() -> Path:
    if (HERE / "rules").is_dir():
        return HERE
    res_dir = HERE.parent / "resources"
    if (res_dir / "rules").is_dir():
        return res_dir
    return HERE


def _load_cfg(root_override=None):
    cfg_path = HERE / "config.json"
    cfg = {}
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if root_override:
        base = Path(root_override).resolve()
    else:
        rr = cfg.get("rules_root", "")
        base = Path(rr).resolve() if (rr and not str(rr).startswith("<")) else _default_rules_root()
    return cfg, base


def _resolve(base: Path, val, default_name: str) -> Path:
    if not val or str(val).startswith("<"):
        return base / default_name
    p = Path(str(val))
    return p if p.is_absolute() else (base / p)


def _sha16(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def check_encoding(base: Path):
    errors = []
    targets = []
    rules_dir = base / "rules"
    if rules_dir.is_dir():
        targets.extend(sorted(rules_dir.glob("*.md")))
    for extra in (base / "RULES.md", base / "core_rules_snippet.md", base / "SYMPTOM-INDEX.md"):
        if extra.is_file():
            targets.append(extra)
    summaries_dir = base / "summaries"
    if summaries_dir.is_dir():
        targets.extend(sorted(summaries_dir.glob("*.md")))

    for fp in targets:
        raw = fp.read_bytes()
        rel = str(fp.relative_to(base))
        if b"\x00" in raw:
            errors.append(f"[编码] {rel} 包含 NUL 字节")
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"[编码] {rel} 存在 UTF-8 BOM（应无 BOM）")
        if b"\r\n" in raw:
            errors.append(f"[换行] {rel} 存在 CRLF（应为纯 LF）")
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"[编码] {rel} UTF-8 解码失败: {exc}")
            continue
        if "\ufffd" in txt:
            errors.append(f"[编码] {rel} 含替换坏字符 U+FFFD")
    return errors, len(targets)


def check_core_budget(base: Path, budget_bytes: int):
    warnings = []
    sizes = {}
    total = 0
    for name in ("01-纪律.md", "02-硬约束.md"):
        p = base / "rules" / name
        if p.is_file():
            sz = p.stat().st_size
            sizes[name] = sz
            total += sz
    if total > budget_bytes:
        warnings.append(f"[体量] 核心常驻文档 01+02 合计 {total} B，超出预算 {budget_bytes} B")
    return warnings, total, sizes


def check_snippet_sync(cfg: dict, snippet_path: Path):
    errors = []
    if not snippet_path.is_file():
        return [f"[核心红线] 缺少 {snippet_path}"], ""
    snippet_txt = snippet_path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    snippet_hash = _sha16(snippet_path)

    entry_paths = []
    for k in cfg.get("pointer_targets", {}):
        if not str(k).startswith("<") and not str(k).startswith("_"):
            entry_paths.append(k)
    for v in cfg.get("summary_sources", {}).values():
        if not str(v).startswith("<"):
            entry_paths.append(v)
    for p in cfg.get("marker_targets", []):
        if isinstance(p, str) and not p.startswith("<"):
            entry_paths.append(p)

    for ep in entry_paths:
        p = Path(ep)
        if not p.is_file():
            errors.append(f"[入口缺失] {ep}")
            continue
        txt = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if snippet_txt and snippet_txt not in txt:
            errors.append(f"[红线漂移] {ep} 未包含最新 core_rules_snippet.md ({snippet_hash})")
    return errors, snippet_hash


def check_symptom_anchors(base: Path, symptom_path: Path):
    errors = []
    if not symptom_path.is_file():
        return [f"[症状索引] 缺少 {symptom_path}"], 0
    txt = symptom_path.read_text(encoding="utf-8", errors="replace")
    refs = sorted(set(re.findall(r"(?<![A-Za-z0-9_])(\d{2})#([A-Za-z0-9._-]+)", txt)))
    rules_dir = base / "rules"
    bad = []
    for doc_num, anchor in refs:
        matches = sorted(rules_dir.glob(f"{doc_num}-*.md")) if rules_dir.is_dir() else []
        if not matches:
            bad.append(f"{doc_num}#{anchor}(文档缺失)")
            continue
        doc_txt = matches[0].read_text(encoding="utf-8", errors="replace")
        if anchor not in doc_txt:
            bad.append(f"{doc_num}#{anchor}(锚点未找到)")
    if bad:
        errors.append(f"[症状死锚点] SYMPTOM-INDEX.md 存在 {len(bad)} 个失效锚点: {bad[:5]}")
    return errors, len(refs)


def check_refs(base: Path, core_path: Path, symptom_path: Path, cfg: dict):
    srcs = []
    rules_dir = base / "rules"
    if rules_dir.is_dir():
        srcs.extend(str(p) for p in sorted(rules_dir.glob("*.md")))
    for extra in (base / "RULES.md", core_path, symptom_path):
        if extra.is_file():
            srcs.append(str(extra))
    for extra_s in cfg.get("audit_extra_sources", []):
        if isinstance(extra_s, str) and not extra_s.startswith("<") and Path(extra_s).is_file():
            srcs.append(extra_s)
    if not srcs:
        return [], 0
    rc = audit_refs.audit(sources=srcs, quiet=True)
    return ([] if rc == 0 else ["[死引用] audit_refs 检出失效路径引用"]), len(srcs)


def check_ops_hints(base: Path, max_backups: int):
    warnings = []
    bdir = base / "_backup"
    bcount = 0
    if bdir.is_dir():
        subs = [p for p in bdir.iterdir() if p.is_dir()]
        bcount = len(subs)
        if bcount > max_backups + 1:
            warnings.append(f"[备份] _backup 共 {bcount} 个目录，超过上限 {max_backups} + last")
    git_state = "未启用"
    if (base / ".git").is_dir():
        try:
            r = subprocess.run(
                ["git", "-C", str(base), "status", "--short"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            )
            git_state = "干净" if (r.returncode == 0 and not r.stdout.strip()) else "有未提交变更"
        except Exception:
            git_state = "查询失败"
    else:
        warnings.append("[版本控制] 规则根目录未初始化本地 Git（建议启用以追踪骨干演进）")
    return warnings, bcount, git_state


def main():
    parser = argparse.ArgumentParser(description="规则体系综合健康体检工具（参数化版）")
    parser.add_argument("--root", default="", help="覆盖规则根目录路径")
    parser.add_argument("--save-baseline", action="store_true", help="保存基线快照至 archive/health_baselines/")
    parser.add_argument("--compare", action="store_true", help="与 archive/health_baselines/latest.json 对比")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    parser.add_argument("--strict", action="store_true", help="建议项也视为失败退出码 1")
    args = parser.parse_args()

    cfg, base = _load_cfg(args.root or None)
    core_path = _resolve(base, cfg.get("core_snippet"), "core_rules_snippet.md")
    symptom_path = _resolve(base, cfg.get("symptom_index"), "SYMPTOM-INDEX.md")
    max_backups = int(cfg.get("max_backups", 4) or 4)
    budget = int(cfg.get("health_check", {}).get("core_budget_bytes", 36000))

    enc_errs, enc_count = check_encoding(base)
    bud_warns, core_bytes, core_sizes = check_core_budget(base, budget)
    snip_errs, snip_hash = check_snippet_sync(cfg, core_path)
    sym_errs, sym_count = check_symptom_anchors(base, symptom_path)
    ref_errs, ref_src_count = check_refs(base, core_path, symptom_path, cfg)
    ops_warns, bcount, git_state = check_ops_hints(base, max_backups)

    errors = enc_errs + snip_errs + sym_errs + ref_errs
    warnings = bud_warns + ops_warns
    report = {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "rules_root": str(base),
        "encoded_files_checked": enc_count,
        "core_bytes": core_bytes,
        "core_budget_bytes": budget,
        "core_sizes": core_sizes,
        "core_snippet_sha16": snip_hash,
        "symptom_anchors_checked": sym_count,
        "ref_sources_checked": ref_src_count,
        "backup_dirs": bcount,
        "git_state": git_state,
        "errors": errors,
        "warnings": warnings,
    }

    bl_dir = base / "archive" / "health_baselines"
    latest_path = bl_dir / "latest.json"
    if args.compare and latest_path.is_file():
        old = json.loads(latest_path.read_text(encoding="utf-8"))
        report["compare_delta"] = {
            "core_bytes_delta": core_bytes - int(old.get("core_bytes", core_bytes)),
            "errors_delta": len(errors) - len(old.get("errors", [])),
            "baseline_time": old.get("timestamp"),
        }

    if args.save_baseline:
        bl_dir.mkdir(parents=True, exist_ok=True)
        day_path = bl_dir / f"baseline_{datetime.date.today().isoformat()}.json"
        payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        day_path.write_text(payload, encoding="utf-8", newline="\n")
        latest_path.write_text(payload, encoding="utf-8", newline="\n")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"=== 规则体系健康体检 ({report['timestamp']}) ===")
        print(f"规则根: {base}")
        print(f"核心 01+02: {core_bytes} B / 预算 {budget} B | core_snippet={snip_hash or '缺失'} | git={git_state}")
        print(f"编码检查: {enc_count} 份 | 症状锚点: {sym_count} 个 | 审计源: {ref_src_count} 份 | 备份目录: {bcount} 个")
        if "compare_delta" in report:
            d = report["compare_delta"]
            print(f"基线对比({d['baseline_time']}): 核心字节 Δ={d['core_bytes_delta']:+d} | 错误数 Δ={d['errors_delta']:+d}")
        for e in errors:
            print(f"  [硬故障] {e}")
        for w in warnings:
            print(f"  [建议项] {w}")
        if not errors:
            print("结论: 硬门禁全部通过" + ("（存在建议项）" if warnings else "（健康）"))
        else:
            print(f"结论: 检出 {len(errors)} 项硬故障")

    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
