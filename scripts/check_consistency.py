#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full-repository consistency gate (scripts/check_consistency.py).

Validates 6 consistency pillars with zero third-party dependencies:
  1. Version consistency across VERSION, docs, installers, site, rules, and packager.
  2. Bilingual single-source rules consistency (core_rules.json <-> snippets <-> standalone-rules <-> site).
  3. Skills inventory & SKILL.md frontmatter/link consistency.
  4. Agent manifest consistency (agents-map.json <-> site/data.js <-> READMEs <-> installers).
  5. Test count & boundary documentation consistency (58 shared fixtures vs 163 independent regression cases,
     all Markdown relative links valid, zero stale references to removed legacy components).
  6. Clean-gate compatibility (health_check --strict, check_text_integrity, distill_check).

Exit codes:
  0 = All 6 consistency checks passed.
  1 = One or more inconsistencies detected.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
SYNC_SCRIPTS = SKILLS_DIR / "cross-agent-rules-sync" / "scripts"
RESOURCES_DIR = SKILLS_DIR / "cross-agent-rules-sync" / "resources"
SECURITY_DIR = REPO_ROOT / "tests" / "security_guard"

sys.path.insert(0, str(SYNC_SCRIPTS))
import sync as sync_mod  # noqa: E402

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "_backup", "release"}
LEGACY_FORBIDDEN_PATHS = (
    "antigravity-plugin",
    "mcp",
    "plugins-portal",
    "plugins-catalog.json",
    os.path.join("scripts", "open_plugin_selector.py"),
)
LEGACY_STALE_TOKENS = (
    "antigravity-plugin",
    "plugins-portal",
    "plugins-catalog.json",
    "open_plugin_selector.py",
    "AGENTS.core.zh.md",
)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _strip_fenced_code(md_text: str) -> str:
    out = []
    in_fence = False
    for ln in md_text.splitlines():
        if re.match(r"^\s*```", ln):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(ln)
    return "\n".join(out)


def _strip_changelog_section(md_text: str) -> str:
    lines = md_text.splitlines()
    out = []
    skip = False
    for ln in lines:
        if re.match(r"^##\s+(?:Changelog|版本变更记录)\b", ln):
            skip = True
            continue
        if skip and re.match(r"^##\s+", ln):
            skip = False
        if not skip:
            out.append(ln)
    return "\n".join(out)


def check_versions():
    errors = []
    ver_p = REPO_ROOT / "VERSION"
    if not ver_p.is_file():
        return ["Missing root VERSION file"], ""
    ver = _read_text(ver_p).strip()
    if not re.match(r"^\d+\.\d+\.\d+$", ver):
        return [f"Invalid VERSION format: {ver!r}"], ver

    vtag = f"v{ver}"
    must_contain = {
        "README.md": vtag,
        "README.zh-CN.md": vtag,
        "standalone-rules/AGENTS.core.md": vtag,
        "standalone-rules/AGENTS.core.en.md": vtag,
        "skills/cross-agent-rules-sync/SKILL.md": vtag,
        "skills/cross-agent-rules-sync/references/architecture-and-distillation.md": vtag,
        "site/index.html": vtag,
        "site/data.js": f'version: "{ver}"',
        "install.ps1": f'"{ver}"',
        "install.sh": f'"{ver}"',
        "scripts/package_release.py": vtag,
    }
    for rel, needle in must_contain.items():
        fp = REPO_ROOT / rel
        if not fp.is_file():
            errors.append(f"Missing versioned file: {rel}")
            continue
        txt = _read_text(fp)
        if needle not in txt:
            errors.append(f"Version mismatch in {rel}: missing {needle!r}")
        stale_short = re.findall(r"v\d+\.\d+(?![.\d])", txt)
        if stale_short:
            errors.append(f"Short version tag {sorted(set(stale_short))} found in {rel}; expected {vtag}")

    cr_p = RESOURCES_DIR / "core_rules.json"
    if cr_p.is_file():
        cr_data = json.loads(_read_text(cr_p))
        if cr_data.get("version") != ver:
            errors.append(f"core_rules.json version ({cr_data.get('version')!r}) != VERSION ({ver!r})")
    else:
        errors.append("Missing skills/cross-agent-rules-sync/resources/core_rules.json")

    return errors, ver


def check_rules_consistency():
    errors = []
    bind_errs, manifest = sync_mod.verify_core_rule_binding(str(RESOURCES_DIR), repo_root=str(REPO_ROOT))
    errors.extend(bind_errs)
    if manifest is None:
        if not errors:
            errors.append("Missing single-source core_rules.json")
        return errors, {}

    core_ids = [r["id"] for r in manifest["core_rules"]]
    rev_ids = [r["id"] for r in manifest["review_rules"]]

    # Verify site/data.js EN & ZH rules match core_rules.json IDs and counts
    data_js = _read_text(REPO_ROOT / "site" / "data.js")
    for block_key, expected_ids, label in (
        ("rules", core_ids, "core rules"),
        ("reviewRules", rev_ids, "review rules"),
    ):
        blocks = re.findall(rf"\b{block_key}:\s*\[([\s\S]*?)\n\s*\]", data_js)
        if len(blocks) != 2:
            errors.append(f"site/data.js expected 2 '{block_key}' blocks (en/zh), found {len(blocks)}")
            continue
        for idx, blk in enumerate(blocks):
            lang_lbl = "en" if idx == 0 else "zh"
            got_ids = re.findall(r'\[\s*"([A-Z]+\d+)"\s*,', blk)
            if got_ids != expected_ids:
                errors.append(f"site/data.js ({lang_lbl}) {label} IDs {got_ids} != core_rules.json {expected_ids}")

    # Verify README rule counts
    n_core, n_rev = len(core_ids), len(rev_ids)
    en_readme = _read_text(REPO_ROOT / "README.md")
    zh_readme = _read_text(REPO_ROOT / "README.zh-CN.md")
    if f"{n_core} Core Rules" not in en_readme or f"{n_rev}-point cross-model independent review" not in en_readme:
        errors.append(f"README.md rule count mismatch (expected {n_core} core + {n_rev} review)")
    if f"{n_core} 条通用底线" not in zh_readme or f"{n_rev} 条跨模型独立 Review" not in zh_readme:
        errors.append(f"README.zh-CN.md rule count mismatch (expected {n_core} core + {n_rev} review)")

    snip_zh = _read_text(RESOURCES_DIR / "core_rules_snippet.md")
    snip_en = _read_text(RESOURCES_DIR / "core_rules_snippet.en.md")
    info = {
        "core_count": n_core,
        "review_count": n_rev,
        "core_ids": f"{core_ids[0]}-{core_ids[-1]}",
        "review_ids": f"{rev_ids[0]}-{rev_ids[-1]}",
        "snippet_zh_sha16": sync_mod._sha16(snip_zh),
        "snippet_en_sha16": sync_mod._sha16(snip_en),
    }
    return errors, info


def check_skills_consistency():
    errors = []
    actual_skills = sorted(
        d.name for d in SKILLS_DIR.iterdir()
        if d.is_dir() and d.name not in SKIP_DIRS
    )
    if not actual_skills:
        return ["No skill directories found under skills/"], []

    for sname in actual_skills:
        sdir = SKILLS_DIR / sname
        smd = sdir / "SKILL.md"
        if not smd.is_file():
            errors.append(f"Missing SKILL.md in skills/{sname}")
            continue
        txt = _read_text(smd)
        m = re.match(r"^---\n(.*?)\n---\n", txt, re.DOTALL)
        if not m:
            errors.append(f"skills/{sname}/SKILL.md missing YAML frontmatter")
        else:
            fm = m.group(1)
            nm = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", fm)
            if not nm or nm.group(1) != sname:
                errors.append(f"skills/{sname}/SKILL.md frontmatter name mismatch: {nm.group(1) if nm else None!r}")
            if not re.search(r"(?m)^description:\s*\S+", fm):
                errors.append(f"skills/{sname}/SKILL.md missing description")
        for link in re.findall(r"\[[^\]]+\]\((\.\.?/[^)#\s]+)\)", _strip_fenced_code(txt)):
            target = (sdir / link).resolve()
            if not target.exists():
                errors.append(f"skills/{sname}/SKILL.md broken relative link: {link}")

    # Check core_rules.json, standalone-rules, READMEs, site/data.js
    cr_data = json.loads(_read_text(RESOURCES_DIR / "core_rules.json"))
    cr_skills = sorted(s["id"] for s in cr_data.get("core_skills", []))
    if cr_skills != actual_skills:
        errors.append(f"core_rules.json core_skills {cr_skills} != skills/ {actual_skills}")

    for rel in ("standalone-rules/AGENTS.core.md", "standalone-rules/AGENTS.core.en.md", "README.md", "README.zh-CN.md"):
        txt = _read_text(REPO_ROOT / rel)
        for sname in actual_skills:
            if f"`{sname}`" not in txt:
                errors.append(f"{rel} missing skill reference `{sname}`")

    data_js = _read_text(REPO_ROOT / "site" / "data.js")
    skill_blocks = re.findall(r"\bskills:\s*\[([\s\S]*?)\n\s*\]", data_js)
    if len(skill_blocks) != 2:
        errors.append(f"site/data.js expected 2 'skills' blocks (en/zh), found {len(skill_blocks)}")
    else:
        for idx, blk in enumerate(skill_blocks):
            got = sorted(re.findall(r'name:\s*"([a-z0-9-]+)"', blk))
            if got != actual_skills:
                errors.append(f"site/data.js ({'en' if idx == 0 else 'zh'}) skills {got} != skills/ {actual_skills}")

    # Installers must dynamically iterate skills/ rather than hardcoding stale names
    ps1_txt = _read_text(REPO_ROOT / "install.ps1")
    sh_txt = _read_text(REPO_ROOT / "install.sh")
    if "Get-ChildItem -LiteralPath $SkillsSrc -Directory" not in ps1_txt:
        errors.append("install.ps1 missing dynamic skills/ directory scan")
    if 'for sdir in "$SKILLS_SRC"/*/' not in sh_txt:
        errors.append("install.sh missing dynamic skills/ directory scan")

    return errors, actual_skills


def _expected_display_paths(agent_def: dict):
    env_home = str(agent_def.get("envHome") or "").strip()
    rpath = str(agent_def["rulePath"]).strip()
    sdir = str(agent_def["skillDir"]).strip()
    if env_home:
        return f"${env_home}/{rpath}", f"${env_home}/{sdir}"
    return rpath, sdir


def _parse_site_agents(data_js: str):
    m = re.search(r"\bagents:\s*\[([\s\S]*?)\n\s*\],\s*\n\s*guardPresets:", data_js)
    if not m:
        return None
    out = []
    for obj in re.findall(r"\{([^{}]+)\}", m.group(1)):
        def _field(key):
            fm = re.search(rf'\b{key}:\s*"([^"]*)"', obj)
            return fm.group(1) if fm else ""
        out.append({
            "id": _field("id"),
            "ruleKind": _field("ruleKind"),
            "rulePath": _field("rulePath"),
            "skillDir": _field("skillDir"),
        })
    return out


def _parse_readme_agents_table(readme_text: str):
    rows = []
    for ln in readme_text.splitlines():
        m = re.match(r"^\|\s*`([a-z0-9-]+)`\s*\|\s*[^|]+\|\s*`([^`]+)`\s*\|\s*`([^`]+)`[^|]*\|\s*`([^`]+)`\s*\|", ln)
        if m:
            rows.append({
                "id": m.group(1),
                "ruleKind": m.group(2),
                "rulePath": m.group(3),
                "skillDir": m.group(4),
            })
    return rows


def check_agents_consistency():
    errors = []
    am_p = REPO_ROOT / "agents-map.json"
    if not am_p.is_file():
        return ["Missing agents-map.json"], 0
    am_data = json.loads(_read_text(am_p))
    agents = am_data.get("agents") or []
    if not agents:
        return ["agents-map.json contains 0 agents"], 0

    expected_map = []
    seen = set()
    for a in agents:
        aid = str(a.get("id") or "").strip()
        if not aid or aid in seen:
            errors.append(f"agents-map.json invalid or duplicate agent id: {aid!r}")
            continue
        seen.add(aid)
        rp, sd = _expected_display_paths(a)
        expected_map.append((aid, str(a.get("ruleKind") or ""), rp, sd))

    # Compare with site/data.js
    data_js = _read_text(REPO_ROOT / "site" / "data.js")
    site_agents = _parse_site_agents(data_js)
    if site_agents is None:
        errors.append("Failed to parse agents array in site/data.js")
    else:
        got_site = [
            (a["id"], a["ruleKind"], a["rulePath"].split(" (")[0].strip(), a["skillDir"].strip())
            for a in site_agents
        ]
        if got_site != expected_map:
            errors.append(f"site/data.js agents mismatch vs agents-map.json: count site={len(got_site)} map={len(expected_map)}")
            for exp_row, got_row in zip(expected_map, got_site):
                if exp_row != got_row:
                    errors.append(f"  site/data.js diff: expected={exp_row} got={got_row}")

    # Compare with README.md and README.zh-CN.md tables
    for rel in ("README.md", "README.zh-CN.md"):
        rows = _parse_readme_agents_table(_read_text(REPO_ROOT / rel))
        got_rows = [(r["id"], r["ruleKind"], r["rulePath"].strip(), r["skillDir"].strip()) for r in rows]
        if got_rows != expected_map:
            errors.append(f"{rel} Supported Agents table mismatch vs agents-map.json (table={len(got_rows)}, map={len(expected_map)})")
            for exp_row, got_row in zip(expected_map, got_rows):
                if exp_row != got_row:
                    errors.append(f"  {rel} diff: expected={exp_row} got={got_row}")

    # Installers must read agents-map.json
    for rel in ("install.ps1", "install.sh"):
        if "agents-map.json" not in _read_text(REPO_ROOT / rel):
            errors.append(f"{rel} does not reference agents-map.json")

    return errors, len(expected_map)


def check_tests_and_docs_consistency():
    errors = []

    # 5A. Shared guard_fixtures.json count (must stay strictly distinct from independent suite)
    fix_p = RESOURCES_DIR / "evals" / "guard_fixtures.json"
    fix_data = json.loads(_read_text(fix_p))
    shared_cnt = len(fix_data.get("cases") or [])
    if shared_cnt <= 0:
        errors.append("guard_fixtures.json has 0 cases")

    # 5B. Independent security regression suite actual counts vs KNOWN_BOUNDARIES.md
    reg_script = SECURITY_DIR / "run_security_regression.py"
    bound_doc = SECURITY_DIR / "KNOWN_BOUNDARIES.md"
    proc = subprocess.run(
        [sys.executable, str(reg_script)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        errors.append(f"run_security_regression.py failed (exit {proc.returncode}): {proc.stdout[-300:]}")
        reg_counts = {}
        reg_total = 0
    else:
        reg_counts = {}
        reg_total = 0
        for ln in proc.stdout.splitlines():
            m = re.match(r"^([A-Za-z0-9()/_& -]+?)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", ln)
            if not m:
                continue
            cat = m.group(1).strip()
            tot = int(m.group(2))
            if cat == "TOTAL":
                reg_total = tot
            else:
                reg_counts[cat] = tot

    if bound_doc.is_file() and reg_counts:
        btxt = _read_text(bound_doc)
        doc_counts = {}
        doc_total = None
        for ln in btxt.splitlines():
            m_row = re.match(r"^\|\s*([^|]+?)\s*\|\s*\*?\*?(\d+)\*?\*?\s*\|\s*([^|]+)\|", ln)
            if not m_row:
                continue
            cat_raw = m_row.group(1).strip().strip("*").replace("`", "")
            val = int(m_row.group(2))
            if cat_raw.upper() == "TOTAL":
                doc_total = val
            else:
                doc_counts[cat_raw] = val
        if doc_counts != reg_counts:
            errors.append(f"KNOWN_BOUNDARIES.md category counts {doc_counts} != live run {reg_counts}")
        if doc_total != reg_total:
            errors.append(f"KNOWN_BOUNDARIES.md TOTAL ({doc_total}) != live run ({reg_total})")
        if f"({reg_total} total cases)" not in btxt:
            errors.append(f"KNOWN_BOUNDARIES.md header count mismatch (expected '{reg_total} total cases')")
    elif not bound_doc.is_file():
        errors.append("Missing tests/security_guard/KNOWN_BOUNDARIES.md")

    # Verify shared fixtures count (58) and independent regression count (163) are never conflated
    mixed_sum = shared_cnt + reg_total
    for rel, need_shared, need_reg in (
        ("README.md", f"{shared_cnt} shared", f"{reg_total} independent"),
        ("README.zh-CN.md", f"{shared_cnt} 条共享", f"{reg_total} 条用例"),
        ("site/data.js", f"{shared_cnt} / {reg_total}", f"{reg_total}"),
        ("site/index.html", f"{shared_cnt} shared fixtures", f"{reg_total} independent"),
    ):
        txt = _read_text(REPO_ROOT / rel)
        if need_shared not in txt:
            errors.append(f"{rel} missing accurate shared fixture count ({need_shared!r})")
        if reg_total and need_reg not in txt:
            errors.append(f"{rel} missing accurate independent security regression count ({need_reg!r})")
        if reg_total and re.search(rf"\b{mixed_sum}\b", txt):
            errors.append(f"{rel} conflates shared fixtures ({shared_cnt}) + security regression ({reg_total}) into {mixed_sum}")

    if f"（{shared_cnt} 条" not in str(fix_data.get("_comment", "")):
        errors.append(f"guard_fixtures.json _comment count mismatch (actual={shared_cnt})")

    # 5C. All Markdown relative links across repository must resolve to existing files/dirs
    checked_links = 0
    for root, dirs, fnames in os.walk(REPO_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(fnames):
            if not fn.endswith(".md"):
                continue
            fp = Path(root) / fn
            rel_fp = fp.relative_to(REPO_ROOT).as_posix()
            # Skip local git-ignored private notes if present
            if fn == "提交要求.md":
                continue
            body = _strip_fenced_code(_read_text(fp))
            for raw_target in re.findall(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", body):
                if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_no_anchor = raw_target.split("#", 1)[0]
                if not target_no_anchor:
                    continue
                checked_links += 1
                resolved = (fp.parent / target_no_anchor).resolve()
                if not resolved.exists():
                    errors.append(f"Broken relative link in {rel_fp}: {raw_target}")

    # 5D. Forbidden removed legacy paths on disk & stale references in active files
    for lrel in LEGACY_FORBIDDEN_PATHS:
        if (REPO_ROOT / lrel).exists():
            errors.append(f"Forbidden legacy path exists: {lrel}")

    skip_stale_files = {
        "scripts/package_release.py",
        "scripts/check_consistency.py",
        "提交要求.md",
    }
    for root, dirs, fnames in os.walk(REPO_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(fnames):
            if not fn.endswith((".md", ".html", ".js", ".json", ".yml", ".yaml", ".ps1", ".sh")):
                continue
            fp = Path(root) / fn
            rel_fp = fp.relative_to(REPO_ROOT).as_posix()
            if rel_fp in skip_stale_files:
                continue
            txt = _read_text(fp)
            if rel_fp in ("README.md", "README.zh-CN.md"):
                txt = _strip_changelog_section(txt)
            for tok in LEGACY_STALE_TOKENS:
                if tok in txt:
                    errors.append(f"Stale legacy token {tok!r} found in active file {rel_fp}")

    return errors, {"shared_fixtures": shared_cnt, "security_regression": reg_total, "checked_links": checked_links}


def check_hygiene_gates():
    errors = []
    gates = [
        ("health_check.py --strict", [sys.executable, str(SYNC_SCRIPTS / "health_check.py"), "--strict"]),
        ("check_text_integrity.py", [sys.executable, str(SKILLS_DIR / "windows-agent-pitfalls" / "scripts" / "check_text_integrity.py"), "."]),
        ("distill_check.py", [sys.executable, str(SYNC_SCRIPTS / "distill_check.py"), ".", "--no-zip", "--skip-gitignored"]),
    ]
    for label, cmd in gates:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", timeout=30)
        if proc.returncode != 0:
            snippet = (proc.stdout + "\n" + proc.stderr).strip()[-400:]
            errors.append(f"{label} failed (exit {proc.returncode}): {snippet}")
    return errors


def main():
    parser = argparse.ArgumentParser(description="engineering-habits-kit full-repository consistency gate")
    parser.add_argument("--skip-hygiene-gates", action="store_true", help="Skip subprocess health/integrity/distill checks (for fast inner loops)")
    args = parser.parse_args()

    checks = []

    e1, ver = check_versions()
    checks.append(("1. Version Consistency", e1, f"VERSION={ver}"))

    e2, rinfo = check_rules_consistency()
    rdetail = (
        f"{rinfo.get('core_count', 0)} core ({rinfo.get('core_ids', '-')}) + "
        f"{rinfo.get('review_count', 0)} review ({rinfo.get('review_ids', '-')}), "
        f"sha16 zh={rinfo.get('snippet_zh_sha16', '-')} en={rinfo.get('snippet_en_sha16', '-')}"
    )
    checks.append(("2. Rules Consistency (EN/ZH Single Source)", e2, rdetail))

    e3, skills = check_skills_consistency()
    checks.append(("3. Skills Inventory & Links", e3, f"{len(skills)} skills: {', '.join(skills)}"))

    e4, n_agents = check_agents_consistency()
    checks.append(("4. Agent Manifest Sync", e4, f"{n_agents} agents synced across map/site/README/installers"))

    e5, tinfo = check_tests_and_docs_consistency()
    tdetail = (
        f"shared_fixtures={tinfo.get('shared_fixtures', 0)}, "
        f"security_regression={tinfo.get('security_regression', 0)}, "
        f"relative_links={tinfo.get('checked_links', 0)}"
    )
    checks.append(("5. Tests, Boundaries & Links", e5, tdetail))

    if args.skip_hygiene_gates:
        checks.append(("6. Hygiene Gates Compatibility", [], "skipped by --skip-hygiene-gates"))
    else:
        e6 = check_hygiene_gates()
        checks.append(("6. Hygiene Gates Compatibility", e6, "health_check --strict + check_text_integrity + distill_check"))

    print("=== Full-Repository Consistency Gate ===")
    failed_total = 0
    for title, errs, detail in checks:
        status = "PASS" if not errs else "FAIL"
        print(f"[{status}] {title} ({detail})")
        for e in errs:
            failed_total += 1
            print(f"  - {e}")

    if failed_total:
        print(f"\nCONSISTENCY_GATE_FAILED ({failed_total} issue(s))")
        return 1

    print("\nCONSISTENCY_GATE_OK (6/6 checks passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
